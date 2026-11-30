"""页面模板。来自 JSON 的文字全部转义；Markdown 由 mistune 渲染，其中的原始 HTML 也会被转义。"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from datetime import date
from html import escape, unescape
from pathlib import Path
from typing import Any
from xml.sax.saxutils import escape as xml_escape

from .content import Doc, Project, Series
from .icons import SVG_DEFS, moon, seal

_STATIC_DIR = Path(__file__).resolve().parents[1] / "static"
_SHOT_ATTR_RE = re.compile(r'(src|srcset)="(/shots/[^"?]+)"')


@dataclass(frozen=True)
class Context:
    site: dict[str, Any]
    show_writing: bool
    css_href: str
    year: int
    locale: str = "zh"
    other_paths: frozenset[str] = frozenset()
    person_site: dict[str, Any] | None = None
    # 脚本地址带内容哈希（?v=），vercel.json 才能对它们放心设置 immutable；单测里直接构造 Context 时用默认值
    boot_href: str = "/boot.js"
    site_js_href: str = "/site.js"
    assets: dict[str, str] = field(default_factory=dict, repr=False, compare=False)

    @property
    def base(self) -> str:
        return self.site["base_url"].rstrip("/")

    @property
    def copy(self) -> dict[str, Any]:
        return _COPY[self.locale]

    def asset_href(self, path: str) -> str:
        return self.assets.get(path, path)

    def version_shots(self, html: str) -> str:
        if not self.assets:
            return html
        return _SHOT_ATTR_RE.sub(lambda m: f'{m.group(1)}="{_e(self.asset_href(m.group(2)))}"', html)

    def page_href(self, path: str, *, locale: str | None = None) -> str:
        target_locale = locale or self.locale
        prefix = "/en" if target_locale == "en" else ""
        return f"{prefix}{path}" if prefix else path

    def language_href(self, path: str) -> str:
        target_locale = "en" if self.locale == "zh" else "zh"
        target_path = path if path in self.other_paths else (
            "/writing/" if path.startswith("/writing/") and "/writing/" in self.other_paths else
            "/projects/" if path.startswith("/projects/") and "/projects/" in self.other_paths else "/"
        )
        return self.page_href(target_path, locale=target_locale)


_COPY: dict[str, dict[str, Any]] = {
    "zh": {
        "html_lang": "zh-CN", "nav_label": "主导航", "nav_work": "产品",
        "nav_writing": "文章", "nav_about": "关于", "language": "EN",
        "switch_language": "切换到英文", "skip": "跳到正文", "home_aria": "，回到首页",
        "new_window": "（在新窗口打开）", "footer_rss": "订阅 RSS", "home_eyebrow": "产品与开发札记",
        "cta_work": "看产品", "cta_about": "关于我", "projects_heading": "精选产品",
        "projects_desc": "一些自己会用的工具。", "writing_heading": "文章",
        "writing_desc": "做的过程和想明白的事。", "all_writing": "全部文章",
        "project_page": "开发记录", "project_go": "前往", "not_open": "尚未开放",
        "flow_label": "方案流程", "crumb_label": "位置", "projects": "产品",
        "back_projects": "回到产品列表", "status": "状态", "technology": "技术",
        "updated": "更新", "about_aside": "联系",
        "contact_heading": "联系与账号", "email": "邮箱", "missing": "待补",
        "writing_list_desc": "半開的文章列表。", "back_writing": "回到文章列表",
        "not_found_title": "这朵花还没开。", "not_found_desc": "你要找的页面不存在，或者还在路上。",
        "back_home": "回到首页", "rss_title": "RSS",
        "statuses": {"building": "建设中", "intro": "仅介绍", "open": "开源", "live": "在线"},
    },
    "en": {
        "html_lang": "en", "nav_label": "Main navigation", "nav_work": "Products",
        "nav_writing": "Writing", "nav_about": "About", "language": "中文",
        "switch_language": "Switch language to Chinese", "skip": "Skip to content",
        "home_aria": ", back to home", "new_window": " (opens in a new tab)",
        "footer_rss": "Subscribe via RSS", "home_eyebrow": "Tools & development notes",
        "cta_work": "Explore tools", "cta_about": "About me", "projects_heading": "Selected tools",
        "projects_desc": "A few tools I use myself.",
        "writing_heading": "Writing", "writing_desc": "Notes on what I build and learn.",
        "all_writing": "All articles", "project_page": "Development notes", "project_go": "Visit",
        "not_open": "Not yet available", "flow_label": "Project workflow", "crumb_label": "Breadcrumb",
        "projects": "Projects", "back_projects": "Back to all projects", "status": "Status",
        "technology": "Technologies", "updated": "Updated", "about_aside": "Contact",
        "contact_heading": "Contact & profiles",
        "email": "Email", "missing": "Not provided", "writing_list_desc": "Articles by 半開.",
        "back_writing": "Back to all articles", "not_found_title": "This page is still taking shape.",
        "not_found_desc": "The page may have moved, or it may not exist yet.", "back_home": "Back to home",
        "rss_title": "半開 — Writing", "statuses": {"building": "In progress", "intro": "Overview",
            "open": "Open source", "live": "Live"},
    },
}

_COPY["zh"].update({
    "all_products": "全部产品与案例", "live_products": "在线产品", "other_projects": "案例与开源",
    "products_lead": "打开工具，或看看它们为什么做、怎么做、怎么验证。",
    "latest_writing": "文章", "read_writing": "读文章", "recent_article": "最近写的", "open_product": "打开", "toc": "本文目录",
    "related_product": "相关产品", "continue_reading": "继续阅读", "process_notes": "过程记录",
    "articles_group": "长文", "notes_group": "开发小记",
    "sponsored": "推广", "types": {"tutorial": "教程", "practice": "实践", "essay": "随笔"},
    "series_heading": "系列教程", "series_count": "共 {n} 篇", "series_toc": "查看目录",
    "series_start": "从第一篇开始", "series_part": "第 {chapter} 篇", "series_count_label": "篇数",
    "series_chapters": "全部章节", "prev_chapter": "上一篇", "next_chapter": "下一篇",
    "standalone_heading": "单篇与小记", "updated_to": "更新至 {date}",
    "series_latest": "最新", "series_order_desc": "按发布时间倒序",
    "reading_time": "约 {minutes} 分钟", "back_to_top": "回到顶部",
})
_COPY["en"].update({
    "all_products": "All tools & case studies", "live_products": "Online tools", "other_projects": "Case studies & open source",
    "products_lead": "Open a tool, or explore why it exists, how it works, and how it was checked.",
    "latest_writing": "Writing", "read_writing": "Read articles", "recent_article": "Latest article", "open_product": "Open", "toc": "On this page",
    "related_product": "Related tool", "continue_reading": "Continue reading", "process_notes": "Process notes",
    "articles_group": "Essays & tutorials", "notes_group": "Development notes",
    "sponsored": "Sponsored", "types": {"tutorial": "Tutorial", "practice": "Practice", "essay": "Essay"},
    "series_heading": "Series", "series_count": "{n} parts", "series_toc": "Full contents",
    "series_start": "Start reading", "series_part": "Part {chapter}", "series_count_label": "Length",
    "series_chapters": "Chapters", "prev_chapter": "Previous", "next_chapter": "Next",
    "standalone_heading": "Articles & notes", "updated_to": "Updated {date}",
    "series_latest": "Latest", "series_order_desc": "Newest first",
    "reading_time": "{minutes} min read", "back_to_top": "Back to top",
})


def _e(text: str) -> str:
    return escape(text, quote=True)


def _phrases(text: str) -> str:
    """按逗号、冒号、分号切成短语，短语之间才换行，避免“正在转 / AI”这种断法。"""
    parts = re.split(r"(?<=[，：；])", text)
    return "".join(f'<span class="phrase">{_e(p)}</span>' for p in parts if p)


def _localized_phrases(text: str, locale: str) -> str:
    if locale == "zh":
        return _phrases(text)
    parts = re.split(r"(?<=[,;:])", text)
    return "".join(f'<span class="phrase">{_e(p)}</span>' for p in parts if p)


def _fmt(d: date | None) -> str:
    return d.strftime("%Y.%m.%d") if d else ""


def _json_ld_script(payload: dict[str, Any]) -> str:
    """转义 HTML 特殊字符，防止 JSON-LD 数据提前关闭 script 标签。"""
    data = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
    data = data.replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026")
    return f'<script type="application/ld+json">{data}</script>'


def _person_json_ld(ctx: Context) -> str:
    """复用公开信息。"""
    site = ctx.person_site or ctx.site
    person: dict[str, Any] = {
        "@context": "https://schema.org",
        "@type": "Person",
        "@id": ctx.base + "/#person",
        "name": site["name"],
        "url": ctx.base + "/",
        "description": site["identity"],
    }
    if site.get("skills"):
        person["knowsAbout"] = site["skills"]
    if site.get("email"):
        person["email"] = site["email"]
    same_as = [a["href"] for a in site["accounts"] if a.get("href")]
    if same_as:
        person["sameAs"] = same_as
    return _json_ld_script(person)


def _breadcrumb_json_ld(ctx: Context, items: list[tuple[str, str]]) -> str:
    elements = [
        {"@type": "ListItem", "position": i, "name": label, "item": ctx.base + ctx.page_href(path)}
        for i, (label, path) in enumerate(items, 1)
    ]
    return _json_ld_script({"@context": "https://schema.org", "@type": "BreadcrumbList", "itemListElement": elements})


def _article_json_ld(ctx: Context, doc: Doc, path: str) -> str:
    url = ctx.base + ctx.page_href(path)
    article: dict[str, Any] = {
        "@context": "https://schema.org",
        "@type": "BlogPosting",
        "headline": doc.title,
        "description": doc.meta.get("summary", doc.title),
        "url": url,
        "inLanguage": ctx.copy["html_lang"],
        "author": {"@id": ctx.base + "/#person"},
        "publisher": {"@id": ctx.base + "/#person"},
        "mainEntityOfPage": url,
    }
    if doc.date:
        article["datePublished"] = doc.date.isoformat()
    if doc.meta.get("updated"):
        article["dateModified"] = doc.meta["updated"]
    elif doc.date:
        article["dateModified"] = doc.date.isoformat()
    return _json_ld_script(article)


def layout(
    ctx: Context,
    *,
    title: str,
    description: str,
    path: str,
    body: str,
    active: str = "",
    body_class: str = "",
    head_extra: str = "",
) -> str:
    site = ctx.site
    copy = ctx.copy
    name = site["name"]
    full_title = (
        site.get("home_title", f"{name} · {site['tagline'].rstrip('。.')}")
        if path == "/" else f"{title} · {name}"
    )
    url, og_image = ctx.base + ctx.page_href(path), ctx.base + ctx.asset_href("/og-image.png")
    og_locale = "en_US" if ctx.locale == "en" else "zh_CN"
    nav_items = [
        (copy["nav_work"], ctx.page_href("/projects/"), "projects", False),
        (copy["nav_writing"], ctx.page_href("/writing/"), "writing", False),
        (copy["nav_about"], ctx.page_href("/about/"), "about", False),
    ]
    new_window_text = f'<span class="sr-only">{_e(copy["new_window"])}</span>'
    nav = "".join(
        f'<a href="{_e(href)}"{" aria-current=\"page\"" if key == active else ""}'
        f'{" target=\"_blank\" rel=\"noopener\"" if external else ""}>{_e(label)}'
        f'{new_window_text if external else ""}</a>'
        for label, href, key, external in nav_items
        if key != "writing" or ctx.show_writing
    )
    target_locale = "en" if ctx.locale == "zh" else "zh"
    target_lang = "en" if target_locale == "en" else "zh-CN"
    language_link = (
        f'<a class="language-switch" href="{_e(ctx.language_href(path))}" '
        f'lang="{target_lang}" hreflang="{target_lang}" aria-label="{_e(copy["switch_language"])}">'
        f'{_e(copy["language"])}</a>'
    )
    feed_link = (
        f'\n<link rel="alternate" type="application/atom+xml" title="{_e(copy["rss_title"])}" '
        f'href="{ctx.page_href("/feed.xml")}">'
        if ctx.show_writing else ""
    )
    accounts = "".join(
        f'<a href="{_e(a["href"])}" rel="me">{_e(a["label"])}</a>' for a in site["accounts"] if a.get("href")
    )
    rss = f'<a href="{ctx.page_href("/feed.xml")}">{_e(copy["footer_rss"])}</a>' if ctx.show_writing else ""
    sponsored = "".join(
        f'<a href="{_e(link["href"])}" target="_blank" rel="sponsored noopener">{_e(link["label"])}</a>'
        for link in site["sponsored_links"]
    )
    sponsored = f'<p class="site-footer__sponsored"><span>{_e(copy["sponsored"])}</span>{sponsored}</p>' if sponsored else ""
    alternates = ""
    if path != "/404.html" and path in ctx.other_paths:
        zh_url = ctx.base + ctx.page_href(path, locale="zh")
        en_url = ctx.base + ctx.page_href(path, locale="en")
        alternates = (
            f'\n<link rel="alternate" hreflang="zh-CN" href="{_e(zh_url)}">'
            f'\n<link rel="alternate" hreflang="en" href="{_e(en_url)}">'
            f'\n<link rel="alternate" hreflang="x-default" href="{_e(zh_url)}">'
        )
    return f"""<!doctype html>
<html lang="{copy["html_lang"]}">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{_e(full_title)}</title>
<meta name="description" content="{_e(description)}">
{('<meta name="robots" content="noindex">' if path == '/404.html' else f'<link rel="canonical" href="{_e(url)}">')}
{alternates}
<meta property="og:type" content="{'article' if active == 'writing' and path != '/writing/' else 'website'}">
<meta property="og:locale" content="{og_locale}">
<meta property="og:site_name" content="{_e(name)}">
<meta property="og:title" content="{_e(full_title)}">
<meta property="og:description" content="{_e(description)}">
<meta property="og:url" content="{_e(url)}">
<meta property="og:image" content="{_e(og_image)}">
<meta name="twitter:card" content="summary_large_image">
<meta name="theme-color" content="#f4efe6" media="(prefers-color-scheme: light)">
<meta name="theme-color" content="#161513" media="(prefers-color-scheme: dark)">
<link rel="icon" href="{_e(ctx.asset_href('/favicon.svg'))}" type="image/svg+xml">
<link rel="apple-touch-icon" href="{_e(ctx.asset_href('/apple-touch-icon.png'))}">
<link rel="preload" href="{_e(ctx.css_href)}" as="style">
<script src="{_e(ctx.boot_href)}"></script>
<link rel="stylesheet" href="{_e(ctx.css_href)}">
<script src="{_e(ctx.site_js_href)}" defer></script>{feed_link}
{_person_json_ld(ctx)}{head_extra}
</head>
<body{f' class="{_e(body_class)}"' if body_class else ''}>
{SVG_DEFS}
<a class="skip" href="#main">{_e(copy["skip"])}</a>
<header class="site-header">
  <div class="wrap site-header__inner">
    <a class="brand" href="{ctx.page_href("/")}" aria-label="{_e(name + copy["home_aria"])}">{seal("seal--sm")}<span>{_e(name)}</span></a>
    <nav class="nav" aria-label="{_e(copy["nav_label"])}">{nav}{language_link}</nav>
  </div>
</header>
<main id="main">
{body}
</main>
<footer class="site-footer">
  <div class="wrap site-footer__inner">
    <p class="site-footer__brand">{seal("seal--xs")}<span>{_e(name)}</span><span class="site-footer__tagline">{_e(site["tagline"])}</span></p>
    <p class="site-footer__links">{accounts}{rss}<span>© {ctx.year}</span></p>
    {sponsored}
  </div>
</footer>
</body>
</html>
"""


def _project_row(index: int, p: Project, ctx: Context, *, compact: bool = False) -> str:
    copy = ctx.copy
    no = "" if compact else f'<span class="index__no">{index:02d}</span>'
    tags = f'<span class="index__tags">{_e(" · ".join(p.tags))}</span>' if p.tags and not compact else ""
    href = ctx.page_href(f"/projects/{p.slug}/") if p.link.type == "page" else p.link.href
    external = ' target="_blank" rel="noopener"' if p.link.type == "external" else ""
    notice = f'<span class="sr-only">{_e(copy["new_window"])}</span>' if external else ""
    title = f'<a class="index__name index__link" href="{_e(href)}"{external}>{_e(p.name)}{notice}</a>' if href else f'<span class="index__name">{_e(p.name)}</span>'
    summary = p.home_summary if compact and p.home_summary else p.summary
    main = f'<div class="index__main">{title}<span class="index__summary">{_e(summary)}</span>{tags}</div>'
    status = f'<span class="index__status">{moon(p.status)}<span>{copy["statuses"][p.status]}</span></span>'
    label = copy["project_page"] if p.link.type == "page" else p.link.label or copy["project_go"]
    go = f'<span class="index__go" aria-hidden="true">{_e(label)} →</span>' if href else f'<span class="index__go">{copy["not_open"]}</span>'
    if compact:
        status = "" if p.status == "live" else status
        go = ""
    app_label = (p.app.short_label or copy["open_product"]) if p.app and compact else p.app.label if p.app else ""
    app = (f'<a class="index__app" href="{_e(p.app.href)}" target="_blank" rel="noopener">'
           f'{_e(app_label)} ↗<span class="sr-only"> · {_e(p.name)}{_e(copy["new_window"])}</span></a>') if p.app else ""
    return f'<li class="index__item" data-reveal><div class="index__row{" index__row--compact" if compact else ""}{" is-static" if not href else ""}">{no}{main}<div class="index__aside">{status}{go}{app}</div></div></li>'


def _post_title(doc: Doc, ctx: Context, *, compact: bool = False) -> str:
    """在「开发小记」分组下展示时去掉重复前缀，独立页面和 RSS 仍保留完整标题。"""
    if not compact:
        return doc.title
    prefix = "Development note — " if ctx.locale == "en" else "开发小记："
    title = doc.title.removeprefix(prefix)
    return title[:1].upper() + title[1:] if ctx.locale == "en" and title else title


def _post_rows(
    posts: list[Doc],
    ctx: Context,
    *,
    show_chapter: bool = False,
    compact: bool = False,
) -> str:
    rows = []
    for i, d in enumerate(posts, 1):
        label = (
            ctx.copy["series_part"].format(chapter=d.chapter or str(i))
            if show_chapter else ctx.copy["types"][d.meta["type"]]
        )
        rows.append(
            f'<li data-reveal><a class="post-row" href="{ctx.page_href(f"/writing/{d.slug}/")}">'
            f'<span class="post-row__meta"><time datetime="{d.date.isoformat() if d.date else ""}">{_fmt(d.date)}</time>'
            f'<span class="post-type">{_e(label)}</span></span>'
            f'<span class="post-row__title">{_e(_post_title(d, ctx, compact=compact))}</span>'
            f'<span class="post-row__summary">{_e(d.meta.get("summary", ""))}</span>'
            f'<span class="post-row__go" aria-hidden="true">→</span></a></li>'
        )
    tag = "ol" if show_chapter else "ul"
    cls = "posts posts--compact" if compact else "posts"
    return f'<{tag} class="{cls}">{"".join(rows)}</{tag}>'


def _series_cards(series_map: dict[str, tuple[Series, list[Doc]]] | None, ctx: Context) -> str:
    if not series_map:
        return ""
    copy = ctx.copy
    cards = []
    for series, chapters in series_map.values():
        href = ctx.page_href(f"/writing/series/{series.slug}/")
        count = copy["series_count"].format(n=len(chapters))
        latest = max((d.date for d in chapters if d.date), default=None)
        updated_text = f' · {_e(copy["updated_to"].format(date=_fmt(latest)))}' if latest else ""
        latest_doc = max(chapters, key=lambda d: (d.date or date.min, d.order or 0))
        latest_part = copy["series_part"].format(chapter=latest_doc.chapter or str(len(chapters)))
        summary = f'<p class="post-row__summary">{_e(series.summary)}</p>' if series.summary else ""
        first_href = ctx.page_href(f"/writing/{chapters[0].slug}/")
        latest_href = ctx.page_href(f"/writing/{latest_doc.slug}/")
        cards.append(
            f'<div class="series-box">'
            f'<p class="post__date">{_e(copy["series_heading"])} · {_e(count)}{updated_text}</p>'
            f'<h3 class="post-row__title"><a href="{href}">{_e(series.title)}</a></h3>'
            f'{summary}'
            f'<p class="series-box__latest"><span>{_e(copy["series_latest"])} · {_e(latest_part)}</span>'
            f'<a href="{latest_href}">{_e(latest_doc.title)}</a></p>'
            f'<p class="section__more"><a class="text-link" href="{href}">{_e(copy["series_toc"])}</a> · '
            f'<a class="text-link" href="{first_href}">{_e(copy["series_start"])}</a></p>'
            f'</div>'
        )
    return "".join(cards)


def _couplet(ctx: Context) -> str:
    """个人介绍右侧的两行竖排小字：tagline 按分句拆开，样式见 .hero__couplet。"""
    separator = ";" if ctx.locale == "en" else "，"
    parts = (part.strip("，。;,. ") for part in ctx.site["tagline"].split(separator))
    lines = "".join(f'<span class="hero__couplet-line">{_e(part)}</span>' for part in parts if part)
    return f'<p class="hero__couplet">{lines}</p>' if lines else ""


def _hero_mark(ctx: Context) -> str:
    """题句下面落一方印；它们背后的月由 .hero__grid::before 绘制。没有题句时连印章一起省略。"""
    couplet = _couplet(ctx)
    return f'<div class="hero__mark">{couplet}{seal("hero__seal")}</div>' if couplet else ""


def _featured_row(index: int, project: Project, ctx: Context) -> str:
    en = ctx.locale == "en"
    shots = {"finunity": ("finunity-overview", 1280, 980, "示例账本，数据虚构" if not en else "Demo ledger · fictional data"),
             "character": ("character-guide", 1100, 882, "五步角色引导" if not en else "Five-step character guide")}
    if project.slug in shots:
        name, width, height, caption = shots[project.slug]
        png_path = f"/shots/{name}.{ctx.locale}.png"
        webp_path = f"/shots/{name}.{ctx.locale}.webp"
        img = (
            f'<img src="{_e(ctx.asset_href(png_path))}" width="{width}" height="{height}" '
            f'loading="lazy" decoding="async" alt="{_e(project.name)} · {_e(caption)}">'
        )
        if webp_path in ctx.assets or (_STATIC_DIR / webp_path.lstrip("/")).is_file():
            img = f'<picture><source srcset="{_e(ctx.asset_href(webp_path))}" type="image/webp">{img}</picture>'
        visual = (
            f'<figure class="product-preview"><a href="{ctx.page_href(f"/projects/{project.slug}/")}">'
            f'{img}</a><figcaption>{_e(caption)}</figcaption></figure>'
        )
    elif project.slug == "dashboards":
        title, left, right, caption = (("内容导览", "指数配置与定投", "A 股资金流", "只读快照 · 非实时行情") if not en else
                                      ("What is inside", "Index allocation", "A-share fund flows", "Read-only snapshots · not live quotes"))
        visual = f'<figure class="product-preview"><div class="product-map"><span>{title}</span><strong>{left}</strong><strong>{right}</strong></div><figcaption>{caption}</figcaption></figure>'
    else:
        visual = ""
    row = _project_row(index, project, ctx, compact=True)
    return row.replace('<li class="index__item" data-reveal>', '<li class="index__item product-card" data-reveal>' + visual, 1)


def home(
    ctx: Context,
    projects: list[Project],
    posts: list[Doc],
    series_map: dict[str, tuple[Series, list[Doc]]] | None = None,
) -> str:
    site = ctx.site
    copy = ctx.copy
    intro = "<br>".join(_e(line) for line in site["intro"].splitlines())
    series_slugs = set(series_map or {})
    notes = [p for p in posts if p.meta.get("series") == "dev-note"]
    non_notes = [p for p in posts if p.meta.get("series") != "dev-note"]
    articles = [p for p in non_notes if p.meta.get("series") not in series_slugs]
    latest_post = non_notes[0] if non_notes else (posts[0] if posts else None)
    recent_date = f' · {_fmt(latest_post.date)}' if latest_post and latest_post.date else ""
    recent = (f'<p class="hero__recent"><span>{_e(copy["recent_article"])}{recent_date}</span>'
              f'<a href="{ctx.page_href(f"/writing/{latest_post.slug}/")}">{_e(latest_post.title)}</a></p>') if latest_post else ""
    rows = "".join(_featured_row(i, p, ctx) for i, p in enumerate((p for p in projects if p.featured), 1))
    writing = ""
    if articles:
        writing = f"""
<section class="section" id="writing" aria-labelledby="writing-title">
  <div class="wrap">
    <div class="section__head">
      <h2 class="section__title" id="writing-title">{_e(copy["latest_writing"])}</h2>
    </div>
    {_post_rows(articles[:5], ctx)}
    <p class="section__more"><a class="text-link" href="{ctx.page_href("/writing/")}">{_e(copy["all_writing"])}</a></p>
  </div>
</section>"""
    series_section = (
        f'<section class="section" id="series" aria-labelledby="series-title"><div class="wrap">'
        f'<div class="section__head"><h2 class="section__title" id="series-title">{_e(copy["series_heading"])}</h2></div>'
        f'{_series_cards(series_map, ctx)}</div></section>'
    ) if series_map else ""
    note_section = (f"""
<section class="section" aria-labelledby="notes-title">
  <div class="wrap">
    <div class="section__head">
      <h2 class="section__title" id="notes-title">{_e(copy["notes_group"])}</h2>
    </div>
    {_post_rows(notes[:3], ctx, compact=True)}
  </div>
</section>""") if notes else ""
    contact_title = "一起聊聊正在做的东西" if ctx.locale == "zh" else "Talk about what you are building"
    contact_copy = ("欢迎交流 AI 应用开发、产品试用反馈，以及具体的开发合作。来信可以告诉我：你遇到什么问题，希望做到哪一步。" if ctx.locale == "zh" else
                    "I welcome conversations about AI applications, product feedback and development collaborations. Tell me the problem you are working on and the next step you need.")
    contact = (f'<section class="section home-contact"><div class="wrap"><h2 class="section__title">{contact_title}</h2><p>{contact_copy}</p>'
               f'<a class="text-link" href="mailto:{_e(site["email"])}">{"发邮件" if ctx.locale == "zh" else "Send an email"} ↗</a> · '
               f'<a class="text-link" href="{ctx.page_href("/about/")}">{"更多关于我" if ctx.locale == "zh" else "More about me"}</a></div></section>')
    series_latest = max(
        (d.date for _, chapters in (series_map or {}).values() for d in chapters if d.date),
        default=date.min,
    )
    articles_latest = max((d.date for d in articles if d.date), default=date.min)
    writing_blocks = f"{series_section}{writing}" if series_latest >= articles_latest else f"{writing}{series_section}"
    body = f"""<div class="home">
<section class="hero">
  <div class="wrap hero__grid">
    <div class="hero__text">
      <h1 class="hero__lead">{_e(site["headline"])}</h1>
      <p class="hero__intro">{intro}</p>
      {recent}
    </div>
    {_hero_mark(ctx)}
  </div>
</section>

<section class="section" id="projects" aria-labelledby="projects-title">
  <div class="wrap">
    <div class="section__head">
      <h2 class="section__title" id="projects-title">{_e(copy["projects_heading"])}</h2>
    </div>
    <ol class="index featured-grid">{rows}</ol>
    <p class="section__more"><a class="text-link" href="{ctx.page_href('/projects/')}">{_e(copy['all_products'])}</a></p>
  </div>
</section>
{writing_blocks}{note_section}{contact}</div>"""
    return layout(ctx, title=site["name"], description=site["description"], path="/", body=body, body_class="is-home")


def projects_index(ctx: Context, projects: list[Project]) -> str:
    sections = []
    for key, group in (("live_products", [p for p in projects if p.status == "live"]),
                       ("other_projects", [p for p in projects if p.status != "live"])):
        if group:
            rows = "".join(_project_row(i, p, ctx) for i, p in enumerate(group, 1))
            sections.append(f'<section class="products-group"><h2 class="section__title">{_e(ctx.copy[key])}</h2><ol class="index">{rows}</ol></section>')
    body = f'<section class="wrap page"><header class="page-head"><h1 class="page-title">{_e(ctx.copy["projects"])}</h1><p class="page-lead">{_e(ctx.copy["products_lead"])}</p></header>{"".join(sections)}</section>'
    return layout(
        ctx, title=ctx.copy["projects"], description=ctx.copy["products_lead"],
        path="/projects/", body=body, active="projects", body_class="is-projects",
    )


def project_page(ctx: Context, p: Project, doc: Doc, posts: list[Doc] | None = None) -> str:
    copy = ctx.copy
    steps = [s.strip() for s in doc.meta.get("flow", "").split("|") if s.strip()]
    flow = (
        f'<ol class="flow" aria-label="{_e(copy["flow_label"])}">'
        + "".join(f"<li><span>{_e(s)}</span></li>" for s in steps)
        + "</ol>"
        if steps else ""
    )
    note = f"<span>· {_e(doc.meta['status_note'])}</span>" if doc.meta.get("status_note") else ""
    tags = f'<div><dt>{_e(copy["technology"])}</dt><dd>{_e(" · ".join(p.tags))}</dd></div>' if p.tags else ""
    updated = f'<div><dt>{_e(copy["updated"])}</dt><dd>{_fmt(doc.date)}</dd></div>' if doc.date else ""
    home_projects = ctx.page_href("/projects/")
    app = f'<p class="project-actions"><a class="button" href="{_e(p.app.href)}" target="_blank" rel="noopener">{_e(p.app.label)} ↗<span class="sr-only">{_e(copy["new_window"])}</span></a></p>' if p.app else ""
    related = [d for d in (posts or []) if d.meta.get("project") == p.slug]
    process = f'<section class="reading-next"><h2>{_e(copy["process_notes"])}</h2>{_post_rows(related, ctx)}</section>' if related else ""
    route = f"/projects/{p.slug}/"
    head_extra = "\n" + _breadcrumb_json_ld(ctx, [(ctx.site["name"], "/"), (copy["projects"], "/projects/"), (p.name, route)])
    body = f"""
<article class="wrap page project">
  <nav class="crumbs" aria-label="{_e(copy["crumb_label"])}"><a href="{home_projects}">{_e(copy["projects"])}</a><span aria-hidden="true">/</span><span>{_e(p.name)}</span></nav>
  <header class="page-head">
    <h1 class="page-title">{_e(p.name)}</h1>
    <p class="page-lead">{_e(p.summary)}</p>
    <dl class="meta">
      <div><dt>{_e(copy["status"])}</dt><dd>{moon(p.status)}<span>{copy["statuses"][p.status]}</span>{note}</dd></div>
      {updated}{tags}
    </dl>{app}
  </header>
  {flow}
  <div class="prose">{ctx.version_shots(doc.html)}</div>
  {process}
  <p class="page-back"><a class="text-link" href="{home_projects}">{_e(copy["back_projects"])}</a></p>
</article>"""
    return layout(
        ctx, title=p.name, description=p.summary, path=route, body=body,
        active="projects", body_class="is-project", head_extra=head_extra,
    )


def about_page(ctx: Context, doc: Doc) -> str:
    site = ctx.site
    copy = ctx.copy
    email = site.get("email", "")
    contacts = [(copy["email"], f'<a href="mailto:{_e(email)}">{_e(email)}</a>' if email else f'<span class="muted">{_e(copy["missing"])}</span>')]
    for a in site["accounts"]:
        handle = _e(a["handle"])
        value = f'<a href="{_e(a["href"])}" rel="me">{handle}</a>' if a.get("href") else f"<span>{handle}</span>"
        contacts.append((_e(a["label"]), value))
    contact_html = "".join(f"<div><dt>{k}</dt><dd>{v}</dd></div>" for k, v in contacts)
    body = f"""
<article class="wrap page about">
  <header class="page-head"><h1 class="page-title">{_e(doc.title)}</h1><p class="page-lead">{_e(site['identity'])}</p></header>
  <div class="prose">{doc.html}</div>
  <aside class="about__aside" aria-label="{_e(copy["about_aside"])}">
    <h2 class="about__heading" id="contact">{_e(copy["contact_heading"])}</h2>
    <dl class="contact">{contact_html}</dl>
  </aside>
</article>"""
    return layout(
        ctx, title=doc.title, description=doc.meta.get("summary", site["description"]),
        path="/about/", body=body, active="about", body_class="is-about",
    )


def writing_index(
    ctx: Context,
    posts: list[Doc],
    series_map: dict[str, tuple[Series, list[Doc]]] | None = None,
) -> str:
    copy = ctx.copy
    series_slugs = set(series_map or {})
    standalone = [p for p in posts if p.meta.get("series") not in series_slugs]
    count = f"共 {len(posts)} 篇" if ctx.locale == "zh" else f"{len(posts)} articles"
    if series_map:
        standalone_articles = [p for p in standalone if p.meta.get("series") != "dev-note"]
        standalone_notes = [p for p in standalone if p.meta.get("series") == "dev-note"]
        if standalone_articles and standalone_notes:
            standalone_body = (
                f'{_post_rows(standalone_articles, ctx)}'
                f'<h3 class="writing-subhead">{_e(copy["notes_group"])}</h3>'
                f'{_post_rows(standalone_notes, ctx, compact=True)}'
            )
        else:
            standalone_body = _post_rows(standalone, ctx, compact=bool(standalone_notes and not standalone_articles))
        content_html = (
            f'<section class="writing-group"><h2 class="section__title">{_e(copy["series_heading"])}</h2>'
            f'{_series_cards(series_map, ctx)}</section>'
            + (
                f'<section class="writing-group"><h2 class="section__title">{_e(copy["standalone_heading"])}</h2>'
                f'{standalone_body}</section>'
                if standalone else ""
            )
        )
    else:
        articles = [p for p in posts if p.meta.get("series") != "dev-note"]
        notes = [p for p in posts if p.meta.get("series") == "dev-note"]
        if articles and notes:
            content_html = (
                f'<section class="writing-group"><h2 class="section__title">{_e(copy["articles_group"])}</h2>{_post_rows(articles, ctx)}</section>'
                f'<section class="writing-group"><h2 class="section__title">{_e(copy["notes_group"])}</h2>{_post_rows(notes, ctx, compact=True)}</section>'
            )
        else:
            content_html = _post_rows(posts, ctx)
    body = f"""
<section class="wrap page writing-page">
  <header class="page-head">
    <h1 class="page-title">{_e(copy["writing_heading"])}</h1>
    <p class="page-lead">{_e(copy["writing_desc"])}</p>
    <p class="writing-meta"><span>{_e(count)}</span><span aria-hidden="true">·</span><a class="writing-subscribe" href="{ctx.page_href('/feed.xml')}">{_e(copy['footer_rss'])} ↗</a></p>
  </header>
  {content_html}
</section>"""
    return layout(
        ctx, title=copy["writing_heading"], description=copy["writing_list_desc"],
        path="/writing/", body=body, active="writing", body_class="is-writing",
    )


def series_page(
    ctx: Context,
    series: Series,
    chapters: list[Doc],
    projects: list[Project] | None = None,
) -> str:
    copy = ctx.copy
    writing_href = ctx.page_href("/writing/")
    latest = max((d.date for d in chapters if d.date), default=None)
    latest_html = f'<div><dt>{_e(copy["updated"])}</dt><dd>{_fmt(latest)}</dd></div>' if latest else ""
    lead = f'<p class="page-lead">{_e(series.summary)}</p>' if series.summary else ""
    start_href = ctx.page_href(f"/writing/{chapters[0].slug}/")
    ordered_chapters = sorted(chapters, key=lambda d: (d.date or date.min, d.order or 0), reverse=True)
    product = next((p for p in (projects or []) if p.slug == series.project), None)
    related = f'<section class="reading-next"><h2>{_e(copy["related_product"])}</h2><ol class="index">{_project_row(1, product, ctx, compact=True)}</ol></section>' if product else ""
    route = f"/writing/series/{series.slug}/"
    head_extra = "\n" + _breadcrumb_json_ld(ctx, [(ctx.site["name"], "/"), (copy["writing_heading"], "/writing/"), (series.title, route)])
    body = f"""
<section class="wrap page writing-page">
  <nav class="crumbs" aria-label="{_e(copy["crumb_label"])}"><a href="{writing_href}">{_e(copy["writing_heading"])}</a><span aria-hidden="true">/</span><span>{_e(series.title)}</span></nav>
  <header class="page-head">
    <h1 class="page-title">{_e(series.title)}</h1>
    {lead}
    <dl class="meta">
      <div><dt>{_e(copy["series_count_label"])}</dt><dd>{_e(copy["series_count"].format(n=len(chapters)))}</dd></div>
      {latest_html}
    </dl>
    <p class="project-actions"><a class="button" href="{start_href}">{_e(copy["series_start"])} →</a></p>
  </header>
  <section class="writing-group">
    <div class="section__head">
      <h2 class="section__title">{_e(copy["series_chapters"])}</h2>
      <span class="section__desc">{_e(copy["series_order_desc"])}</span>
    </div>
    {_post_rows(ordered_chapters, ctx, show_chapter=True)}
  </section>
  {related}
  <p class="page-back"><a class="text-link" href="{writing_href}">{_e(copy["back_writing"])}</a></p>
</section>"""
    return layout(
        ctx,
        title=series.title,
        description=series.summary or series.title,
        path=route,
        body=body,
        active="writing",
        body_class="is-writing",
        head_extra=head_extra,
    )


def post_page(
    ctx: Context,
    doc: Doc,
    posts: list[Doc] | None = None,
    projects: list[Project] | None = None,
    series_map: dict[str, tuple[Series, list[Doc]]] | None = None,
) -> str:
    copy = ctx.copy
    writing_href = ctx.page_href("/writing/")
    toc = ""
    if len(doc.headings) >= 3:
        items = "".join(f'<li><a href="#{_e(anchor)}">{_e(unescape(re.sub(r"<[^>]+>", "", title)))}</a></li>' for anchor, title in doc.headings)
        toc = f'<nav class="toc" aria-label="{_e(copy["toc"])}"><details open><summary>{_e(copy["toc"])}</summary><ol>{items}</ol></details></nav>'
    product = next((p for p in (projects or []) if p.slug == doc.meta.get("project")), None)
    related = f'<section class="reading-next"><h2>{_e(copy["related_product"])}</h2><ol class="index">{_project_row(1, product, ctx, compact=True)}</ol></section>' if product else ""

    series_info = (series_map or {}).get(doc.series)
    series_crumb = ""
    series_banner = ""
    chapter_note = ""
    if series_info:
        series_obj, chapters = series_info
        series_href = ctx.page_href(f"/writing/series/{series_obj.slug}/")
        idx = next((i for i, item in enumerate(chapters) if item.slug == doc.slug), 0)
        chapter_label = copy["series_part"].format(chapter=doc.chapter or str(idx + 1))
        chapter_note = f'<span>{_e(chapter_label)}</span>'
        series_crumb = f'<span aria-hidden="true">/</span><a href="{series_href}">{_e(series_obj.title)}</a>'
        series_banner = (
            f'<p class="series-box">{_e(copy["series_heading"])}：<a href="{series_href}">{_e(series_obj.title)}</a>'
            f'（{idx + 1} / {len(chapters)}）</p>'
        )
        nav_links = []
        if idx > 0:
            prev_doc = chapters[idx - 1]
            prev_label = copy["series_part"].format(chapter=prev_doc.chapter or str(idx))
            nav_links.append(
                f'<a href="{ctx.page_href(f"/writing/{prev_doc.slug}/")}">'
                f'<span>← {_e(copy["prev_chapter"])} · {_e(prev_label)}</span><strong>{_e(prev_doc.title)}</strong></a>'
            )
        if idx + 1 < len(chapters):
            next_doc = chapters[idx + 1]
            next_label = copy["series_part"].format(chapter=next_doc.chapter or str(idx + 2))
            nav_links.append(
                f'<a href="{ctx.page_href(f"/writing/{next_doc.slug}/")}">'
                f'<span>{_e(copy["next_chapter"])} · {_e(next_label)} →</span><strong>{_e(next_doc.title)}</strong></a>'
            )
        more = f'<nav class="chapter-nav" aria-label="{_e(copy["series_chapters"])}">{"".join(nav_links)}</nav>' if nav_links else ""
    else:
        next_posts = [p for p in (posts or []) if p.slug != doc.slug][:2]
        more = f'<section class="reading-next"><h2>{_e(copy["continue_reading"])}</h2>{_post_rows(next_posts, ctx)}</section>' if next_posts else ""

    updated = doc.meta.get("updated", "")
    update_note = f' · {_e(copy["updated"])} <time datetime="{_e(updated)}">{_fmt(date.fromisoformat(updated))}</time>' if updated and updated != doc.meta.get("date") else ""
    read_note = f'<span>{_e(copy["reading_time"].format(minutes=doc.reading_minutes))}</span>' if doc.reading_minutes > 0 else ""
    route = f"/writing/{doc.slug}/"
    crumb_items = [(ctx.site["name"], "/"), (copy["writing_heading"], "/writing/")]
    if series_info:
        crumb_items.append((series_info[0].title, f"/writing/series/{series_info[0].slug}/"))
    crumb_items.append((doc.title, route))
    meta_parts = []
    if doc.date:
        meta_parts.append(f'<meta property="article:published_time" content="{doc.date.isoformat()}">')
    if updated:
        meta_parts.append(f'<meta property="article:modified_time" content="{_e(updated)}">')
    meta_parts.append(_article_json_ld(ctx, doc, route))
    meta_parts.append(_breadcrumb_json_ld(ctx, crumb_items))
    head_extra = "\n" + "\n".join(meta_parts)
    layout_cls = "post__layout post__layout--toc" if toc else "post__layout"
    body_cls = "is-post has-toc" if toc else "is-post"
    if "——" in doc.title:
        main_title, sub_title = (part.strip() for part in doc.title.split("——", 1))
        title_html = (
            f'{_e(main_title)}<span class="page-title__sub">{_e(sub_title)}</span>'
            if main_title and sub_title else _e(doc.title)
        )
    else:
        title_html = _e(doc.title)
    body = f"""
<article class="wrap page post">
  <nav class="crumbs" aria-label="{_e(copy["crumb_label"])}"><a href="{writing_href}">{_e(copy["writing_heading"])}</a>{series_crumb or f'<span aria-hidden="true">/</span><span>{_e(copy["types"][doc.meta["type"]])}</span>'}</nav>
  <header class="page-head">
    <h1 class="page-title">{title_html}</h1>
    <p class="post__date"><time datetime="{doc.date.isoformat() if doc.date else ""}">{_fmt(doc.date)}</time><span class="post-type">{_e(copy['types'][doc.meta['type']])}</span>{chapter_note}{read_note}{update_note}</p>
    <p class="page-lead post__summary">{_e(doc.meta.get('summary', ''))}</p>
  </header>
  {series_banner}
  <div class="{layout_cls}">{toc}<div class="prose">{ctx.version_shots(doc.html)}</div></div>
  {related}{more}
  <section class="author-note"><h2>{_e(ctx.site['name'])}</h2><p>{_e(ctx.site['identity'])}</p><p><a class="text-link" href="{ctx.page_href('/about/#contact')}">{_e(copy['cta_about'])}</a><a class="text-link" href="{ctx.page_href('/feed.xml')}">{_e(copy['footer_rss'])}</a></p></section>
  <p class="page-back page-back--split"><a class="text-link" href="{writing_href}">{_e(copy["back_writing"])}</a><a class="text-link text-link--up" href="#main">{_e(copy["back_to_top"])}</a></p>
</article>"""
    return layout(ctx, title=doc.title, description=doc.meta.get("summary", doc.title),
                  path=route, body=body, active="writing", body_class=body_cls, head_extra=head_extra)


def not_found(ctx: Context) -> str:
    copy = ctx.copy
    body = f"""
<section class="wrap notfound">
  {moon("building", "notfound__moon")}
  <h1 class="page-title">{_e(copy["not_found_title"])}</h1>
  <p class="page-lead">{_e(copy["not_found_desc"])}</p>
  <p><a class="button" href="{ctx.page_href("/")}">{_e(copy["back_home"])}</a></p>
</section>"""
    return layout(ctx, title="页面不存在", description=ctx.site["description"], path="/404.html", body=body, body_class="is-notfound")


def sitemap(ctx: Context, paths: list[str]) -> str:
    urls = "".join(f"<url><loc>{xml_escape(ctx.base + p)}</loc></url>" for p in paths)
    return (
        '<?xml version="1.0" encoding="utf-8"?>\n'
        f'<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">{urls}</urlset>\n'
    )


def robots(ctx: Context) -> str:
    return f"User-agent: *\nAllow: /\nSitemap: {ctx.base}/sitemap.xml\n"


def atom(ctx: Context, posts: list[Doc]) -> str:
    base, name = ctx.base, xml_escape(ctx.site["name"])
    writing_path = ctx.page_href("/writing/")
    feed_path = ctx.page_href("/feed.xml")
    stamp = lambda d: f"{d.isoformat()}T00:00:00+08:00"  # noqa: E731
    entries = "".join(
        f"<entry><title>{xml_escape(d.title)}</title><link href=\"{base}{writing_path}{d.slug}/\"/>"
        f"<id>{base}{writing_path}{d.slug}/</id><published>{stamp(d.date)}</published>"
        f"<updated>{stamp(date.fromisoformat(d.meta['updated']) if d.meta.get('updated') else d.date)}</updated>"
        f"<summary>{xml_escape(d.meta.get('summary', ''))}</summary></entry>"
        for d in posts
        if d.date
    )
    updated = stamp(max(date.fromisoformat(d.meta["updated"]) if d.meta.get("updated") else d.date for d in posts if d.date))
    return (
        '<?xml version="1.0" encoding="utf-8"?>\n'
        f'<feed xmlns="http://www.w3.org/2005/Atom"><title>{name}</title>'
        f"<subtitle>{xml_escape(ctx.site['tagline'])}</subtitle>"
        f'<link href="{base}{ctx.page_href("/")}"/><link rel="self" href="{base}{feed_path}"/>'
        f'<id>{base}{ctx.page_href("/")}</id>'
        f"<updated>{updated}</updated><author><name>{name}</name></author>{entries}</feed>\n"
    )
