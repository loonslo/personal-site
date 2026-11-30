---
title: 什么时候根本不需要 Agent？——串行（Chaining）与路由（Routing）工作流设计
type: tutorial
date: 2026-11-12
updated: 2026-11-30
series: ai-app-engineering
chapter: 2.1
order: 4
summary: 对比确定性工作流与自主 Agent 的成本与稳定性边界，用路由（Routing）和串行（Chaining）承接明确业务流。
draft: false
---
> 代码与测试：`course/2.1/workflow_router.py`、`course/2.1/test_2_1.py`  
> 运行命令：`python -m pytest course/2.1/test_2_1.py -v`

很多人接触大模型应用时，喜欢让模型自主规划所有步骤。比如把报销单扔给一个自由循环的 Agent，让它自己决定先查什么规则、再调什么接口、最后怎么判断合规。

但在企业日常的财务流程里，这种全自主的智能体往往既慢又不可控。一次核对经常需要在模型和工具之间来回交互三四轮，耗时动辄十几秒。如果中间某一步模型理解偏差选错了工具，后续所有的判断都会跟着跑偏。

Anthropic 在总结[智能体构建实践](https://www.anthropic.com/research/building-effective-agents)时提出过一个清晰的区分：绝大多数企业业务根本不需要复杂的自主智能体。用代码写死执行路径的确定性工作流（Workflow），不仅运行速度快，成本低，而且结果具备确定性。

---

## 路由与串行的分工边界

确定性工作流的核心思路是：**规则能写死的地方全用代码写死，大模型只在需要理解自然语言的关键节点出场**。

以一张报销单的核验为例，流程实际上由三个明确的步骤组成：
第一步是意图路由（Routing）。判断这笔支出属于交通、餐饮还是办公用品。对于常用类别，一段简单的关键词匹配或轻量正则就足够准确，完全不用调用昂贵的大模型。
第二步是规则校验。交通费单笔是否超过 200 元，加班餐人均是否超过 50 元。这种纯数值比较由代码做百分之百可靠，绝不能让模型凭感觉判断。
第三步是串行链条（Chaining）。在完成上述检查后，如果需要给员工输出一段通顺、易懂的复核结论，这时候再调用一次模型，把前面的校验结果组织成自然语言。

代码在 `course/2.1/workflow_router.py`：

```python
# course/2.1/workflow_router.py
from dataclasses import dataclass
from decimal import Decimal
from typing import Callable

@dataclass
class ReviewResult:
    claim_id: str
    category: str
    amount: Decimal
    passed: bool
    reason: str
    summary: str

def rule_route_category(description: str) -> str:
    # 纯代码规则路由，几微秒完成，不耗费任何 token
    if any(k in description for k in ("地铁", "公交", "打车", "机票", "高铁")):
        return "交通"
    if any(k in description for k in ("餐", "饭", "外卖", "咖啡")):
        return "餐饮"
    return "通用"

def verify_traffic_rule(amount: Decimal) -> tuple[bool, str]:
    if amount > Decimal("200.00"):
        return False, "市内交通单笔超过 200 元上限，需提交主管特批说明"
    return True, "交通费金额在常规限额内"
```

核心流程串行执行：

```python
def execute_review_workflow(
    claim_id: str,
    description: str,
    amount: Decimal,
    llm_summarizer: Callable[[str, bool, str], str],
    people_count: int = 1
) -> ReviewResult:
    # 步骤 1：代码快速路由
    category = rule_route_category(description)

    # 步骤 2：确定性规则计算
    if category == "交通":
        passed, reason = verify_traffic_rule(amount)
    elif category == "餐饮":
        passed, reason = verify_meal_rule(amount, people_count)
    else:
        passed, reason = True, "通用类目无需专项审批"

    # 步骤 3：仅在最后生成自然语言说明时调用一次模型
    summary = llm_summarizer(description, passed, reason)

    return ReviewResult(
        claim_id=claim_id,
        category=category,
        amount=amount,
        passed=passed,
        reason=reason,
        summary=summary,
    )
```

相比自主 Agent 在外部工具循环里反复试探，这个工作流只发生了一次网络调用。业务规则全在本地代码控制下，金额判定永远是精确的。
