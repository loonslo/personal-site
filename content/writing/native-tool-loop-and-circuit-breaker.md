---
title: Agent 究竟怎么调用工具？——从零手写带 Schema 校验与防死循环的 Tool Loop
type: tutorial
date: 2026-11-17
updated: 2026-11-30
series: ai-app-engineering
chapter: 4.1
order: 9
summary: 手写带参数 Schema 校验、错误回传自愈与最大步数熔断的原生 Tool Loop，控制 Agent 工具调用边界。
draft: false
---
在很多 Agent 框架的宣传文案里，自主智能体被描绘成一种近乎拥有自我意识的系统。
开发人员只需要给它挂上一堆 Python 函数，它就会自己思考、自己规划、自己把复杂的业务搞定。
等到实际把框架引入生产，很多人马上就会遇到一连串现实打击：
模型经常传出类型错误的参数，比如把本该传整数的 ID 传成了空字符串。
当接口报错后，模型不仅没有修复，反而用一模一样的错误参数在死循环里反复重试，短短几分钟刷爆成百上千次 API，耗尽调用额度。
更糟糕的是，框架内部层层封装，堆栈深达几十层，发生故障时根本查不清是模型想调这个函数，还是框架的正则解析出了岔子。

如果把 Agent 身上的黑盒外衣剥开，它的底层核心机制非常简单。
在 [Yao 等人在 ICLR 2023 发表的 ReAct 经典论文](https://arxiv.org/abs/2210.03629) 以及 [Schick 等人的 Toolformer 研究](https://arxiv.org/abs/2302.04761) 中，Agent 的本质就是一个由外部宿主程序控制的有限状态循环：推理（Reasoning）与行动（Acting）。

这一篇我们脱离任何外部 Agent 库，纯手写一个能够注册业务工具、执行 JSON Schema 强校验、支持参数自愈纠错并具备步数硬上限物理熔断的原生 Tool Loop。

---

## 模型其实从来不会真正“执行”代码

理解工具调用的第一步，是明确语言模型的物理边界。
大模型本质上是一个基于概率预测下一个 Token 的文字引擎。
它不能主动发网络请求，不能连接数据库，更不能在它的进程里直接运行你的 Python 函数。

所谓的工具调用，是由宿主程序（我们的代码）与模型协同完成的一场协议交互。
宿主程序在请求模型时，把一组工具的名字、说明和参数要求（JSON Schema）格式化后塞给模型。
模型经过推理，输出一段结构化文本，表达它的意图：“我需要调用 `get_invoice` 工具，参数是 `{'invoice_id': 'INV-001'}`”。
宿主程序捕获到这段意图，在本地解析参数并真正执行 Python 函数。
执行拿到结果后，宿主程序把结果以 `role="tool"` 的消息身份再次追加进对话历史，重新调用模型。
模型看到工具返回的数据，继续组织下一段回复，或者决定发起下一个工具调用。

因此，工具调用的安全性、稳定性和容错能力，百分之百取决于宿主程序的 Tool Loop 写得有多严密。

---

## 为什么不能无限信任模型的参数

模型生成的参数本质上是概率抽样的结果。
即使在提示词里三令五申“必须传递 invoice_id 且不能为空”，在面对复杂的长文本上下文时，模型依然可能漏掉某个关键字段。

如果宿主程序直接把模型给的字典当作关键字参数解包喂给业务函数：

```python
func(**model_args)
```

一旦缺少参数，Python 会直接抛出 `TypeError: missing required argument` 导致整个服务崩溃中断。

稳妥的宿主循环必须在调用底层函数之前进行 Schema 校验。
当发现参数缺失或格式不合法时，不要直接让程序崩溃，而是把具体的错误原因转成文本消息回填给大模型：
`"工具参数错误: 缺少必填参数 'invoice_id'，请补充后重试"`。
模型看到这条工具执行报错，在下一轮推理时会根据上下文自动纠正参数。
这种自我纠错与自愈能力，是构建鲁棒 Agent 的关键细节。

---

## 步数预算：防止模型刷爆信用卡

Agent 系统最致命的线上事故是死循环。
有时候外部接口返回了一个意料之外的错误码，模型误以为是网络抖动，不断发起重试。
如果宿主程序用 `while True` 来驱动工具循环，Agent 就会陷入永无止境的自言自语。
每一次循环都在往上下文里追加 Token，随着上下文越来越长，单次请求的费用呈指数级飙升。

在工程实践中，必须为每次 Agent 任务设置物理步数预算（Turn Budget）。
例如设置 `max_turns = 5`。
一旦循环计数器超过这个阈值，无论模型多么坚决地想要继续调用工具，宿主循环必须强行截断，物理抛出 `MaxTurnsExceededError` 熔断退出，并触发告警让工程师介入排查。

---

## 原生 Tool Loop 完整实现

下面是完整的原生 ReAct 控制循环代码。
包含参数校验、自愈回填和物理熔断。

```python
from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any, Callable, Dict, List, Optional


class MaxTurnsExceededError(RuntimeError):
    """当 Agent 执行步数超过硬上限时抛出的熔断异常。"""
    pass


@dataclass
class ToolDefinition:
    """工具元数据与执行契约。"""
    name: str
    description: str
    parameters_schema: Dict[str, Any]
    func: Callable[..., Any]

    def validate_and_execute(self, arguments: Dict[str, Any]) -> Any:
        """根据 Schema 校验参数并安全执行。"""
        required = self.parameters_schema.get("required", [])
        for field in required:
            if field not in arguments:
                raise ValueError(f"缺少必填参数: '{field}'")
        return self.func(**arguments)


@dataclass
class AgentMessage:
    """标准消息结构体。"""
    role: str  # system, user, assistant, tool
    content: str = ""
    tool_calls: Optional[List[Dict[str, Any]]] = None
    tool_call_id: Optional[str] = None


class NativeAgent:
    """不依赖任何第三方框架的原生 ReAct 执行器。"""

    def __init__(
        self,
        tools: List[ToolDefinition],
        model_client: Any,
        system_prompt: str = "",
        max_turns: int = 5
    ):
        self.tools = {t.name: t for t in tools}
        self.model_client = model_client
        self.system_prompt = system_prompt
        self.max_turns = max_turns

    def run(self, user_prompt: str) -> str:
        """执行观察-思考-行动循环。"""
        messages: List[AgentMessage] = []
        if self.system_prompt:
            messages.append(AgentMessage(role="system", content=self.system_prompt))
        messages.append(AgentMessage(role="user", content=user_prompt))

        turn_count = 0

        while turn_count < self.max_turns:
            turn_count += 1
            
            # 驱动模型生成下一步决策
            response = self.model_client.generate(messages, list(self.tools.values()))

            # 如果模型没有提出工具调用，说明已经得到最终回复
            if not response.tool_calls:
                return response.content

            # 将助手的思考与工具调用意图追加进历史
            messages.append(response)

            # 遍历并执行本次所有的工具调用意图
            for tool_call in response.tool_calls:
                call_id = tool_call.get("id", "call_default")
                fn_name = tool_call.get("name", "")
                raw_args = tool_call.get("arguments", {})

                if fn_name not in self.tools:
                    tool_output = f"错误: 找不到工具 '{fn_name}'，请检查工具名称。"
                else:
                    tool = self.tools[fn_name]
                    try:
                        args = json.loads(raw_args) if isinstance(raw_args, str) else raw_args
                        result = tool.validate_and_execute(args)
                        tool_output = json.dumps(result, ensure_ascii=False)
                    except Exception as exc:
                        # 捕获参数或业务错误，将错误原因以文本形态传回上下文，引导模型自愈
                        tool_output = f"工具参数或执行错误: {str(exc)}。请修正后重试。"

                # 记录工具执行输出
                messages.append(AgentMessage(
                    role="tool",
                    content=tool_output,
                    tool_call_id=call_id
                ))

        raise MaxTurnsExceededError(
            f"Agent 执行步数超过物理硬上限 ({self.max_turns} 步)，已强行截断，防止死循环耗尽预算。"
        )
```

这段代码把工具调用的控制权牢牢握在宿主程序手里。
在 `validate_and_execute` 内部，任何缺失参数都会被转化为包含字段名的明确错误。
在 `try...except` 块中，我们将异常捕获并格式化为 `role="tool"` 的提示信息回填给上下文，而不是任由异常击穿进程。
下游的业务端在捕获到 `MaxTurnsExceededError` 时，可以直接返回降级兜底提示，或者把当前任务挂起转交给人工审核。
线上排障时，只需要打印 `messages` 列表，每一步模型想调什么工具、传了什么参数、工具返回了什么报错，时间线一目了然。
