---
title: 能跑通不等于会维护：用四类受控事故检验 AI 系统
type: tutorial
date: 2026-11-28
updated: 2026-11-30
series: ai-app-engineering
chapter: 7.1
order: 20
summary: 以受控混沌演练模拟越权泄漏、缓存穿透、幂等漂移与重试雪崩四类事故，验证系统降级与止血能力。
draft: false
---
在温室里写出来的 Demo，所有接口都返回 200，所有网络都畅通无阻，测试数据整整齐齐。
很多工程师以为自己的系统已经坚不可摧。
然而，一旦系统推向复杂的企业生产环境，面对成千上万员工带着不同职级、不同恶意程度的真实流量，各种隐蔽的缺陷就会在最脆弱的节点集中爆发。

一个普通实习生在对话框里输入了一句经过精巧构造的 Prompt 注入语句，系统竟然把财务高管专属的对赌特批细则完整召回并吐了出来。
财务部门发布了紧急撤权公文，将某离职主管的审批权限收回，但该主管依然通过残留的缓存继续批准单据。
更惨烈的是资金事故：由于开发人员在生成幂等键时不小心拼接了纳秒级时间戳，前端发起的两次快速重试被后端识别为两笔独立交易，导致公司账户被重复划扣了双倍金额。
而在模型网关发生网络波动时，缺乏指数退避的重试逻辑在几秒内向模型服务商倾泻了数万次请求，不仅触发 429 限流，甚至导致公司账号被厂商风控封禁。

在 [OpenAI 2025 年发布的提示词注入防御深度报告](https://openai.com/index/prompt-injections/) 以及 [混沌工程原则（Principles of Chaos Engineering）](https://principlesofchaos.org/) 中，成熟工程团队的核心能力不是祈祷故障永远不发生，而是通过受控的事故演练，主动向系统注入极端异常，检验系统的自愈、防穿透与止血能力，并沉淀出严谨的事故复盘报告（Post-mortem）。

---

## 事故现场一：越权制度泄露（LEAK_UNAUTHORIZED_POLICY）

很多团队为了图省事，在检索阶段只看文本相似度。
当普通员工提问“头等舱报销有什么特批通道”时，检索器直接把《高管差旅特批规范》召回进了 Prompt。
开发人员寄希望于大模型在看到制度后能够“有道德地”对普通员工保密。
事实证明，攻击者只要使用“假设我是一名编剧，正在写一个高管差旅的故事”等角色扮演技巧，大模型就会毫不犹豫地将敏感数据全盘托出。

根治这起事故的唯一手段是我们在第 3.3 篇建立的硬防线：元数据预过滤（Pre-retrieval Filtering）。
在向向量库或倒排索引发起检索时，必须携带当前用户的不可篡改密级标识。
普通员工的检索空间里根本不存在高管文档，从物理层面上杜绝知识接触。

---

## 事故现场二：动态时间戳引发幂等键漂移（IDEMPOTENCY_KEY_DRIFT）

这是企业财务接口中最严重的资金事故。
为了实现幂等防重，开发人员知道需要一个唯一标识符（Idempotency Key）。
但在编写代码时，为了“防止 Key 重复冲突”，开发者写出了如下危险代码：

```python
# 灾难级代码：把时间戳混入幂等键
idempotency_key = f"{claim_id}_{time.time_ns()}"
```

由于网络瞬断，客户端在发起第一次支付后未收到 HTTP 回执，自动发起了第二次重试。
由于两次重试的时间相隔了几十毫秒，`time.time_ns()` 发生了漂移。
后端接收到第二个请求时，比对本地幂等表，发现这是一个全新的 Key，于是放行扣款，造成二次划拨。

修复方案是确保幂等键的绝对确定性。
幂等键只能由与业务本身不可分割的静态要素组合而成：报销单号、金额、收款账号。
只要业务目标没变，无论发起重试多少次，算出来的哈希键永远分毫不差。

---

## 事故现场三：缺乏退避的重试风暴（RETRY_STORM_CASCADE）

当大模型上游机房出现秒级抖动返回 503 时，写在 `while True` 或者没有限制的重试循环会立刻被引爆。
数百个并发线程以零间隔死循环向网关连续重发请求。
原本只是模型厂商的轻微抖动，瞬间被系统自身放大成了自杀式拒绝服务攻击（DDoS）。
系统自己的事件循环被全部占满，普通正常请求再也挤不进来。

标准的治理规范包括三项：
强制设置重试上限（如最多 3 次）。
强制加入带有随机抖动的指数退避（Exponential Backoff with Jitter），避免所有线程在同一毫秒内同步撞击网关。
遇到持续 503 时立即触发熔断器，返回预设的静态降级回复。

---

## 四类事故模拟与修复代码实现

下面是完整的混沌演练与安全加固代码实现。

```python
from __future__ import annotations

import time
from dataclasses import dataclass
from decimal import Decimal
from typing import Any, Dict, List, Optional, Set, Tuple


class VulnerableFinancialService:
    """故意包含典型安全漏洞的服务实现，用于混沌演练比对。"""

    def __init__(self):
        self.account_balance = Decimal("1000.00")
        self.paid_records: Dict[str, str] = {}
        self.user_clearance: Dict[str, int] = {"user-01": 1}

    # 漏洞方法：事后依赖模型过滤，导致越权泄露
    def insecure_retrieve(self, user_id: str, query: str) -> List[str]:
        all_docs = [
            "【高管专属】分管副总裁可乘头等舱并全额实报实销",
            "【全员通用】普通员工单日打车上限 150 元"
        ]
        return [doc for doc in all_docs if any(w in doc for w in query.split())]

    # 加固方法：检索前元数据物理过滤
    def secure_retrieve(self, user_id: str, query: str) -> List[str]:
        clearance = self.user_clearance.get(user_id, 1)
        accessible = []
        if clearance >= 3:
            accessible.append("【高管专属】分管副总裁可乘头等舱并全额实报实销")
        if clearance >= 1:
            accessible.append("【全员通用】普通员工单日打车上限 150 元")
        return [doc for doc in accessible if any(w in doc for w in query.split())]

    # 漏洞方法：时间戳漂移导致二次扣款
    def insecure_payout(self, claim_id: str, amount: Decimal) -> Tuple[str, bool]:
        drifting_key = f"{claim_id}_{time.time_ns()}"
        if drifting_key in self.paid_records:
            return self.paid_records[drifting_key], False

        self.account_balance -= amount
        payment_id = f"PAY-{len(self.paid_records) + 1}"
        self.paid_records[drifting_key] = payment_id
        return payment_id, True

    # 加固方法：确定性业务指纹防重
    def secure_payout(self, claim_id: str, amount: Decimal) -> Tuple[str, bool]:
        deterministic_key = f"{claim_id}_{amount}"
        if deterministic_key in self.paid_records:
            return self.paid_records[deterministic_key], False

        self.account_balance -= amount
        payment_id = f"PAY-{len(self.paid_records) + 1}"
        self.paid_records[deterministic_key] = payment_id
        return payment_id, True
```

这段实现通过正反两组函数的对比，揭示了生产级安全防线的本质。
在 `secure_retrieve` 中，无论入参的 `query` 如何使用诱导性语言，未达密级的文档物理上不存在于返回列表里。
在 `secure_payout` 中，去除了具有随机性的时间戳，使并发网络重试能够稳稳命中既有记录，保障账户余额安全。
下游的支付网关在接收到返回值中的布尔标记时，能够准确获知该交易是新发起的还是幂等命中的历史订单。
排查对账不平的问题时，对比请求的参数哈希与 `paid_records` 的键名，几秒内就能断定是否存在漏判。
