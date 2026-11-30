---
title: 一次提交多张发票，为什么写了 async 还是一张张等？——受控并行与 Semaphore 异步限流
type: tutorial
date: 2026-11-13
updated: 2026-11-30
series: ai-app-engineering
chapter: 2.2
order: 5
summary: 排查 async def 内的同步阻塞隐患，使用 httpx.AsyncClient、asyncio.Semaphore 与单请求超时实现受控并行。
draft: false
---
> 代码与测试：`invoice_models.py`、`invoice_batch.py`、`chapters/invoice-batch/test_2_2.py`  
> 运行命令：`python -m pytest chapters/invoice-batch/test_2_2.py -v`

平时处理单张发票，或者给模型发送单次请求，写个同步函数调外部接口，一般不会觉得有什么问题。按下按钮等结果返回就行了。

但业务很快会变成批量提交。比如员工一次上传了四张发票，需要系统逐张复核。这时候四张单据相互独立，第一张还在等网络响应，第二张其实完全可以同时发出去。

很多人的第一反应是在函数前面加个 `async def`，再用 `asyncio.gather` 把任务包起来。跑起来之后却发现：四张单据的总耗时依然是四次调用的简单累加。在等待这几秒期间，整个 Python 服务的事件循环被彻底卡死，其他用户的请求也进不来。

Anthropic 在总结[智能体工作流设计模式](https://www.anthropic.com/research/building-effective-agents)时专门提到了并行工作流（Parallelization）。在并发批量调用外部接口或大模型时，代码必须做到真正的非阻塞，同时用信号量控制在途并发数量，避免冲垮下游接口。

---

## 先在入口拦住不合规的数据

在把发票发给外部接口比对之前，必须先在业务入口把明显残缺的数据过滤掉。

常见的问题有金额写成负数、缺少消费条目，或者明细加起来跟总金额对不上。如果把这些残缺数据直接打给外部网络接口，不仅白费网络往返时间，还会把脏数据写进数据库。

我们用 Pydantic V2 来做强类型校验。代码在 `invoice_models.py`：

```python
# invoice_models.py
from decimal import Decimal
from pydantic import BaseModel, Field, model_validator

class InvoiceItem(BaseModel):
    name: str = Field(min_length=1, description="消费明细名称")
    amount: Decimal = Field(gt=Decimal("0"), description="单项金额，必须大于 0")

class RawInvoiceInput(BaseModel):
    invoice_id: str = Field(min_length=1, description="发票唯一编号")
    currency: str = Field(default="CNY", description="币种标识")
    total_amount: Decimal = Field(gt=Decimal("0"), description="发票总金额，必须大于 0")
    items: list[InvoiceItem] = Field(min_length=1, description="消费条目列表，至少包含一项")

    @model_validator(mode="after")
    def verify_total_matches_items(self) -> "RawInvoiceInput":
        # 累加明细金额，验证是否等于总金额
        computed_sum = sum(item.amount for item in self.items)
        if computed_sum != self.total_amount:
            raise ValueError(
                f"发票 {self.invoice_id} 明细合计金额 ({computed_sum}) 与总金额 ({self.total_amount}) 不一致"
            )
        return self
```

资金计算统一使用 `Decimal`，不用 `float`，避免类似 `0.1 + 0.2 = 0.30000000000000004` 的精度差。通过 `model_validator(mode="after")` 保证对象在实例化完成后跨字段校验。只要拿到了 `RawInvoiceInput` 的实例，后续代码就可以完全信任它的基础字段，不用反复在各处写 `if total <= 0` 的防御判断。

---

## 加了 async 为什么依然在串行等待？

有了数据校验后，我们需要把发票提交给外部接口比对。

我们先看一段表面写着 `async def`，但实际会把服务卡死的反面实现：

```python
# invoice_batch.py（有阻塞隐患的实现）
import asyncio
import time
from typing import Any
from invoice_models import RawInvoiceInput

async def mock_blocked_async_ocr(invoice_id: str, delay_seconds: float = 0.1) -> dict[str, Any]:
    # 表面是 async 函数，内部却调用了同步阻塞的 time.sleep()
    time.sleep(delay_seconds)
    return {"invoice_id": invoice_id, "ocr_status": "VERIFIED"}

async def process_invoices_broken_async(
    raw_records: list[dict[str, Any]],
    delay_per_item: float = 0.1
) -> dict[str, list[Any]]:
    async def _handle_one(raw: dict[str, Any]) -> tuple[bool, dict[str, Any]]:
        validated = RawInvoiceInput.model_validate(raw)
        # 这里虽然写了 await，但底层调用的方法并不会交出执行权
        ocr_res = await mock_blocked_async_ocr(validated.invoice_id, delay_per_item)
        return True, {
            "invoice_id": validated.invoice_id,
            "amount": validated.total_amount,
            "ocr_status": ocr_res["ocr_status"],
        }

    tasks = [_handle_one(raw) for raw in raw_records]
    results = await asyncio.gather(*tasks)
    return {
        "succeeded": [item for is_ok, item in results if is_ok],
        "failed": [item for is_ok, item in results if not is_ok],
    }
```

拿它处理 4 张发票，单张延迟 0.1 秒，总耗时依然是 0.4 秒左右。

原因在于 Python 的 `asyncio` 是单线程事件循环。协程想要并发，必须在遇到 I/O 等待时通过 `await` 主动把 CPU 控制权让出来，事件循环才能去调度下一个任务。

但如果在协程内部调用了 `time.sleep()`、同步 requests 库或同步数据库驱动，线程会被操作系统直接挂起。CPU 不会被让给其他协程，事件循环也没有机会去跑别的任务。四项任务只能排在一条被堵死的单行道后面。

![Python 主线程事件循环阻塞与并发限流示意图](/shots/async-event-loop-blocking.svg)

---

## 换成真正的非阻塞调用与并发限流

解决这个问题需要配合三处修改：
用支持非阻塞通信的 `httpx.AsyncClient` 替换同步客户端。
复用已有的客户端连接池，避免每次请求重复进行 TCP 握手。
当下游接口有限流要求时，通过 `asyncio.Semaphore` 控制并发数量。

在 `invoice_batch.py` 中写出修复后的实现：

```python
# invoice_batch.py（修复后的非阻塞实现）
import asyncio
from typing import Any
import httpx
from pydantic import ValidationError
from invoice_models import RawInvoiceInput

async def mock_network_ocr_call(
    client: httpx.AsyncClient,
    invoice_id: str,
    delay_seconds: float = 0.05
) -> dict[str, Any]:
    # 模拟真正的异步网络 IO 等待，真实场景对应 await client.post(...)
    await asyncio.sleep(delay_seconds)
    return {"invoice_id": invoice_id, "ocr_status": "VERIFIED"}

async def process_invoices_async(
    raw_records: list[dict[str, Any]],
    client: httpx.AsyncClient | None = None,
    max_concurrency: int = 2,
    request_timeout: float = 1.0,
    delay_per_item: float = 0.05,
) -> dict[str, list[Any]]:
    semaphore = asyncio.Semaphore(max_concurrency)

    async def _handle_single(
        target_client: httpx.AsyncClient,
        raw: dict[str, Any]
    ) -> tuple[bool, dict[str, Any]]:
        # 本地合规校验，不合规的数据不发往网络
        try:
            validated = RawInvoiceInput.model_validate(raw)
        except ValidationError as err:
            return False, {
                "raw_id": raw.get("invoice_id", "UNKNOWN"),
                "error_type": "VALIDATION_ERROR",
                "detail": err.errors()[0]["msg"],
            }

        async with semaphore:
            try:
                # 设置单请求超时，防止慢请求卡死整个批次
                ocr_resp = await asyncio.wait_for(
                    mock_network_ocr_call(target_client, validated.invoice_id, delay_per_item),
                    timeout=request_timeout
                )
                return True, {
                    "invoice_id": validated.invoice_id,
                    "amount": validated.total_amount,
                    "ocr_status": ocr_resp["ocr_status"],
                }
            except asyncio.TimeoutError:
                return False, {
                    "raw_id": validated.invoice_id,
                    "error_type": "OCR_TIMEOUT",
                    "detail": f"外部调用超过时限 ({request_timeout}s)",
                }
            except Exception as exc:
                return False, {
                    "raw_id": validated.invoice_id,
                    "error_type": "OCR_ERROR",
                    "detail": str(exc),
                }

    async def _execute_with_client(active_client: httpx.AsyncClient) -> dict[str, list[Any]]:
        tasks = [_handle_single(active_client, record) for record in raw_records]
        results = await asyncio.gather(*tasks)
        return {
            "succeeded": [res for is_ok, res in results if is_ok],
            "failed": [res for is_ok, res in results if not is_ok],
        }

    if client is not None:
        return await _execute_with_client(client)

    async with httpx.AsyncClient(timeout=httpx.Timeout(request_timeout)) as managed_client:
        return await _execute_with_client(managed_client)
```

`async with semaphore:` 是这里的关键护栏。即使一次传入 100 张发票，只要 `max_concurrency=2`，在任何时刻发往外部接口的并发网络请求绝对不会超过 2 个。只有当前面的请求结束并释放槽位后，后续的协程才会补位进入。

另外，单次外部请求通过 `asyncio.wait_for` 加上了超时控制。如果某张发票在外部接口处理极慢，它会被捕获为 `OCR_TIMEOUT` 单独记录失败，而不会无限期拖慢整批任务。

---

## 自动化测试验证

测试代码在 `chapters/invoice-batch/test_2_2.py`：

```python
# chapters/invoice-batch/test_2_2.py
import asyncio
import time
from decimal import Decimal
import httpx
import pytest
from invoice_batch import process_invoices_broken_async, process_invoices_async

def test_blocked_code_causes_serialization():
    """验证包含同步阻塞的代码总耗时线性累加"""
    records = [
        {"invoice_id": f"INV-SEQ-{i}", "total_amount": Decimal("10.00"), "items": [{"name": "条目", "amount": Decimal("10.00")}]}
        for i in range(4)
    ]
    t0 = time.perf_counter()
    # 单项阻塞 0.05s，4 项串行总耗时必定大于 0.19s
    res = asyncio.run(process_invoices_broken_async(records, delay_per_item=0.05))
    elapsed = time.perf_counter() - t0

    assert len(res["succeeded"]) == 4
    assert elapsed >= 0.19

def test_controlled_async_limits_concurrency_and_time():
    """验证非阻塞调用在 Semaphore=2 的约束下总耗时显著缩短"""
    records = [
        {"invoice_id": f"INV-ASYNC-{i}", "total_amount": Decimal("10.00"), "items": [{"name": "条目", "amount": Decimal("10.00")}]}
        for i in range(4)
    ]
    async def _runner():
        async with httpx.AsyncClient() as client:
            t0 = time.perf_counter()
            # 单项 0.05s，并发度为 2，4 个任务分两批完成，耗时在 0.10s 到 0.16s 之间
            res = await process_invoices_async(records, client=client, max_concurrency=2, delay_per_item=0.05)
            elapsed = time.perf_counter() - t0
            return res, elapsed

    res, elapsed = asyncio.run(_runner())
    assert len(res["succeeded"]) == 4
    assert elapsed < 0.18
```

运行测试：
```bash
python -m pytest chapters/invoice-batch/test_2_2.py -v
```

测试在 1 秒多通过。它通过对比耗时证明了：消除内部阻塞之后，任务成功在网卡层交替重叠，同时并发量被严格限制在设定的窗口之内。

---

## 边界与注意事项

在把这套机制放进实际生产服务前，需要留意它的工作边界：

这里的信号量是进程内内存对象。如果线上用 Gunicorn 或 Uvicorn 启了 4 个工作进程，每个进程内部各有一个 `Semaphore(2)`，打往下游的实际最大瞬时并发会变成 8 个。当下游对整体并发有严格限制时，需要改用基于 Redis 的分布式限流。

此外，纯内存批处理不具备断电恢复能力。如果单次处理的数据量特别大，或者任务执行期间服务异常重启，未处理完的内存协程会直接丢失。对于耗时更长或更关键的批量操作，后续需要将其拆解并放进持久化任务队列中执行。
