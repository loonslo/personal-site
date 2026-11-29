# 文章排版与列表样式优化

日期：2026-11-28。环境：Windows / Python 3.14 / 本机 Chrome headless。

## 改动内容

- 恢复宋体标题层级：文章列表标题（`.post-row__title`）、内页标题（`.page-title`）、正文二级/三级标题（`.prose h2` / `h3`）与文末推荐/作者标题恢复 `--serif`（英文站全站统一 `--book` 衬线），修复 11-11 提交中误覆盖的 `.post-row:hover .post-row__title` 朱砂悬停高亮。
- 统一文章列表视觉与交互：规范日期与类型细线徽章（`.post-type`）的垂直对齐，增加右侧悬停箭头提示（`.post-row__go`）；列表页与内页“继续阅读”采用左侧朱砂细线与浅纸底悬停反馈，首页保留纯文字变色与箭头以维持留白感。
- 优化首页「开发小记」与 `/writing/` 列表页：首页 `#notes-title` 补齐 `.section__head` 间距并采用紧凑行距（`posts--compact`）；`/writing/` 页约束为 `50em` 阅读列宽，按“长文”与“开发小记”分组，显示文章计数与 RSS 入口，并在小记分组下隐藏重复的“开发小记：”/“Development note — ”前缀（独立详情页与 RSS 保留完整标题）。
- 对齐文章详情页版心与目录：页头加底部分隔线，页头摘要与正文文字段落统一保持 `36em` 行宽，配图、代码块（补充细边框）与宽表格最大延展至 `44em`；桌面端右侧目录改用左细线与 `--ink-faint` 序号（`01`、`02`...），手机端详情页标题恢复 `28px`。
- 构建压缩：`build.py` 新增 `_minify_css` 在输出 `dist/styles.css` 时去除注释与多余空白（保留引号内 data URI 与空格语义），`static/styles.css` 源码保持完整注释与可读性。

## 实际验证

- `py -3 -m pytest -q`：97 passed（含新增的 `/writing/` 分组与 `_minify_css` 单测，覆盖既有系列与页面测试及 30 KB 构建 CSS 预算断言）。
- `py -3 build.py check`：构建 56 页，站内链接错误 0；合并后构建产物 `dist/styles.css` 为 27,356 bytes。
- 本机 Chrome headless（Playwright）检查：中英文首页、`/writing/`、`/en/writing/`、`/writing/series/ai-app-engineering/`、单篇文章及系列章节页在桌面（1280px 浅/深色）与手机（390px 浅色）下排版、悬停状态、目录序号、系列卡片与上下篇导航均正常。

## 未验证

- 未提交、推送或部署至生产环境。
- 未验证 Firefox / Safari / 真机设备。
- 未联网检查外链，未提供禁用词清单（`SITE_BLOCKLIST`），小红书链接仍待补。
