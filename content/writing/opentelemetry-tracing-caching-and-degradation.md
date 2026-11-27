---
title: 用户说 AI 又慢又贵，应该先查哪里？——OpenTelemetry Tracing、分层缓存与故障降级
type: tutorial
date: 2026-11-25
series: ai-app-engineering
chapter: 6.3
order: 20
summary: 按 OpenTelemetry GenAI 约定拆解阶段耗时与 token 成本，并用权限版本感知缓存和主备降级。
draft: false
---

FinOps 报销平台投入试用后，常会收到两类笼统反馈：员工觉得“问个报销标准要等半天”，财务觉得“调用账单比预算高出一截”。如果服务端日志里只打了一条“请求总耗时 6.4 秒”，开发人员根本分不清慢在数据库权限查询、向量检索，还是大模型输出太长；也看不出费用高是因为同一条制度被反复问了几百次，还是某次提示词拼了过长的上下文。

要同时查清“慢在哪里”和“贵在哪里”，需要把一次 AI 请求按阶段拆成独立 Span，在做到隐私脱敏的前提下采集耗时与 token 数据，再用版本与权限感知缓存削减重复调用，并在主模型不稳定时做受控降级。

---

## 用 OpenTelemetry GenAI 语义约定拆解耗时与成本

在分布式追踪里，把一次报销问答拆成父子 Span：外层是业务接口 Span，内部按顺序记录“权限与单据数据库查询（`INTERNAL`）”“向量检索（`INTERNAL`）”“大模型请求（`SpanKind.CLIENT`）”三类子 Span。把外部模型请求和内部检索拆开看，在瀑布图上就能一眼看出时间究竟卡在本地数据库、向量库，还是卡在外部大模型服务商。

对于大模型调用，应尽量贴合 OpenTelemetry GenAI 语义约定（Semantic Conventions），使用规范属性名记录供应商、模型与消耗：

- `gen_ai.provider.name`：模型供应商标识（如 `openai`、`anthropic` 或内部网关名）。
- `gen_ai.request.model`：实际请求的模型名称。
- `gen_ai.usage.input_tokens` 与 `gen_ai.usage.output_tokens`：输入与输出 token 数量，用于核算成本与判断是否存在输入上下文膨胀或输出失控。
- `gen_ai.client.ttft_ms`（扩展计时属性）：首字延迟（Time to First Token），用来区分是模型排队慢，还是生成文本太长导致的拖延。
- `error.type`：失败时的规范错误分类（如 `TimeoutError`、`RateLimitError`），方便按错误类型聚合告警。

### 隐私安全埋点：只记元数据，不采正文

报销问答里经常出现员工姓名、出差行程、发票金额甚至收款账户等信息。在企业合规要求下，Telemetry 系统绝对不能把用户提问原文（prompt）和报销单据内容（completion body）直接上报到可观测平台。下面是一段覆盖检索阶段与脱敏模型调用的追踪封装教学示例：

```python
import time
from opentelemetry import trace
from opentelemetry.trace import SpanKind, Status, StatusCode

tracer = trace.get_tracer("finops.reimbursement.ai")

def run_traced_qa(
    *, request_id: str, tenant_id: str, provider_name: str, model_name: str, retrieve_fn, invoke_fn
):
    """按检索与模型调用拆分父子 Span，只上报脱敏元数据（教学示例）。"""
    with tracer.start_as_current_span("finops.qa.handle") as root_span:
        root_span.set_attribute("app.request_id", request_id)
        root_span.set_attribute("tenant.id", tenant_id)
        # 1. 本地向量检索 Span：用 INTERNAL 区分内部检索耗时，不记录正文
        with tracer.start_as_current_span("rag.retrieve", kind=SpanKind.INTERNAL) as ret_span:
            chunks = retrieve_fn(tenant_id)
            ret_span.set_attribute("rag.retrieved_count", len(chunks))

        # 2. 外部模型调用 Span：使用 CLIENT 标明跨进程网络请求
        with tracer.start_as_current_span("gen_ai.chat", kind=SpanKind.CLIENT) as llm_span:
            llm_span.set_attribute("gen_ai.provider.name", provider_name)
            llm_span.set_attribute("gen_ai.request.model", model_name)
            start = time.perf_counter()
            try:
                result = invoke_fn(chunks)
                llm_span.set_attribute("gen_ai.usage.input_tokens", result.input_tokens)
                llm_span.set_attribute("gen_ai.usage.output_tokens", result.output_tokens)
                llm_span.set_attribute("gen_ai.client.ttft_ms", result.ttft_ms)
                return result
            except Exception as exc:
                # 只记录异常类名作为 error.type，防止异常消息带出敏感入参
                llm_span.set_attribute("error.type", type(exc).__name__)
                llm_span.set_status(Status(StatusCode.ERROR))
                raise
            finally:
                llm_span.set_attribute("app.llm_elapsed_ms", round((time.perf_counter() - start) * 1000, 2))
```

这段封装把追踪范围死死卡在 `request_id`、`tenant_id`、片段计数、token 计数、延迟和 `error.type` 这几个安全字段上，完全不接触提示词和回答正文。下游成本报表系统可以直接按 `tenant.id` 和 `gen_ai.request.model` 聚合 `input_tokens` 与 `output_tokens`；排查“为什么慢”和“为什么贵”时，先对比 `rag.retrieve` 与 `gen_ai.chat` 耗时确定瓶颈阶段，再看 `gen_ai.client.ttft_ms` 和 `app.llm_elapsed_ms` 的差值。

### 拿到追踪数据后怎么看排查方向

实际排障时，把上面采集到的几个指标对照着看，通常能直接收敛到具体修改点：

- **检索 Span 占大头**：检查向量库过滤条件有没有建索引，或者是不是每次都在实时调用外部重排接口。
- **TTFT 很长但输出很短**：说明模型网关排队严重、跨区网络延迟高，或者所选大模型本身首字响应慢。
- **TTFT 很快但总耗时极长**：通常是 `gen_ai.usage.output_tokens` 失控，应检查提示词是否缺少输出字数约束，或请求参数没设 `max_tokens`。
- **费用突增但请求量没涨**：按 `tenant.id` 聚合 `gen_ai.usage.input_tokens`，重点核对是不是检索召回片段数（`rag.retrieved_count`）被调大，或者缓存命中率突然下降。

---

## 版本与权限感知缓存，配合主备模型降级

在报销场景里，员工高频询问的制度条文（例如“一线城市住宿标准是多少”）其实高度重复。但直接拿“问题字符串”做缓存键非常危险：一是新旧制度交替时，旧答案会继续返回；二是不同职级或不同子公司（租户）的报销上限不同，直接按问题缓存会引发越权串数据。

正确的缓存键必须把**制度版本号**和**权限作用域（租户、角色集合）**一起放进哈希里。同时，当主模型遇到超时或熔断切换成备用模型时，返回体里必须标记 `degraded=true`，并且**绝对不能把降级结果写进缓存**，以免主模型恢复后用户还在长期命中质量较差的兜底答案。

```python
import hashlib
import json

def build_policy_cache_key(
    *,
    tenant_id: str,
    role_scope: tuple[str, ...],
    policy_version: str,
    normalized_query: str,
) -> str:
    """构造同时包含租户、角色与制度版本的缓存键（教学示例）。"""
    payload = {
        "tenant_id": tenant_id,
        "roles": sorted(role_scope),
        "policy_version": policy_version,
        "query": normalized_query.strip().lower(),
    }
    digest = hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()
    return f"policy_qa:{policy_version}:{digest}"

def answer_with_fallback(cache, cache_key: str, primary_fn, fallback_fn) -> dict:
    """优先读缓存；主模型失败时切备用模型，降级结果不写回缓存（教学示例）。"""
    if cached := cache.get(cache_key):
        return {**cached, "cache_hit": True, "degraded": False}

    try:
        answer = primary_fn()
        result = {"answer": answer, "cache_hit": False, "degraded": False}
        # 只有主模型正常产出的结果才允许进入长期缓存
        cache.set(cache_key, {"answer": answer}, ttl_seconds=3600)
        return result
    except TimeoutError:
        # 主模型超时后切备用小模型或模板兜底，显式告知上游已降级
        fallback_answer = fallback_fn()
        return {"answer": fallback_answer, "cache_hit": False, "degraded": True}
```

这里的 `answer_with_fallback` 把 `degraded` 和 `cache_hit` 作为显式字段返回给接口层：前端或审批记录看到 `degraded=true` 时，可以给出“当前为简化制度摘要，复杂问题请稍后重试或转人工”的提示，而不把降级回答当作高置信度依据。如果线上发现某天成本突然上升且 `cache_hit=False` 比例骤增，排查时先检查是不是 `policy_version` 拼接逻辑被意外改动，或者 `role_scope` 传入了不稳定的临时标识导致缓存全部穿透。

---

## 验证思路与适用边界

上线可观测与降级策略前，可以在测试环境用内存 Span 导出器（如 OTel `InMemorySpanExporter`）和模拟超时的测试替身做三项验证：

1. **脱敏断言**：遍历导出器收集到的所有 Span 属性，确认里面既没有出现测试用的员工姓名、报销金额，也没有出现 `prompt` 或 `completion` 全文字段；同时验证 `rag.retrieve` 为 `INTERNAL`、`gen_ai.chat` 为 `CLIENT`。
2. **缓存隔离断言**：同一条问题先后用不同的 `tenant_id`、`role_scope` 或 `policy_version` 调用，确认生成的 `cache_key` 不同，不会命中同一份结果。
3. **降级不入缓存断言**：第一次让 `primary_fn` 抛出 `TimeoutError`，验证返回 `degraded=True`；第二次恢复 `primary_fn` 正常返回，验证第二次请求没有读到第一次的降级文本，而是重新执行了主模型并写入缓存。

下面是一段离线校验“脱敏字段”与“降级结果不入缓存”的测试教学示例：

```python
def test_fallback_does_not_pollute_cache_and_redacts_body():
    """验证主模型超时降级后不写缓存，且 Span 不含报销正文（教学示例）。"""
    fake_cache = {}
    key = build_policy_cache_key(
        tenant_id="t_fin", role_scope=("staff",), policy_version="v3", normalized_query="住宿标准"
    )
    # 1. 首次调用主模型超时，触发降级
    res1 = answer_with_fallback(
        _DictCache(fake_cache), key,
        primary_fn=lambda: (_ for _ in ()).throw(TimeoutError("timeout")),
        fallback_fn=lambda: "当前服务繁忙，请参考制度 v3 基础条款",
    )
    assert res1["degraded"] is True and key not in fake_cache

    # 2. 主模型恢复后再次请求，应正常写入缓存并返回非降级结果
    res2 = answer_with_fallback(
        _DictCache(fake_cache), key,
        primary_fn=lambda: "一线城市住宿上限 600 元/晚",
        fallback_fn=lambda: "fallback",
    )
    assert res2["degraded"] is False and key in fake_cache
```

这段测试通过 `_DictCache` 内存字典直接断言 `key not in fake_cache`，把“降级回答绝不污染缓存”变成每次合入代码都会检查的硬契约。实际集成到 OTel 测试夹具时，再配合遍历 `exporter.get_finished_spans()` 检查属性键集合，就能把隐私脱敏边界一起锁住。

这套方案也有清晰的使用边界：

- **精确哈希缓存只对高频重复问题有效**：对于每次都带着独特发票明细、行程日期和个人金额的报销单计算请求，缓存命中率天然偏低，这类请求更应该靠前置数据库查询和缩减上下文长度来降本。
- **单次异常切换不等于熔断器**：本文示例演示了单次超时切换逻辑，实际生产环境如果主模型已经持续故障，每次都等完几秒超时再降级会拖垮工作进程，还需要在外层配合基于滑动窗口失败率的熔断器（Circuit Breaker），在熔断打开期间直接走备用模型，并定期放行少量探测请求确认主模型恢复。
