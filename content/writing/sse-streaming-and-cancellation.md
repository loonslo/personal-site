---
title: 浏览器点击“停止”，为什么模型还在生成？——原生 Async SDK 与 SSE 取消传播
type: tutorial
date: 2026-11-10
updated: 2026-12-02
series: ai-app-engineering
chapter: 1.2
order: 2
summary: 前后端中断流式响应时，服务端通过断开检测、心跳超时与资源关闭传播取消信号，避免无效 token 消耗。
draft: false
---
> 代码与测试：`course/1.2/sse_stream.py`、`course/1.2/test_1_2.py`  
> 运行命令：`python -m pytest course/1.2/test_1_2.py -v`

做 AI 问答界面，最直观的体验是像打字机一样逐字往外蹦。这种效果通常靠 Server-Sent Events (SSE) 流式传输实现。

但在接入实际业务时，经常会遇到一个被忽视的资源浪费问题。大模型生成一段完整的制度说明可能需要五到十秒。如果员工在第二秒看到前几个字就发现问错了，随手点击了界面上的“停止生成”，或者直接关掉了浏览器网页。

这时候前端的 HTTP 连接虽然断开了，后端的服务如果还在继续等待大模型吐完剩下的几百个 token，不仅服务器的协程和网络连接一直被占着，调模型的费用也在照常扣除。

Anthropic 在总结[上下文工程实践](https://www.anthropic.com/engineering/effective-context-engineering-for-ai-agents)时提到过长请求的管理问题。服务端在处理长耗时推理时，必须具备感知客户端状态并及时停止生成的能力。

![SSE 流式响应与取消传播链路：浏览器 AbortController 经无缓冲代理与 FastAPI 连接检测中止上游模型生成](/shots/sse-cancellation-propagation.svg)
*从浏览器点击“停止生成”到中止上游模型推理的取消传播路径*

---

## 流式响应的基本结构与缓冲陷阱

普通的 HTTP 接口是等服务端把所有数据准备齐了，一次性把响应正文打包返回。流式响应不同，它建立的是一个保持打开的长连接。服务端每拿到几个 token，就立即按照 SSE 规范推给前端。

SSE 协议非常轻量，本质上就是纯文本流，每条消息以 `data: ` 开头，以两个换行符 `\n\n` 结尾。

我们来看最小的服务端实现，代码在 `course/1.2/sse_stream.py`：

```python
# course/1.2/sse_stream.py
import asyncio
from typing import AsyncGenerator
from fastapi import FastAPI, Request
from fastapi.responses import StreamingResponse

app = FastAPI()

async def mock_llm_stream(prompt: str, chunk_delay: float = 0.05) -> AsyncGenerator[str, None]:
    # 模拟大模型流式输出 token 的异步生成器
    sample_tokens = [
        "根据", "公司", "差旅", "管理", "制度", "规定", "，",
        "市内", "交通", "费用", "可凭", "有效", "发票", "全额", "申请", "报销", "。",
        "请", "核对", "发票", "抬头", "与", "税号", "是否", "准确", "无误", "。"
    ]
    for token in sample_tokens:
        await asyncio.sleep(chunk_delay)
        yield token
```

在把生成器交给 FastAPI 暴露为 HTTP 接口时，有两个必须配置的响应头：

```python
@app.get("/api/chat/stream")
async def chat_stream(request: Request, prompt: str = ""):
    return StreamingResponse(
        sse_event_generator(request, prompt),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",  # 告知反向代理不要缓存分块数据
        }
    )
```

注意这里的 `X-Accel-Buffering: no`。如果服务部署在 Nginx 反向代理后面，Nginx 默认会把后端的响应数据先缓存满一个 buffer（比如 4KB）才发给前端。不加这个响应头，打字机效果就会退化成卡住几秒然后突然蹦出一大段。

---

## 把前端的取消信号传导给服务端

前端在用户点击“停止生成”时，通常调用 `AbortController.abort()` 中断请求。但这只是断开了浏览器与后端服务器之间的 TCP 连接。

如果后端的生成器函数写成普通的死循环，它并不知道连接已经断了，依然会按照原计划把模型吐出的 token 全部消费完。

要让后端停下来，需要在每推送一个 token 前，通过 `request.is_disconnected()` 主动检查客户端连接状态：

```python
async def sse_event_generator(request: Request, prompt: str) -> AsyncGenerator[str, None]:
    try:
        async for token in mock_llm_stream(prompt):
            # 每推一个 token 前，检查客户端是否还在连着
            if await request.is_disconnected():
                # 客户端断开连接，立即退出生成器，释放底层协程
                return
            yield f"data: {token}\n\n"
        yield "data: [DONE]\n\n"
    except asyncio.CancelledError:
        # 当上层任务被强行取消时触发
        raise
```

这里通过 `if await request.is_disconnected(): return` 实现了主动截断。只要检测到底层连接已经关闭，函数立刻退出，等待大模型的异步迭代器随之被垃圾回收，终止网络通信。
