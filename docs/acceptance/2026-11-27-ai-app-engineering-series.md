# 生产级 AI 应用开发系列上线验收（2026-11-27）

日期：2026-11-27。环境：Windows / Python 3.14。用户确认新增系列功能、仅迁移 22 篇正文并发布到 `main`。

## 交付

- **系列功能扩展**：在 `sitegen/content.py`、`sitegen/render.py`、`build.py` 与 `static/styles.css` 中新增系列支持（`content/series.json` + 文章 frontmatter `series` / `chapter` / `order`），生成 `/writing/series/<slug>/` 系列目录页；首页保留 `dev-note` 分组并从最近文章列表过滤系列章节，改为展示系列入口卡片；文章列表分组展示系列与单篇/小记；章节详情页展示面包屑、系列进度条和上一篇/下一篇导航。
- **22 篇正文迁移**：以只读方式从 `ai-app-engineering/monkfish/course/lesson_01..22/README.md` 迁移正文至 `content/writing/<slug>.md`（日期 `2026-11-06` 至 `2026-11-27`，`type: tutorial`，`series: ai-app-engineering`，`draft: false`）；移除重复 `# H1` 与原顶部系列引用头；将 `lesson_01`–`lesson_03` 中 10 处相对代码文件链接改为行内代码引用；将 `lesson_01` 事件循环阻塞图转为 `static/shots/async-event-loop-blocking.svg`（支持浅/深色媒体查询），并将 `lesson_01`/`lesson_08` 中 3 处 LaTeX 数学记号转为可读纯文本/代码块。
- **测试补充**：在 `tests/test_sitegen.py` 更新 Feed 条数预期（30 条中文 / 6 条英文），新增 `test_series_validation_rejects_invalid_metadata` 与 `test_ai_app_engineering_series_builds_22_chapters_and_keeps_home_clean`。

## 实际验证

- `py -3 -m pytest -q`：95 passed（12.53s）。涵盖系列字段校验、22 篇目录排序、首页独立文章保序、上下篇导航、SVG 配图、CSS `< 30KB` 预算（30,696 bytes）与既有安全/链接检查。
- `py -3 build.py check`：构建 56 个 HTML 页面，站内链接与禁用词命中共 0 条（未传 `SITE_BLOCKLIST`，未启用 `--check-external`）。
- `git diff --check`：通过，无空白符或行尾异常。

## 未验证与边界

- 未执行真实浏览器（桌面/移动端、浅色/深色）视觉截图检查与真人阅读测试。
- 未传入外部 `SITE_BLOCKLIST`，未联网检查外链。
- 22 篇文章均为中文单语，未生成英文译文（英文页语言切换与 `/en/` 首页保持无空系列区）。
