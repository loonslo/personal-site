---
title: 登录成功为什么不代表可以审批？——OIDC/OAuth2、JWT 与服务端 RBAC 全链路
type: tutorial
date: 2026-11-21
series: ai-app-engineering
chapter: 5.1
order: 16
summary: 完整校验 JWT 声明与服务端 RBAC、租户隔离和职责分离，并封堵 SSE 流式接口的鉴权后门。
draft: false
---

在 FinOps 报销与工单协同平台上线前，最常见的一类高危漏洞是把“用户登录成功”等价于“能操作页面上的任何按钮或对话指令”。

刚接入公司统一登录（SSO / OIDC）时，前端往往已经拿到了当前用户的资料。有些实现图省事，在调用 AI 对话或审批接口时，直接让前端把 `user_id` 和 `role: "manager"` 塞进 POST 请求的 JSON 体里，服务端读出来就直接当权限凭据。或者后端虽然接了 JWT（JSON Web Token），却只校验了签名对不对，漏掉了 `iss`（签发者）、`aud`（受众）、`exp`（过期时间）和单据归属校验；还有的在 REST 接口加了鉴权，SSE 流式输出接口却因为浏览器 `EventSource` 传 Header 不方便而直接跳过了校验。

---

## 认证（Authentication）与授权（Authorization）的边界

要把权限链路写对，先把两件事分开：

- **认证（Authentication）解决“你是谁”**：由身份提供商（IdP，如企业 OIDC 服务）完成密码与多因素验证后签发 Token。后端只负责验证这个 Token 确实出自受信任的 IdP、专门签给当前应用、且尚未过期。
- **授权（Authorization）解决“你能对这张单据做什么”**：即便已经确认你是张经理，也不代表你能审批 B 租户的报销单，更不代表你能审批自己提交的那张报销单。这部分规则必须由后端基于服务端角色（RBAC）和数据库里的资源状态来裁决，前端传来的任何身份声明都不能采信。

在完整的请求链路里，前端通过 OIDC 拿到登录态后，每次调用后端 API（包含 AI 对话、审批确认和 SSE 事件流）都只传递凭据本身，身份解析与权限判断全部留在服务端执行。

这里还容易混淆 OIDC 返回的两张令牌：`id_token` 主要交给前端用来展示当前登录人姓名和邮箱；后端资源服务器校验接口权限时，应当校验带有目标服务受众（`aud`）和权限范围的 `access_token`。如果企业身份提供商定期轮换签名公钥，后端验签层应通过 JWKS（JSON Web Key Set）端点配合带 TTL 的本地缓存自动拉取新公钥，而不是把单个静态公钥字符串长期硬编码在配置文件里。

---

## 故障是怎么绕过防线的

如果认证与授权链路有缺口，越权操作通常通过三种方式发生：

1. **请求体身份伪造**：前端传 `{"user_id": "U-102", "role": "manager", "action": "approve"}`。只要抓包改掉 JSON 字段再用 `curl` 重放，普通员工就能冒充经理批准自己的报销单。
2. **JWT 声明校验不全**：只调用 `jwt.decode(..., verify_signature=True)` 而不核对 `aud` 和 `iss`，会导致同一公司其他非核心应用签发的 Token 被拿来访问报销审批 API；漏掉 `exp` 校验则让已过期的会话继续有效。
3. **只有角色校验、没有资源与业务约束**：后端检查了 `if "manager" in user.roles`，却没有核对 `user.tenant_id == bill.tenant_id`，导致租户 B 的经理只要猜中单据编号就能批租户 A 的单；或者没有限制“提交人与审批人不能是同一人”，让管理员自批自报。

---

## 工程修复一：校验 JWT 完整声明并构造只读 `SecurityContext`

在 FastAPI 这类后端框架里，应该把身份校验收口到统一的依赖项（`Depends`）中。所有接口——包括普通的 JSON 接口和 SSE 流式接口——都必须从请求头 `Authorization: Bearer <token>` 或受保护的 `HttpOnly` Cookie 中提取凭据，严禁从请求体读取 `user_id` 或 `role`。

下面是一段教学示例，展示如何校验 JWT 的签名、签发者、受众与过期时间，并构建不可变的 `SecurityContext`：

```python
# 教学示例：FastAPI 依赖项严格校验 JWT 声明并输出只读 SecurityContext
from dataclasses import dataclass
from fastapi import Depends, HTTPException, Request, status
import jwt  # PyJWT

OIDC_ISSUER = "https://sso.corp.example"
EXPECTED_AUDIENCE = "finops-platform-api"

@dataclass(frozen=True)
class SecurityContext:
    user_id: str
    tenant_id: str
    roles: frozenset[str]

def extract_token(request: Request) -> str:
    # 优先读取标准 Authorization 请求头；SSE 若用浏览器 Cookie 也可从此兜底
    auth_header = request.headers.get("Authorization", "")
    if auth_header.startswith("Bearer "):
        return auth_header.removeprefix("Bearer ").strip()
    if cookie_token := request.cookies.get("finops_session"):
        return cookie_token
    raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="缺少有效认证凭据")

def get_security_context(token: str = Depends(extract_token), public_key: str = "...") -> SecurityContext:
    try:
        # 强制校验 exp、iss、aud 与签名算法，拒绝跨应用或过期 Token
        claims = jwt.decode(
            token,
            key=public_key,
            algorithms=["RS256"],
            audience=EXPECTED_AUDIENCE,
            issuer=OIDC_ISSUER,
            options={"require": ["exp", "sub", "iss", "aud", "tenant_id"]},
        )
    except jwt.PyJWTError as exc:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Token 校验失败") from exc
    return SecurityContext(user_id=str(claims["sub"]), tenant_id=str(claims["tenant_id"]), roles=frozenset(claims.get("roles", [])))
```

把 `SecurityContext` 设为 `frozen=True` 的不可变数据类，是为了保证身份信息一旦在请求入口确定，后续的路由函数和 Agent 工具只能读取，不能在业务代码里被意外改写。`jwt.decode` 里显式传入 `audience`、`issuer` 和 `options={"require": [...]}`，能把缺失租户字段、过期或跨服务借用的 Token 统一挡在业务入口之外并返回 401。如果线上收到用户反馈频繁 401，可以在 `except` 分支里按异常子类（如 `ExpiredSignatureError`、`InvalidAudienceError`）记录脱敏后的错误类型，不要把完整 `token` 写进日志。

---

## 工程修复二：RBAC 角色 + 租户归属 + 职责分离校验

拿到 `SecurityContext` 只是完成了“你是谁”。在执行报销单审批、或 Agent 触发支付草稿确认前，必须结合数据库里的单据记录做四层授权判断：

```python
# 教学示例：审批操作的服务端 RBAC 与业务规则全链路校验
from dataclasses import dataclass
from fastapi import HTTPException, status

APPROVER_ROLES = frozenset({"dept_manager", "finance_approver"})

@dataclass(frozen=True)
class ExpenseRecord:
    expense_id: str
    tenant_id: str
    submitter_id: str
    status: str

def authorize_expense_approval(ctx: SecurityContext, expense: ExpenseRecord) -> None:
    # 1. 角色校验：必须具备审批角色
    if not (ctx.roles & APPROVER_ROLES):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="当前角色无权审批报销单")

    # 2. 租户隔离校验：禁止跨租户访问或审批单据
    if ctx.tenant_id != expense.tenant_id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="无权操作其他租户的报销单")

    # 3. 职责分离校验：即使拥有经理角色，也不能审批自己提交的报销单
    if ctx.user_id == expense.submitter_id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="提交人不能审批本人报销单")

    # 4. 状态校验：只有处于待审批状态的单据才允许继续流转
    if expense.status != "pending_approval":
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=f"当前单据状态不可审批: {expense.status}")
```

这四步检查把“能登录”“有角色”“是同一家公司”“不是自己批自己”“单据未完结”全部拆开判定。下游审批服务或 LangGraph 恢复节点必须在调用 `authorize_expense_approval(ctx, expense)` 通过后，才能修改数据库状态。出现误拒或疑似越权审计时，在安全日志里同时记下 `ctx.user_id`、`ctx.tenant_id`、`expense.expense_id` 和具体的拒绝原因（角色不符 / 跨租户 / 自批拦截），即可还原权限判定过程。

---

## SSE 流式接口的鉴权不能留后门

前端对接 AI 流式输出时，原生 `window.EventSource` 不支持自定义 `Authorization` 请求头。工程上常见的错误妥协有两个：一是干脆放开 `/chat/stream` 的鉴权；二是把 JWT 拼在 URL 参数 `/chat/stream?token=...` 里。把 Token 放进 URL 会让它明文留在 Nginx 访问日志、浏览器历史记录和代理网关日志里，造成凭据泄露。

更安全的做法只有两种：

1. **改用 `fetch` + `ReadableStream` 读取 SSE**：现代浏览器配合 `fetch` 可以直接发送 `Authorization: Bearer <token>` 请求头，与普通 REST 接口走完全一致的依赖校验。缺点是不能直接复用原生 `EventSource` 自带的断线重连，需要在前端请求封装里补上重连与 `Last-Event-ID` 头部。
2. **必须用原生 `EventSource` 时走 `HttpOnly` Cookie**：在 OIDC 登录回调时由后端种下 `HttpOnly; Secure; SameSite=Lax` 的会话 Cookie，服务端 `extract_token` 自动读取该 Cookie 并完成同样的 JWT 验签和 RBAC 检查。此时需要在后端加上 Origin 校验或 CSRF 防护，防止第三方网页借用浏览器自动携带 Cookie 的特性发起跨站流式请求。

---

## 权限测试用例清单与边界说明

上线前可以按下面这组用例做自动化权限回归测试（使用测试公钥签发构造 JWT，无需连真实企业 IdP）：

- **请求体伪造测试**：携带普通员工 JWT，但在 POST Body 中传入 `{"user_id": "manager-1", "role": "finance_approver"}`，请求审批接口，断言返回 `403`。
- **Token 声明边界测试**：分别传入过期 Token（`exp` 已过）、其他应用 Token（`aud="hr-portal"`）、伪造签发者 Token（`iss="https://evil.example"`），断言全部返回 `401`。
- **租户与自批拦截测试**：同租户经理审批他人单据返回 `200`；跨租户经理审批返回 `403`；经理审批自己提交的单据返回 `403`。
- **已终态单据防重测试**：对状态已变为 `approved` 或 `paid` 的单据再次调用 `authorize_expense_approval`，断言返回 `409 Conflict`。
- **SSE 入口对齐测试**：不带凭证或携带无效凭证请求 SSE 流式接口，断言在建流之前直接返回 `401`，不向模型发送任何请求。

关于排障日志还需要注意一条红线：在记录 401/403 安全审计日志时，可以记录 `user_id`、`tenant_id`、`endpoint` 和校验失败的具体原因（例如 `invalid_audience`、`tenant_mismatch`），但禁止把完整的 `Authorization` 请求头、原始 JWT 字符串或 `finops_session` Cookie 值打印进应用日志或异常堆栈，防止日志系统本身变成凭据泄露源。

此外需要留意无状态 JWT 的撤权窗口：如果员工刚在后台被撤掉审批角色或离职，其手中尚未过期的 JWT 在 `exp` 到期前依然能通过签名校验。对审批、打款等高敏操作，建议把角色列表或撤权版本号放进短期缓存（如 Redis 会话黑名单），在授权前再核对一次实时状态。

同时把 `access_token` 的有效期控制得足够短（例如 15 分钟），配合后端可控的 `refresh_token` 刷新机制，可以把权限变更后的最大生效延迟压缩在可接受范围内。
