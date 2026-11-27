---
title: 能跑通不等于线上可用：四类 AI 生产故障的排查与受控演练
type: tutorial
date: 2026-11-26
series: ai-app-engineering
chapter: 7.1
order: 21
summary: 剖析检索后过滤越权、撤权缓存失效、幂等键漂移与重试雪崩四类事故，并固化防回归测试。
draft: false
---

FinOps 报销平台在本地用单个测试账号跑通功能并不难，但进入多租户、权限动态变更、异步打款和外部网关限流的环境后，功能测试通过的代码依然可能出事故。这些故障平时很隐蔽，一旦触发就会造成越权泄漏、重复打款或整条链路不可用。

下面整理四类最危险的 AI 生产故障，给出每类的故障表现、排查第一跳、最小修复思路，以及怎么把它固化成一条防回归测试用例。

---

## 一、检索后过滤或缓存键漏租户导致的越权泄漏

**故障表现**：A 公司的员工问“高管差旅住宿标准”，系统把 B 公司的制度文档、甚至其他租户的报销摘要混进了回答或引用列表；另一种表现是明明本租户有权限看某份制度，系统却反复回答“未找到相关规定”。

**排查第一跳**：先查检索 Span 的输入过滤条件与召回日志，确认过滤是在向量检索**之前**（Pre-filtering）还是**之后**（Post-filtering）执行的；如果是缓存命中的响应，先核对实际生成的缓存键里是否包含 `tenant_id` 和权限角色。在 Post-filtering 模式下，向量库先把全库相似度最高的 top-k（比如前 5 条）捞出来再按租户过滤，如果前 5 条恰巧全是别家公司写法更贴近的文档，过滤完就变成空列表，而在代码漏判或异常分支里甚至可能把未过滤片段直接送进模型上下文。

**最小修复**：向量库查询强制下推 `tenant_id` 与部门可见性元数据条件（Pre-filtering）；响应缓存与 Embedding 缓存键全部显式拼接 `tenant_id`。

---

## 二、员工离职或角色降权后旧缓存未失效（撤权失效）

**故障表现**：财务专员调岗或离职后，管理员已经在权限系统里收回了审批与敏感报表查询权限，但在接下来几十分钟甚至几小时内，该账号拿着未过期的会话或提问同一句话，依然能看到受限制度原文或查出缓存结果。

**排查第一跳**：对照审计日志里的“撤权时间点”与请求日志里的命中状态。先看 JWT 验证有没有查服务端权限版本号（或 `jti` 黑名单），再看缓存命中日志是不是在权限变更之后仍然命中了旧 TTL 期间写入的结果。

**最小修复**：在用户权限记录里维护一个单调递增的 `auth_version`；服务端鉴权必须校验 token 里的版本与当前库内版本一致，同时把 `auth_version` 编进缓存键（或者在撤权事件触发时按前缀清理相关缓存）。

下面是一段把“租户隔离”和“撤权版本号”同时收进缓存键，并固定业务幂等键的教学示例：

```python
import hashlib
import json

def make_tenant_aware_cache_key(
    *,
    tenant_id: str,
    auth_version: int,
    policy_version: str,
    query: str,
) -> str:
    """缓存键强制绑定租户、权限版本与制度版本，防止越权与撤权失效（教学示例）。"""
    raw = f"{tenant_id}|auth_v{auth_version}|policy_{policy_version}|{query.strip()}"
    return f"qa:{hashlib.sha256(raw.encode('utf-8')).hexdigest()}"

def build_stable_payout_key(
    *,
    tenant_id: str,
    reimbursement_id: str,
    proposal_hash: str,
) -> str:
    """只基于稳定业务字段生成打款幂等键，禁止掺入时间戳或随机 UUID（教学示例）。"""
    # 同一次审批提案无论客户端或 Worker 重试多少次，得到的幂等键必须完全一致
    payload = {
        "tenant_id": tenant_id,
        "reimbursement_id": reimbursement_id,
        "proposal_hash": proposal_hash,
    }
    return hashlib.sha256(json.dumps(payload, sort_keys=True).encode("utf-8")).hexdigest()
```

把 `auth_version` 写进缓存键后，只要员工角色降权或离职导致服务端 `auth_version` 加 1，旧缓存自然全部失效，不需要去 Redis 里做全表扫描删键。`build_stable_payout_key` 则是为了防止接下来要说的第三类故障：下游支付网关只要收到相同的幂等键，就会保证同一笔钱只打一次。

---

## 三、打款与审批重试引起的“幂等键漂移”

**故障表现**：银行打款接口因为网络抖动超时，后台 Worker 自动重试了一次，结果同一个报销单给员工打了两笔钱；或者同一个审批链接点两次，生成了两笔独立的付款流水。

**排查第一跳**：在支付日志和数据库流水表里按 `reimbursement_id` 查出这两笔付款记录，直接对比它们发往支付网关的 `idempotency_key`（幂等键）。如果同一个报销单在两次重试里带出了两个不同的 `idempotency_key`，十有八九是生成幂等键的函数里混入了 `time.time()`、`datetime.now()` 或每次重试新生成的 `uuid.uuid4()`。

**最小修复**：幂等键必须在进入重试循环**之前**就确定下来，或者严格由 `tenant_id`、`reimbursement_id` 和冻结后的 `proposal_hash` 这类确定性字段计算得出。

---

## 四、上游 429 限流时多层代码叠加引发“重试雪崩”

**故障表现**：大模型网关只是短暂返回了几秒钟 `429 Too Many Requests`，整个报销系统的后台队列却瞬间积压瘫痪，外部账单暴增，恢复时间被拉长很多。

**排查第一跳**：拿着单个 `request_id` 去关联外发 HTTP 请求日志，数一下一次业务请求实际向大模型网关发出了多少次 POST 调用。常见的根因是“多层叠加重试”：底层 HTTP SDK 默认重试 3 次，外层 Agent 封装捕获异常后又重试 3 次，最外层的后台任务队列失败后再重试 5 次——1 个请求被放大成 `3 × 3 × 5 = 45` 次调用，直接把限流阈值彻底打死。

**最小修复**：关闭内层 SDK 和 Agent 循环的隐式重试，只在最外层统一保留一处带随机抖动（Jitter）的指数退避策略，并且优先遵守响应头里的 `Retry-After`，同时加上总重试预算上限。

下面是一段防重试雪崩的单层退避实现教学示例：

```python
import random
import time
from typing import Callable

class RateLimitExhaustedError(RuntimeError):
    """单层重试耗尽后抛出明确错误，禁止外层无限制继续重试。"""

def call_with_single_layer_backoff(
    invoke_once: Callable[[], dict],
    *,
    max_attempts: int = 3,
    base_delay: float = 0.5,
    sleep_fn: Callable[[float], None] = time.sleep,
) -> dict:
    """只在一处执行带抖动的退避重试，并支持注入 sleep_fn 做离线快测（教学示例）。"""
    for attempt in range(1, max_attempts + 1):
        try:
            return invoke_once()
        except TimeoutError:
            if attempt == max_attempts:
                raise RateLimitExhaustedError(f"单层重试已达上限 {max_attempts} 次")
            # 指数退避加随机抖动，防止大量失败请求在同一毫秒齐发重试
            jitter = random.uniform(0.0, 0.25)
            sleep_fn(base_delay * (2 ** (attempt - 1)) + jitter)
```

这里把 `sleep_fn` 作为参数留了出来，是因为测试防雪崩逻辑时不应该真的在流水线里等十几秒。遇到连续限流报错时，结合外层队列策略检查 `RateLimitExhaustedError` 是否直接进入死信队列或人工告警，而不是又触发队列层的重入循环。

---

## 把四类故障固化为防回归测试用例

修完线上或预发问题后，必须为每一类故障补上可离线运行的防回归断言，保证后续改动不会把漏洞重新打开。下面是一段覆盖缓存隔离、幂等键稳定性和重试次数的测试断言教学示例：

```python
def test_four_fault_regressions():
    """把四类故障的修复约束固化成确定性回归断言（教学示例）。"""
    # 1-2. 不同租户或撤权升级 auth_version 后，缓存键必须变化
    k1 = make_tenant_aware_cache_key(
        tenant_id="t_a", auth_version=1, policy_version="v2", query="住宿标准"
    )
    k2 = make_tenant_aware_cache_key(
        tenant_id="t_b", auth_version=1, policy_version="v2", query="住宿标准"
    )
    k3 = make_tenant_aware_cache_key(
        tenant_id="t_a", auth_version=2, policy_version="v2", query="住宿标准"
    )
    assert len({k1, k2, k3}) == 3

    # 3. 同一报销提案跨越多次重试，幂等键必须完全一致
    p1 = build_stable_payout_key(
        tenant_id="t_a", reimbursement_id="BX-9", proposal_hash="sha_abc"
    )
    p2 = build_stable_payout_key(
        tenant_id="t_a", reimbursement_id="BX-9", proposal_hash="sha_abc"
    )
    assert p1 == p2

    # 4. 连续超时时，总调用次数必须严格等于 max_attempts，不能级联放大
    calls = 0
    def always_timeout():
        nonlocal calls
        calls += 1
        raise TimeoutError("429/timeout")

    try:
        call_with_single_layer_backoff(always_timeout, max_attempts=3, sleep_fn=lambda _: None)
    except RateLimitExhaustedError:
        pass
    assert calls == 3
```

这类离线回归用例属于**受控演练**：成本低、跑得快、适合放进每次 PR 门禁，用来守住已经修好的安全与稳定性约束。但它也有明确边界——不能替代真实环境下的压力测试和混沌工程（Chaos Engineering）：离线 Mock 无法还原真实网络半开连接、数据库连接池耗尽或分布式缓存主从切换时的延迟毛刺。如果在预发或生产环境做混沌演练，必须先具备流量染色开关、明确的熔断阈值和一键止损回滚能力，只在受控小比例流量上验证。
