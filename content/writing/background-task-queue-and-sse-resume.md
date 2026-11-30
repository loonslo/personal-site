---
title: AI 前端不是一个文本框：流式状态机、证据抽屉、防重提交与后台任务续传
type: tutorial
date: 2026-11-23
updated: 2026-11-30
series: ai-app-engineering
chapter: 5.3
order: 15
summary: 用判别联合状态机、证据抽屉、提交锁与基于 Last-Event-ID 的断线续传重构生产级 AI 对话前端。
draft: false
---
很多团队在把模型算法包装成产品时，由于赶进度，往往直接从开源社区套用一个最基础的打字机聊天界面。
屏幕中央是一个大大的文本气泡，底部是一个单调的输入框。
当用户上传一张发票并点击提交后，前端页面开始枯燥地转圈等待。
如果后台 Agent 正在调用三方税务接口验真，或者正在向量库里检索十几篇制度，前端由于收不到任何事件反馈，用户会以为系统卡死而疯狂连续点击“提交”，瞬间把后端打出重复单据。
更让人沮丧的是，一个长达一分钟的深度审核流程走到第 50 秒，用户不小心刷新了一下浏览器标签页，整个会话界面立刻被清空重置，之前的中间推导和审批提案瞬间无影无踪。

把 AI 技术交付给严肃的企业用户，界面形态必须脱离纯粹的“打字机聊天气泡”。
在 [Anthropic 2025 年发布的《Effective Harnesses for Long-Running Agents》系统架构报告](https://www.anthropic.com/engineering/effective-harnesses-for-long-running-agents) 中明确强调：面向生产的长耗时 Agent 交互，必须建立在强类型的前端状态机（Discriminated Union State Machine）之上。
前端不能盲目把所有的服务端数据当成文字拼接，而是要基于 SSE 多事件协议把文字流、工具调用状态卡片、制度证据抽屉和人机审批弹窗分流渲染，并借助 W3C 标准的 `Last-Event-ID` 机制实现浏览器刷新后的无缝断线续传。

---

## 前端状态机：从布尔标志位到判别联合类型

很多前端工程师在处理异步状态时，喜欢在组件里定义一堆互斥的布尔值：

```typescript
// 脆弱的状态定义方式
const [isLoading, setIsLoading] = useState(false);
const [isStreaming, setIsStreaming] = useState(false);
const [isCallingTool, setIsCallingTool] = useState(false);
const [isWaitingApproval, setIsWaitingApproval] = useState(false);
```

随着状态越来越多，这些布尔值会出现不可能同时成立的“非法组合”。
比如 `isLoading === true` 并且 `isWaitingApproval === true`，代码很难判断此刻到底该渲染骨架屏还是审批确认卡。

在 TypeScript 中，健壮的工程方案是使用判别联合类型（Discriminated Unions）定义显式有限状态机：

```typescript
type WorkflowUIState =
  | { status: 'idle' }
  | { status: 'streaming_text'; text: string }
  | { status: 'calling_tool'; toolName: string; args: Record<string, any> }
  | { status: 'awaiting_approval'; proposal: ImmutableProposal }
  | { status: 'completed'; summary: string; citations: string[] }
  | { status: 'error'; message: string };
```

在组件渲染层，通过一个严格的 `switch (state.status)` 即可精确分发视图。
处于 `calling_tool` 状态时，界面呈现带有微动效的工具调用卡片。处于 `awaiting_approval` 时，界面自动弹出不可变提案的确认授权抽屉。处于 `streaming_text` 时，平滑更新文字打字流。
非法状态在编译期就会被类型系统拦截，杜绝界面出现精神分裂式的闪烁。

---

## SSE 多事件协议（Multi-event SSE）

传统的流式接口往往只推送一种 `data: {"text": "..."}` 格式。
前端收到消息后除了把 `text` 往界面末尾追加，什么都做不了。
如果 Agent 在中间执行了发票核验或者召回了制度条款，这些至关重要的结构化证据只能混在文字流里被当成文本打印出来。

符合工业规范的设计是充分利用 W3C Server-Sent Events 的 `event` 字段进行事件类型分流。
服务端在推送时明确指定事件名称：
`event: token`：携带正在生成的推理文字碎片。
`event: tool_call`：告知前端正在执行某个具体工具，附带参数与当前状态。
`event: citations`：向前端推送本次回答参考的正式制度条款列表，前端可以在界面右侧点亮“证据抽屉”。
`event: approval_required`：告知前端流程已挂起，需要用户进行二次确认。
`event: done`：告知全流程结束，推送最终结算凭证。

前端基于 `eventSource.addEventListener(eventName, handler)` 针对不同事件注册独立监听器，各司其职。

---

## 浏览器刷新后的断线续传：Last-Event-ID

长流程任务最怕网络闪断或人为刷新。
服务端如果只是把事件发往一个没有记忆的 socket，连接一断，之前的事件就再也找不回来了。

真正的解法是利用 SSE 原生支持的 `Last-Event-ID` 规范。
服务端在任务执行期间，将所有发射出去的事件依次赋予递增的整数 `event_id`，并将它们暂存在该任务的流式缓冲区（TaskStreamBuffer）中。
在推送每条消息时，带上 `id: {event_id}` 声明。
浏览器原生 `EventSource` 在断开重连时，会自动在 HTTP 请求头中携带 `Last-Event-ID: 2`。
服务端的流式端点解析到该头部后，不会傻傻地从头重新运行一遍大模型，而是顺着内存或 Redis 缓冲区，只把编号大于 2 的事件精准补发给客户端。
页面刷新后在零点几秒内就能无缝追赶上当前最新进度。

---

## 后端流式缓冲区与断线续传代码实现

下面是完整的流式事件打包器与增量续传缓冲区实现代码。

```python
from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any, Dict, Generator, List, Optional


@dataclass
class SSEEvent:
    """标准 SSE 事件结构。"""
    event_id: int
    event_name: str  # token, tool_call, citations, approval_required, done
    payload: Dict[str, Any]

    def format_sse(self) -> str:
        """格式化为标准 W3C SSE 文本块。"""
        data_str = json.dumps(self.payload, ensure_ascii=False)
        return f"id: {self.event_id}\nevent: {self.event_name}\ndata: {data_str}\n\n"


class TaskEventStreamer:
    """管理长耗时 Agent 任务的事件流缓冲区，支持断线重连增量回放。"""

    def __init__(self, task_id: str):
        self.task_id = task_id
        self.events: List[SSEEvent] = []
        self._current_id = 0

    def emit(self, event_name: str, payload: Dict[str, Any]) -> SSEEvent:
        """产生并追加一个新事件。"""
        self._current_id += 1
        event = SSEEvent(
            event_id=self._current_id,
            event_name=event_name,
            payload=payload
        )
        self.events.append(event)
        return event

    def stream_from(self, last_event_id: Optional[int] = None) -> Generator[str, None, None]:
        """根据客户端提供的 Last-Event-ID 进行增量回放。"""
        start_id = last_event_id or 0
        for ev in self.events:
            if ev.event_id > start_id:
                yield ev.format_sse()
```

这段实现非常克制，但完全契合 W3C 标准规范。
在 `emit` 阶段，事件序号单调递增，所有历史事件都被严格存放在有序列表中。
在 `stream_from` 阶段，传入 `last_event_id` 时，系统自动跳过已经发送过的历史事件，只推送增量数据。
下游的前端页面在接收到事件后，可以直接根据 `id` 更新本地接收水位线。
在排障时，如果前端报告界面显示缺了一段文字，打印 `events` 列表中各个事件的 ID 和 payload，一眼就能查清是服务端没发射，还是客户端重连时漏传了事件序号。
