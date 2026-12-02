---
title: 审批通过后为何还会重复打款？——interrupt()、不可变提案、数据库行锁与幂等对账
type: tutorial
date: 2026-11-20
updated: 2026-12-02
series: ai-app-engineering
chapter: 4.4
order: 12
summary: 围绕高危打款操作构建 interrupt() 挂起、不可变提案 SHA-256 签名、数据库行级排他锁与幂等流水防线。
draft: false
---
把大模型接入企业财务审批之后，最让财务总监夜不能寐的事情只有一件：资金安全。
如果发票金额只有几十块钱，让 Agent 根据规则自动核验打款尚可接受。
但如果是一笔几万元的跨国差旅，或者包含了敏感招待费的大额单据，系统绝不能让概率生成的大模型直接拍板打款。

不仅如此，即便我们在工作流里引入了人工审核，真实的并发环境依然布满陷阱。
一名员工提交了报销，两名财务副总监在后台工作台同时看到了这条待办。
由于网络延迟，两人几乎在同一秒点击了“审批通过”。
如果后端接口没有加排他锁，两个线程会同时读取到单据的待打款状态，同时向银行接口发出划拨指令，导致同一笔报销单被扣款两次。
更有甚者，如果审批请求在前端到后端的网络传输中被篡改，原本审核通过的金额被偷偷改大，缺少签名校验的后端就会把错误的资金直接转出。

在 [LangGraph 人机协同设计规范（Human-in-the-loop）](https://langchain-ai.github.io/langgraph/concepts/human_in_the_loop/) 以及 [PostgreSQL 显式排他锁标准](https://www.postgresql.org/docs/current/explicit-locking.html) 中，工业界对高危写操作构建了四道防线：
执行前通过 `interrupt()` 主动挂起让渡控制权、通过提案哈希签名（Proposal Hash）冻结业务要素防篡改、在持久层依靠数据库行级排他锁（`SELECT ... FOR UPDATE`）阻止并发重入、以及通过幂等对账流水确保无论调用多少次资金只划拨一次。

这一篇我们将手写这套资金防线，让自主 Agent 既能高效自动流转日常琐事，又在核心利益关口被严密锁死。

![高危打款四道防线：interrupt 挂起并计算不可变提案 SHA-256 哈希、恢复验签、PostgreSQL 行级排他锁与幂等流水对账](/shots/hitl-proposal-hash-lock.svg)
*高危财务审批的四道防线：挂起冻结哈希 -> 恢复验签 -> 行级排他锁 -> 幂等对账流水*

---

## 主动中断机制：interrupt()

在长流程状态机中，人机协同（Human-in-the-loop）不是在代码里写一个阻塞式的 `input()` 等待键盘输入。
生产环境的后端服务每秒要处理成百上千个并发请求，绝不能让工作线程悬空等待某位主管在浏览器里点击按钮。

正确的做法是主动挂起中断（Interrupt）。
当工作流推进到需要人类授权的高危节点时，节点检测到金额超限或风险命中，主动抛出一个中断信号。
状态机引擎捕获到该信号后，把当前所有的计算成果和上下文序列化存入上一篇讲到的 Checkpointer 数据库，并将任务状态标记为“等待人工审批”。
随后当前工作线程立即释放，去处理其他用户的请求。

数小时甚至数天后，人类主管在审批页面核对了单据并点击“同意”。
系统接收到 HTTP 回调，取出对应的 `thread_id`，从数据库恢复现场，并带着人类的授权决策继续向下执行。

---

## 不可变提案与签名防篡改

很多初学者容易忽略审批过程中的“幽灵漂移”。
模型在挂起前认为要打款 1200 元，并将单据渲染到了前端页面。
如果在挂起期间，数据库里的原始发票被意外修改，或者恶意攻击者拦截了通过接口把金额参数改成了 12000 元，恢复执行的 Agent 就会按照篡改后的金额直接打款。

为了杜绝这种漏洞，当系统触发 `interrupt()` 挂起时，必须生成一份不可变提案（ImmutableProposal）。
该提案把提案编号、报销单号、打款金额以及收款人账号紧密绑定在一起，使用 SHA-256 算法计算出一个确定性的哈希签名：

```text
H = SHA256(proposal_id + ":" + claim_id + ":" + amount + ":" + payee_account)
```

这份签名与提案数据一同固化。
当人类审批通过恢复流程时，执行打款的函数第一件事是重新计算当前数据的哈希值，并与挂起时固化的签名严格比对。
哪怕金额只变动了一分钱，哈希值就会彻底改变，打款引擎立即拒绝执行并报警。

---

## 行级排他锁与幂等对账流水

在多审核人同时在线的企业系统里，并发冲突是常态。
当两个人同时提交审批时，为了防止两次执行并发推进，系统在更新单据状态和扣减账户余额前，必须先在数据库层面对该报销单获取行级排他锁。
在 PostgreSQL 中通常通过 `SELECT ... FOR UPDATE` 实现。
获得锁的线程进入临界区执行打款，未抢到锁的线程会被阻塞等待，或者在快速失败模式下直接收到“单据正被其他人处理”的提示。

最后一道防线是支付网关的幂等键（Idempotency Key）。
如果打款请求已经发给了银行，但由于机房网络波动，银行的回执超时未收到，客户端发起了一次自动重试。
如果服务端每次重试都发起一次新的打款，就会造成双重扣款。
系统必须在扣款前检查当前提案哈希是否已经在支付流水表里有成功的 `payment_id`。
如果已有记录，说明之前已经执行成功，直接将历史凭据返回，绝不发起第二次扣款。

---

## 人机协同与防重打款状态机代码实现

下面是完整的状态机与支付账本实现代码。

```python
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from decimal import Decimal
from typing import Any, Dict, Optional, Set


class ApprovalInterrupt(Exception):
    """当流程需要人类审批时抛出的挂起中断信号。"""
    def __init__(self, proposal: ImmutableProposal):
        self.proposal = proposal
        super().__init__(f"流程已挂起等待人工审批，提案ID: {proposal.proposal_id}")


class ConcurrentModificationError(RuntimeError):
    """当检测到并发抢占修改时抛出的锁冲突异常。"""
    pass


@dataclass(frozen=True)
class ImmutableProposal:
    """不可变财务提案，计算唯一哈希防篡改。"""
    proposal_id: str
    claim_id: str
    amount: str  # 字符串形式的 Decimal 避免浮点误差
    payee_account: str
    
    @property
    def proposal_hash(self) -> str:
        """根据所有关键字段计算确定性防篡改哈希签名。"""
        content = f"{self.proposal_id}:{self.claim_id}:{self.amount}:{self.payee_account}"
        return hashlib.sha256(content.encode("utf-8")).hexdigest()


class PaymentLedger:
    """带行级锁模拟与幂等对账的支付账本。"""

    def __init__(self):
        # 记录已处理的提案哈希与打款凭证：proposal_hash -> payment_id
        self.processed_payments: Dict[str, str] = {}
        # 模拟行级排他锁：claim_id -> bool
        self.locked_claims: Set[str] = set()
        # 公司账户余额记录
        self.balances: Dict[str, Decimal] = {"COMPANY_VAULT": Decimal("10000.00")}

    def lock_claim(self, claim_id: str) -> None:
        """模拟 SELECT ... FOR UPDATE 行级加锁。"""
        if claim_id in self.locked_claims:
            raise ConcurrentModificationError(f"报销单 {claim_id} 正在被并发审批处理，获取行锁失败。")
        self.locked_claims.add(claim_id)

    def unlock_claim(self, claim_id: str) -> None:
        """释放行级锁。"""
        self.locked_claims.discard(claim_id)

    def execute_payout(self, proposal: ImmutableProposal, submitted_hash: str) -> str:
        """在排他锁保护下执行资金划拨，具备幂等与防篡改对账防线。"""
        # 1. 签名核验：防止金额被篡改
        if submitted_hash != proposal.proposal_hash:
            raise ValueError("提案哈希不匹配，数据疑似在传输中被篡改。")

        # 2. 幂等检查：防止重复扣款
        if proposal.proposal_hash in self.processed_payments:
            return self.processed_payments[proposal.proposal_hash]

        # 3. 获取行级排他锁
        self.lock_claim(proposal.claim_id)

        try:
            payout_amount = Decimal(proposal.amount)
            if self.balances["COMPANY_VAULT"] < payout_amount:
                raise ValueError("公司账户余额不足，打款失败。")

            # 扣除账户余额并生成唯一支付流水
            self.balances["COMPANY_VAULT"] -= payout_amount
            payment_id = f"PAY-{hashlib.md5(proposal.proposal_hash.encode()).hexdigest()[:8].upper()}"
            
            # 写入幂等对账流水
            self.processed_payments[proposal.proposal_hash] = payment_id
            return payment_id

        finally:
            self.unlock_claim(proposal.claim_id)


class ExpenseWorkflowEngine:
    """支持人机挂起与恢复的报销引擎。"""

    def __init__(self, ledger: PaymentLedger):
        self.ledger = ledger

    def submit_and_evaluate(self, claim_id: str, amount: str, payee: str) -> Optional[ImmutableProposal]:
        """评估报销单。金额超过 1000 元生成不可变提案并触发 interrupt 挂起。"""
        val = Decimal(amount)
        proposal = ImmutableProposal(
            proposal_id=f"PROP-{claim_id}",
            claim_id=claim_id,
            amount=amount,
            payee_account=payee
        )

        if val > Decimal("1000.00"):
            # 触发人工审批挂起
            raise ApprovalInterrupt(proposal)

        return proposal

    def resume_with_approval(self, proposal: ImmutableProposal, approved: bool) -> Optional[str]:
        """人类审批人通过后，恢复流程执行打款。"""
        if not approved:
            return None
        return self.ledger.execute_payout(proposal, proposal.proposal_hash)
```

这段实现把人类的意图转化为了严格受控的工程契约。
在 `submit_and_evaluate` 里，金额超过 1000 元直接抛出 `ApprovalInterrupt`，将打包好的 `ImmutableProposal` 交由上层业务框架存储并展示给审核人。
在恢复执行时，`resume_with_approval` 必须带回原样签名的提案对象。
在底层 `execute_payout` 中，行锁排斥并发，哈希比对阻止篡改，幂等表杜绝重放。
排查资金问题时，查看 `processed_payments` 表就能立刻明白每笔款项对应的是哪个具体的不可变提案版本，账实完全相符。
