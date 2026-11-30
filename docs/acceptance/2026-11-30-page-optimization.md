# 页面性能、语义与阅读体验优化

日期：2026-11-30。环境：Windows / Python 3.14 / Node v22.22.3 / 本机系统 Chrome headless（Playwright）。

## 优化内容

- **图片与缓存**：
  - [tools/make_images.py](../../tools/make_images.py) 为 `apple-touch-icon.png`（5,437 B → 1,754 B）与 `og-image.png`（404,197 B → 197,829 B）启用调色板量化压缩，并为 `static/shots/*.png` 生成无损 WebP 版本（体积减少 20.8%–24.9%）。
  - [sitegen/content.py](../../sitegen/content.py) 扩展 `_svg_size`，为 `/shots/*.svg` 补全 `width`、`height`、`loading="lazy"`、`decoding="async"`；为存在同名 `.webp` 的 PNG 截图输出 `<picture><source type="image/webp"><img ...></picture>`；将独立图注段落转为语义化 `<figure>` / `<figcaption>`。
  - [build.py](../../build.py) 为 `/favicon.svg`、`/apple-touch-icon.png`、`/og-image.png` 及 `/shots/*` 统一追加 `?v=<sha256[:10]>` 内容哈希；[sitegen/render.py](../../sitegen/render.py) 在 `<head>` 为 `styles.css` 添加 `<link rel="preload" as="style">`；[vercel.json](../../vercel.json) 与 [static/_headers](../../static/_headers) 为带 `?v=` 的样式、脚本、图片与图标配置 `immutable` 长缓存。
- **语义与 CSS 渲染**：
  - [sitegen/render.py](../../sitegen/render.py) 为各页面 `<body>` 与文章目录容器输出静态语义类名（`is-home`、`is-post`、`is-project`、`post__layout--toc` 等），[static/styles.css](../../static/styles.css) 移除全部 `:has()` 选择器。
  - 修复 `body` 上 `overflow-x: hidden` 对旧环境 `position: sticky` 的潜在影响，改为 `@supports (overflow-x: clip)`；在 `@media (prefers-reduced-motion: reduce)` 显式归零 `animation-duration`；为 `/writing/` 长列表项增加 `content-visibility: auto`。
- **阅读体验与文章页版式精修**：
  - [sitegen/content.py](../../sitegen/content.py) 与 [sitegen/render.py](../../sitegen/render.py) 在构建期计算文章预计阅读时长（展示于 `.post__date`），并在文章页底增加“回到顶部”链接；对含 `——` 的文章标题自动拆分主标题与次级副标题（`.page-title__sub`）。
  - [static/styles.css](../../static/styles.css) 统一全站容器宽度为 `1120px`（移除 `body.is-home .wrap { --wrap: 840px; }`），消除首页与文章/列表/关于页切换时的页眉宽度跳动，同时将首页 `.post-row__summary` 收束至 `46em`；文章页左缘与页眉“半開”严格对齐，有目录长文在 `≥ 1024px` 桌面端采用 `minmax(0, 1fr) 200px`（左列 `840px`、间距 `80px`、右列轻量目录 `200px` 与页眉右缘对齐），正文段落 `47em`（约 `800px`），页头、系列提示、代码块与配图统一 `840px` 边界；`< 1024px` 自动收折为正文前目录；`.post .series-box` 去灰底方框改用左侧 `2px` 朱砂细线；`.prose hr` 改为左右短细线与中央小半月；`.prose code` 去掉全包围框线；放宽 `.post .page-title` 的 `word-break` 断行并设 `clamp(25px, 2.8vw, 32px)` + `text-wrap: balance`。
  - [static/site.js](../../static/site.js) 增加长文目录滚动章节高亮（`IntersectionObserver`）、代码块轻量一键复制按钮，以及同源 `prefetch` 队列上限（最多 8 条）。
- **结构化数据与检查**：
  - [sitegen/render.py](../../sitegen/render.py) 为文章详情页增加 `BlogPosting` JSON-LD、`og:locale` 与 `article:published_time` / `article:modified_time`，为项目页、系列页与文章页增加 `BreadcrumbList` JSON-LD。
  - [sitegen/checks.py](../../sitegen/checks.py) 扩展支持校验 `<source srcset="...">`。

## 实际验证

- `py -3 -m pytest -q`：99 passed（19.52s），涵盖新增 SVG 尺寸解析、`<picture>`/`<figure>`、阅读时长、`has-toc`/副标题拆分、结构化数据、版本化缓存头、`site.js` prefetch 上限/TOC 高亮/代码复制等用例。
- `py -3 build.py check`：构建 56 页，站内链接（含 `srcset` 与 `#main` 锚点）问题 0 条；构建产物 `dist/index.html` 为 14,699 bytes（< 16 KB），`dist/styles.css` 为 29,769 bytes（< 30 KB），`dist/og-image.png` 为 197,829 bytes。
- 本机 Chrome headless（Playwright）检查：覆盖桌面（1920×1080、1280×800）与手机（390×844）的浅色/深色模式页面访问，无 JS/控制台报错、无图片加载失败、无横向溢出；实测首页 `1120px` 版心与三列精选卡片、`.webp` 优先加载，文章页左缘与页眉“半開”对齐、`840px` 正文列与右侧 `200px` 页边目录与页眉右缘“EN”协调、主副题平衡、左朱砂线系列提示、居中半月分隔线、无边框行内代码、`.toc` 滚动高亮与 `sticky`（`387.3px -> 32px`）、`.about__aside`（`top: 24px`）及代码复制按钮均正常。

## 线上发布与验证

- 提交与推送：`7ce331f` 已推送至 `origin/main`。
- `halfopen.dev`：GitHub push 触发 Vercel Production 自动部署（`dpl_8enjkgYHNJ4v776mDxDoPtmmzUrh`，`● Ready`）；线上 `/version.json` 为 `7ce331f`；`/` 与 `/writing/async-blocking-and-rate-limiting/` 返回 HTTP 200、self-canonical 正确、包含 `is-post has-toc` 与 `BlogPosting` JSON-LD、`CSP` / `HSTS` 响应头完整；带 `?v=` 的 `/styles.css`、`/shots/finunity-overview.zh.webp` 与 `/og-image.png` 均返回 `HTTP 200` 及 `Cache-Control: public, max-age=31536000, immutable`。
- `personal-site-baikai`：通过 `deploy/prepare_domain_release.py` 导出 `7ce331f` 独立部署至 Vercel Production（`dpl_5CXWf7TXgyaA4gK3YcQqRj3ugVS5`，`● Ready`），`personal-site-baikai.vercel.app/robots.txt` 指向 `baikai.site/sitemap.xml`；因 2026-10-28 已启用 `baikai.site` 停用与 Cloudflare 代理跳转至 `halfopen.dev`，公开访问 `https://baikai.site/` 呈现 `halfopen.dev` 对应内容。

## 未验证

- 真机、Safari / Firefox 跨浏览器、外链联网检查（`--check-external`）与禁用词清单扫描（`SITE_BLOCKLIST`）未执行。
