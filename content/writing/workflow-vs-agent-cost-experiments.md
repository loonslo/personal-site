---
title: 什么时候根本不需要 Agent？——串行、路由与并行 Workflow 的成本实验
type: tutorial
date: 2026-11-11
series: ai-app-engineering
chapter: 1.3
order: 6
summary: 区分确定性 Workflow 与自主 Agent 边界，用确定性规则与编排控制调用次数和模型成本。
draft: false
---

做 FinOps 报销初审功能时，常见的一种第一反应是把发票查重、制度检索、超标判断全部包装成工具，塞进一个自主循环的 Agent 里，让模型自己决定先查哪张表、再对照哪条制度，最后给出“通过”或“驳回”结论。

实际跑起来往往会暴露几个工程问题：一张 180 元的市内打车发票，模型有时调了三轮工具才算出有没有超标；明明公司规定“单张发票号不可重复报销”是硬条件，偶尔模型在上下文变长后会跳过查重工具直接给出通过；更普遍的是，为了保证复杂推理不出错，整条链路都配了高价推理模型，连最简单的类目判断也在按高单价计费。

Anthropic 在《Building Effective Agents》里提出过一个很务实的工程分界：**Workflow（确定性工作流）是由开发者用代码编排固定的调用路径，而 Agent 是由模型在循环里自己决定下一步调什么工具、走几步**。如果一个任务的执行步骤在写代码时就能确定下来，强行用自主 Agent 循环只会带来不必要的调用次数、延迟和排障成本。

---

## 第一道闸门：能用 Python 算清楚的规则，不调模型

报销初审里有一半以上的工作其实不需要自然语言理解。比如检查发票号是否在数据库里出现过、单笔金额是否超出财务总监审批门槛、消费日期是否落在有效期内，这些规则条件明确、边界固定，直接用 Python 写死比交给模型更可靠。

先走代码规则把明显不合规的单据直接挡在门外，再按报销类型把剩余单据路由给对应的提示词和模型档位，能省掉大量无效请求：

```python
# 教学示例：确定性规则短路闸门与按类目路由（Routing）
from dataclasses import dataclass
from decimal import Decimal


@dataclass
class RouteConfig:
    model: str
    policy_snippet: str


# 路由表：不同报销类型只加载各自相关的制度片段，并匹配不同成本的模型
POLICY_ROUTES: dict[str, RouteConfig] = {
    "office": RouteConfig(model="gpt-4o-mini", policy_snippet="办公用品单件上限 500 元，需附明细清单。"),
    "travel": RouteConfig(model="gpt-4o-mini", policy_snippet="差旅住宿一线城市上限 600 元/晚，需核对行程日期。"),
    "hospitality": RouteConfig(model="gpt-4o", policy_snippet="业务招待需写明拜访客户、事由及同行人数，严禁烟酒礼品。"),
}


def deterministic_gate(claim: dict, seen_invoices: set[str]) -> str | None:
    """命中硬规则时直接返回驳回或转审原因，返回 None 才放行给模型。"""
    if claim["invoice_no"] in seen_invoices:
        return "驳回：发票号重复提交"
    if Decimal(str(claim["total_amount"])) > Decimal("50000.00"):
        return "转人工：单笔超过 5 万元硬门槛，直接进财务总监复核"
    if claim["category"] not in POLICY_ROUTES:
        return "转人工：未知报销类目"
    return None
```

这里把 `POLICY_ROUTES` 设计成静态映射表有两个原因：一是避免每次初审都把几十页《员工报销手册》全文塞进系统提示词，既降了输入 token 量，也减少无关条款对模型的干扰；二是把标准化程度高的办公采购、常规差旅留给轻量模型，把表述口语化、容易夹带模糊事由的业务招待分给能力更强的模型。下游编排函数只要检查 `deterministic_gate(...)` 返回值不是 `None`，就直接结束流程并记入拦截原因，根本不用建立模型连接；如果线上出现“明明重复报销却漏过”的问题，只需要排查 `seen_invoices` 的数据库查询条件，不必去猜提示词哪里写松了。

---

## 串行（Chaining）与并行（Parallelization）怎么组合

通过确定性闸门后，报销初审剩下的工作适合拆成**串行（Chaining）**与**并行（Parallelization）**两类编排方式：

- **串行编排**：结构抽取、闸门校验、审批摘要生成之间存在强依赖，必须按“先抽取并过硬规则，再进入下一跳”的顺序执行，前面不通过后面就不触发。
- **并行检查**：互不依赖的两项内容检查（如对照类目制度判断金额事由是否合规、排查明细里是否包含烟酒或购物卡等违禁关键词）可以同时发出请求，总耗时取决于较慢的那一个检查，而不是两者相加。

```python
# 教学示例：用 Semaphore 限流的并行合规检查与违禁品筛查
import asyncio, json
from openai import AsyncOpenAI


async def call_json_check(
    client: AsyncOpenAI, sem: asyncio.Semaphore, model: str, system_prompt: str, payload: str
) -> dict:
    # 使用信号量控制并发，避免批量初审时打满供应商速率限制
    async with sem:
        resp = await client.chat.completions.create(
            model=model,
            temperature=0.0,
            response_format={"type": "json_object"},
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": payload},
            ],
        )
        return json.loads(resp.choices[0].message.content)
```

把单次结构化检查抽成统一的异步辅助函数，是为了让并行任务共用同一套并发限制和温度设定。排查线上限流（429）时，只要调整外层传入的 `sem` 上限，就能同时收紧所有并行分支的请求速率；如果某条分支返回格式异常，日志里也能直接定位到对应的 `system_prompt` 和模型名。

接下来把门禁、路由、并行核对和最终决策串成完整的初审工作流：

```python
# 教学示例：串行编排门禁、路由、并行核对与确定性归并
async def run_expense_audit_workflow(
    client: AsyncOpenAI, sem: asyncio.Semaphore, claim: dict, seen_invoices: set[str]
) -> dict:
    # 步骤 1（串行门禁）：命中硬规则直接短路，模型调用次数为 0
    gate_reason = deterministic_gate(claim, seen_invoices)
    if gate_reason:
        return {"decision": "blocked", "reason": gate_reason, "llm_calls": 0}

    # 步骤 2（路由 + 并行）：按报销类目选模型和制度，再同时发出两项独立检查
    route = POLICY_ROUTES[claim["category"]]
    compliance_task = call_json_check(
        client, sem, route.model,
        f"依据制度判断报销是否合规：{route.policy_snippet}。输出 JSON: {{pass: bool, reason: str}}",
        json.dumps(claim, ensure_ascii=False),
    )
    prohibited_task = call_json_check(
        client, sem, "gpt-4o-mini",
        "排查明细是否含香烟、酒水、预付卡等违禁品。输出 JSON: {flagged: bool, matched: list[str]}",
        claim["items_summary"],
    )
    compliance, prohibited = await asyncio.gather(compliance_task, prohibited_task)

    # 步骤 3（串行归并）：用确定性代码做最终裁决，不再多调一次模型写总结
    if prohibited.get("flagged") or not compliance.get("pass"):
        return {
            "decision": "reject",
            "reason": f"合规: {compliance.get('reason')}；违禁: {prohibited.get('matched')}",
            "llm_calls": 2,
        }
    return {"decision": "approve", "reason": compliance.get("reason"), "llm_calls": 2}
```

这里没有在 `asyncio.gather` 之后再调用一次模型去“写总结”，而是直接用 Python 代码归并 `prohibited` 和 `compliance` 的结构化结果。因为审批系统下游消费的是明确的 `decision` 枚举值（`blocked` / `reject` / `approve`），再让模型总结一次既多花一次往返延迟，又存在把“不通过”总结反了的风险。排查线上异常时，把每次调用的 `llm_calls` 和单步返回的原始 JSON 记在同一个 `trace_id` 下，就能迅速分清是合规提示词误判，还是违禁品筛查漏报。

---

## 确定性 Workflow 与自主 Agent 的选型边界

在成本、延迟和失败可控性上，确定性 Workflow 与自主循环 Agent 的差异主要体现在运行机制本身：

| 对比维度 | 确定性规则 + Workflow | 自主循环 Agent |
|---|---|---|
| **调用次数与成本上限** | 命中代码规则时调用 0 次；走通 Workflow 的最大调用次数在代码里写死，成本上界可预测 | 循环步数取决于模型当次判断，遇到模糊输入可能连续多轮调用工具，需靠 `max_steps` 强行截断 |
| **端到端延迟** | 规则判断几乎不耗时；无依赖检查可用 `asyncio.gather` 并行压低总耗时 | 每一步都必须串行等待“模型决策 → 工具执行 → 结果回填 → 下一轮推理” |
| **失败可控性与测试** | 每一步输入输出边界固定，可以用测试替身对单个节点做独立断言和回归 | 失败原因可能是提示词误解、工具选错、参数传偏或长上下文遗忘，故障排查链条更长 |
| **适用业务场景** | 步骤明确、分支可枚举（如报销初审、票据抽取、工单自动分类） | 步骤数量和工具顺序在运行前无法预知（如跨多个系统调查一笔异常对账差异、多轮追问补充材料） |

---

## 怎么设计一次严谨的成本对照实验与测试

如果要验证自己的报销业务到底该用 Workflow 还是 Agent，不要凭单次体感下结论，建议用一套离线对照实验和单元测试共同核验：

1. **固定样本集**：从历史报销单里抽出覆盖全面的一批脱敏样本（例如正常单据、重复发票、金额超标、夹带违禁品、事由表述模糊各占一定比例），人工标好标准审批结论。
2. **跑三组对照基线**：同一批样本分别跑“纯规则 + Workflow”、“单次全量提示词模型调用”以及“开放全部工具的自主 Agent 循环”，记录每条样本的 `prompt_tokens`、`completion_tokens`、端到端耗时和误放行率。
3. **观察误差分布**：统计有多少错误可以通过修改一条确定性 Python 规则解决，有多少必须依赖多轮动态工具探索。

在把 Workflow 代码合入主干前，同样可以用测试替身在 `pytest` 里锁住四项关键行为：一是重复发票号或超 5 万元单据必须返回 `decision == "blocked"` 且 `llm_calls == 0`，确认短路闸门没有被绕过；二是 `hospitality` 类目必须路由到指定的高阶模型，而 `office` 类目仍走轻量模型；三是当合规检查返回 `pass=True` 但违禁品筛查返回 `flagged=True` 时，最终归并结果必须判定为 `reject`，确保并行分支不会互相覆盖；四是单步检查抛超时异常时应进入人工复核状态，而不是直接默认放行。

还需要留意一个常见的演化误区：Workflow 并不是一成不变的静态脚本。随着业务规则变复杂，可以先用代码规则兜住已知边界，把省下来的预算只投入真正需要自然语言判断的节点；当某类工单在日志里反复出现“必须根据上一轮工具返回值再决定查哪张新表”的开放式路径时，再把那一小块子任务单独升级成有步数上限的 Agent。

对于步骤固定、规则清晰、容错要求高的常规财务初审，先把确定性代码与串行、路由、并行 Workflow 做扎实，往往比直接引入自主 Agent 更容易控制成本与故障范围；真正把 Agent 留给那些“连人都说不清要先查哪张表”的开放式排查任务。
