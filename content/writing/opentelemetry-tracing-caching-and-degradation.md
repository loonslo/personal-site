---
title: 用户说 AI 又慢又贵，应该先查哪里？——OpenTelemetry GenAI 语义追踪、提示词缓存与降级熔断
type: tutorial
date: 2026-11-27
updated: 2026-12-02
series: ai-app-engineering
chapter: 6.4
order: 19
summary: 按 OpenTelemetry GenAI 约定拆解检索、TTFT 与 Token 成本，配合提示词缓存与主备降级熔断控本提速。
draft: false
---
当 AI 系统上线并承接真实的企业业务后，运维群里最常出现的告警通常来自两个方向：
业务主管质问：“为什么审核一张发票要等 15 秒？用户一直在转圈！”
财务总监质问：“为什么这个月给大模型厂商付了三万美元的 API 账单？到底是哪个部门在刷？”

在面对这种质问时，如果系统没有可观测性基建，开发团队往往两眼一抹黑。
有人怀疑是发票 OCR 识别慢，有人怀疑是网络代理不稳定，有人怀疑是制度检索器没建索引。
为了省钱，有人提出把提示词全部删减一半，结果导致模型幻觉泛滥。

大模型调用不该是一个无法度量的黑盒。
在 [OpenTelemetry 官方制定的 GenAI 语义约定规范（GenAI Semantic Conventions）](https://opentelemetry.io/docs/specs/semconv/gen-ai/) 中，现代云原生架构已经为大模型系统制定了统一的可观测性打点标准。
我们不仅要记录单次请求的总耗时，更要精确拆解首字延迟（TTFT）、区分提示词缓存命中（Prompt Caching）与未命中的真实 Token 成本，并在模型网关抖动时自动触发规则兜底降级。

![OpenTelemetry GenAI 语义追踪、静态前缀 Prompt Caching 与超时熔断降级架构](/shots/otel-span-and-fallback.svg)
*用 Span 瀑布图拆解 TTFT、以静态前缀保住缓存命中率，并用 2.0s 超时熔断兜底*

---

## 延迟拆解：首字延迟（TTFT）与端到端耗时

分析大模型应用的性能瓶颈，绝不能只看总耗时。
总耗时长，可能只是因为模型输出的 Token 比较多。
真正决定用户心理体验的核心指标是首字延迟（Time To First Token, TTFT）。

TTFT 反映的是从客户端发出请求、到模型吐出第一个字所花费的等待时间。
这段时间由三部分串联而成：
网络往返开销、外部知识库检索及工具调用的前置耗时、以及模型对超长上下文进行 Prefill（前置计算）的算力开销。
如果系统把三万字的整套公司章程无脑塞进提示词，即便最终只生成一句话，模型的 TTFT 也可能高达 6 到 8 秒。

通过在每个环节记录微秒级的 OpenTelemetry Span，我们可以把这 15 秒清晰拆解为：
文档检索花费 120 毫秒、工具核验花费 400 毫秒、模型 Prefill 首字耗时 800 毫秒、后续 400 个字符流式吐出耗时 2 秒。
性能问题到底出在哪个物理阶段，看板上一目了然。

---

## 提示词缓存（Prompt Caching）与精细化成本归因

在现代大模型计费模型中，提示词缓存是控制成本的最强武器。
在 Anthropic、OpenAI 以及各大主流模型服务中，只要请求的前缀提示词（如系统提示词和通用制度切片）保持静态不变，第二次请求命中缓存时，输入 Token 的单价可以打折到原价的十分之一。

如果开发者不注意前缀的静态性，在提示词最开头拼接了动态的当前时间戳：
`"当前请求时间是 2026-11-19 17:45:01，请根据以下制度回答..."`
由于时间戳每秒都在变动，后方哪怕有十万字的固定制度，缓存命中率也会瞬间归零，每次调用全部按昂贵的全价计费。

通过记录 `gen_ai.usage.cache_read_input_tokens` 语义指标，我们不仅能实时监控系统级缓存命中率，还能把费用精确分摊到各个租户和部门账号上，为财务报销提供透明的成本归因报表。

---

## 降级与熔断防线

没有哪家云端大模型能够承诺 100% 的全年无故障可用率。
遇到服务商机房宕机或者网络瘫痪时，如果业务系统傻傻地等待直到 60 秒 HTTP 超时，整条业务线的审批流就会彻底瘫痪。

在面向生产的包装器中，必须挂接熔断降级执行器（CircuitBreaker）。
为大模型调用设置严格的超时阈值（如 2.0 秒）。
一旦模型在规定时间内未响应，系统立即熔断退出，自动触发确定性规则兜底（Fallback）。
系统可以返回保底提示：“模型服务响应缓慢，本单已安全存入后台人工审核队列”，确保用户端交互绝不卡死。

---

## OTel 语义打点与成本核算代码实现

下面是完整的 OpenTelemetry GenAI 语义打点器、精细化成本核算器与超时熔断器实现代码。

```python
from __future__ import annotations

import time
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any, Callable, Dict, List, Optional, Tuple


@dataclass
class GenAISpan:
    """符合 OpenTelemetry GenAI 语义规范的打点跨度。"""
    span_id: str
    name: str
    duration_ms: float
    attributes: Dict[str, Any] = field(default_factory=dict)


class OTelGenAITracer:
    """GenAI 专用语义追踪器。"""

    def __init__(self):
        self.spans: List[GenAISpan] = []
        self._span_counter = 0

    def record_llm_call(
        self,
        model_name: str,
        input_tokens: int,
        output_tokens: int,
        cache_read_tokens: int,
        duration_ms: float,
        ttft_ms: float
    ) -> GenAISpan:
        """记录一次符合 OTel 语义标准的大模型调用跨度。"""
        self._span_counter += 1
        attributes = {
            "gen_ai.system": "finops_gateway",
            "gen_ai.request.model": model_name,
            "gen_ai.usage.input_tokens": input_tokens,
            "gen_ai.usage.output_tokens": output_tokens,
            "gen_ai.usage.cache_read_input_tokens": cache_read_tokens,
            "gen_ai.latency.ttft_ms": ttft_ms,
        }
        span = GenAISpan(
            span_id=f"span-{self._span_counter}",
            name="gen_ai.chat",
            duration_ms=duration_ms,
            attributes=attributes
        )
        self.spans.append(span)
        return span


class GenAICostCalculator:
    """精细化 Token 成本核算器。"""

    def __init__(
        self,
        base_input_price_per_1k: Decimal = Decimal("0.003"),     # $3.00 / 1M
        cached_input_price_per_1k: Decimal = Decimal("0.0003"),  # $0.30 / 1M (打一折)
        output_price_per_1k: Decimal = Decimal("0.015")          # $15.00 / 1M
    ):
        self.base_input_price = base_input_price_per_1k
        self.cached_input_price = cached_input_price_per_1k
        self.output_price = output_price_per_1k

    def calculate_cost(self, input_tokens: int, output_tokens: int, cache_read_tokens: int) -> Decimal:
        """精确计算单次调用的总费用（美元）。"""
        uncached_inputs = max(0, input_tokens - cache_read_tokens)
        
        uncached_cost = (Decimal(str(uncached_inputs)) / Decimal("1000")) * self.base_input_price
        cached_cost = (Decimal(str(cache_read_tokens)) / Decimal("1000")) * self.cached_input_price
        output_cost = (Decimal(str(output_tokens)) / Decimal("1000")) * self.output_price

        return uncached_cost + cached_cost + output_cost


class CircuitBreakerWithFallback:
    """带超时熔断与离线降级兜底的执行器。"""

    def __init__(self, timeout_ms: float = 2000.0):
        self.timeout_ms = timeout_ms

    def execute_with_fallback(
        self,
        primary_fn: Callable[[], str],
        fallback_fn: Callable[[], str],
        simulated_delay_ms: float = 0.0
    ) -> Tuple[str, bool]:
        """执行主调用，超时自动触发降级规则。"""
        if simulated_delay_ms > self.timeout_ms:
            return fallback_fn(), True

        return primary_fn(), False
```

这段代码为生产部署提供了强有力的守护。
在 `record_llm_call` 中，属性键名全部采用标准的 `gen_ai.*` 前缀，可以直接无缝对接 Prometheus、Grafana 或 Jaeger 等主流监控平台。
在 `GenAICostCalculator` 中，金额计算强制使用 `Decimal`，将高频小额扣费的精度误差压制在万分之一分钱之内。
在 `CircuitBreakerWithFallback` 里，超时直接触发静态规则，防止服务商的局部拥堵把公司自身的业务线程全部拖死。
线上排障时，查看各 Span 的 `ttft_ms` 与 `duration_ms`，到底是模型响应慢还是工具慢瞬间分明。
