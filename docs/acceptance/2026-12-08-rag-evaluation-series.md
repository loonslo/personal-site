# RAG 分层评测入门发布记录

2026-12-08 将第一至第五课整理成中文独立系列。沿用招聘客服的例子，用短句、配图和小练习解释找错、出题、查资料、判分和回归。第五课保留完整成绩和「个人进度查询」的剩余问题。

| 课次 | 正文 | 配图 |
| --- | --- | --- |
| 1 | [客服答错了，错在哪一步？](../../content/writing/rag-evaluation-1.md) | 五步检查流程 |
| 2 | [给客服出一套能打分的题](../../content/writing/rag-evaluation-2.md) | 考题卡 |
| 3 | [找到了资料，AI 看全了吗？](../../content/writing/rag-evaluation-3.md) | 截断前后示意 |
| 4 | [一句一句给客服判分](../../content/writing/rag-evaluation-4.md) | 逐句查证 |
| 5 | [新版多答对了十三题，可以上线吗？](../../content/writing/rag-evaluation-5.md) | 28 格成绩对照 |

## 2026-12-08 本地验收

- Windows、Python 3.14。运行 `py -3 build.py check`，构建 65 页，检查 0 错误。运行 `py -3 -m pytest -q`，99 项通过。
- Chromium 在 320、390、1280 像素宽度和浅色、深色下检查系列目录及五篇正文，共 36 次页面检查。首课入口、向后翻课、返回系列和上一课链接、30 次配图加载、图注、替代文字和页面宽度通过。
- 在隔离临时目录重跑讲义实战的 `py -3 -B -m pytest -p no:cacheprovider -q`，4 项通过。运行 `py -3 -B run_regression.py`，生成报告与原稿附带报告完全一致。28 道模拟题由 14 题通过增至 27 题，旧版通过转为失败 0 道，仍失败的是第 23 题。
- 本次核对了五篇公开正文及图片，没有公开原始脚本、个人知识库路径或原始数据。未提供站点禁用词清单，未做全站外链扫描、Safari、Firefox、真机和真人阅读测试。

## 生产验收

- 发布提交 `e87cf1588351ce427836ac308bba682f5c52e439` 已快进推送至 `origin/main`；[GitHub Actions CI](https://github.com/loonslo/personal-site/actions/runs/48013970076) 通过。
- 2026-12-08 [主站课程目录](https://halfopen.dev/writing/series/rag-evaluation/) 及 5 篇正文、首页、文章索引均返回 200；核对了课程链接、标题、正文上下篇和图片路径。5 张线上 PNG 的 SHA-256 与仓库文件一致；主站 `/version.json` 回读为发布提交。
- 同日确认 `baikai.site` 的对应 8 个入口都以 301 跳到 `halfopen.dev` 同路径，最终返回 200。生产验收以公开域名响应为准。
