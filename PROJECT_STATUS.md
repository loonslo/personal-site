---
project_id: personal-site
updated: 2026-12-06
status: active
overview: 纯静态个人博客与产品导航，记录 AI 应用、软件开发和个人产品的用途及验证过程；支持中英文与单语文章。
progress: 2026-12-06 完成全站现代版式与交互质感精修：更新 DESIGN.md，在不新增色相的前提下派生浅/深色表面色与轻阴影；实现粘性半透明页眉、胶囊语言/外链/主操作按钮、首页最近文章胶囊条、三列浮层产品卡（含看板点阵图）、圆角流程卡片、1120px 齐平文章与系列目录、代码块/引用/表格/粘性联系卡片质感，以及文章顶部阅读进度条（site.js）；本机最后一次编辑后 build.py check（59 页、0 断链，styles.css 30,400 B）、pytest（99 passed in 18.79s）与 Playwright 17 路由及 9 张渲染截图审阅通过；待推送 main 并核实 halfopen.dev 与 personal-site-baikai 线上部署（Safari/Firefox/真机与外链/禁用词未测）。
  2026-12-02 补全 langchain-learning 双语项目页与系列配图并发布双域名（ee9f995）：升级站内中英文项目详情页，迁移 feedback-pipeline-division.svg 与《一个需求里，哪些步骤适合交给模型》（2026-12-02），并为 1.1/1.2/3.2/4.4/6.4 五篇系列章节绘制自适应架构 SVG；99 项 pytest、59 页站内链接检查及 Playwright 检查通过，halfopen.dev 与 personal-site-baikai（dpl_H2cFLM1C24Ss8aV3v2mekFk7Qj98）均已 READY 并核对线上 200 响应（Safari/Firefox/真机与外链/禁用词未测）。
  2026-11-30 同步 ai-app-engineering 最新 22 篇课程大纲（1.1–7.3）并发布上线：更新 17 篇既有正文、新增 1.1/3.1/6.2/7.2/7.3 共 5 篇并移除 5 篇旧稿（在 vercel.json 配置带/不带尾斜杠 308 永久重定向），转换 3.1/3.2/4.4 公式为可读文本；99 项 pytest（19.29s）、56 页站内链接检查及 Playwright 检查通过，halfopen.dev 与 personal-site-baikai 均已部署 READY 并核对线上 22 篇目录及重定向响应（Safari/Firefox/真机与外链/禁用词未测）。
  同日完成页面性能、语义与全站版式全面优化并发布上线（447cdbc）：压缩 og-image.png（404 KB→198 KB）与图标、生成无损 WebP 及全站静态资源 `?v=` 长缓存；统一全站 1120px 版心与文章页左缘对齐、主副标题层级、去灰底系列条、半月分隔线、无边框行内代码、阅读时长/目录高亮/代码复制及 BlogPosting/BreadcrumbList 结构化数据；halfopen.dev 与 personal-site-baikai 均已 READY（Safari/Firefox/真机与外链/禁用词未测）。
  2026-11-29 从第一性原则重构文章时间顺序与系列展示：首屏「最近写的」取全站最新非小记文章并显示日期，首页按最新更新日期把「系列教程」排在「文章」之前，系列卡片增加更新日期与最新章节直达入口，系列目录页改为按发布时间倒序展示（保留「从第一篇开始」按钮与正文章节正序上下篇）；同时完成文章板块字体与版心精修（已于 c225464 部署上线，本次调整待提交推送并复核线上）。
  2026-11-27 新增文章系列功能（系列目录页、首页分流卡片、章节上下篇导航）并迁移发布 22 篇《生产级 AI 应用开发》教程，本机 95 项 pytest 与 56 页站内链接检查 0 错误通过（未做浏览器视觉检查、外链联网检查与敏感词清单扫描）；拟推送 main 自动部署 halfopen.dev，线上部署结果待核实。
  历史进展：2026-10-30 精选产品卡片排版在隔离环境通过布局检查，证据见产品排版验收记录。2026-11-11 合并了本机排版与文章改动，生产版本待核验。
  2026-10-29 首页预览、双语长文及三篇双语小记、交流入口和卡片对齐修复已提交推送并部署halfopen.dev；93项测试、31页站内链接及9条线上HTTP检查通过，生产版本8776209已回读，视觉验收尚未完成。
  2026-10-29 内容补充与卡片对齐修复已通过93项测试及31页站内链接检查；待本次授权提交推送及部署。 2026-10-15 复核两个域 version.json
  均为 e9d866b，18 项 HTTP 与 12 项 TLS 通过；应用内容已在线，无需重复部署。 历史进展：2026-10-15 已按用户指令提交（e25c441）、推送并发布两个域名：首页自我介绍整句改成“目前在做
  AI 应用相关的开发。”（不提测试背景），个人介绍右侧恢复两行竖排题句、一枚印章和背后一轮淡月，分享图重新生成；92 项 pytest 通过，23 页站内链接
  0 错误，五种宽度、浅深色、中英文截图检查通过，两个域名线上首页、canonical、og-image 与监控脚本核对通过；Safari/Firefox/真机、真人测试和收录观察未验证。2026-10-14
  已按用户指令提交、推送并发布 2026-10-11 的改版与主站到三个子站的交接（提交 9148833），Knowledge 演示上线后当天补上演示入口（提交
  5567bba）：衡仓、角色设定卡、Knowledge 的卡片文案与按钮、带来源和语言参数的深链、名称统一（知识库名称沿用默认值，用户已确认）、项目页真实截图。两个域名生产部署均
  READY；干净检出 91 项 pytest、23 页站内链接 0 错误、GitHub Actions 成功；线上从卡片点进三个子站（中英文、两个域名）和布局检查通过。线上响应头逐项、Safari/Firefox/真机、真人测试、Search
  Console 收录观察和中国大陆可达性未验证。此前部署与产品业务结果为历史验收。
next: 补充 Safari/Firefox/真机视觉验收；观察 Google 对新标题与新项目页的收录（2～4 周）；补充小红书主页与 SITE_BLOCKLIST；子站访问计数方式待定（用户决定先不做）；中国大陆网络下的可达性仍待测；用真人做 5 秒与 30 秒测试。
evidence:
- docs/acceptance/2026-12-06-modern-ui-refinement.md
- docs/acceptance/2026-12-02-project-page-and-article-diagrams.md
- docs/acceptance/2026-11-30-course-curriculum-sync.md
- docs/acceptance/2026-11-30-page-optimization.md
- docs/acceptance/2026-11-29-chronology-and-series-design.md
- docs/acceptance/2026-11-28-writing-typography.md
- docs/acceptance/2026-11-27-ai-app-engineering-series.md
- docs/acceptance/2026-10-30-product-layout.md
- docs/acceptance/2026-10-28-baikai-retirement.md
- docs/acceptance/2026-10-29-content-expansion.md
- docs/WORKSPACE_RELEASE_2026-10-15.md
- docs/acceptance/2026-10-15-hero-intro-and-couplet.md
- docs/acceptance/2026-10-14-subsite-handoff.md
- docs/RELEASE_CACHE_NAVIGATION_2026-10-08.md
- docs/acceptance/2026-10-11-minimal-ui.md
- docs/acceptance/2026-10-11-blog-redesign.md
- docs/BLOG_REFERENCE_REVIEW_2026-10-11.md
- DESIGN.md
- README.md
- docs/acceptance/2026-09-28-seo-geo.md
- docs/acceptance/2026-09-30-project-status-evidence.md
- docs/acceptance/2026-10-01-bilingual-site.md
- docs/acceptance/2026-10-02-dashboard-nav-entry.md
- docs/acceptance/2026-10-02-project-list-refresh.md
- docs/acceptance/2026-10-03-seo-phase1.md
- docs/SEO.md
- docs/seo-pages.json
- docs/acceptance/2026-10-03-seo-phase2.md
- docs/SEO_RELEASE_CHECKLIST.md
- docs/SEO_RELEASE_CANDIDATE_ACCEPTANCE.md
- docs/SEO_PRODUCTION_ACCEPTANCE_2026-10-03.md
- docs/acceptance/2026-10-03-header-project-release.md
- docs/acceptance/2026-10-03-sitemap-coverage.md
- docs/DOMAIN_MIGRATION_2026-10-03.md
- docs/VERCEL_FRONTEND_MIGRATION_2026-10-03.md
- docs/acceptance/2026-10-05-reliability.md
- docs/DUAL_DOMAIN_DEPLOYMENT_2026-10-07.md
- docs/dual-domain-http-2026-10-07.json
- docs/dual-domain-platform-http-2026-10-07.json
- docs/dual-domain-final-redeploy-2026-10-07.json
- docs/DUAL_DOMAIN_CHANGE_SCOPE_2026-10-07.md
- docs/acceptance/2026-10-08-navigation-performance.md
- docs/acceptance/2026-10-08-navigation-performance/old-switch-60ms.jpg
- docs/acceptance/2026-10-08-navigation-performance/new-switch-60ms.jpg
- docs/acceptance/2026-10-11-navigation-release.md
- docs/REDESIGN_PLAN_2026-10-08.md
---

# 半開个人站 · 项目概览与进度

本页是本项目的概览与进度摘要。更新进度时先核对证据文件及实际验收；任务细节仍以项目原有的 TASKS、ROADMAP 或验收记录为准。只根据有证据的变化修改状态与日期；未验证事项保留“待核实”，不把文件存在或 Git 改动当作完成。

## 2026-12-06 全站现代版式与交互质感精修

- **样式与布局**：重构 [static/styles.css](static/styles.css)（压缩后 `30,400 B`）并同步 [DESIGN.md](DESIGN.md)，引入 `--surface` 与 `--shadow-sm` / `--shadow-md`、粘性半透明页眉、胶囊控件与主按钮、首页精选产品浮层卡片、无换行断线的 `.flow` 步骤卡、文章索引齐平 `1120px` 主版心，以及引用/表格/代码/侧栏的统一质感。
- **渐进交互与本机验收**：[static/site.js](static/site.js) 新增文章顶部阅读进度条；最后一次编辑后 `py -3 build.py check` 构建 **59 页**（0 断链/0 禁用词命中）、`py -3 -m pytest -q` **99 passed in 18.79s**、Playwright 17 路由浅/深色检查与 9 张界面截图审阅通过。详见 [docs/acceptance/2026-12-06-modern-ui-refinement.md](docs/acceptance/2026-12-06-modern-ui-refinement.md)。

## 2026-12-02 项目详情页升级与课程配图补全

- **项目详情页**：将 [content/projects.json](content/projects.json) 与 [content/en/projects.json](content/en/projects.json) 中的 `langchain-learning` 升级为站内详情页（[中文](content/projects/langchain-learning.md) / [英文](content/en/projects/langchain-learning.md)），梳理 22 讲 FinOps 工程化结构与离线验证边界。
- **配图与随笔**：迁移 `feedback-pipeline-division.svg` 与 [task-decomposition-rules-vs-llm.md](content/writing/task-decomposition-rules-vs-llm.md)（`2026-12-02`），并为 `1.1`/`1.2`/`3.2`/`4.4`/`6.4` 五个重点章节绘制浅/深色自适应架构 SVG。
- **本机验收**：最后一次编辑后 `py -3 build.py check` 构建 **59 页**（0 断链/0 禁用词命中）、`py -3 -m pytest -q` **99 passed in 19.04s**、Playwright 17 路由及 6 张新 SVG 截图审阅通过。详见 [docs/acceptance/2026-12-02-project-page-and-article-diagrams.md](docs/acceptance/2026-12-02-project-page-and-article-diagrams.md)。

## 2026-11-30 生产级 AI 应用开发课程系列更新（1.1–7.3）

从 `ai-app-engineering` 同步最新 22 篇课程正文（`1.1` 至 `7.3`，新增 5 篇、更新 17 篇、退役 5 篇旧稿并在 `vercel.json` 设 301 重定向），转换 `3.1`/`3.2`/`4.4` 数学公式，更新 [content/series.json](content/series.json) 与 [tests/test_sitegen.py](tests/test_sitegen.py)。`99 passed`、`build.py check` 56 页 0 错误、Playwright 检查 0 错误。详见 [docs/acceptance/2026-11-30-course-curriculum-sync.md](docs/acceptance/2026-11-30-course-curriculum-sync.md)。

## 2026-11-30 页面性能、语义与阅读体验优化

依据 [DESIGN.md](DESIGN.md) 完成图片/WebP 压缩与全站静态资源 `?v=` 长缓存、SVG 尺寸与语义化 `<figure>` / `<body>` 类名重构、文章页 `1120px`（`840px` + `200px`）双栏左缘对齐与版式精修、阅读时长/目录高亮/代码复制/回到顶部增强以及 `BlogPosting` / `BreadcrumbList` 结构化数据补充。本机 99 项 `pytest`、`build.py check`（56 页 0 错误）及 Playwright 桌面/手机检查通过；提交 `7ce331f` 推送后 `halfopen.dev`（`dpl_8enjkgYHNJ4v776mDxDoPtmmzUrh`）与 `personal-site-baikai`（`dpl_5CXWf7TXgyaA4gK3YcQqRj3ugVS5`）均已 READY，线上 HTML、安全头与 `?v=` 资源 `immutable` 缓存头核对通过；Safari/Firefox/真机与外链/禁用词扫描未验证。详见 [docs/acceptance/2026-11-30-page-optimization.md](docs/acceptance/2026-11-30-page-optimization.md)。

## 2026-09-30 同步格式修订

原摘要维护日期为 2026-09-30。本次统一状态枚举与 evidence 路径格式；摘要维护日期更新为 2026-09-30，原进展文字和其中的验证日期保留。本次未重新运行项目测试或线上验收。 原 evidence 描述已原样搬迁至 docs/acceptance/2026-09-30-project-status-evidence.md，并标明历史来源与未复测边界。

## 2026-10-01 中英文站点本地验收

中文保留根路径，英文首页位于 /en/；新增经历页和 knowledge、alpha-research、finunity 三个项目介绍的英文版本。页眉语言切换保留对应页面路径，缺少译文时回到目标语言首页。默认构建仍隐藏文章草稿；当前草稿没有英文译文。

Windows / Python 3.14 本地语法检查通过。隔离临时目录的公开构建 11 个 HTML 页面、草稿预览 13 个 HTML 页面，离线站内链接错误均为 0。此段记录的是部署前本地验收；后续 Production 部署与线上结果见下节。pytest、浏览器响应式与深色模式、外链联网检查未执行。详见 docs/acceptance/2026-10-01-bilingual-site.md。

## 2026-10-01 双语站点 Production 部署验收

Vercel Production 部署 dpl_AxFoSJwpMhxUhNh2iZ1YAksNJ3D6 已 READY，生产别名为 https://baikai.site。中文首页、经历页及三个项目页与对应的英文 `/en/` 路由共 10 条均返回 HTTP 200；页面语言、canonical、语言切换目标和 hreflang 均核对通过，首页与英文页的 CSP/HSTS 响应头存在。浏览器响应式与深色模式、pytest 和外链联网检查未执行。详细结果见 docs/acceptance/2026-10-01-bilingual-site.md。

## 2026-10-03 页眉与六项目生产发布

本批已发布页眉改名、投资看板导航、六项目列表和双语衡仓案例。英文品牌挤压及 320px 内容溢出已修复，41 pytest 与本地/生产各 88 组浏览器布局检查通过，正式 16 页元数据、安全头、静态产物与 404 边界已复核。详见 docs/acceptance/2026-10-03-header-project-release.md。

此前“页眉及六项目尚未部署、英文挤压未修复”均为历史快照，已由本批生产验收更新。小红书完整主页及企业案例仍等待用户材料，不填猜测信息，也不将历史项目测试数字写成本次复测。


## 2026-10-03 域名迁移


主站已迁移到 halfopen.dev；四个子站导航均使用新域名，旧根域名及旧 www HTTPS 301 保留路径与查询，新 www 308 至新根。Vercel 最终 Production/READY dpl_HWA7wkVF17Mz2ZHiHX8vnwxJv6mv；16 公开页与 self-canonical 通过。Google 主站及旧 www 地址变更已确认，sitemap 报表 Success，发现 16 页；后续页面收录待 Google。 详见 docs/DOMAIN_MIGRATION_2026-10-03.md。

## 2026-10-05 可靠性改造

本机改动，未提交、未部署。新增线上监控、版本记录与 CI。本机验证与未验证项见 [验收记录](docs/acceptance/2026-10-05-reliability.md)。

## 2026-10-08 页面切换与缓存

本机改动，未提交、未部署。针对“点导航要等、每页都重播动画”：脚本地址带内容哈希且仅带版本号时 immutable、入场动画仅首访播放、跨页过渡、悬停预取同源页面并预连接各子站。本机验证、未验证项和发布注意见 [docs/acceptance/2026-10-08-navigation-performance.md](docs/acceptance/2026-10-08-navigation-performance.md)；线上响应头、Safari/Firefox 与国内网络均未验证。

## 2026-10-08 本次代码发布结果

本批从最新远程分支的独立发布副本提交与推送，两个域名生产部署均返回 READY。代码提交 d782acd5d5af4e13c4a374beb550dfd3d4292abb。按用户指令跳过测试与线上页面/缓存头验收；原工作树及父工作区的其他改动保留。详见 docs/RELEASE_CACHE_NAVIGATION_2026-10-08.md。

## 2026-10-08 改版方案（未实施）

用户确认站点改为“个人介绍与文章 + 个人产品导航”：求职信息先拿掉，推广链接移到页脚，文章不再强制中英双语，首页先放产品再放文章。完整方案、分批计划、视觉检查点和验收标准见 docs/REDESIGN_PLAN_2026-10-08.md，由其他执行人实施。本次只核对了源码与线上页面并写出方案，没有改代码，也没有运行测试或构建；方案里的首页文案、“正在做”条目和产品顺序都是草稿，须用户确认。


## 2026-10-11 参考博客研究

已完成参考博客内容结构研究，实看本站首页与文章列表截图、文章详情结构及四个参考站桌面截图。记录见 docs/BLOG_REFERENCE_REVIEW_2026-10-11.md；新增建议尚未定稿或实施。没有修改页面代码、运行测试/构建、部署或进行移动端与深色模式验收。项目摘要在本项目内自检，不调用跨项目同步工具。

## 2026-10-11 参考评审实施与本地验收

上一节为当天研究阶段记录。用户随后要求“根据参考评审文档进行调整”，本地已完成首页、完整产品页和文章阅读路径改版，保留纸色、宋体、朱砂与月相风格，落实 10-08 四项已确认决定。

Windows / Python 3.14 实际验收：81 项 pytest 通过；公开构建 23 个 HTML（22 个公开页面和 404），草稿构建 24 个 HTML，两者站内链接错误均为 0；48 组 Chromium 响应式明暗布局及键盘/目录/产品导航交互通过；halfopen.dev 和 baikai.site 静态副本各 22 页 canonical/hreflang 与 sitemap 核对通过。首页 9,715 bytes、CSS 27,968 bytes 满足预算。

验收正本为 docs/acceptance/2026-10-11-blog-redesign.md。新版未提交、推送或部署；未验收生产响应头、线上表现、真机及其他浏览器，未提供禁用词清单，未联网检查外链。项目和产品历史数字不算本次业务复测。既有页面切换发布文档仍写“待发布”，本轮没有据此推断其发布成功。

只维护本项目进度；交付前在本项目内自检 frontmatter 必填字段、日期、状态与证据路径，不调用跨项目同步工具。

## 2026-10-11 简洁风格优化

用户进一步要求突出简洁、优化 UI。参考 frontend-design skill，首页改为单列，移除大月、纸纹、挂轴、重复题名、编号与按钮组；两句说明作者背景及写作主题，最新文章入口出现在首屏。首页产品名称通向介绍，独立“打开”链接保留，说明保留使用边界。

最终 Windows / Python 3.14 验收：81 项 pytest 通过；23 个 HTML 站内链接错误为 0；64 组 Chromium 中英响应式明暗布局、可见键盘焦点、产品回车导航及文章点击通过；双域静态副本各 22 页 canonical/hreflang 通过。首页 7,772 bytes、CSS 25,670 bytes，未实测加载速度。上一轮 48 组记录保留历史日期，不当作本轮复验。

证据为 docs/acceptance/2026-10-11-minimal-ui.md。新版未部署；未验证生产头、线上表现、真机或其他浏览器，未联网检查外链与敏感禁用词。项目摘要仍只在本项目自检。

## 2026-10-14 主站到三个子站的交接

依据日常库《三站首屏引导与交互调整方案》第五节，本机完成：衡仓与角色设定卡的卡片一句话用途、首页短按钮“试用示例”、项目页按钮“试用示例（不用注册）”“试用五步引导（不用注册）”，以及带 `from=portfolio` 与 `lang` 的深链（子站据此显示“半開 的作品”窄栏和对应界面语言）；名称统一（角色设定卡英文 Character Atelier，知识库“Knowledge 本地知识库”/“Knowledge”，名称待用户确认）；Knowledge 仍为“仅介绍”，项目页与 RAG 文章不再链到演示站；衡仓与角色设定卡项目页加真实界面截图、“不注册先试”和“电脑版”说明，并更正了几处旧说法（进取/balanced、Web 端没有账户页）。新增 `app.short_label` 与图片尺寸渲染，修了项目页状态行在手机上被拆成竖排的问题。（该批已于 2026-10-14 发布，见下节；本机 `dist/` 没有重建。）

验证（2026-10-14，Windows、Chrome，本机）：91 项 pytest 通过（改前 81 项）；构建 23 个 HTML，站内链接含图片错误为 0；baikai.site 变体副本上深链改写正确；9 个页面在浅色 1280/768/390 与深色 1280/390 下无横向溢出、无页面错误。未验证：线上一切（卡片承诺依赖子站示例先发布）、真人测试、Safari/Firefox/真机、外链与禁用词扫描。发布顺序、与方案的差异和配套的子站改动见 [docs/acceptance/2026-10-14-subsite-handoff.md](docs/acceptance/2026-10-14-subsite-handoff.md)。

只维护本项目进度；交付前在本项目内自检 frontmatter 必填字段、日期、状态与证据路径，不调用跨项目同步工具。

## 2026-10-14 改版与三个子站交接发布

用户明确要求提交、推送、部署。2026-10-11 的改版与本次交接以提交 `9148833` 发布，Knowledge 演示上线后当天以提交 `5567bba` 补上演示入口；两个域名生产部署均 READY，线上核对通过。发布顺序、两次发布的部署编号、线上核对、没有验证的事项与回滚见 [docs/acceptance/2026-10-14-subsite-handoff.md](docs/acceptance/2026-10-14-subsite-handoff.md)。

2026-10-15：把公开仓库里的本页同步为完整版——概览改为改版后的表述，补回 2026-10-11 的几节和对应证据。这只是文字同步，没有新的验收，上面各节的验证日期与未验证边界不变。

只维护本项目进度；交付前在本项目内自检 frontmatter 必填字段、日期、状态与证据路径，不调用跨项目同步工具。

## 2026-10-15 首页自我介绍与右侧装饰

用户要求首页自我介绍不再提测试，整句换成“目前在做 AI 应用相关的开发。”，并把旧版右侧的题句、印章和淡月带回来。提交 `e25c441` 已推送，并部署到 halfopen.dev（Git 集成）和 baikai.site（命令行，同一提交；这次起 `/version.json` 能看到提交）。验收细节与没验证的事项见 [docs/acceptance/2026-10-15-hero-intro-and-couplet.md](docs/acceptance/2026-10-15-hero-intro-and-couplet.md)。关于页的 `identity` 仍写“做过软件测试”，未改。

同日起本项目是独立的 Git 仓库（origin 为公开仓库），直接在本目录提交和推送，不再从别的目录叠加。

只维护本项目进度；交付前在本项目内自检 frontmatter 必填字段、日期、状态与证据路径，不调用跨项目同步工具。
