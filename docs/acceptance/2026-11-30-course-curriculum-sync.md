# 生产级 AI 应用开发系列课程同步更新（2026-11-30）

日期：2026-11-30。环境：Windows / Python 3.14 / Node v22.22.3 / 本机系统 Chrome headless（Playwright）。

## 更新内容

- **22 篇课程正文同步**：从 `ai-app-engineering/course/1.1..7.3`（其中 `2.2` 位于 `ai-app-engineering/chapters/invoice-batch/README.md`）只读迁移最新 22 篇课程正文至 `content/writing/`（`chapter: 1.1` 至 `7.3`，`order: 1` 至 `22`，发布日期顺排 `2026-11-09` 至 `2026-11-30`，更新的既有篇目标注 `updated: 2026-11-30`）。
  - 保留并更新 17 篇既有 slug 正文；新增 `first-ai-app-host-boundaries`（1.1）、`bm25-policy-retriever-from-scratch`（3.1）、`deterministic-scripted-eval`（6.2）、`multicurrency-expense-migration`（7.2）、`ai-agent-capstone-and-defense`（7.3）。
  - 移除已被新大纲替代的 5 篇旧稿（`concurrent-expense-transaction-locks`、`pytest-fixtures-mock-and-testcontainers`、`minimal-rag-citations-and-refusal`、`rag-incremental-sync-and-versioning`、`ai-engineering-adr-and-project-defense`），并在 [vercel.json](../../vercel.json) 配置永久 301 重定向至对应新章。
  - 剥离仓库目录的 `## 配套实战代码与练习`、`## 学习记录与文章发布指南` 与底部相对路径导航，保留 `async-blocking-and-rate-limiting.md` 中的 `/shots/async-event-loop-blocking.svg` 图示，将 `3.1`、`3.2`、`4.4` 中的 LaTeX 公式转为纯文本代码块与行内代码。
- **系列与单测同步**：更新 [content/series.json](../../content/series.json) 系列简介，并同步 [tests/test_sitegen.py](../../tests/test_sitegen.py) 中的首页最新文章、系列目录首末篇（`1.1` 至 `7.3`）及无 LaTeX 残留断言。

## 实际验证

- `py -3 -m pytest -q`：99 passed（19.29s）。
- `py -3 build.py check`：构建 56 页，站内链接与 `srcset` 问题 0 条；全站文章 HTML 扫描无残留 `$$`、`\\frac{` 或仓库模板段落；`dist/index.html` 为 14,766 B，`dist/styles.css` 为 29,769 B。
- Playwright 无头浏览器检查：覆盖桌面（1920×1080、1280×800）与手机（390×844）浅/深色访问，0 报错、0 横向溢出、0 断图。

## 线上发布与核对

- 提交与推送：`b97dede`（22 篇课程正文同步）及后续 `vercel.json` 尾斜杠重定向修复提交已推送 `origin/main`。
- `halfopen.dev`：GitHub push 触发 Vercel Production 自动部署（READY），线上 `/writing/series/ai-app-engineering/` 展示 22 篇（`第 1.1 篇` 至 `第 7.3 篇`），`1.1` 与 `7.3` 新页面返回 HTTP 200，5 组旧 URL（含带/不带尾斜杠）308 永久重定向至对应新章节。
- `personal-site-baikai`：通过 `deploy/prepare_domain_release.py` 导出并独立部署至 Vercel Production（`dpl_8NmX9zyv5Ui8nJwaXyv3Jn3gLeT1` 及重定向同步版本均 READY）。

## 未验证

- 真机、Safari / Firefox、外链联网检查（`--check-external`）与禁用词清单扫描（`SITE_BLOCKLIST`）未执行。
