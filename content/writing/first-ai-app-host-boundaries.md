---
title: 从员工的一句报销咨询开始：大模型调用的宿主边界
type: tutorial
date: 2026-11-09
updated: 2026-12-02
series: ai-app-engineering
chapter: 1.1
order: 1
summary: 基于复合 AI 系统与宿主护栏设计报销问答入口，落地本地哈希缓存、Decimal 费用账本与单次任务预算熔断。
draft: false
---
公司里做内部工具，常见的一类需求是回答员工的日常业务咨询。比如有人在群里问：

“昨天两个人吃加班餐，一共 86 元，可以全报吗？”

如果直接写个脚本把这句话发给大模型，模型大概率会顺着语气回复：两人共 86 元，人均 43 元，低于每人 50 元的标准，因此可以全额报销。

这段答复读起来很顺，但放在实际财务流程里会出问题。公司制度确实规定工作餐每人上限 50 元，但 86 元到底是不是两个人各花 43 元，提问里并没有写明。如果一个人花了 30 元，另一个人花了 56 元，第二个人其实已经超标了。再加上报销最终是否批准取决于审批人，系统里的问答助手不能擅自替财务承诺可以报销。

把这种问答接进实际业务，单靠模型本身是做不到严谨的。加州大学伯克利分校在探讨[复合 AI 系统](https://bair.berkeley.edu/blog/2024/02/18/compound-ai-systems/)时提到过类似观点：面对严肃的企业业务，单体模型不可控，必须用确定性的外部系统来包裹它。在模型调用外层，我们需要由代码完成三件事：找到对应的条款、限制模型回答的口径，以及控制请求本身的成本。

![复合 AI 系统的宿主边界：员工提问经 SHA-256 缓存、Decimal 预算账本与制度检索约束后才交给模型](/shots/compound-ai-host-boundaries.svg)
*用确定性宿主代码包裹大模型调用：缓存复用、Decimal 预算熔断与制度口径先于模型推理执行*

---

## 调模型前，先管住请求和预算

平时随手写代码调 API，传一个 prompt 拿到结果就打印出来。但把代码接进服务后，很快会遇到几个很实际的麻烦。比如调试某个格式问题时，相同的提问反复发送，每次都要干等几秒网络响应，白白消耗 token。又或者测试循环逻辑时一旦写错，程序在后台不断发请求，直到账户余额被扣光。

所以在写业务逻辑之前，我们先给调用函数加上最基础的控制：本地缓存、费用记账和单次调用的预算上限。这套思路参考了[斯坦福 CS329Z 的 Harness 设计](https://github.com/cs329z/assignment1-harness)。

代码在 `course/1.1/llm_client.py`：

```python
# course/1.1/llm_client.py
from dataclasses import dataclass
from decimal import Decimal
import hashlib
import json
from pathlib import Path
from typing import Any

class BudgetExceededError(RuntimeError):
    """累计花费超出预算时抛出，阻断后续请求"""
    pass

@dataclass
class CallRecord:
    model: str
    prompt_tokens: int
    completion_tokens: int
    cost_usd: Decimal
    cached: bool = False

class LMClient:
    def __init__(
        self,
        model: str = "deepseek-chat",
        cache_dir: str | Path = ".lm_cache",
        budget_usd: Decimal = Decimal("1.00"),  # 单次任务硬预算 1 美元
        price_per_1k_input: Decimal = Decimal("0.00014"),
        price_per_1k_output: Decimal = Decimal("0.00028"),
    ):
        self.model = model
        self.cache_dir = Path(cache_dir)
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self.budget_usd = budget_usd
        self.price_per_1k_input = price_per_1k_input
        self.price_per_1k_output = price_per_1k_output
        self.ledger: list[CallRecord] = []

    @property
    def total_cost_usd(self) -> Decimal:
        # 从流水记录中汇总未命中的真实调用开销
        return sum((record.cost_usd for record in self.ledger), Decimal("0"))

    def _hash_messages(self, messages: list[dict[str, str]]) -> str:
        # 对输入消息内容做稳定排序后取哈希，作为本地缓存键
        payload = json.dumps({"model": self.model, "messages": messages}, sort_keys=True)
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()
```

这里有两个具体细节。计算金额和成本时统一用 Python 自带的 `Decimal`，不用 `float`。浮点数计算容易产生微小尾差，长期累加后账目会漂移。另外，缓存根据消息正文的 SHA-256 哈希值查找本地 JSON 文件。只要模型参数和输入文字完全一致，第二次调用直接读盘返回，耗时是 0，费用也是 0。

---

## 制度检索与入口问答

有了客户端后，再处理具体业务。我们先准备两条虚构制度：

```python
# course/1.1/first_answer.py
import json
from typing import Any, Protocol

POLICIES = {
    "差旅-01/v1": ("市内交通", ("地铁", "公交", "打车"), "市内地铁、公交、因公打车可凭发票申请全额报销。"),
    "餐费-02/v1": ("工作餐", ("工作餐", "加班餐", "外卖"), "工作餐每人每次上限 50 元，超额部分需单独说明审批。"),
}

def retrieve(question: str) -> list[dict[str, str]]:
    # 根据员工提问中的关键词找对应制度
    return [
        {"id": policy_id, "text": text}
        for policy_id, (_, keywords, text) in POLICIES.items()
        if any(keyword in question for keyword in keywords)
    ]
```

核心入口函数负责把整个过程串起来：

```python
def answer(question: str, lm: Any) -> dict[str, Any]:
    # 步骤 1：先在本地匹配制度
    citations = retrieve(question)
    
    # 步骤 2：如果压根没有制度依据，直接返回提示，不调用模型
    if not citations:
        return {
            "question": question,
            "citations": [],
            "draft": "未找到适用的报销制度条款，请补充用途说明或联系财务人工核对。",
            "model_called": False,
        }

    # 步骤 3：把制度原文和提问拼入消息体
    messages = [
        {
            "role": "system",
            "content": (
                "你是企业报销核对助手。严格根据随附制度回答员工问题。\n"
                "1. 明确引用制度编号与条款要求；\n"
                "2. 若问题里只有多人合计金额而缺少分项明细，必须提示补充各人金额，不得擅自按均摊认定合格；\n"
                "3. 审批结论由审批人给出，不得向员工承诺已批准报销。"
            ),
        },
        {"role": "user", "content": json.dumps({"员工问题": question, "适用制度": citations}, ensure_ascii=False)},
    ]
    draft = lm.generate(messages)

    return {
        "question": question,
        "citations": citations,
        "draft": draft,
        "model_called": True,
    }
```

注意第 2 步的提前返回。很多与报销完全无关的问题，比如“今天食堂有什么菜”，检索结果必然是空的。在这里直接拦截，连网络请求都不发，既省了费用，也能让回复在几毫秒内返回。
