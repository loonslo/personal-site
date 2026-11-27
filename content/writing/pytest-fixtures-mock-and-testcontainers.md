---
title: 没有真实外部接口，怎么证明代码可靠？——pytest 夹具、Mock 隔离与测试容器底座
type: tutorial
date: 2026-11-08
series: ai-app-engineering
chapter: 0.3
order: 3
summary: 用 httpx MockTransport 隔离外部依赖、tmp_path 夹具隔离库状态，并按需接入测试容器。
draft: false
---

做接口和数据库测试时，最容易碰到两类让测试不可信的情况。

一类是测试直接连了第三方 OCR 接口或大模型服务：外网一抖动、测试账号一限流，CI 就跟着变红，根本分不清是代码写错了还是外部服务挂了；而且 429 限流、504 超时这类异常分支，靠真实服务很难稳定测到。

另一类是所有测试共用同一个本地数据库：第一条测试往库里插了一条 `REC-001`，第二条测试再运行就报唯一键冲突，或者测试顺序一调换，结果就时过时不过。

要让测试结果只取决于代码本身，做法是把“纯逻辑与外部契约”放进内存 Mock 里测，把“真实 SQL 与锁行为”放进隔离的临时库或临时容器里测。

---

## 先把外部客户端做成可替换的

写测试替身前，业务代码本身要先留出替换入口。如果在函数内部直接 `async with httpx.AsyncClient() as client:` 新建客户端，测试想拦截请求就只能去硬改模块私有属性，代码一重构测试就碎。

把 `client: httpx.AsyncClient` 作为参数传进业务函数，生产环境传入应用共享的连接池，测试环境传入带内存拦截器（`MockTransport`）的客户端。核心代码见 `ocr_client.py`：

```python
# ocr_client.py（节选）
async def verify_invoice_ocr(
    client: httpx.AsyncClient,
    *,
    invoice_id: str,
    expected_amount: Decimal,
    endpoint: str = "https://ocr.internal.example/v1/verify",
) -> OcrResult:
    """调用外部 OCR 服务核对发票金额；通过注入 client 隔离真实网络。"""
    try:
        response = await client.post(
            endpoint,
            json={"invoice_id": invoice_id, "amount": str(expected_amount)},
        )
    except httpx.TimeoutException as exc:
        # 超时属于瞬时故障，允许上层按退避策略重试
        raise OcrClientError("OCR 接口请求超时", retryable=True) from exc

    if response.status_code == 200:
        data = response.json()
        return OcrResult(
            invoice_id=data["invoice_id"],
            verified=bool(data["verified"]),
            recognized_amount=Decimal(str(data["recognized_amount"])),
        )

    if response.status_code == 429 or response.status_code >= 500:
        raise OcrClientError(
            f"OCR 服务暂不可用 ({response.status_code})",
            retryable=True,
            status_code=response.status_code,
        )

    # 其余 4xx（如 400 参数错误、401 鉴权失败）重试无效，直接中止
    raise OcrClientError(
        f"OCR 请求被拒绝 ({response.status_code})",
        retryable=False,
        status_code=response.status_code,
    )
```

这里有两个工程习惯值得长期保留：

一是金额在 JSON 序列化时显式转成字符串 `str(expected_amount)`，解析回来再转 `Decimal(str(...))`，避免在跨服务传输时经过 JSON 浮点数丢失精度。

二是上层调用方拿到的不是裸露的 `httpx` 异常，而是带 `retryable` 和 `status_code` 属性的 `OcrClientError`。下游调度器只要读 `err.retryable` 就能决定要不要重试；线上日志出现大量 `retryable=False` 时，也能立刻判断是请求参数或密钥出了问题，而不是盲目加重试次数。

---

## 用 `MockTransport` 注入 200、429 和超时

`httpx` 自带 `MockTransport`，不需要额外装第三方拦截库，就能在内存里完整走完请求序列化、状态码分支和异常捕获。

`test_0_3.py` 里这样验证正常请求和故障分类：

```python
# test_0_3.py（节选）
def _handler(request: httpx.Request) -> httpx.Response:
    # 先校验业务代码发出去的请求体格式，再返回模拟响应
    captured_body.update(json.loads(request.content.decode("utf-8")))
    return httpx.Response(
        200,
        json={
            "invoice_id": "INV-900",
            "verified": True,
            "recognized_amount": "128.50",
        },
    )

transport = httpx.MockTransport(_handler)
async with httpx.AsyncClient(transport=transport) as client:
    result = await verify_invoice_ocr(
        client, invoice_id="INV-900", expected_amount=Decimal("128.50")
    )
```

要测超时分支，只需要在 `_handler` 里直接抛出 `httpx.ReadTimeout("simulated timeout", request=request)`；要测限流，就返回 `httpx.Response(429)`。

只验证返回值的 Mock 很容易漏掉一类 bug：调用方把请求字段名写错了，测试却因为 Mock 根本没看请求体而照样通过。所以在 `_handler` 里顺手检查 `request.content` 的字段和类型，能把“发出去的包对不对”一起锁住。

---

## 用 `pytest` 夹具隔绝数据库状态

接口逻辑没问题，测试数据互相打架依然会让回归失真。解决办法是利用 `pytest` 提供的临时目录夹具 `tmp_path`，让每条用例在独立文件里建表、运行、销毁：

```python
# test_0_3.py（节选）
@pytest.fixture
def isolated_session_factory(tmp_path: Path):
    """每条测试用例独享独立库文件，彻底隔绝测试执行顺序间的状态污染。"""
    db_path = tmp_path / "isolated.db"
    engine = create_async_engine(f"sqlite+aiosqlite:///{db_path.as_posix()}")

    async def _init() -> None:
        async with engine.begin() as conn:
            await conn.run_sync(_TestBase.metadata.create_all)

    asyncio.run(_init())
    factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    try:
        yield factory
    finally:
        # 必须显式释放连接池，否则 Windows 上清理临时目录会报文件被占用
        asyncio.run(engine.dispose())
```

这里把 `yield` 和 `finally` 配合起来用，哪怕测试断言中途失败，夹具也会回收数据库连接。对后续排查很有帮助的一点是：如果只测两条用例各自都能过，但合在一起跑就报唯一键冲突，大概率就是夹具作用域设成了 `session` 级却忘了清表。

---

## 什么时候必须拉起测试容器（Docker Compose）

单文件 SQLite 适合快速跑通逻辑和事务测试，但它替代不了真实 PostgreSQL。第 0.2 篇提到过，SQLite 不支持行级锁（`SELECT ... FOR UPDATE`），数据类型检查也比 PostgreSQL 宽松。

为了在不弄脏开发库的前提下验证真实数据库行为，在 `compose.yaml` 里配一个专用测试库：

```yaml
services:
  postgres-test:
    image: postgres:16-alpine
    environment:
      POSTGRES_USER: finops
      POSTGRES_PASSWORD: finops_test_only_password
      POSTGRES_DB: finops_test
    # 故意映射到 5433，避免和本机 5432 开发库混淆
    ports:
      - "5433:5432"
    tmpfs:
      - /var/lib/postgresql/data
    healthcheck:
      test: ["CMD-SHELL", "pg_isready -U finops -d finops_test"]
      interval: 2s
      timeout: 3s
      retries: 10
```

这段配置有两个专门为测试环境准备的细节：

一是把数据目录挂在内存文件系统 `tmpfs` 上，容器一停数据自动消失，重启就是干净环境，同时比写本地磁盘快很多。

二是加了 `healthcheck`（`pg_isready`）。容器启动命令返回 0 只代表进程拉起来了，不代表 PostgreSQL 已经能接收 TCP 查询；CI 脚本等待容器 `healthy` 之后再跑 `alembic upgrade head` 和 `pytest`，能避免测试一上来就报 `ConnectionRefusedError`。

---

## 运行离线测试与边界说明

执行第 0.3 篇的 5 项离线测试（覆盖请求序列化、200/429/400/超时分类与跨用例数据库隔离）：

```powershell
.venv/Scripts/python.exe -m pytest course/lesson_03/test_0_3.py -v
```

如果本机装有 Docker，在执行 PostgreSQL 集成验证时可以用如下命令拉起并等待健康状态：

```bash
docker compose -f course/lesson_03/compose.yaml up -d --wait
```

写完这一课后，需要清楚这套测试分层的边界：

- **Mock 只能证明“假设成立时的行为”**：`MockTransport` 里的 JSON 是我们自己写的。如果第三方 OCR 供应商悄悄把 `recognized_amount` 改成了 `amount_cents`，本地 Mock 测试依然会全部绿灯。所以关键外部接口上线前，仍需要低频跑一次真实沙箱连通测试。
- **本篇验证范围**：`test_0_3.py` 已经在本机离线环境下通过；`compose.yaml` 为后续接入真实 PostgreSQL 提供配置模板，本机未实际启动 Docker 容器验证。

到这里，阶段 0 的三项工程准备（异步限流、事务锁、测试隔离）已经对齐。下一篇 `1.1` 开始进入模型调用：当用户在浏览器点击“停止”时，服务端和原生 SDK 怎么真正中断还在生成的模型请求。
