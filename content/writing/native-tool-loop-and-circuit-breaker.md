---
title: Agent 究竟怎么调用工具？——手写带防错与步数限制的原生 Tool Loop
type: tutorial
date: 2026-11-16
series: ai-app-engineering
chapter: 3.1
order: 11
summary: 手写原生 Tool Loop，结合只读白名单、参数自纠、输出裁剪、死循环检测与 max_steps 熔断。
draft: false
---

在企业报销平台里，员工经常会问这类问题：“我上个月去上海出差的 480 元住宿发票报销到了哪一步，有没有超过城市标准？”这类问题靠纯提示词答不出来，因为答案不在模型权重里，而在业务数据库和差旅规则表里。

如果只是按最小做法把几个业务函数注册给模型、写个 `while True` 循环就接进服务，上线后很快会遇到三类故障：模型传错参数类型让服务端直接抛出 `TypeError` 崩溃；模型连续五六轮传一模一样的参数反复查同一条记录，把单次请求拖到超时；或者工具一次返回两百行差旅明细，把上下文窗口撑爆。

其实模型并不会自己执行任何本地代码。所谓“工具调用”，本质上是应用程序和模型之间的一轮轮结构化对话。只要把循环拆清楚，把校验、白名单和步数熔断放在本地代码里，就能把绝大多数失控挡在门外。

---

## 模型到底是怎么“调用”工具的

用原生 `openai` SDK 调用兼容接口时，服务端把工具名称、用途说明和参数 JSON Schema 放进 `tools` 参数里一并发送。模型如果判断现有信息足够回答，就会直接返回普通文本，此时 `finish_reason` 为 `"stop"`；如果判断需要外部数据，它会在返回体里带上 `tool_calls` 列表，里面写明它想调哪个函数、传入什么 JSON 字符串参数。

接下来的动作完全由应用程序控制：本地代码解析参数、执行对应函数、把执行结果包装成 `role="tool"` 的消息，连同上一轮带有 `tool_calls` 的 `assistant` 消息一起追加到 `messages` 里，再发一次请求给模型。这个“模型思考 → 本地执行 → 结果回填”的往返过程，就是一个完整的 Tool Loop。

正因为执行权在本地，所有边界检查都必须由应用程序自己承担，不能指望模型自觉遵守规则。

---

## 第一道防线：只读白名单与参数自纠

让模型直接调用“发起打款”或“修改报销单状态”这类写操作函数，在生产环境里风险极高。一旦对话里混入带有诱导文本的报销单备注，模型就可能被误导去触发敏感动作。工具循环的第一原则，是在注册表里严格限制为只读查询工具，把写操作隔离到独立的人工审批流程中。

即便开放的只是只读工具，模型生成的 `function.arguments` 也经常出问题：比如把金额写成带货币符号的字符串，或者漏掉必填字段，甚至偶尔拼出不合法的 JSON。如果直接 `json.loads()` 后丢进函数，一旦报错，整个接口就返回 500 了。

更好的做法是用 Pydantic 对参数做严格校验；校验失败时不要直接抛异常终止请求，而是把清晰的错误说明作为 tool message 回填给模型，让它在下一轮自行修正参数：

```python
import json
from typing import Any, Callable
from pydantic import BaseModel, Field, ValidationError

class InvoiceQueryArgs(BaseModel):
    # 限制发票号长度，防止模型把整段自然语言塞进查询参数
    invoice_id: str = Field(..., min_length=4, max_length=32)

class TravelStandardArgs(BaseModel):
    city: str = Field(..., min_length=2, max_length=20)
    level: int = Field(..., ge=1, le=10)

def query_invoice_status(args: InvoiceQueryArgs) -> dict[str, Any]:
    return {"invoice_id": args.invoice_id, "status": "PENDING_FINANCE", "amount": "480.00"}

def get_travel_standard(args: TravelStandardArgs) -> dict[str, Any]:
    return {"city": args.city, "level": args.level, "hotel_limit_cny": "500.00"}

# 白名单仅注册只读查询工具，打款等写操作绝不放入此映射
READONLY_TOOLS: dict[str, tuple[type[BaseModel], Callable[[Any], dict[str, Any]]]] = {
    "query_invoice_status": (InvoiceQueryArgs, query_invoice_status),
    "get_travel_standard": (TravelStandardArgs, get_travel_standard),
}

def execute_readonly_tool(tool_name: str, raw_arguments: str) -> str:
    """校验工具名与参数，出错时返回结构化错误 JSON 供模型纠偏（教学示例）。"""
    if tool_name not in READONLY_TOOLS:
        return json.dumps({"ok": False, "error": "tool_not_allowed", "tool": tool_name}, ensure_ascii=False)
    schema_cls, handler = READONLY_TOOLS[tool_name]
    try:
        validated_args = schema_cls.model_validate(json.loads(raw_arguments))
    except (json.JSONDecodeError, ValidationError) as exc:
        # 把具体出错字段返回给模型，让它在下一轮自行修正，而不是让接口崩溃
        return json.dumps({"ok": False, "error": "invalid_arguments", "detail": str(exc)}, ensure_ascii=False)
    return json.dumps({"ok": True, "data": handler(validated_args)}, ensure_ascii=False)
```

这段代码把“白名单拦截”和“Pydantic 校验”都收敛在 `execute_readonly_tool` 的返回值里。下游循环不需要捕获校验异常，只要把返回的 JSON 字符串原样塞进 `role="tool"` 消息即可；模型看到 `"error": "invalid_arguments"` 和具体字段提示后，通常能在下一轮改用正确类型重新发起调用。排查线上问题时，只要在日志里检索 `"tool_not_allowed"` 或 `"invalid_arguments"` 的出现频率，就能迅速判断是工具描述写得含糊，还是有人在尝试诱导模型调用未授权函数。

---

## 第二道防线：输出裁剪与重复循环检测

只防单次调用还不够，长对话和多轮查询里还会遇到两类问题：一是工具返回体过大（比如一次性吐出几百条报销明细），回填后直接把上下文撑爆；二是外部接口返回某张发票不存在，但模型连续用相同的参数反复查询，把请求预算耗干。

先把“输出截断”和“重复调用签名”拆成两个小工具函数，方便单独测试和复用：

```python
import json

def truncate_tool_output(raw_text: str, max_chars: int = 2000) -> str:
    """裁剪过长的工具输出，防止单次结果撑爆模型上下文。"""
    if len(raw_text) <= max_chars:
        return raw_text
    # 保留前缀结构并显式标注截断，避免模型误以为拿到了全量明细
    return raw_text[:max_chars] + "\n...[TRUNCATED: 仅保留前 2000 字符]"

def build_call_signature(tool_name: str, raw_arguments: str) -> tuple[str, str]:
    """生成规范化调用签名，避免键顺序或空格差异绕过重复检测。"""
    try:
        canonical = json.dumps(json.loads(raw_arguments), sort_keys=True, ensure_ascii=False)
    except json.JSONDecodeError:
        canonical = raw_arguments.strip()
    return (tool_name, canonical)
```

单独抽出 `build_call_signature` 是为了解决 JSON 键顺序不一致的问题：模型第一轮传 `{"city":"上海","level":3}`，第二轮传 `{"level": 3, "city": "上海"}`，字符串看起来不同，实际参数完全一样。通过 `sort_keys=True` 规范化之后，下游循环就能准确认出重复调用；线上排查时把签名打进追踪日志，也能直接看出模型到底卡在哪个参数组合上。

---

## 第三道防线：带 `max_steps` 硬上限的主循环

有了白名单执行器、签名函数和裁剪函数，原生 `openai` SDK 的主循环可以写得很紧凑：

```python
from typing import Any

def run_readonly_tool_loop(
    client: Any, *, model: str, messages: list[dict[str, Any]],
    tools_schema: list[dict[str, Any]], max_steps: int = 6,
) -> dict[str, Any]:
    """带步数上限与重复熔断的原生 Tool Loop（教学示例）。"""
    last_sig: tuple[str, str] | None = None
    repeat_count = 0

    for step in range(1, max_steps + 1):
        # temperature=0.0 尽量保持工具选择与参数生成的稳定性
        resp = client.chat.completions.create(
            model=model, messages=messages, tools=tools_schema, temperature=0.0
        )
        msg = resp.choices[0].message
        if not msg.tool_calls:
            return {"status": "completed", "steps_used": step, "answer": msg.content or ""}

        # 必须先追加带有 tool_calls 的 assistant 消息，再逐条追加对应的 tool 消息
        messages.append(msg.model_dump(exclude_none=True))
        for tc in msg.tool_calls:
            sig = build_call_signature(tc.function.name, tc.function.arguments)
            repeat_count = repeat_count + 1 if sig == last_sig else 1
            last_sig = sig
            if repeat_count >= 2:
                return {"status": "degraded", "reason": "repeated_tool_call", "steps_used": step}

            raw_out = execute_readonly_tool(tc.function.name, tc.function.arguments)
            messages.append({
                "role": "tool", "tool_call_id": tc.id,
                "content": truncate_tool_output(raw_out),
            })

    return {"status": "degraded", "reason": "max_steps_exceeded", "steps_used": max_steps}
```

这里把 `max_steps` 硬上限和 `repeat_count >= 2` 结合起来用：`max_steps` 负责兜住总成本和延迟上限，重复检测负责在模型原地打转的第 2 步就提前止损，不用傻等跑满 6 步。下游 API 收到 `status == "degraded"` 时，可以根据 `reason` 字段给前端展示降级提示或转人工工单，而不是向用户抛出 500 错误。排查任务中途终止的原因时，结合日志里的 `steps_used` 和 `reason` 就能区分是预算不够还是查询死循环。

---

## 如何用离线替身验证这些防线

验证 Tool Loop 不应直接依赖远程大模型，因为真实模型输出有波动，很难稳定复现参数格式错误或连续重复调用。离线测试时可以构造一个假客户端替身，按顺序返回脚本化的响应对象：

- **纠偏测试**：替身第 1 轮返回 `{"invoice_id": "1"}`（触发 `min_length=4` 失败），断言业务查询函数未被调用，且发给第 2 轮模型的 `messages` 末尾包含 `role="tool"` 与 `"invalid_arguments"`；第 2 轮替身修正参数后正常结束。
- **白名单测试**：替身请求调用未注册的 `execute_payout`，断言返回内容包含 `"tool_not_allowed"`，确认敏感函数不可能被触达。
- **循环熔断与上限测试**：替身连续两次返回完全相同的 `query_invoice_status` 调用，断言在第 2 次调用前返回 `status="degraded"` 且 `reason="repeated_tool_call"`；再让替身每次换不同参数查询直到第 7 轮，断言在 `max_steps=6` 时退出并返回 `"max_steps_exceeded"`。
- **输出裁剪测试**：模拟工具返回 5000 个字符的字符串，断言回填给模型的 `tool` 消息长度不超限且带有截断标记。

---

## 边界与适用范围

手写原生 Tool Loop 代码量少、调用链透明，也不依赖重型编排框架。对于单次对话内完成的只读问答、查单据、查制度这类短任务，这套实现已经够用了。

它的边界也很明确：所有对话消息和步数计数都只活在当前请求的进程内存里。一旦任务需要跨越几十分钟甚至几天（比如等待财务主管点击审批），或者服务发布重启导致当前 Worker 进程被杀掉，内存里的 `messages` 就会全部丢失，只能从头重来。需要跨重启持久化工作进度时，就需要引入专门的状态图与检查点机制。
