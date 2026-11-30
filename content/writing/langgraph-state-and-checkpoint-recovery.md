---
title: 服务器重启后，Agent 为什么丢失工作进度？——LangGraph 状态图与 Postgres Checkpointer
type: tutorial
date: 2026-11-19
updated: 2026-11-30
series: ai-app-engineering
chapter: 4.3
order: 11
summary: 用 LangGraph 状态图与 Postgres Checkpointer 持久化中间状态，实现服务重启后按 thread_id 断点恢复。
draft: false
---
在本地写 Demo 时，一个 Agent 跑完通常只需要十几秒，所有状态存在 Python 变量或者一个简单的内存字典里就足够了。
但在真实的生产环境里，企业级工单流转或者复杂发票审核往往是一个长耗时过程。
Agent 提取了发票信息、校验了报销标准后，可能需要等待外部网银或者三方税务接口的回执，整个流程跨越几分钟甚至几小时。
如果在这段等待期间，K8s 容器发生了日常滚动更新，或者主机突发网络闪断导致进程退出，保存在进程内存里的执行现场就会瞬间归零。
用户重新刷新页面时，只能看到一个僵死的转圈状态，后台必须从第一步重新再跑一遍，重复扣减模型 Token，甚至造成业务重复提交。

要让 Agent 具备长流程的生存能力，必须把内存状态与执行进程彻底解耦。
在 [Packer 等人关于长期记忆与状态持久化架构的 MemGPT 研究](https://arxiv.org/abs/2310.08560) 以及 [LangGraph 状态图持久化官方设计规范](https://langchain-ai.github.io/langgraph/) 中，现代 Agent 框架采用了一种标准的状态机设计范式：将系统执行拆解为离散的状态图节点（Nodes），并在每个节点执行完毕的边界处，将当前全量状态以快照形式持久化保存至可靠数据库（如 PostgreSQL Checkpointer）。

这一篇我们将透视 LangGraph 状态恢复的底层原理，纯手写一个具备检查点持久化（Checkpoint Storage）与断电后凭 `thread_id` 无损恢复执行的状态机引擎。

---

## 为什么传统脚本难以应对故障恢复

在面向过程的代码里，业务逻辑通常是一条直线走到底：

```python
invoice_data = parse_invoice(pdf_file)
validation_result = check_policies(invoice_data)
approval_ticket = create_ticket(validation_result)
```

这种直铺式代码在遇到中途崩溃时有致命弱点。
如果程序在 `create_ticket` 挂了，系统根本不知道前面的 `invoice_data` 算到了哪一步。
唯一的补救措施是整个函数从头重试一次。
如果前面已经向外部三方接口发起了扣费或者短信通知，从头重试就会直接引发灾难性的重复调用。

状态图（StateGraph）的核心思想是把线性流程切分成具有明确输入输出契约的节点（Node）。
整个系统的状态不是散落在各个局部变量里，而是收敛在一个共享的全局状态字典（State）中。
每一个节点只接收当前的状态副本，进行局部更新后返回新的状态。
更关键的是，在两个节点交接的间隙，框架提供了一个物理切入点：检查点（Checkpoint）。

---

## 检查点（Checkpointer）的数据库模型

Checkpointer 的物理形态非常朴素，它本质上就是关系型数据库（如 Postgres）中的一张快照流水表。
一张标准的检查点表通常包含四个核心字段：
`thread_id`：当前任务会话的唯一业务标识，例如工单编号或者报销单号。
`checkpoint_id`：单调递增的版本序号，每走完一个节点自增一次。
`step_name`：刚刚执行结束的节点名称。
`state_payload`：当前全量状态序列化后的 JSON 字符串。

有了这张表，每一次节点执行都会在数据库里留下一条不可篡改的确定性快照。
当进程崩溃重启时，宿主程序不需要盲目猜测进度。
只需要拿着 `thread_id` 到数据库里查询 `checkpoint_id` 最大的一行记录，把 `state_payload` 反序列化为 Python 字典。
程序立刻获知上一个完成的节点是什么、当前的账目数据是什么，接着执行下一个预定节点即可。

---

## 状态图与持久化检查点代码实现

下面是完整的状态图引擎与持久化检查点实现。

```python
from __future__ import annotations

import copy
import json
from dataclasses import dataclass
from typing import Any, Callable, Dict, List, Optional, Tuple


@dataclass
class CheckpointRecord:
    """持久化存储的检查点记录，对应数据库单行记录。"""
    thread_id: str
    checkpoint_id: int
    step_name: str
    state_payload: str  # 序列化后的 JSON 字符串


class CheckpointStorage:
    """模拟持久化存储（对应生产环境的 Postgres checkpointer 表）。"""

    def __init__(self):
        # 存储映射：(thread_id, checkpoint_id) -> CheckpointRecord
        self.records: Dict[Tuple[str, int], CheckpointRecord] = {}

    def save(self, thread_id: str, checkpoint_id: int, step_name: str, state: Dict[str, Any]) -> None:
        """持久化保存状态快照。"""
        serialized = json.dumps(state, ensure_ascii=False)
        self.records[(thread_id, checkpoint_id)] = CheckpointRecord(
            thread_id=thread_id,
            checkpoint_id=checkpoint_id,
            step_name=step_name,
            state_payload=serialized
        )

    def load_latest(self, thread_id: str) -> Optional[Tuple[int, str, Dict[str, Any]]]:
        """按 thread_id 加载最新的检查点快照。
        
        返回 (checkpoint_id, step_name, state_dict)。
        """
        thread_records = [rec for rec in self.records.values() if rec.thread_id == thread_id]
        if not thread_records:
            return None

        # 取当前线程下版本号最大的最新快照
        latest = max(thread_records, key=lambda r: r.checkpoint_id)
        state_dict = json.loads(latest.state_payload)
        return latest.checkpoint_id, latest.step_name, state_dict


class StatefulWorkflow:
    """基于持久化检查点的状态工作流执行器。"""

    def __init__(self, storage: CheckpointStorage):
        self.storage = storage
        self.nodes: Dict[str, Callable[[Dict[str, Any]], Dict[str, Any]]] = {}

    def add_node(self, name: str, func: Callable[[Dict[str, Any]], Dict[str, Any]]) -> None:
        self.nodes[name] = func

    def run_step(
        self,
        thread_id: str,
        step_name: str,
        input_state: Optional[Dict[str, Any]] = None
    ) -> Dict[str, Any]:
        """单步执行指定节点并在完成后立即落盘。"""
        latest_cp = self.storage.load_latest(thread_id)
        
        if latest_cp is None:
            checkpoint_id = 1
            current_state = copy.deepcopy(input_state or {})
        else:
            prev_cp_id, _, prev_state = latest_cp
            checkpoint_id = prev_cp_id + 1
            current_state = copy.deepcopy(prev_state)
            if input_state:
                current_state.update(input_state)

        if step_name not in self.nodes:
            raise ValueError(f"未知节点: {step_name}")

        # 执行业务节点逻辑
        node_func = self.nodes[step_name]
        updated_state = node_func(current_state)

        # 节点执行完成，立即持久化落盘
        self.storage.save(
            thread_id=thread_id,
            checkpoint_id=checkpoint_id,
            step_name=step_name,
            state=updated_state
        )

        return updated_state

    def resume_from_crash(self, thread_id: str, next_step_name: str) -> Dict[str, Any]:
        """发生宕机或重启后，从最新检查点无缝恢复并继续执行下一个节点。"""
        latest = self.storage.load_latest(thread_id)
        if latest is None:
            raise RuntimeError(f"未找到 thread_id '{thread_id}' 的历史检查点，无法恢复。")

        # 直接从断点状态继续执行
        return self.run_step(thread_id, next_step_name)
```

这段代码揭示了 LangGraph 等现代状态图框架的核心本质。
在每一个节点执行结束后，`self.storage.save` 会同步落盘当前快照。
在发生宕机时，即便原来的应用实例内存彻底蒸发，新拉起的进程只需要调用 `resume_from_crash` 并传入之前的 `thread_id`，就能瞬间重建上一刻的数据现场。
下游的服务接口在拿到恢复后的状态字典时，完全感知不到中间经历过一次崩溃。
在排查复杂分支逻辑时，检查点流水表相当于一份天然的系统审计录像，可以随意回溯任意时间步的系统状态。
