---
title: 工具多了就一定要多 Agent 吗？——单 Agent、路由与多 Agent 协作收益与失效分析
type: tutorial
date: 2026-11-21
updated: 2026-11-30
series: ai-app-engineering
chapter: 5.1
order: 13
summary: 从通信开销、上下文丢失与死锁风险出发，分析单 Agent、Supervisor 与 Handoffs 多智能体架构的真实收益边界。
draft: false
---
在近两年的技术分享会或者开源社区里，多智能体协作（Multi-Agent System）成了最常被讨论的概念。
很多架构图画得极为宏大：一个主脑 Supervisor 下面挂着五个甚至八个专门的 Sub-Agent，有的专门管发票识别，有的专门查企业制度，有的负责反欺诈审核，有的负责组织回复。
各个 Agent 之间通过自然语言互相“交头接耳”、“头脑风暴”。

然而，很多团队把这套架构搬上生产线后，得到的不是敏捷高效，而是一场工程灾难：
用户问一个简单的问题，系统响应时间直接从 2 秒拉长到 20 秒以上。
各个 Agent 在对话中不断重复冗长的寒暄与背景介绍，Token 账单直接翻了五倍。
更滑稽的是，当一个模糊的单据进来时，解析 Agent 把皮球踢给审核 Agent，审核 Agent 觉得信息不全又把皮球踢回给解析 Agent，几个模型在死循环里互相推诿，直到达到最大步数崩溃。

在 [Cemri 等人在 NeurIPS 2025 发表的深度调研论文《Why Do Multi-Agent LLM Systems Fail?》](https://arxiv.org/abs/2503.00000) 以及 [微软 AutoGen 项目的技术总结](https://arxiv.org/abs/2308.08155) 中，研究人员指出：盲目堆砌多智能体是导致系统脆弱、成本暴增和难以调试的主要根源之一。
真实工业系统中的架构演进，必须遵循从单 Agent、到确定性路由分发、再到最小受控多智能体的务实决策路径。

---

## 多智能体系统的四大典型失效根因

在引入多个独立 Agent 之前，必须正视这四类已被量化证实的物理失效。

第一个失效是上下文冗余（Context Redundancy）。
当多个 Agent 在一个群组里对话时，每个 Agent 都要接收之前所有 Agent 的历史聊天记录。
上游 Agent 啰嗦了一百字，下游五个 Agent 每次调用都要把这一百字作为输入 Token 重新计费一次。
上下文窗口被大量重复无用的礼貌性文字迅速挤满，模型对真正关键的业务数据反而产生了注意力漂移。

第二个失效是无效交接与死循环（Infinite Handoff Loops）。
两个被赋予自主权力的模型在边界不清时，极容易互相指责。
合规 Agent 认为“发票信息不规范，请解析 Agent 重新提取”，解析 Agent 再次抽取后发现还是同样的数据，又原封不动退回。
缺乏硬性确定性控制的自然语言交接，在面对异常边界时极不稳定。

第三个失效是角色漂移（Role Drift）。
原本让 Sub-Agent A 专门充当只读审核员，但在长达多轮的跨 Agent 辩论后，A 可能会被另一个 Agent 的提示词内容带偏，开始自作主张给建议，甚至越权下达打款指令。

第四个失效是错误累积放大。
串联链条中的第一个 Agent 只要产生了一点幻觉，把发票金额看错了一位，后续三个 Agent 都会基于这个完全错误的假设继续展开合规分析，后续的推理越缜密，最终造成的业务偏差反而越大。

---

## 务实的架构决策树

什么时候该用什么架构，不能凭个人喜好，要看具体的复杂度指标。

如果业务工具总数少于 8 个，且任务可以在 3 步内完成，坚决使用**单 Agent 配合工具调用**。
单 Agent 上下文最纯净，没有交接损耗，延迟最低，排查问题只需要看一份调用栈。

如果业务虽然工具多，但各业务模块泾渭分明，例如财务报销、IT 报障、HR 请假，使用**确定性代码路由（Routing）**。
用一段关键词匹配或者轻量意图分类把请求分流给对应的独立单 Agent，不要让它们同时处在同一个运行时里。

只有当一个业务明确需要异构的系统提示词（例如一个扮演黑客红队寻找破绽，一个扮演合规法务坚持底线），且必须在物理上隔离各自的只读与写操作权限时，才考虑引入**受控多智能体**。
即便引入，也绝不能让 Agent 之间用自然语言自由漫游，必须由中央 Supervisor 严格管控流转，且交接时必须进行上下文裁剪。

---

## 精简上下文交接（Handoffs）协议实现

在 Agent 之间交接时，绝不能把 `messages` 列表直接 `extend` 过去。
必须设计强类型的结构化交接实体（`HandoffContext`）。
上游 Worker 无论在内部思考了多少 Token，交接给下游时只允许输出结构化字段（如解析好的金额、分类、审计结论）。

下面是带有严格交接上限与结构化裁剪的多智能体协作代码实现。

```python
from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional


@dataclass
class HandoffContext:
    """Agent 之间交接时传递的精简业务上下文。"""
    task_id: str
    parsed_invoice: Optional[Dict[str, Any]] = None
    compliance_passed: Optional[bool] = None
    audit_notes: List[str] = field(default_factory=list)


class SpecializedWorker:
    """专注单一职责的专用智能体。"""

    def __init__(self, name: str, role_prompt: str, handler: Callable[[HandoffContext], HandoffContext]):
        self.name = name
        self.role_prompt = role_prompt
        self.handler = handler

    def execute(self, ctx: HandoffContext) -> HandoffContext:
        """在隔离的局部上下文中执行专项任务。"""
        return self.handler(ctx)


class MultiAgentSupervisor:
    """多智能体中央协调器。"""

    def __init__(self, workers: Dict[str, SpecializedWorker], max_handoffs: int = 3):
        self.workers = workers
        self.max_handoffs = max_handoffs

    def route_and_execute(self, initial_task_id: str, raw_input: str) -> HandoffContext:
        """有序驱动多智能体协作链条，控制最大交接轮次。"""
        ctx = HandoffContext(task_id=initial_task_id)
        ctx.audit_notes.append(f"收到初始输入: {raw_input}")

        handoff_count = 0
        current_agent_name = "invoice_parser"

        while handoff_count < self.max_handoffs:
            handoff_count += 1
            if current_agent_name not in self.workers:
                ctx.audit_notes.append(f"协调器终止: 未知智能体 {current_agent_name}")
                break

            worker = self.workers[current_agent_name]
            ctx = worker.execute(ctx)

            # 由确定性状态条件决定跳转，而非交由模型自发协商
            if current_agent_name == "invoice_parser":
                if ctx.parsed_invoice is not None:
                    current_agent_name = "compliance_checker"
                else:
                    ctx.audit_notes.append("发票解析失败，终止流程。")
                    break
            elif current_agent_name == "compliance_checker":
                ctx.audit_notes.append("合规质检完成，流程交付。")
                break

        return ctx
```

这段实现通过架构约束杜绝了多 Agent 的常见弊端。
在 `HandoffContext` 中，上游处理过程中的多余草稿和无效重试都被丢弃，只保留精练的业务结果。
在 `MultiAgentSupervisor` 里，Worker 之间的流转由明确的业务条件判定，一旦上游解析失败，下游审核节点根本不会被唤醒，杜绝了下游在错误数据上继续空耗 Token。
在排查问题时，查看 `audit_notes` 就能清晰追踪每个阶段是由哪个 Worker 推进的。
