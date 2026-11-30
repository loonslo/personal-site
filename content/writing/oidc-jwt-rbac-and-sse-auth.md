---
title: 登录成功为什么不代表可以审批？——OIDC/OAuth2、JWT 验签与服务端 RBAC 鉴权
type: tutorial
date: 2026-11-22
updated: 2026-11-30
series: ai-app-engineering
chapter: 5.2
order: 14
summary: 打通 OIDC/OAuth2 登录、JWT 验签与服务端 RBAC 鉴权依赖，在服务端彻底拦截越权审批与提示词伪造。
draft: false
---
很多刚从前端或者算法转向全栈 AI 开发的工程师，在实现用户鉴权时容易养成一个极其危险的习惯：
前端页面判断当前用户是普通员工，于是把“审批通过”和“确认打款”的按钮用 CSS 隐藏起来。
只有当检测到管理员登录时，才把操作按钮显示在界面上。

这种“前端防君子不防小人”的假鉴权，在自动化脚本和抓包工具面前脆弱得不堪一击。
一名熟悉网络协议的普通员工，只需要在浏览器开发者工具里复制一条审批接口的 cURL 请求，把参数里的报销单号换成自己的，直接向服务端 POST 发包。
如果后端服务只看用户有没有登录，没有对请求令牌的签名和操作权限进行服务端校验，接口就会大门敞开，把属于财务总监的特权直接借给普通员工。

在 [IETF RFC 7519 定义的 JSON Web Token (JWT) 规范](https://datatracker.ietf.org/doc/html/rfc7519) 以及 [OpenID Connect (OIDC) 企业级认证标准](https://openid.net/specs/openid-connect-core-1_0.html) 中，认证（Authentication）与授权（Authorization）是两个截然不同的安全维度。
用户登录成功只能证明“你是谁”，绝不代表“你可以做什么”。
真正的生产级 AI 平台，必须在网关和服务端入口层对请求头携带的凭证执行密码学验签，并基于基于角色访问控制（RBAC）模型完成细粒度拦截。

---

## 认证（AuthN）与授权（AuthZ）的物理隔离

认证（AuthN，Authentication）解决的是身份确认问题。
员工通过公司统一的单点登录系统（SSO）输入账号密码并完成二次验证，Identity Provider（IdP）签发一个带有数字签名的 JWT 凭据。
这个凭据用来向后台证明：当前发起请求的人确实是工号为 8848 的张三。

授权（AuthZ，Authorization）解决的是行为边界问题。
即便确认了你是张三，张三只是销售部的一名普通销售。
当张三调用 `/api/claims/payout` 接口试图给自己的报销单划拨资金时，服务端必须核对张三名下的权限列表（Permissions）。
如果权限清单里没有 `payout:execute`，系统必须毫不客气地返回 HTTP 403 Forbidden。

把授权逻辑从前端搬到服务端的每一个核心接口，是企业系统不发生灾难性越权的绝对红线。

---

## JWT 凭证的密码学验签细节

JWT 字符串由三部分组成：头部（Header）、载荷（Payload）以及签名（Signature）。
头部声明了签名算法（如 HMAC-SHA256），载荷记录了用户编号、租户标识、角色以及过期时间。
签名是由前两部分与服务端绝密密钥（Secret Key）共同计算出来的哈希摘要。

在服务端验证 JWT 时，绝对不能只拿 Base64 解码 Payload 就直接读取里面的 `role` 字段。
攻击者可以轻易把 Payload 里的 `role="employee"` 改成 `role="finance_vp"` 并重新 Base64 编码。
服务端必须用相同的密钥重新计算签名，并与 Token 尾部的签名进行常量时间比对（Constant-time comparison），防止计时攻击。
只要签名有一位对不上，说明内容遭到了中间人篡改，必须立刻拒绝。

除了签名比对，服务端还必须逐项检查声明（Claims）：
`iss`（Issuer）：核验签发方是否为公司受信任的 SSO 域名，防止攻击者拿其他系统的合法 Token 跨系统混淆。
`aud`（Audience）：核验受众标识是否明确指向本 AI 服务。
`exp`（Expiration Time）：核验当前时间是否已经超过过期时间戳，拒绝过期令牌重放。

---

## 原生 JWT 验签与 RBAC 拦截器实现

下面是完整的 JWT 签发、强验签以及基于角色权限对应表（RBAC）拦截器的纯 Python 实现。

```python
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import time
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Set


class AuthenticationError(Exception):
    """身份认证失败，对应 HTTP 401 Unauthorized。"""
    pass


class AuthorizationError(Exception):
    """权限不足拒绝访问，对应 HTTP 403 Forbidden。"""
    pass


def b64_url_encode(data: bytes) -> str:
    """Base64 URL 安全编码，剔除尾部填充等号。"""
    return base64.urlsafe_b64encode(data).decode("utf-8").rstrip("=")


def b64_url_decode(data: str) -> bytes:
    """Base64 URL 安全解码，补齐等号。"""
    rem = len(data) % 4
    if rem > 0:
        data += "=" * (4 - rem)
    return base64.urlsafe_b64decode(data.encode("utf-8"))


@dataclass(frozen=True)
class AuthenticatedUser:
    """经过服务端强签名校验的用户会话实体。"""
    user_id: str
    tenant_id: str
    role: str
    permissions: Set[str]


class JWTAuthManager:
    """JWT 签发与强校验管理器。"""

    def __init__(self, secret_key: str, expected_issuer: str, expected_audience: str):
        self.secret_key = secret_key
        self.expected_issuer = expected_issuer
        self.expected_audience = expected_audience

    def create_token(self, payload: Dict[str, Any], expires_in_seconds: int = 3600) -> str:
        """签发符合规范的 JWT Token。"""
        header = {"alg": "HS256", "typ": "JWT"}
        claims = dict(payload)
        now = int(time.time())
        claims.setdefault("iss", self.expected_issuer)
        claims.setdefault("aud", self.expected_audience)
        claims.setdefault("iat", now)
        claims.setdefault("exp", now + expires_in_seconds)

        header_b64 = b64_url_encode(json.dumps(header, separators=(",", ":")).encode("utf-8"))
        payload_b64 = b64_url_encode(json.dumps(claims, separators=(",", ":")).encode("utf-8"))
        signing_input = f"{header_b64}.{payload_b64}"

        signature = hmac.new(
            self.secret_key.encode("utf-8"),
            signing_input.encode("utf-8"),
            hashlib.sha256
        ).digest()
        sig_b64 = b64_url_encode(signature)

        return f"{signing_input}.{sig_b64}"

    def verify_token(self, token: str) -> Dict[str, Any]:
        """完整核验 JWT 签名、iss、aud 与过期时间 exp。"""
        parts = token.strip().split(".")
        if len(parts) != 3:
            raise AuthenticationError("JWT 结构非法，必须包含三段由点号分隔的 Base64 字符串。")

        header_b64, payload_b64, sig_b64 = parts
        signing_input = f"{header_b64}.{payload_b64}"

        # 1. 签名核验
        expected_sig = hmac.new(
            self.secret_key.encode("utf-8"),
            signing_input.encode("utf-8"),
            hashlib.sha256
        ).digest()
        actual_sig = b64_url_decode(sig_b64)

        if not hmac.compare_digest(expected_sig, actual_sig):
            raise AuthenticationError("JWT 签名比对失败，内容疑似被伪造或篡改。")

        # 2. 解码 Payload
        try:
            payload = json.loads(b64_url_decode(payload_b64).decode("utf-8"))
        except Exception:
            raise AuthenticationError("JWT Payload 反序列化失败。")

        # 3. 校验发行者 iss 与受众 aud
        if payload.get("iss") != self.expected_issuer:
            raise AuthenticationError(f"无效的签发者: {payload.get('iss')}")
        if payload.get("aud") != self.expected_audience:
            raise AuthenticationError(f"无效的受众标识: {payload.get('aud')}")

        # 4. 校验过期时间 exp
        now = int(time.time())
        exp = payload.get("exp", 0)
        if now > exp:
            raise AuthenticationError("Token 已过期，请重新登录。")

        return payload


# 企业 RBAC 角色权限对应表
ROLE_PERMISSIONS: Dict[str, Set[str]] = {
    "employee": {"claim:create", "claim:read_own"},
    "finance_auditor": {"claim:read_all", "claim:audit"},
    "finance_vp": {"claim:read_all", "claim:audit", "payout:execute"}
}


class RBACGuard:
    """服务端基于角色与权限的依赖注入拦截器。"""

    def __init__(self, auth_manager: JWTAuthManager):
        self.auth_manager = auth_manager

    def authenticate_header(self, authorization_header: str) -> AuthenticatedUser:
        """从 Authorization: Bearer <token> 解析验证用户上下文。"""
        if not authorization_header or not authorization_header.startswith("Bearer "):
            raise AuthenticationError("缺少 Bearer Token 请求头。")

        token = authorization_header.replace("Bearer ", "").strip()
        payload = self.auth_manager.verify_token(token)

        role = payload.get("role", "employee")
        user = AuthenticatedUser(
            user_id=payload.get("sub", ""),
            tenant_id=payload.get("tenant_id", "default"),
            role=role,
            permissions=ROLE_PERMISSIONS.get(role, set())
        )
        return user

    def require_permission(self, user: AuthenticatedUser, required_perm: str) -> None:
        """强制校验用户是否持有指定细粒度权限。"""
        if required_perm not in user.permissions:
            raise AuthorizationError(
                f"权限不足: 当前角色 '{user.role}' 缺少所需权限 '{required_perm}'，禁止访问。"
            )
```

这段实现把权限防线稳稳立在服务端。
在 `authenticate_header` 中，任何伪造的签名或者过期 Token 都会被立即识别并拦截在业务逻辑之外。
在 `require_permission` 中，接口按原子级权限进行核对，不论前端如何伪造请求，没有 `payout:execute` 的请求绝无可能触碰打款逻辑。
下游的路由方法只需要在进入业务前挂上这行校验，即可高枕无忧。
排查接口 403 异常时，对比抛出的错误信息与 `ROLE_PERMISSIONS` 字典，几秒内就能查明用户缺少哪一项具体权限。
