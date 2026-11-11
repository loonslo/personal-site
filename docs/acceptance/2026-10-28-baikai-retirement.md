# baikai.site 停用与跳转（2026-10-28）

用户授权旧主站及四个子站永久跳转到对应 halfopen.dev，停用旧域邮箱和 API。

Cloudflare 中新增主站和子站 301 跳转规则，六条网站 CNAME 改为代理；原看板跳转规则保留。Windows 公开 HTTPS 检查：baikai.site、www、character、knowledge、finunity、dashboards 的 /about/?check=1 均返回 301，路径及查询参数保留；www 经 www.halfopen.dev 308 到主域。halfopen.dev 首页返回 200。仅验证测试路径的跳转，不代表所有落地页面存在或全部功能通过。

Cloudflare 邮件路由对 baikai.site 执行禁用，控制台显示该域不再启用，DNS 列表不再显示托管的 MX、DKIM 和 SPF 记录。删除 finunity-api.baikai.site 的 A 记录，控制台显示成功；操作后 1.1.1.1 仍返回旧地址，可能受缓存影响，尚未验证全球生效。移除 DNS 不代表关闭共享后端。保留域名及网站 DNS 以继续提供跳转；未取消域名续费、删除托管项目或变更 halfopen.dev。

Search Console 复核：截至 10 月 23 日，halfopen.dev 域资源该原因涉及 4 页：主站首页、about、finunity 英文导入指南、knowledge 首页。首页 URL Inspection 上次抓取为 10 月 18 日，用户 canonical 是 halfopen.dev，Google 选定 baikai.site。10 月 28 日已提交主域和 character、dashboards、finunity、knowledge 四个子域的对应地址变更，Google 验证通过且分别显示迁移进行中；该索引问题的 Validate Fix 显示 started。尝试首页 Request Indexing，未看到提交成功确认，不能算作已提交。新域 6 份 sitemap 显示 Success，主站地图发现 22 页。报告尚未反映迁移后的抓取或最终收录。HTTP 变体、全部页面和邮箱发信服务未逐项测试。历史双域独立部署文档保留为历史，不代表当前策略。
