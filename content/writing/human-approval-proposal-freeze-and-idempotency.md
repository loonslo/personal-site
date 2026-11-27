---
title: 审批通过后为何还会重复打款？——interrupt()、提案冻结与幂等对账
type: tutorial
date: 2026-11-18
series: ai-app-engineering
chapter: 3.3
order: 13
summary: 通过提案哈希冻结与 interrupt() 暂停、RBAC 一次性审批令牌及业务幂等键对账防止重复打款。
draft: false
---

在企业报销平台里，前面的步骤即使都由 Agent 自动核验完了，一旦进入“向员工银行卡打款”这一步，也绝不能让大模型直接调用打款函数。资金划转属于不可逆的外部写操作，必须经过人工审批（Human-in-the-Loop）确认。

但不少系统加上了审批弹窗，线上还是会遇到两类事故：一类是审批页上显示的是 480 元，但恢复执行时底层状态被别的请求改成了 4800 元；另一类是主管网络卡顿连点了两次“同意”，或者服务端调用银行网关遇到超时后自动重试，结果同一笔报销单被银行扣款两次。

要堵住这些漏洞，必须把整条链路拆成三道防线：模型只生成冻结哈希的“打款提案”并用 `interrupt()` 暂停、独立审批接口做服务端鉴权与一次性令牌消费、恢复执行时带业务幂等键并维护状态机对账。

---

## 第一步：计算提案哈希并用 `interrupt()` 暂停

Agent 核验完票据和政策后，不能直接转账，而是先把关键付款要素（租户、报销单号、收款账号、币种、金额、版本号）组装成一份只读提案，并计算 SHA-256 哈希。先看提案哈希的计算方式：

```python
import hashlib
import json
from decimal import Decimal
from typing import TypedDict

class PayoutState(TypedDict):
    tenant_id: str
    claim_id: str
    payee_account: str
    currency: str
    amount: str
    proposal_version: int
    proposal_hash: str
    approval_token_id: str
    payout_status: str

def compute_proposal_hash(state: PayoutState) -> str:
    """对冻结的打款要素计算规范化 SHA-256 哈希，防止审批前后参数漂移。"""
    canonical_payload = {
        "tenant_id": state["tenant_id"],
        "claim_id": state["claim_id"],
        "payee_account": state["payee_account"],
        "currency": state["currency"],
        # 金额统一转为固定两位小数字符串，避免 "480" 和 "480.00" 算出不同哈希
        "amount": f"{Decimal(state['amount']):.2f}",
        "proposal_version": state["proposal_version"],
    }
    encoded = json.dumps(canonical_payload, sort_keys=True, ensure_ascii=False).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()
```

接着在 LangGraph 节点里调用 `interrupt()`，把带着 `proposal_hash` 和一次性令牌编号的提案挂起，等待外部审批唤醒后再做一次哈希比对：

```python
from langgraph.types import interrupt

def request_payout_approval(state: PayoutState) -> dict:
    """冻结提案内容并暂停等待人工复核，恢复时再次核对哈希（教学示例）。"""
    frozen_hash = compute_proposal_hash(state)
    # 教学示例：实际应由服务端生成密码学随机 token 并落入审批表
    token_id = f"tok_{state['claim_id']}_v{state['proposal_version']}"

    # interrupt 会保存检查点并把提案参数暴露给调用方，直到外部 Command(resume=...) 唤醒
    decision = interrupt({
        "action": "approve_payout",
        "claim_id": state["claim_id"],
        "amount": state["amount"],
        "currency": state["currency"],
        "payee_account": state["payee_account"],
        "proposal_hash": frozen_hash,
        "approval_token_id": token_id,
    })

    if not decision.get("approved"):
        return {"proposal_hash": frozen_hash, "payout_status": "REJECTED"}
    # 恢复执行时必须核对回传的哈希与当前状态重算出的哈希是否一致
    if decision.get("proposal_hash") != frozen_hash:
        raise ValueError("打款提案哈希不匹配，疑似审批期间数据被篡改")

    return {
        "proposal_hash": frozen_hash,
        "approval_token_id": token_id,
        "payout_status": "APPROVED_PENDING_EXECUTION",
    }
```

这里有两个关键保护。第一，金额用 `Decimal` 格式化成固定两位小数再做 `sort_keys=True` 序列化，避免因为字符串格式差异误报篡改。第二，当审批人点完“同意”恢复图执行时，节点会从 `interrupt()` 处重新执行并核对 `decision["proposal_hash"] == frozen_hash`。如果等待审批期间报销单被修改过金额，哈希校验会直接拦截打款，排查时比对审批记录里的 `proposal_hash` 和当前订单计算值就能立刻定位漂移源头。

---

## 第二步：服务端 RBAC 鉴权与一次性令牌消费

审批弹窗绝对不能只靠前端传一个 `{"approved": true, "role": "manager"}` 就放行，否则普通员工绕过界面直接发 HTTP 请求就能给自己批款。独立的审批接口必须在服务端校验当前登录态的身份、所属租户与审批角色，同时用数据库条件更新原子消费一次性审批令牌：

```python
from datetime import datetime, timezone

class ApprovalConflictError(Exception):
    """审批令牌已被消费或状态已变更。"""

def approve_payout_request(
    *,
    principal_tenant_id: str,
    principal_roles: set[str],
    claim_tenant_id: str,
    token_id: str,
    submitted_hash: str,
    token_store: dict[str, dict],
) -> dict:
    """服务端校验角色与租户边界，并原子消费一次性审批令牌（教学示例）。"""
    # 1. 严格校验租户归属与服务端 RBAC 权限，绝不信任请求体里的角色字段
    if principal_tenant_id != claim_tenant_id:
        raise PermissionError("跨租户越权审批被拒绝")
    if "finance:approve" not in principal_roles:
        raise PermissionError("当前账号缺少 finance:approve 审批权限")

    # 2. 模拟数据库原子条件更新：
    # 生产 SQL 应为 UPDATE approval_tokens SET consumed_at = NOW()
    # WHERE token_id = :id AND tenant_id = :tid AND proposal_hash = :h AND consumed_at IS NULL
    record = token_store.get(token_id)
    if not record or record["proposal_hash"] != submitted_hash:
        raise ApprovalConflictError("审批令牌无效或提案哈希不匹配")
    if record["consumed_at"] is not None:
        # 主管双击或并发重试时，第二次请求直接拦截并返回冲突，不再唤醒 LangGraph
        raise ApprovalConflictError("该审批已处理，请勿重复提交")

    record["consumed_at"] = datetime.now(timezone.utc).isoformat()
    return {"approved": True, "proposal_hash": submitted_hash, "token_id": token_id}
```

这里把防重点击做在了数据库原子更新这一层，而不是靠前端把按钮置灰。前端置灰只能防误触，防不住弱网重试或并发请求；服务端要求 `consumed_at IS NULL` 才能更新成功，即便主管一秒内发出两个完全相同的审批请求，也只有一个能拿到放行资格去调用 `Command(resume=...)` 唤醒工作流，另一个会直接收到 409 冲突提示。

---

## 第三步：幂等键与银行打款对账状态机

即使工作流只被唤醒了一次，真正调外部银行网关时依然可能出事：请求发出去以后，银行其实已经扣款成功，但回包在半路上触发了 `ReadTimeout`。如果这时候按普通 HTTP 错误直接重发一次不带标记的转账请求，就会变成实打实的重复打款；如果直接把单据标成失败，账面和银行流水就会对不上。

正确的做法是在调用银行网关前先生成确定性的业务幂等键（`idempotency_key`），并把本地状态机推进到 `PENDING`，再根据网关响应结果精确分流到明确结果态或待对账态：

```python
import httpx

def execute_bank_payout(
    client: httpx.Client, *, tenant_id: str, claim_id: str,
    proposal_hash: str, payee_account: str, amount: str, gateway_url: str,
) -> dict[str, str]:
    """携带幂等键执行模拟银行打款，并输出对账状态机流转结果（教学示例）。"""
    # 幂等键绑定租户、单号与提案哈希前缀：同一份冻结提案重试时键不变，改价重审才会换键
    idempotency_key = f"{tenant_id}:{claim_id}:{proposal_hash[:16]}"
    # 调用外部网关前，业务库应先落盘状态为 PENDING 并记录 idempotency_key
    try:
        resp = client.post(
            gateway_url,
            headers={"Idempotency-Key": idempotency_key},
            json={"payee_account": payee_account, "amount": amount},
            timeout=5.0,
        )
    except httpx.TimeoutException:
        # 超时属于“结果未知”：银行可能已经执行成功，严禁盲目重试，必须进入对账
        return {"status": "RECONCILE_REQUIRED", "idempotency_key": idempotency_key}

    if resp.status_code == 200:
        return {"status": "SUCCEEDED", "idempotency_key": idempotency_key}
    if resp.status_code in (429, 503):
        # 明确被限流或服务暂不可用，确认未落账，允许带同一 idempotency_key 退避重试
        return {"status": "FAILED_RETRYABLE", "idempotency_key": idempotency_key}
    if resp.status_code >= 500:
        # 如 502/504 无法确认上游是否已处理，保守归入待对账
        return {"status": "RECONCILE_REQUIRED", "idempotency_key": idempotency_key}
    # 400/422 等明确业务拒付不可重试，需人工核正账户或金额
    return {"status": "FAILED_NON_RETRYABLE", "idempotency_key": idempotency_key, "code": str(resp.status_code)}
```

这组状态流转最核心的区别在于把 `TimeoutException` 和 502/504 单独拆成 `RECONCILE_REQUIRED`，而不是和 429 一样丢进自动重试队列。对下游对账任务来说，只要定时扫描所有处于 `RECONCILE_REQUIRED` 的记录，拿对应的 `idempotency_key` 去银行查单接口确认最终交易状态，就能安全地把状态收口为 `SUCCEEDED` 或终止为失败。日常排查财务对账差异时，直接在数据库按 `idempotency_key` 关联本地流水和银行网关日志即可。

---

## 离线验证思路与使用边界

整套打款防重放链路可以用离线单元测试加 `httpx.MockTransport` 完整验证，不需要连接真实银行通道：

- **防篡改断言**：`interrupt()` 暂停后，在构造 `Command(resume=...)` 时故意修改 `amount` 或传入旧的 `proposal_hash`，断言节点抛出校验异常且银行网关 Mock 收到 0 次请求。
- **防重点击断言**：用同一个 `token_id` 连续调用两次 `approve_payout_request`，断言第一次成功并返回 `approved=True`，第二次抛出 `ApprovalConflictError`。
- **超时对账断言**：用 `MockTransport` 注入 `httpx.ReadTimeout`，断言 `execute_bank_payout` 返回 `status="RECONCILE_REQUIRED"` 且请求头中携带了预期的 `Idempotency-Key`；再分别注入 200、429 和 400，验证状态分别流转为 `SUCCEEDED`、`FAILED_RETRYABLE` 和 `FAILED_NON_RETRYABLE`。

需要说明的是，请求头里的 `Idempotency-Key` 能够防止重复扣款，前提是下游银行或支付网关服务端本身实现了幂等键去重表。如果对接的老旧外部接口不支持幂等键，那么哪怕在 `FAILED_RETRYABLE` 状态下重试前，也必须先调用对方提供的交易状态查询接口确认没有入账记录。
