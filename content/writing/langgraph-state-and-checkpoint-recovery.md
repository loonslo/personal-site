---
title: 服务器重启后，Agent 为什么丢失工作进度？——LangGraph 状态图与检查点恢复边界
type: tutorial
date: 2026-11-17
series: ai-app-engineering
chapter: 3.2
order: 12
summary: 用 LangGraph TypedDict 状态图与持久化 Checkpointer 按 thread_id 恢复长流程并守住幂等边界。
draft: false
---

在企业报销平台里，一条复杂的差旅报销单要经过多步审核：先核对电子发票真伪和金额，再比对员工职级对应的城市住宿与餐补标准，如果发现超标或异常，还要挂起工单等待部门主管复核。

如果把这套流程写在一个普通的内存函数或原生 `while` 循环里，只要执行到一半遇到服务发布重启、容器 OOM 被杀，或者只是等待主管审批的几个小时里进程回收，前面已经花掉的模型推理结果和中间判断就全没了。下次请求进来，系统只能从第一步重新查发票、重新调大模型。

把时间线拉近看，故障通常是这样发生的：Worker 进程在第 1 步拿到发票核验结果，刚把数据放进局部变量，第 2 步去查差旅政策时遇到下游超时或容器缩容被杀。因为所有中间变量只存在内存栈里，新拉起的进程拿不到任何上下文，只能当成全新请求重新来过。

---

## 什么时候才值得引入 LangGraph

并不是所有 AI 功能都需要状态图框架。如果业务只是单轮问答、固定两步的文本提取，或者几秒内就能跑完的只读工具查询，直接用原生 SDK 加普通 Python 函数更简单，排查链路也更直白。

只有在流程满足以下三个条件之一时，引入 LangGraph 才划算：

- **步骤间有条件分支和回退**：例如政策比对通过后直接结束，超标则转入人工复核分支。
- **任务需要长时间暂停并唤醒**：流程在中间某个节点停住，等几小时后外部审批完成再继续往下走。
- **故障恢复要求跳过已完成步骤**：进程崩溃重启后，希望从上一个已经完成的节点接着执行，而不是从头重调一遍大模型和外部接口。

LangGraph 的核心思路，是把流程拆成显式的状态（State）、节点（Node）和边（Edge），并在每个节点执行完后由检查点器（Checkpointer）把状态快照落盘。

---

## 用 `TypedDict` 与条件边定义报销审核图

把过程状态显式声明出来，是保证可恢复的前提。下面的教学示例定义了一个报销审核状态 `ReviewState`，并用 `Annotated` 为日志列表指定累加归约器（reducer）：

```python
import operator
from typing import Annotated, Literal, TypedDict

class ReviewState(TypedDict):
    # 业务主键，用于关联外部报销单与隔离租户
    tenant_id: str
    claim_id: str
    amount_cny: str
    # 使用 operator.add：每个节点只需返回新增的审核记录，框架会自动追加合并
    audit_notes: Annotated[list[str], operator.add]
    invoice_verified: bool
    policy_passed: bool
    status: str

def verify_invoices(state: ReviewState) -> dict:
    # 教学示例：模拟票据核验节点，只返回发生变化的增量字段
    return {
        "invoice_verified": True,
        "audit_notes": [f"发票核验通过：报销单 {state['claim_id']}"],
        "status": "INVOICE_VERIFIED",
    }

def check_policy(state: ReviewState) -> dict:
    # 教学示例：假设金额超过 1000 元需要主管复核
    passed = float(state["amount_cny"]) <= 1000.0
    note = "符合差旅标准" if passed else "超出常规标准，需主管复核"
    return {
        "policy_passed": passed,
        "audit_notes": [note],
        "status": "POLICY_CHECKED",
    }

def route_after_policy(state: ReviewState) -> Literal["auto_approve", "supervisor_review"]:
    # 条件边函数只读状态并决定下一跳节点名称，不做外部 I/O
    if state["policy_passed"]:
        return "auto_approve"
    return "supervisor_review"
```

这样写有两个实际考虑。第一，节点只返回增量字典，不直接原地修改传入的 `state["audit_notes"]`。配合 `Annotated[list[str], operator.add]`，框架在每次节点完成后做统一归并，避免并发分支或重试时把历史日志覆盖掉。第二，下游接口想向前端展示当前卡在哪里，直接读取检查点里的 `status` 和 `audit_notes` 即可。排查流转异常时，只要把 `route_after_policy` 依赖的字段值打印出来，就能确认路由分支为什么走偏，不用去翻整个模型上下文。

---

## 接入 `Checkpointer` 与按 `thread_id` 恢复

定义好节点和边之后，在编译图（`compile`）时传入持久化检查点器。生产环境通常使用 PostgreSQL 后端的 `PostgresSaver`（需要单独安装 `langgraph-checkpoint-postgres` 并在启动时初始化表结构），每次调用必须传入稳定的 `thread_id`：

```python
from langgraph.graph import END, START, StateGraph

def auto_approve(state: ReviewState) -> dict:
    return {"status": "AUTO_APPROVED", "audit_notes": ["系统自动审批通过"]}

def supervisor_review(state: ReviewState) -> dict:
    return {"status": "WAITING_SUPERVISOR", "audit_notes": ["已提交主管待复核"]}

def build_review_graph(checkpointer):
    """构建并编译带有检查点器的报销审核图（教学示例）。"""
    builder = StateGraph(ReviewState)
    builder.add_node("verify_invoices", verify_invoices)
    builder.add_node("check_policy", check_policy)
    builder.add_node("auto_approve", auto_approve)
    builder.add_node("supervisor_review", supervisor_review)

    builder.add_edge(START, "verify_invoices")
    builder.add_edge("verify_invoices", "check_policy")
    # 根据政策比对结果分发到不同终态节点
    builder.add_conditional_edges(
        "check_policy",
        route_after_policy,
        {
            "auto_approve": "auto_approve",
            "supervisor_review": "supervisor_review",
        },
    )
    builder.add_edge("auto_approve", END)
    builder.add_edge("supervisor_review", END)

    # 传入 checkpointer 后，每个节点（superstep）结束都会持久化一次快照
    return builder.compile(checkpointer=checkpointer)

# 生产调用约定：用租户 ID 与报销单 ID 拼接成稳定的 thread_id
# 配合 PostgresSaver 使用时：
# with PostgresSaver.from_conn_string(DB_DSN) as checkpointer:
#     checkpointer.setup()
#     graph = build_review_graph(checkpointer)
#     config = {"configurable": {"thread_id": f"{tenant_id}:{claim_id}"}}
#     result = graph.invoke(initial_state, config=config)
```

把 `thread_id` 固定为 `"{tenant_id}:{claim_id}"`，一方面能保证多租户之间绝对不会串用同一份快照，另一方面让重入恢复有了确定的查找索引。

实际落地时还要注意区分 `MemorySaver` 和 `PostgresSaver`：`MemorySaver` 把状态存在进程内存里，只适合写单元测试，进程一重启数据照样清零；生产环境必须接 `PostgresSaver`，并在应用启动或数据库迁移阶段执行一次 `checkpointer.setup()` 建好检查点表，不要放到每次请求里重复建表。

当 `verify_invoices` 执行完毕，LangGraph 会把最新的 `ReviewState` 和下一步待执行节点 `check_policy` 写入检查点表。假如进程在执行 `check_policy` 的过程中突然崩溃，重启后的新进程只需要拿到同一个 `checkpointer` 和同一个 `config`（带着原来的 `thread_id`），以 `None` 作为输入再次调用 `graph.invoke(None, config=config)`。图引擎会自动从数据库读出上一个已落盘的快照，跳过已经完成并保存过结果的 `verify_invoices`，直接从 `check_policy` 接着往下跑。日常排查卡单问题时，调用 `graph.get_state(config)` 就能看到当前快照里的 `values` 和 `next`（下一个待执行节点列表）。

---

## 检查点恢复的两个硬边界

检查点能解决“进度丢失”，但它不是万能的事务回滚工具。上线前必须清楚下面两个边界：

1. **检查点只能恢复图状态，无法撤销已经发出的外部副作用**  
   LangGraph 是在节点执行成功并返回之后才写入检查点的。假设 `verify_invoices` 节点内部先调了一次外部接口（比如扣减了某项配额或发出了一封通知邮件），紧接着在返回前服务器断电了。因为节点没来得及写检查点，重启恢复后引擎会认为 `verify_invoices` 尚未完成，于是重新再执行一次这个节点——那次外部 HTTP 请求就会被发出去两遍。因此，只要节点里包含写入型外部调用，就必须配合幂等键或前置状态检查，不能指望检查点替你兜底。

2. **节点代码升级时，旧快照存在 Schema 兼容问题**  
   数据库里存的是历史版本代码跑出来的序列化快照。如果某条流程在星期五暂停，周末研发发布新版本时把节点名字从 `check_policy` 改成了 `audit_policy`，或者在节点里直接用 `state["risk_level"]` 去读一个旧快照里根本不存在的新增字段，星期一恢复旧 `thread_id` 时就可能报 `KeyError` 或找不到目标节点。因此，读取后期新增的状态字段时应使用 `state.get("risk_level", "NORMAL")` 提供默认值，涉及节点重命名则应先把旧流程排空，或把版本号编进 `thread_id` 命名空间。

---

## 离线验证重启恢复的思路

验证检查点恢复行为不需要真的去杀 Docker 容器，在本地测试里就可以用“两次构建图实例 + 共享持久层”来模拟重启：

- 准备一个共享的持久化 checkpointer 实例（例如测试用 SQLite checkpointer 或跨实例共享的测试内存存储），在 `verify_invoices` 内部挂一个计数器。
- **第一次运行**：故意让 `check_policy` 在第 1 次被调用时抛出模拟网络异常，验证 `verify_invoices` 计数为 1，且异常中断后 `graph.get_state(config).next` 指向 `("check_policy",)`。
- **模拟重启恢复**：销毁旧的 `graph` 对象，重新调用 `build_review_graph(checkpointer)` 生成全新图实例，用同一个 `thread_id` 传入 `None` 触发恢复。解除故障注入后，断言 `verify_invoices` 的计数器依然是 1（证明没有重跑已完成节点），而 `check_policy` 和后续分支正常跑完。

只要能区分清楚“图内部状态由检查点保护”和“外部世界副作用靠幂等保护”这两件事，LangGraph 的状态持久化就能稳定用在多步异步流程里。至于涉及打款等不可逆操作时如何在人工审批前冻结提案并防止重复执行，需要另一套专门的防重放机制。
