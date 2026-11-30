"""读取并校验站点内容：site.json、projects.json 和带 frontmatter 的 Markdown。"""

from __future__ import annotations

import json
import ipaddress
import re
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import mistune
from mistune.toc import add_toc_hook

STATUSES = ("building", "intro", "open", "live")
STATUS_LABELS = {"building": "建设中", "intro": "仅介绍", "open": "开源", "live": "在线"}
LINK_TYPES = ("page", "external", "none")
_SLUG = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
_SITE_KEYS = (
    "name", "tagline", "poem", "identity", "headline", "intro",
    "description", "base_url", "sponsored_links", "email", "accounts",
)
_URL_CONTROL_OR_SPACE = re.compile(r"[\x00-\x20\x7f\\]")
_DNS_LABEL = re.compile(r"^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$", re.IGNORECASE)

_STATIC = Path(__file__).resolve().parents[1] / "static"
_PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
_SVG_VIEWBOX_RE = re.compile(r'viewBox=["\']\s*[-\d.]+\s+[-\d.]+\s+([\d.]+)\s+([\d.]+)\s*["\']')
_SVG_ATTR_RE = re.compile(r'^(?=.*\bwidth=["\']([\d.]+)(?:px)?["\'])(?=.*\bheight=["\']([\d.]+)(?:px)?["\'])', re.S)
_FIGURE_CAPTION_RE = re.compile(
    r"<p>((?:<picture>(?:(?!</p>).)*?</picture>|<img [^>]*>))\s*<em>((?:(?!</em>|</p>).)*)</em></p>",
    re.S,
)
_FIGURE_SOLO_RE = re.compile(r"<p>((?:<picture>(?:(?!</p>).)*?</picture>|<img [^>]*>))</p>", re.S)
_CODE_FENCE_RE = re.compile(r"```[\s\S]*?```|`[^`\n]+`")
_CJK_RE = re.compile(r"[\u4e00-\u9fff\u3400-\u4dbf]")
_WORD_RE = re.compile(r"[A-Za-z0-9_'-]+")


def _png_size(path: Path) -> tuple[int, int] | None:
    """读 PNG 头里的宽高；文件缺失或不是 PNG 时返回 None。"""
    try:
        with path.open("rb") as file:
            head = file.read(24)
    except OSError:
        return None
    if head[:8] != _PNG_SIGNATURE or head[12:16] != b"IHDR":
        return None
    return int.from_bytes(head[16:20], "big"), int.from_bytes(head[20:24], "big")


def _svg_size(path: Path) -> tuple[int, int] | None:
    """读 SVG 根元素的 viewBox 或固定像素宽高，避免内嵌 SVG 配图缺少尺寸。"""
    if path.suffix.lower() != ".svg":
        return None
    try:
        head = path.read_text(encoding="utf-8", errors="ignore")[:2048]
    except OSError:
        return None
    m = _SVG_VIEWBOX_RE.search(head)
    if not m:
        tag_end = head.find(">")
        m = _SVG_ATTR_RE.search(head[: tag_end + 1] if tag_end != -1 else head)
    if not m:
        return None
    w, h = round(float(m.group(1))), round(float(m.group(2)))
    return (w, h) if w > 0 and h > 0 else None


def _image_size(path: Path) -> tuple[int, int] | None:
    return _png_size(path) or _svg_size(path)


def _estimate_reading_minutes(markdown_body: str) -> int:
    """按中文约 350 字/分、英文约 200 词/分估算阅读时长（至少 1 分钟）。"""
    plain = _CODE_FENCE_RE.sub(" ", markdown_body)
    plain = re.sub(r"!\[[^\]]*\]\([^)]+\)|\[([^\]]+)\]\([^)]+\)", r" \1 ", plain)
    cjk_count = len(_CJK_RE.findall(plain))
    ascii_only = _CJK_RE.sub(" ", plain)
    word_count = len(_WORD_RE.findall(ascii_only))
    if cjk_count + word_count == 0:
        return 0
    return max(1, round(cjk_count / 350 + word_count / 200))


def _upgrade_figures(html: str) -> str:
    """将独立的「图片」或「图片 + 斜体说明」段落转为语义化 <figure>/<figcaption>。"""
    html = _FIGURE_CAPTION_RE.sub(r"<figure>\1<figcaption>\2</figcaption></figure>", html)
    return _FIGURE_SOLO_RE.sub(r"<figure>\1</figure>", html)


class _Renderer(mistune.HTMLRenderer):
    """站内截图放在 static/shots/，渲染时补上宽高、WebP source 和懒加载，避免图片出现时页面跳动。"""

    def image(self, text: str, url: str, title: str | None = None) -> str:
        html = super().image(text, url, title)
        if not url.startswith("/shots/"):
            return html
        path = (_STATIC / url.lstrip("/")).resolve()
        size = _image_size(path) if path.is_relative_to(_STATIC) else None
        if size is None:
            return html
        img = html.replace("<img ", f'<img width="{size[0]}" height="{size[1]}" loading="lazy" decoding="async" ', 1)
        if path.suffix.lower() == ".png" and path.with_suffix(".webp").is_file():
            webp_url = url[:-4] + ".webp"
            return f'<picture><source srcset="{webp_url}" type="image/webp">{img}</picture>'
        return img


_markdown = mistune.create_markdown(renderer=_Renderer(escape=True), plugins=["table", "strikethrough", "url"])
add_toc_hook(_markdown, min_level=2, max_level=2)


def _valid_https_url(value: object, *, origin_only: bool = False) -> bool:
    """Reject unsafe or malformed HTTPS targets before placing them in HTML/XML."""
    if not isinstance(value, str) or not value or _URL_CONTROL_OR_SPACE.search(value):
        return False
    try:
        parts = urlsplit(value)
        hostname = parts.hostname
        port = parts.port
    except ValueError:
        return False
    if not hostname or not _valid_public_host(hostname):
        return False
    if (
        parts.scheme.lower() != "https"
        or parts.username is not None
        or parts.password is not None
        or (port is not None and not 1 <= port <= 65535)
    ):
        return False
    if origin_only and (parts.path not in ("", "/") or parts.query or parts.fragment):
        return False
    return True


def _valid_public_host(hostname: str) -> bool:
    if "%" in hostname:
        return False
    try:
        address = ipaddress.ip_address(hostname)
    except ValueError:
        try:
            ascii_host = hostname.encode("idna").decode("ascii").rstrip(".")
        except UnicodeError:
            return False
        labels = ascii_host.split(".")
        return (
            len(ascii_host) <= 253
            and len(labels) >= 2
            and any(char.isalpha() for char in ascii_host)
            and all(_DNS_LABEL.fullmatch(label) for label in labels)
            and not ascii_host.lower().endswith((".localhost", ".local", ".internal"))
        )
    if isinstance(address, ipaddress.IPv6Address) and address.ipv4_mapped:
        address = address.ipv4_mapped
    return address.is_global


class ContentError(ValueError):
    """内容数据不符合约定时抛出，信息里带文件和位置。"""


@dataclass(frozen=True)
class Link:
    type: str
    href: str = ""
    label: str = ""
    short_label: str = ""


@dataclass(frozen=True)
class Project:
    slug: str
    name: str
    summary: str
    status: str
    link: Link
    tags: tuple[str, ...] = ()
    app: Link | None = None
    featured: bool = False
    home_summary: str = ""


@dataclass(frozen=True)
class Series:
    slug: str
    title: str
    summary: str = ""
    project: str = ""


@dataclass(frozen=True)
class Doc:
    slug: str
    meta: dict[str, str] = field(default_factory=dict)
    html: str = ""
    headings: tuple[tuple[str, str], ...] = ()
    reading_minutes: int = 0

    @property
    def title(self) -> str:
        return self.meta.get("title", self.slug)

    @property
    def draft(self) -> bool:
        return self.meta.get("draft", "").lower() == "true"

    @property
    def date(self) -> date | None:
        raw = self.meta.get("date") or self.meta.get("updated")
        return date.fromisoformat(raw) if raw else None

    @property
    def series(self) -> str:
        return self.meta.get("series", "").strip()

    @property
    def order(self) -> int | None:
        raw = self.meta.get("order", "").strip()
        return int(raw) if raw else None

    @property
    def chapter(self) -> str:
        return self.meta.get("chapter", "").strip()

    @property
    def is_dev_note(self) -> bool:
        return self.series == "dev-note"


def parse_frontmatter(text: str) -> tuple[dict[str, str], str]:
    """解析 `---` 包围的扁平 key: value 头部；没有头部时返回空字典。"""
    if not text.startswith("---\n"):
        return {}, text
    end = text.find("\n---\n", 4)
    if end == -1:
        raise ContentError("frontmatter 缺少结束标记 ---")
    meta: dict[str, str] = {}
    for n, line in enumerate(text[4:end].splitlines(), start=2):
        if not line.strip():
            continue
        key, sep, value = line.partition(":")
        if not sep or not key.strip():
            raise ContentError(f"frontmatter 第 {n} 行不是 key: value 格式：{line!r}")
        meta[key.strip()] = value.strip()
    return meta, text[end + 5 :]


def render_markdown(text: str) -> str:
    html = _markdown(text)
    html = _upgrade_figures(html)
    return html.replace("<table>", '<div class="table-wrap"><table>').replace("</table>", "</table></div>")


def load_doc(path: Path) -> Doc:
    meta, body = parse_frontmatter(path.read_text(encoding="utf-8"))
    html, state = _markdown.parse(body)
    html = _upgrade_figures(html)
    html = html.replace("<table>", '<div class="table-wrap"><table>').replace("</table>", "</table></div>")
    headings = tuple((item[1], item[2]) for item in state.env.get("toc_items", []))
    return Doc(slug=path.stem, meta=meta, html=html, headings=headings, reading_minutes=_estimate_reading_minutes(body))


def load_docs(folder: Path) -> list[Doc]:
    if not folder.exists():
        return []
    docs = [load_doc(p) for p in sorted(folder.glob("*.md"))]
    for doc in docs:
        if not doc.meta.get("date"):
            raise ContentError(f"{folder / (doc.slug + '.md')}: 文章缺少 date")
        try:
            published = doc.date
        except ValueError as exc:
            raise ContentError(f"{doc.slug}: date 必须是 ISO 日期") from exc
        if doc.meta.get("type") not in ("tutorial", "practice", "essay"):
            raise ContentError(f"{doc.slug}: type 必须是 tutorial/practice/essay")
        if not doc.meta.get("summary", "").strip():
            raise ContentError(f"{doc.slug}: 文章缺少 summary")
        if doc.meta.get("updated"):
            try:
                updated = date.fromisoformat(doc.meta["updated"])
            except ValueError as exc:
                raise ContentError(f"{doc.slug}: updated 必须是 ISO 日期") from exc
            if updated < published:
                raise ContentError(f"{doc.slug}: updated 不得早于 date")
        if doc.series and not _SLUG.match(doc.series):
            raise ContentError(f"{doc.slug}: series 只能用小写字母、数字和连字符：{doc.series!r}")
        if doc.meta.get("order", "").strip():
            try:
                order = doc.order
            except ValueError as exc:
                raise ContentError(f"{doc.slug}: order 必须是正整数") from exc
            if order is None or order < 1:
                raise ContentError(f"{doc.slug}: order 必须是正整数")
    return sorted(docs, key=lambda d: d.date or date.min, reverse=True)


def load_series(path: Path) -> list[Series]:
    if not path.exists():
        return []
    raw = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(raw, list):
        raise ContentError(f"{path}: 顶层必须是数组")
    items: list[Series] = []
    seen: set[str] = set()
    for i, item in enumerate(raw):
        where = f"{path} 第 {i + 1} 项"
        if not isinstance(item, dict):
            raise ContentError(f"{where}: 必须是对象")
        slug = item.get("slug", "")
        title = item.get("title", "")
        if not isinstance(slug, str) or not _SLUG.match(slug):
            raise ContentError(f"{where}: slug 只能用小写字母、数字和连字符：{slug!r}")
        if slug in seen:
            raise ContentError(f"{where}: slug 重复：{slug}")
        seen.add(slug)
        if not isinstance(title, str) or not title.strip():
            raise ContentError(f"{where}: title 必须是非空字符串")
        summary = item.get("summary", "")
        project = item.get("project", "")
        if not isinstance(summary, str) or not isinstance(project, str):
            raise ContentError(f"{where}: summary 与 project 必须是字符串")
        items.append(Series(slug=slug, title=title.strip(), summary=summary.strip(), project=project.strip()))
    return items


def collect_series(posts: list[Doc], configured: list[Series]) -> dict[str, tuple[Series, list[Doc]]]:
    """按系列收集已构建文章并按篇序排列；dev-note 保留在首页小记分组，不生成系列页。"""
    grouped: dict[str, list[Doc]] = {}
    for doc in posts:
        if doc.series and not doc.is_dev_note:
            grouped.setdefault(doc.series, []).append(doc)
    by_slug = {item.slug: item for item in configured}
    ordered_slugs = [item.slug for item in configured if item.slug in grouped]
    for slug in grouped:
        if slug not in by_slug:
            ordered_slugs.append(slug)
    result: dict[str, tuple[Series, list[Doc]]] = {}
    for slug in ordered_slugs:
        chapters = sorted(
            grouped[slug],
            key=lambda d: (d.order if d.order is not None else 10**9, d.date or date.max, d.slug),
        )
        info = by_slug.get(slug) or Series(
            slug=slug,
            title=chapters[0].meta.get("series_title") or slug,
        )
        result[slug] = (info, chapters)
    return result


def load_site(path: Path) -> dict[str, Any]:
    site = json.loads(path.read_text(encoding="utf-8"))
    missing = [k for k in _SITE_KEYS if k not in site]
    if missing:
        raise ContentError(f"{path}: 缺少字段 {', '.join(missing)}")
    if not isinstance(site["poem"], list) or not site["poem"]:
        raise ContentError(f"{path}: poem 必须是非空列表")
    if not _valid_https_url(site["base_url"], origin_only=True):
        raise ContentError(f"{path}: base_url 必须是有效的 HTTPS 站点源地址")
    skills = site.get("skills", [])
    if not isinstance(skills, list) or any(not isinstance(skill, str) or not skill.strip() for skill in skills):
        raise ContentError(f"{path}: skills 必须是非空字符串组成的列表")
    if not isinstance(site["accounts"], list):
        raise ContentError(f"{path}: accounts 必须是列表")
    for i, account in enumerate(site["accounts"], start=1):
        if not isinstance(account, dict):
            raise ContentError(f"{path}: accounts 第 {i} 项必须是对象")
        href = account.get("href", "")
        if not isinstance(href, str):
            raise ContentError(f"{path}: accounts 第 {i} 项的 href 必须是字符串")
        if href and not _valid_https_url(href):
            raise ContentError(f"{path}: accounts 第 {i} 项的 href 必须是有效的 HTTPS 链接")
    for key in ("headline", "identity", "intro", "description"):
        if not isinstance(site[key], str) or not site[key].strip():
            raise ContentError(f"{path}: {key} 必须是非空字符串")
    if not isinstance(site["sponsored_links"], list):
        raise ContentError(f"{path}: sponsored_links 必须是列表")
    for i, link in enumerate(site["sponsored_links"], start=1):
        if not isinstance(link, dict):
            raise ContentError(f"{path}: sponsored_links 第 {i} 项必须是对象")
        label, href = link.get("label"), link.get("href")
        if not isinstance(label, str) or not label.strip():
            raise ContentError(f"{path}: sponsored_links 第 {i} 项的 label 必须是非空字符串")
        if not isinstance(href, str) or not _valid_https_url(href):
            raise ContentError(f"{path}: sponsored_links 第 {i} 项的 href 必须是有效的 HTTPS 链接")
    return site


def load_projects(path: Path, pages_dir: Path) -> list[Project]:
    raw = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(raw, list) or not raw:
        raise ContentError(f"{path}: 顶层必须是非空数组")
    projects: list[Project] = []
    seen: set[str] = set()
    for i, item in enumerate(raw):
        where = f"{path} 第 {i + 1} 项"
        if not isinstance(item, dict):
            raise ContentError(f"{where}: 必须是对象")
        for key in ("slug", "name", "summary", "status", "link"):
            if not item.get(key):
                raise ContentError(f"{where}: 缺少 {key}")
        slug, status, link = item["slug"], item["status"], item["link"]
        if not isinstance(link, dict):
            raise ContentError(f"{where}: link 必须是对象")
        if not _SLUG.match(slug):
            raise ContentError(f"{where}: slug 只能用小写字母、数字和连字符：{slug!r}")
        if slug in seen:
            raise ContentError(f"{where}: slug 重复：{slug}")
        seen.add(slug)
        if status not in STATUSES:
            raise ContentError(f"{where}: status 必须是 {'/'.join(STATUSES)}，实际为 {status!r}")
        kind = link.get("type")
        if kind not in LINK_TYPES:
            raise ContentError(f"{where}: link.type 必须是 {'/'.join(LINK_TYPES)}")
        if kind == "external" and not _valid_https_url(link.get("href")):
            raise ContentError(f"{where}: 外部链接必须是指向有效主机的 https:// URL")
        if kind == "page" and not (pages_dir / f"{slug}.md").exists():
            raise ContentError(f"{where}: 缺少介绍页 {pages_dir / (slug + '.md')}")
        if kind == "none" and status != "building":
            raise ContentError(f"{where}: 只有“建设中”的项目可以没有链接")
        app = item.get("app")
        if app is not None:
            if not isinstance(app, dict) or not _valid_https_url(app.get("href")):
                raise ContentError(f"{where}: app 必须提供有效的 HTTPS 链接")
            if not isinstance(app.get("label"), str) or not app["label"].strip():
                raise ContentError(f"{where}: app.label 必须是非空字符串")
            if not isinstance(app.get("short_label", ""), str):
                raise ContentError(f"{where}: app.short_label 必须是字符串")
        if not isinstance(item.get("featured", False), bool):
            raise ContentError(f"{where}: featured 必须是布尔值")
        if not isinstance(item.get("home_summary", ""), str):
            raise ContentError(f"{where}: home_summary 必须是字符串")
        projects.append(
            Project(
                slug=slug,
                name=item["name"],
                summary=item["summary"],
                status=status,
                link=Link(type=kind, href=link.get("href", ""), label=link.get("label", "")),
                tags=tuple(item.get("tags", [])),
                app=Link(type="external", href=app["href"], label=app["label"], short_label=app.get("short_label", "").strip()) if app else None,
                featured=item.get("featured", False),
                home_summary=item.get("home_summary", ""),
            )
        )
    if sum(p.featured for p in projects) > 3:
        raise ContentError(f"{path}: 首页最多精选三个产品")
    return projects
