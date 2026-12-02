# `langchain-learning` 项目页与课程配图补全验收（2026-12-02）

## 改动范围

1. **项目页升级（`langchain-learning`）**
   - [content/projects.json](../../content/projects.json)、[content/en/projects.json](../../content/en/projects.json)：将 `langchain-learning` 由 `external` 外链卡片改为站内 `page`，把 GitHub 仓库链接移至 `app` 主按钮，并同步更新围绕企业报销 / FinOps 22 讲课程及 `capstone/` 原型的简介与标签。
   - [content/projects/langchain-learning.md](../../content/projects/langchain-learning.md)、[content/en/projects/langchain-learning.md](../../content/en/projects/langchain-learning.md)：补全双语项目详情页（含流程条、方案设计、个人职责、与 `ai-app-engineering` 系列及独立随笔互链），并在“怎么验证的 / How it was checked”中如实引用原学习仓库 2026-11-24（71 项离线测试、493 个 Markdown 0 断链）及 2026-11-19（66/66 通过、约 3.49s）历史验证与本地离线原型未公网部署边界。
2. **学习仓库配图与独立随笔迁移**
   - 从 `ai-app-engineering` 提交 `c40d99e` 迁移 `shots/feedback-pipeline-division.svg` 至 [static/shots/feedback-pipeline-division.svg](../../static/shots/feedback-pipeline-division.svg)（并将 `viewBox` 由 `920 380` 微调为 `950 380` 以消除“清洗通过”标签与卡片边框重叠）。
   - 从同提交迁移 `docs/articles/1.1-task-decomposition.md` 为独立工程文章 [content/writing/task-decomposition-rules-vs-llm.md](../../content/writing/task-decomposition-rules-vs-llm.md)（`date: 2026-12-02`，`project: langchain-learning`，用静态 SVG 图替代原 Mermaid 块，保留离线可运行 Python 示例代码与 Task Spec）。
3. **重点系列章节新增架构 SVG 配图（浅/深色自适应）**
   - `1.1` [first-ai-app-host-boundaries.md](../../content/writing/first-ai-app-host-boundaries.md) -> `static/shots/compound-ai-host-boundaries.svg`
   - `1.2` [sse-streaming-and-cancellation.md](../../content/writing/sse-streaming-and-cancellation.md) -> `static/shots/sse-cancellation-propagation.svg`
   - `3.2` [hybrid-search-rrf-and-rerank.md](../../content/writing/hybrid-search-rrf-and-rerank.md) -> `static/shots/hybrid-rrf-version-governance.svg`
   - `4.4` [human-approval-proposal-freeze-and-idempotency.md](../../content/writing/human-approval-proposal-freeze-and-idempotency.md) -> `static/shots/hitl-proposal-hash-lock.svg`
   - `6.4` [opentelemetry-tracing-caching-and-degradation.md](../../content/writing/opentelemetry-tracing-caching-and-degradation.md) -> `static/shots/otel-span-and-fallback.svg`
4. **测试更新**
   - [tests/test_sitegen.py](../../tests/test_sitegen.py)、[tests/test_blog_redesign.py](../../tests/test_blog_redesign.py)：同步中文文章总数 `30 -> 31`、首屏最新文章指向 `task-decomposition-rules-vs-llm`（`2026.12.02`）、首页新独立文章排在系列之前，并新增中英文 `projects/langchain-learning` 及 6 张新 SVG 尺寸输出断言。

## 本机验收结果（2026-12-02，最后一次编辑后）

- **`py -3 build.py check`**：构建完成，**59 个页面**、站内链接问题与禁用词命中 **0 条**（注：小红书链接待补、未配置 `--blocklist`、未联网 `--check-external`）。
- **`py -3 -m pytest -q`**：**99 passed in 19.04s**（0 skipped / 0 failed）。
- **Playwright 无头浏览器检查**：在 `1280x800` 与 `390x844`、浅色与深色模式覆盖 17 条核心路由（含 `/projects/langchain-learning/`、`/en/projects/langchain-learning/`、`/writing/task-decomposition-rules-vs-llm/` 及全部 5 篇新配图章节页），控制台错误 0、请求失败 0、横向溢出 0、图片全部加载（`naturalWidth > 0`），目录吸顶（`387.3 -> 32`）与高亮（`#toc_3`）、代码复制按钮与 `/about/` 边栏正常；人工审阅渲染截图，确认 6 张 SVG 与项目详情页无文字截断或叠字。

## 未验证与边界

- 真机（iOS/Android Safari）、Firefox 桌面版与真实线上外部链接连通性尚未在本轮单独验证。
- 本记录在推送 `main` 与执行双域名部署前写入，推送后 `halfopen.dev` 与 `personal-site-baikai` 线上状态须在部署步骤中实测确认。
