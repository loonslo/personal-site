---
title: 网页刷新或切走后任务从头来？——后台任务队列、Last-Event-ID 断线续传与前端状态契约
type: tutorial
date: 2026-11-22
series: ai-app-engineering
chapter: 5.2
order: 17
summary: 将长耗时 Agent 移入后台队列并持久化序号事件流，通过 Last-Event-ID 实现断线与刷新续传。
draft: false
---

在 FinOps 报销平台里，让 Agent 批量核对 20 张发票并对照合同条款出具审查意见，通常需要几十秒甚至超过一分钟。

如果把整个 Agent 执行过程直接放在浏览器发起的那一次 HTTP 或 SSE 请求协程里，只要用户随手按一下 F5 刷新页面、手机切到微信导致系统挂起网络、或者经过网关时触碰 60 秒超时，TCP 连接一断，前端界面上的推理步骤和中间引用就全没了。更麻烦的是，用户看到页面没反应往往会再点一次“提交审查”，导致后台把同一批报销单重新跑一遍，甚至发出重复的工单或审批请求。

---

## 为什么不能把长耗时任务绑死在单次 HTTP 请求上

把长任务绑在请求生命周期里，会同时引发两个问题：

1. **连接生命周期与任务生命周期耦合**：HTTP 请求和浏览器标签页一样是易碎的。用户刷新、网络切换或代理超时都会终止响应流，服务端即使把任务跑完了，结果也找不到原来的页面去投递。
2. **缺乏全局递增事件序号**：普通流式接口吐出的是一段段纯文本 Token，前端只顾着往聊天框里追加字符串。一旦中间断连重连，服务端不知道客户端刚才已经收到了哪一行，只能要么从头重跑，要么丢失中间步骤。

解决办法是把整条链路拆成三部分：**提交接口只负责入队并返回 `task_id`；后台 Worker 边执行边把结构化事件持久化；前端通过 `Last-Event-ID` 断线续传并按事件类型渲染界面。**

完整的时间线是这样的：客户端发起提交后拿到 `task_id` 并更新页面路由参数；紧接着连接事件流端点收到 `seq_id=1` 和 `seq_id=2`；第 15 秒用户刷新了页面，后台 Worker 仍在继续推进并把 `seq_id=3`、`seq_id=4` 写入存储；页面重载后拿着 `task_id` 和本地记录的 `Last-Event-ID: 2` 重连，服务端先把 3 和 4 补发给前端，再无缝接上后续实时事件。

---

## 工程修复一：请求立即入队，Worker 持久化带序号的事件流

当用户点击“发起批量审查”时，API 接口不做任何大模型调用，而是先在数据库或 Redis 里创建任务记录（结合客户端传来的 `idempotency_key` 防止连点重复建单），把任务丢给后台队列（例如基于 Redis 的 ARQ 或 Celery Worker），然后立刻返回 `202 Accepted` 和 `task_id`。

Worker 在后台推进任务时，每经过一个关键节点，就给事件分配一个该任务内单调递增的 `seq_id`，写入事件日志表（或 Redis Stream）：

```python
# 教学示例：幂等提交任务与后台 Worker 持久化单调递增事件流
from dataclasses import dataclass, asdict
import json

@dataclass
class TaskEvent:
    task_id: str
    seq_id: int
    event_type: str   # "step_started" | "citation" | "approval_required" | "completed"
    payload: dict

def submit_audit_task(store, queue, batch_id: str, idempotency_key: str) -> dict:
    # 若相同幂等键已存在任务，直接返回原 task_id，避免刷新重提交产生重复任务
    existing_task_id = store.get_task_by_idempotency_key(idempotency_key)
    if existing_task_id:
        return {"task_id": existing_task_id, "deduplicated": True}

    task_id = store.create_task(batch_id=batch_id, idempotency_key=idempotency_key)
    # 仅投递任务 ID 到后台队列（如 Redis / ARQ），HTTP 请求立即结束
    queue.enqueue("run_batch_audit_worker", task_id=task_id)
    return {"task_id": task_id, "deduplicated": False}

def emit_task_event(store, task_id: str, event_type: str, payload: dict) -> TaskEvent:
    # 由存储层原子生成任务内严格递增的 seq_id，保证断线续传时顺序唯一
    seq_id = store.next_seq_id(task_id)
    event = TaskEvent(task_id=task_id, seq_id=seq_id, event_type=event_type, payload=payload)
    store.append_event(task_id, seq_id, event_type, json.dumps(asdict(event), ensure_ascii=False))
    return event
```

这里用 `idempotency_key` 配合 `store.next_seq_id` 把“防重提交”和“事件定序”两件事落在了存储层，而不是靠内存变量维持。下游前端拿到 `submit_audit_task` 返回的 `task_id` 后，可以立刻把页面 URL 更新为 `/audit?task_id=...`，哪怕下一秒用户刷新页面，前端也能从 URL 读出同一个 `task_id` 去重连事件流。排障时如果发现前端卡在某个进度不动，只要查这个 `task_id` 在事件日志里最后一条 `seq_id` 和状态，就能分清是 Worker 停在了半路，还是前端没收到推送。

---

## 工程修复二：用 `Last-Event-ID` 实现 SSE 断线补发与续传

事件持久化之后，前端页面通过 `GET /tasks/{task_id}/events` 建立 SSE 连接来消费进度。按照 SSE 协议标准，服务端在每条推送帧里带上 `id: <seq_id>`。当浏览器断网重连、或用户刷新页面后重新连接时，客户端在请求头里带上 `Last-Event-ID: 3`（或通过查询参数显式传入已收到的最大序号），服务端先从持久层补发 `seq_id > 3` 的历史事件，再继续监听后续新产生的事件。

```python
# 教学示例：支持 Last-Event-ID 断点补发与实时追踪的 SSE 服务端生成器
import asyncio
import json

TERMINAL_EVENTS = frozenset({"completed", "failed"})

async def stream_task_events(store, task_id: str, last_event_id: int = 0):
    cursor = last_event_id

    while True:
        # 1. 先按序号升序读取所有大于 cursor 的已持久化事件（包含断线期间错过的事件）
        missed_events = store.fetch_events_after(task_id=task_id, after_seq=cursor)
        for ev in missed_events:
            cursor = ev["seq_id"]
            # 标准 SSE 帧格式：id 用于客户端记录断点，event 用于前端按类型路由组件
            yield (
                f"id: {ev['seq_id']}\n"
                f"event: {ev['event_type']}\n"
                f"data: {json.dumps(ev['payload'], ensure_ascii=False)}\n\n"
            )
            if ev["event_type"] in TERMINAL_EVENTS:
                return

        # 2. 若任务已结束且无新事件（例如客户端重连时传了最后一个序号），直接退出循环
        if store.is_terminal(task_id):
            return

        # 3. 无新事件时短休眠或等待 Pub/Sub 通知，同时可定期发送注释心跳保活
        await asyncio.sleep(0.5)
```

把补发和追踪收敛在同一个 `cursor = ev["seq_id"]` 推进循环里，可以避免“先查历史再订实时队列”时容易漏掉临界时间窗里那条事件的竞态问题。前端消费这段 SSE 流时，每收到一条消息就把本地记录的 `lastSeqId` 更新为 `ev.seq_id` 并做幂等去重（若 `ev.seq_id <= lastSeqId` 直接跳过）。排查“刷新后某个状态卡片丢了”时，只需对比浏览器 Network 面板发出请求里的 `Last-Event-ID` 和服务端实际下发的 `id:` 序列，就能立刻定位断点是否对齐。

对于页面整页刷新的场景，单靠原生 `EventSource` 内存里的自动重连是不够的——因为整页重载会清空 JS 内存。前端可以把 `last_seq_id` 随 `task_id` 一起暂存在 `sessionStorage` 里；页面刷新挂载后先读取 `sessionStorage` 中的断点去重连，或者直接从 `after_seq=0` 快速回放一次该任务的持久化事件流来重建界面状态。

---

## 前端状态契约：不再只有一个聊天文本框

当后台吐出的是结构化事件，前端就不需要把步骤状态、参考文献和审批按钮混写在同一段 Markdown 文本里。建议在接口契约中明确前端需要处理的四类核心事件：

| `event_type` | 核心 `payload` 字段 | 前端界面对应渲染与交互动作 |
| --- | --- | --- |
| `step_started` | `step_name`, `progress_text` | 更新顶部或侧边步骤条状态（如“正在核对合同条款 3/10”），展示思考与执行中状态 |
| `citation` | `doc_id`, `title`, `excerpt`, `page` | 在右侧或抽屉里追加可点击的来源卡片，点击展开对应制度/合同原文片段 |
| `approval_required` | `proposal_id`, `proposal_hash`, `amount`, `summary` | 渲染冻结摘要的审批卡片；点击确认时携带 `proposal_hash`，按钮立即置灰防连点 |
| `completed` / `failed` | `final_report` 或 `error_message` | 结束加载态，锁定最终报告视图，关闭当前 SSE 重连逻辑 |

其中审批卡片的防重提交尤为关键：前端点击“确认审批”后，除了立刻把按钮设为 `submitting` 禁用状态，还要把服务端下发的 `proposal_hash` 和一次性动作 ID 一起回传给审批接口。哪怕页面刷新后重放了 `approval_required` 事件，前端也应结合任务最新状态判断该提案是否已处理，已处理则直接显示“已确认”，不再开放重复点击。

---

## 任务状态机与 Worker 异常重启边界

把执行挪到后台 Worker 后，任务主表需要维护一组清晰的状态流转，配合事件日志共同工作：

| 任务主状态 | 触发时机 | 前端展示与重连行为 |
| --- | --- | --- |
| `queued` | 提交接口落库并入队成功 | 显示“排队等待执行”，打开 SSE 连接等待 `seq_id=1` |
| `running` | Worker 抢占到任务并开始推理 | 按 `step_started` 与 `citation` 实时更新步骤与引用抽屉 |
| `waiting_approval` | Agent 触发写操作提案并暂停 | 渲染不可变审批卡片，等待人工操作或外部回调恢复执行 |
| `completed` / `failed` | Worker 写完终态事件 | 渲染最终报告或错误提示，关闭 SSE 自动重连 |

如果 Worker 进程在执行到第 3 步时意外重启，队列在超时后把任务重新投递给另一个 Worker，新的 Worker 必须先读取任务当前已保存的检查点或最新 `seq_id`，避免从第 1 步重新向模型和用户发送重复的 `step_started` 事件。只有把“任务主表状态”和“事件流序号”放在同一个存储事务或原子操作里推进，前端在任何时刻刷新页面才能看到一致的结果。

---

## 验证思路与清理边界

在离线测试替身环境中，可以重点验证以下四个场景：

1. **防重提交断言**：使用相同的 `idempotency_key` 连续调用两次 `submit_audit_task`，断言第二次返回 `deduplicated=True` 且队列里只入队了一次。
2. **断点补发断言**：预先在测试存储里写入 `seq_id` 为 1、2、3、4 的四条事件，传入 `last_event_id=2` 调用 `stream_task_events`，断言输出帧仅包含 `id: 3` 和 `id: 4`，顺序完整且第 4 条为 `completed` 时流正常关闭。
3. **跨刷新状态还原断言**：模拟前端清空内存状态后，拿着原 `task_id` 与 `last_event_id=0` 重新拉取全量事件，验证前端状态机能够重新拼出相同的进度条、引用列表和审批卡片状态。
4. **重复事件去重断言**：连续投递两次相同 `seq_id` 的 `citation` 事件，验证前端状态机只保留一条引用卡片。

实际部署时还需明确事件日志的存储边界：事件流不能无限期保留在 Redis 或数据库热表里。通常需要为已完成任务的事件流水设置保留窗口（例如 24 小时或 7 天后清理归档），同时保留任务主表里的最终摘要快照；当用户打开超过保留期的历史任务链接时，界面直接降级读取最终快照，而不是依赖已过期的 SSE 事件流。

另外，如果后端采用多实例水平扩展，SSE 网关节点与执行任务的后台 Worker 往往不在同一台机器上。此时 `stream_task_events` 不能依赖本机内存变量唤醒新事件，而应读取共享数据库或订阅 Redis Pub/Sub 通道通知，再按 `seq_id` 从共享存储补拉具体载荷，才能保证用户在任意一台网关重连都能拿到连续事件。

对前端而言，建议把 SSE 重连逻辑限制为有限次数的指数退避（例如最多重试 5 次），并在收到 HTTP `401`/`403`/`404` 或服务端下发 `completed`/`failed` 终态事件后立即停止重连，避免页面在后台空跑无效请求打满网关连接数。
