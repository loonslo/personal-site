---
title: 工具多了就一定要多 Agent 吗？——单 Agent、路由与上下文隔离的收益对比
type: tutorial
date: 2026-11-20
series: ai-app-engineering
chapter: 4.2
order: 15
summary: 对比单 Agent、工具路由器与子代理隔离三种渐进架构，避免过早引入多 Agent 协同开销。
draft: false
---

在 FinOps 报销与工单系统刚开始搭建时，可能只有两三个工具：查报销单状态、搜报销制度、算一下汇率。把它们全放进一个 Agent 的工具列表里，系统提示词不过几百字，模型几乎不会选错工具。

等到业务接入完整，工具数量很快会涨到十几个：查发票 OCR、核预算余额、查合同条款、翻审计日志、创建 IT 工单、更新报销草稿、查税率规则。这时候常见两种极端做法：要么把全部工具和示例硬塞进一个超长 Prompt，要么一开始就拆成五个互相发消息的 Multi-Agent。前者导致模型选错工具率上升，后者让简单请求也绕好几轮大模型调用。

---

## 为什么“全塞一个 Agent”和“直接拆多 Agent”都会出问题

把十几个工具同时挂在一个 Agent 上，最直接的影响是上下文膨胀和语义干扰。每个工具的名称、描述、JSON Schema 和调用示例都会占用输入 Token；名字接近的工具（比如 `search_policy` 和 `search_contract_clause`、`get_ticket` 和 `get_reimbursement`）同时出现在候选列表里，模型在模糊提问下很容易调错工具或填错参数名。

反过来，如果一上来就拆成“主调度 Agent + 制度 Agent + 发票 Agent + 预算 Agent + 工单 Agent”，表面看职责清楚了，实际工程代价却会迅速放大。用户只问一句“报销单 EXP-2026-019 现在到哪一步了”，请求也要先经过主 Agent 理解意图，再转交给子 Agent 调接口，最后回到主 Agent 组织回复。原本一次查库就能答完的事，变成了多次模型推理串行等待；一旦中间某一步传丢了参数，排查时还要同时翻好几条跨 Agent 的对话记录，很难定位是路由交接出错还是工具执行出错。

---

## 三种渐进架构与各自的适用条件

在工程上，通常没必要在单 Agent 和复杂多 Agent 之间二选一，可以按任务复杂度分三层处理：

### 1. 确定性前置路由（把简单请求分流出去）

报销平台里大量高频请求其实不需要自由规划。比如用户输入明确的报销单号查询进度，或者点击快捷入口查询固定城市的住宿报销标准。如果在进 Agent 循环之前，先用正则表达式或轻量规则拦截掉这些确定性请求，直接调用后端查询函数，就能省掉完整的 Tool Loop 推理，也消除了模型选错工具的风险。

### 2. 单 Agent + 按场景动态裁剪工具

需要多步推理、但工具之间存在明确页面或业务边界时，依然保留单个主 Agent，只是**不再每次都挂载全量工具**。根据用户当前所在页面（例如“报销审核页”只挂载发票、预算与制度相关的 4 个工具，“工单中心”只挂载工单相关的 3 个工具），或者先由前置路由器识别一级场景后再过滤工具列表。工具候选集从十几个降到三五个后，系统提示词变短，工具选择干扰也随之减少。

下面这段教学示例展示了“前置规则分流 + 场景工具裁剪”的最小实现：

```python
# 教学示例：确定性前置路由与按场景裁剪工具列表
import re
from dataclasses import dataclass

TICKET_ID_PATTERN = re.compile(r"\b(EXP|TK)-\d{4}-\d{3,6}\b")

# 按业务场景分组的工具清单，避免每次请求把十几个工具全塞给模型
SCENE_TOOLS = {
    "reimbursement_review": ["verify_invoice_ocr", "get_budget_balance", "search_policy", "create_approval_draft"],
    "ticket_support": ["get_ticket_detail", "create_support_ticket", "search_policy"],
}

@dataclass(frozen=True)
class RouteDecision:
    mode: str                 # "direct_lookup" 或 "single_agent"
    tools: list[str]
    extracted_id: str | None = None
    reason: str = ""

def route_request(user_query: str, ui_scene: str) -> RouteDecision:
    # 1. 明确的单据编号查询走确定性直查，跳过开放式 Agent 调度
    match = TICKET_ID_PATTERN.search(user_query)
    if match and len(user_query.strip()) < 30 and ("进度" in user_query or "状态" in user_query):
        return RouteDecision(
            mode="direct_lookup",
            tools=["get_reimbursement_status"],
            extracted_id=match.group(0),
            reason="命中单据号与状态查询规则，直接查库",
        )
    # 2. 需要推理时仍用单 Agent，但只挂载当前场景对应的工具子集
    scoped_tools = SCENE_TOOLS.get(ui_scene, ["search_policy"])
    return RouteDecision(
        mode="single_agent",
        tools=scoped_tools,
        reason=f"按场景 {ui_scene} 裁剪工具数量至 {len(scoped_tools)} 个",
    )
```

把 `route_request` 放在模型调用之前，核心考量是“先用确定性逻辑收窄问题空间，再让模型做规划”。下游编排器读取返回值里的 `RouteDecision.mode`：命中 `direct_lookup` 时直接拿着 `extracted_id` 调业务 API 返回结果；命中 `single_agent` 时，只把 `decision.tools` 对应的 Schema 传给大模型。线上遇到模型选错工具或答非所问时，只需在日志里查 `decision.reason` 和 `decision.tools`，就能快速分清是路由场景判错了，还是模型在已裁剪的工具里选错了。

### 3. 真正需要 Multi-Agent 的场景：用 Subagent 做上下文隔离

只有当某个子任务会产生**大量中间噪音**、把主 Agent 的上下文窗口撑满或冲淡核心指令时，才值得拆出独立运行的 Subagent（子 Agent）。

典型的例子是“翻查近三个月 40 页审计日志，核对某供应商是否存在拆分报销”。如果让主 Agent 自己一页页调 `fetch_audit_log` 工具，几十条冗长的 JSON 日志会全部留在主对话历史里，主 Agent 在后续总结或做合规判断时，很容易被中间废话干扰甚至触及上下文上限。

用 Subagent 处理这类子任务时，关键不是“拟人化分工”，而是**上下文隔离**：Subagent 使用一个全新的空消息列表在后台跑完翻页和检索，最后只把提炼后的结构化摘要和证据编号交回主 Agent。

```python
# 教学示例：用独立上下文的 Subagent 消化大体积日志，只回传精简摘要
from typing import Callable

def run_audit_subagent(
    vendor_id: str,
    run_tool_loop: Callable[[list[dict], list[str]], dict],
) -> dict:
    # 关键点：构造完全独立的消息列表，不继承主 Agent 的历史对话
    sub_messages = [
        {
            "role": "system",
            "content": (
                "你是审计核查子任务执行器。翻查指定供应商的报销日志，"
                "只返回异常条目编号、金额差异和原文证据，禁止输出冗长原始日志。"
            ),
        },
        {
            "role": "user",
            "content": f"请核查供应商 {vendor_id} 近 90 天是否存在拆分报销记录。",
        },
    ]

    # 子 Agent 仅挂载日志检索类只读工具，限制其操作边界
    sub_result = run_tool_loop(sub_messages, ["fetch_audit_log", "aggregate_vendor_bills"])

    # 返回给主 Agent 的只有压缩后的结构化结论，中间几十页日志随 sub_messages 丢弃
    return {
        "vendor_id": vendor_id,
        "anomaly_found": bool(sub_result.get("anomalies")),
        "summary": str(sub_result.get("summary", ""))[:800],
        "evidence_ids": list(sub_result.get("evidence_ids", [])),
        "subagent_trace_id": sub_result.get("trace_id"),
    }
```

这里专门新建 `sub_messages` 而不是复用主会话的 `messages`，是为了防止几十页审计日志污染主 Agent 的工作记忆。下游主 Agent 只把这个函数的返回值当成一次普通工具调用的结果（一条几百字的 JSON）写进自己的上下文里。如果事后核对发现主 Agent 漏掉了某条异常记录，可以通过返回值里的 `subagent_trace_id` 单独调出这次 Subagent 的完整轨迹日志，定位是子任务翻页遗漏还是摘要截断造成的。

拆出 Subagent 之后，还必须给子任务套上独立的超时和步数上限（例如最多执行 8 轮工具调用）。如果子任务翻查日志时触达上限，不要直接向主 Agent 抛异常导致整轮对话中断，而是让 `run_audit_subagent` 返回带有 `"truncated": True` 标记的部分摘要和已收集到的 `evidence_ids`，由主 Agent 明确告知用户“只核查了部分区间的日志”，再决定是否缩小时间范围重查。

为了避免多 Agent 退化成无止境的内部传话，工程上还应守住一条约束：不允许 Subagent 再去拉起下一级 Subagent，也不允许两个子 Agent 互相发消息协商，所有子任务一律由主调度入口单向派发并汇总结果。

---

## 三种架构的对比与评估指标

落地时如果需要向团队说明架构演进路线，可以参考下面这张取舍对比表：

| 架构方案 | 适用条件 | 上下文噪音 | 排障与链路复杂度 | 引入代价 |
| --- | --- | --- | --- | --- |
| 确定性前置路由 | 高频、参数明确、无需开放推理的查询或固定流程 | 极低（可不进模型） | 低（规则命中即可定位） | 需维护规则或轻量分类器边界 |
| 单 Agent + 动态裁剪工具 | 需要多步推理，但按场景可将工具控制在 3–6 个以内 | 可控 | 低（单一 `messages` 轨迹） | 需按页面或一级意图维护工具分组 |
| 主 Agent + 隔离 Subagent | 单个子任务会拉回海量原始文本/日志/多份长附件 | 主上下文低，子上下文高 | 中高（需靠 `trace_id` 关联父子轨迹） | 增加一层编排契约与并发/超时管理 |

如果要做严谨的架构对比实验，建议准备同一批测试样本（混合简单状态查询、多工具常规核验、以及多页日志核查三类任务），在固定模型与相同 `temperature` 下对比四项指标：**工具首跳选对率**、**单请求总输入/输出 Token**、**端到端步骤数**，以及**异常样本的根因定位耗时**（具体数值取决于业务分布与模型能力，需基于实际数据集测算，本文未附带实测结果）。

在记录这些指标时，建议把前置路由命中的直查请求和进入模型循环的请求分开统计，避免直查分流把平均 Token 摊薄后掩盖了单 Agent 在复杂样本上的选错工具问题。

实际排查效果差异时，重点看两类样本：一是“短单号状态查询”在接入前置路由前后的耗时和 Token 变化；二是“40 页审计日志核查”在单 Agent 直接翻页与隔离 Subagent 两种做法下，主流程是否出现漏看规则或超长截断。

在没有真实模型时，也可以用离线单元测试锁住编排边界：

1. **前置路由命中测试**：输入 `"帮我查下 EXP-2026-019 的进度"`，断言 `route_request` 返回 `mode="direct_lookup"` 且 `extracted_id="EXP-2026-019"`，不进入自由调度循环。
2. **工具裁剪范围测试**：在 `ui_scene="ticket_support"` 下断言 `decision.tools` 不包含 `verify_invoice_ocr` 或 `create_approval_draft`，防止工单页对话误触报销写工具。
3. **上下文隔离测试**：模拟 `run_tool_loop` 在 Subagent 内部产生 20 条工具消息，断言 `run_audit_subagent` 返回给主流程的字典长度受控，且主会话的 `messages` 列表不包含子任务内部日志。
4. **超时降级测试**：模拟子任务触发步数上限，断言 `run_audit_subagent` 返回 `truncated=True` 与已采集的 `evidence_ids`，而不是向外抛出未捕获异常。

实际推进时，先用确定性路由挡掉机械查询，再用带场景工具裁剪的单 Agent 覆盖大部分业务请求；只有当真实观测到“某类工具返回的大量原始数据把主 Agent 上下文撑坏”时，再为那一类重型任务引入上下文隔离的 Subagent。
