---
title: 浏览器点击“停止”，为什么模型还在继续生成？——原生 SDK、SSE 流式与取消边界
type: tutorial
date: 2026-11-09
series: ai-app-engineering
chapter: 1.1
order: 4
summary: 前端中断请求后，服务端主动监听断开并关闭上游模型流，避免无效 token 消耗与槽位占用。
draft: false
---

在企业报销与工单平台里，员工经常会向制度助手提一些较长的问题，比如跨城出差的住宿补贴标准，或者外币发票的折算口径。模型完整生成一段说明往往需要十几秒甚至更久，如果等全部文本生成完再一次性返回，页面会长时间处于空白等待状态。

实际工程里通常会把接口改成流式输出：服务端通过 FastAPI 的 `StreamingResponse` 建立 SSE（Server-Sent Events）长连接，内部用大模型原生异步客户端一边读取分片（chunk），一边推给前端。

改完之后，另一个问题很快会浮现。用户看到前两行发现问错了，点击浏览器上的“停止生成”按钮，界面立刻停住，看起来请求已经结束。但去查模型供应商的用量账单和服务端日志，会发现那次请求的生成一直持续到自然结束，输出 token 一个没少扣，服务端并发槽位也一直占到最后。

---

## 最小实现为什么拦不住取消

下面是一段常见的 SSE 流式接口最小写法。为了方便说明问题，这里省略了鉴权和限流逻辑：

```python
# 教学示例：未处理连接取消的最小 SSE 接口
import json
from fastapi import FastAPI
from fastapi.responses import StreamingResponse
from openai import AsyncOpenAI

app = FastAPI()
# 从环境变量 OPENAI_API_KEY 读取密钥，避免硬编码
client = AsyncOpenAI()


@app.post("/api/policy/chat")
async def chat_policy(question: str) -> StreamingResponse:
    async def event_generator():
        # 开启 stream=True，服务端会逐块接收模型吐出的增量内容
        stream = await client.chat.completions.create(
            model="gpt-4o-mini",
            messages=[{"role": "user", "content": question}],
            temperature=0.0,
            stream=True,
        )
        async for chunk in stream:
            delta = chunk.choices[0].delta.content if chunk.choices else None
            if delta:
                payload = json.dumps({"text": delta}, ensure_ascii=False)
                # SSE 协议规定每条消息以两个换行符结尾
                yield f"data: {payload}\n\n"
        yield "event: done\ndata: {}\n\n"

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
```

这段代码在“正常问完”的场景下表现正常，但只要前端中途断开，实际发生的事情往往和直觉相反。之所以加 `X-Accel-Buffering: no`，是为了防止 Nginx 这类反向代理把小块文本攒在缓冲区里，导致前端迟迟收不到首包；`Cache-Control: no-cache` 则避免代理或浏览器缓存事件流。如果下游排查发现前端总是一大段一大段地跳字而不是逐字显示，通常先查这一层响应头有没有被网关覆盖。

---

## 客户端断开后，服务端发生了什么

把一次中途取消拆开成时间线，就能看清请求为什么没有立刻停下来：

1. **T0（建立连接）**：前端调用 `fetch` 并传入 `AbortController` 的 `signal`，服务端发起对上游模型接口的 HTTP 长连接。
2. **T1（开始推送）**：模型开始吐字，服务端通过 ASGI 通道不断向外写 `data: ...\n\n`。
3. **T2（前端点停止）**：前端触发 `controller.abort()`，浏览器关闭这条 TCP 连接并向服务端发送 FIN/RST 报文。
4. **T3（服务端协程卡在等待态）**：问题就出在这一步。浏览器关掉连接时，后端的 `event_generator` 往往正挂起在 `async for chunk in stream:` 上等待上游模型返回下一个分片。FastAPI / Starlette 并不会主动打断正在等待上游网络的协程，只有当生成器恢复运行并执行下一次 `yield`（触发底层 `send`）时，ASGI 服务器才会发现连接已断并抛出断连异常。

更麻烦的是，如果在模型思考停顿、长时间没有新 token 吐出的空窗期里前端点停止，服务端根本走不到下一次 `yield`。即使最终触发了异常退出，如果生成器里没有 `try...finally` 显式调用 `await stream.close()`，底层的 `httpx` 连接对象要等到垃圾回收时才释放，上游模型服务器在收到连接关闭前还会继续往缓存里写完剩余内容。

---

## 前端取消与 SSE 协议约定

浏览器原生的 `EventSource` 只支持 `GET` 请求且不方便带 `Authorization` 请求头，AI 对话接口大多改用 `fetch` 配合 `ReadableStream` 读取 SSE。取消操作依靠 `AbortController` 完成：

```javascript
// 教学示例：前端使用 AbortController 发起并取消 POST SSE 请求
async function streamPolicyAnswer(question, onDelta, onError) {
  const controller = new AbortController();
  // 把 controller.abort() 绑定到页面上的“停止生成”按钮
  window.stopCurrentChat = () => controller.abort();

  try {
    const resp = await fetch("/api/policy/chat", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ question }),
      signal: controller.signal,
    });
    const reader = resp.body.getReader();
    const decoder = new TextDecoder("utf-8");
    let buffer = "";

    while (true) {
      const { value, done } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });
      // 按 SSE 空行分隔完整事件，防止半个 JSON 跨 TCP 分包被提前解析
      const events = buffer.split("\n\n");
      buffer = events.pop() || "";
      for (const raw of events) {
        if (raw.startsWith("data: ")) {
          onDelta(JSON.parse(raw.slice(6)).text);
        }
      }
    }
  } catch (err) {
    // 主动取消会抛出 AbortError，应视为正常结束，不当成接口报错弹窗
    if (err.name !== "AbortError") onError(err);
  }
}
```

这里按 `\n\n` 切分事件并保留末尾残余 `buffer`，是因为单次 `reader.read()` 读到的字节块不一定对齐一整条 JSON，直接 `JSON.parse` 很容易在长中文句子处报语法错。前端捕获异常时一定要把 `err.name === "AbortError"` 单独放行，否则每次用户点“停止”都会在界面上弹一次网络错误提示。

SSE 一旦发出 HTTP 200 响应头，后续如果模型接口超时或限流，就不能再改写 HTTP 状态码了。工程上通常约定三类帧格式：正文增量用 `data: {"text": "..."}\n\n`；长停顿时定期发注释心跳 `: ping\n\n`（浏览器按规范会忽略注释行，不污染业务解析）；遇到异常则发 `event: error\ndata: {"code": "...", "retryable": false}\n\n`，前端据此展示提示并结束读取循环。

---

## 服务端主动监听断开并关闭上游流

要在服务端真正打断生成，需要同时做三件事：在等待上游分片时用短超时轮询 `await request.is_disconnected()`；停顿期间发心跳唤醒写通道；在 `finally` 块里确保关闭原生 SDK 的异步流。

```python
# 教学示例：带断连检测、心跳保活与流关闭的服务端 SSE 实现
import asyncio, json
from fastapi import Request
from fastapi.responses import StreamingResponse

@app.post("/api/policy/chat")
async def chat_policy(request: Request, question: str) -> StreamingResponse:
    async def event_generator():
        stream = await client.chat.completions.create(
            model="gpt-4o-mini",
            messages=[{"role": "user", "content": question}],
            temperature=0.0,
            stream=True,
            # 要求最后一个分片附带 token 用量，便于记录取消前的实际消耗
            stream_options={"include_usage": True},
        )
        iterator, stop_reason = stream.__aiter__(), "completed"
        try:
            while True:
                if await request.is_disconnected():
                    stop_reason = "client_disconnected"
                    break
                try:
                    # 最长等 2 秒；超时为了醒来检查断连并发送心跳，而非判定模型失败
                    chunk = await asyncio.wait_for(iterator.__anext__(), timeout=2.0)
                except asyncio.TimeoutError:
                    yield ": ping\n\n"
                    continue
                except StopAsyncIteration:
                    break
                delta = chunk.choices[0].delta.content if chunk.choices else None
                if delta:
                    yield f"data: {json.dumps({'text': delta}, ensure_ascii=False)}\n\n"
        except asyncio.CancelledError:
            stop_reason = "asgi_cancelled"
            raise
        finally:
            # 无论正常结束、报错还是用户点停止，都必须关闭上游 HTTP 流
            await stream.close()
    return StreamingResponse(event_generator(), media_type="text/event-stream")
```

这段代码把 `async for` 改写成手动调用 `iterator.__anext__()` 配合 `asyncio.wait_for(..., timeout=2.0)`，目的是解决“模型思考停顿时协程被死死挂住、无法响应断连”的问题。如果上游停顿超过 2 秒，协程会醒来检查 `request.is_disconnected()`，顺便发出一行 `: ping\n\n` 心跳；这行心跳既能防止网关空闲超时断开连接，也能让浏览器端的异常关闭更快暴露出来。下游排查问题时，`stop_reason` 非常有用：如果日志里出现大量 `client_disconnected` 且耗时集中在首包前几秒，往往说明响应太慢或用户频频误触；如果前端已点停止但日志依然显示 `completed`，通常是反向代理（如配置了连接复用的网关）没有把客户端 FIN 透传给后端进程。

---

## 首包前后取消的成本边界与验证思路

把连接关掉并不等于“这次调用完全没花钱”，取消动作发生在生命周期的不同阶段，成本边界完全不同：

- **排队阶段取消（未发出上游请求）**：如果请求还在本地 `asyncio.Semaphore` 并发队列里等待，此时取消不会向模型供应商发起任何网络请求，输入和输出成本都是 0。
- **首包之前取消（已建连、模型正在处理提示词）**：只要请求已经送达模型供应商，对方就已经开始计算输入提示词（prefill 阶段）。此时关闭连接只能省掉后续输出 token，输入 token 费用通常无法退回。
- **首包之后取消（流式输出途中）**：关闭上游 `stream` 会让模型服务端感知到 TCP 连接断开并中止后续解码，省下剩余未生成的输出 token；但已经发出或在传输缓冲区里的那几个分片依然会计入用量。

在没有真实模型账号的离线环境下，可以通过构建一个假的异步流对象来验证取消逻辑：让假流对象按固定间隔吐出 20 个分片，内部维护一个 `self.closed = False` 标记和 `self.emitted_count` 计数，在 `close()` 方法里把 `self.closed` 设为 `True`。测试时用客户端只读取前 2 条事件就主动关闭连接，然后断言 `fake_stream.closed is True` 且 `fake_stream.emitted_count < 20`。需要留心的是，本地 ASGI 内存测试只能证明“FastAPI 生成器收到了断连并关闭了 `stream` 对象”，真实线上是否受限于网关缓冲或负载均衡的长连接保活策略，仍需要在部署环境里抓包或观察日志核实。

如果一个业务动作在用户关掉网页后依然必须执行完（例如批量报销对账或长时间后台生成报表），就不适合把它直接绑在一条随页面关闭而中断的 SSE 请求上，更稳妥的做法是把生成任务放进后台队列执行，SSE 只负责订阅任务进度。
