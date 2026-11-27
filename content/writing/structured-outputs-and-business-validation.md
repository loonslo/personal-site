---
title: 模型输出是合法 JSON，为什么还是报销错账？——Structured Outputs 与业务语义校验
type: tutorial
date: 2026-11-10
series: ai-app-engineering
chapter: 1.2
order: 5
summary: 在 Structured Outputs 之上补上 Decimal 核算、业务日期与币种语义校验，并做有界重试。
draft: false
---

在 FinOps 报销平台里，员工提交发票图片或报销说明文本后，后端会调用大模型把非结构化文字抽取成标准报销单字段，方便后续自动入账。

为了让下游代码不再自己去切 Markdown 代码块或正则提取字段，很多人会直接开启模型的 Structured Outputs（结构化输出）功能，把一个 Pydantic 模型传给接口的 `response_format`。请求跑起来之后，接口返回 200，JSON 解析再也不报 `JSONDecodeError` 了。

但财务对账时依然会出现几类典型的错账：不含税金额 `100.00` 加上税额 `6.00`，模型填出来的总额 `total_amount` 却是 `116.00`；报销单上的消费日期比员工入职日期还早半年，或者已经超出公司规定的 90 天报销窗口；收据原文写的是日元 `15000 JPY`，模型把币种填成了 `CNY`，直接按人民币报销了 15000 元；还有些时候，总额明明算对了，入库前用 Python `float` 累加几笔明细时却冒出了 `106.30000000000001`，导致借贷平衡校验直接失败。

---

## 为什么 Schema 合法不等于业务事实正确

开启 Structured Outputs 后，模型推理层会依据 JSON Schema 做受限解码（constrained decoding），保证吐出来的每个键名、枚举值和数据类型都严格符合 Schema 定义。这套机制解决的是**格式语法**问题，管不到以下三类**业务语义**约束：

1. **跨字段数值关系**：JSON Schema 只能声明 `subtotal`、`tax_amount` 和 `total_amount` 都是数字，无法在解码阶段约束 `subtotal + tax_amount == total_amount`。
2. **外部上下文依赖**：模型看一张单据时，并不知道报销人什么时候入职、今天是不是已经超过 90 天报销期限，这些信息在企业的 HR 库和当前系统时间里，不在静态 Schema 中。
3. **二进制浮点精度漂移**：JSON 规范本身没有 `Decimal` 类型，所有小数在 Python `json.loads` 默认都会解析成 `float`。在 IEEE 754 二进制浮点表示下，`100.1 + 6.2` 在 Python 里得到的是 `106.30000000000001` 而不是精确的 `106.3`，财务系统里直接用 `float` 做等值比对迟早会误报不平。

另外还需留心一个结构化输出特有的细节：即使开启了 `response_format`，模型在触发拒答策略时也可能不返回 JSON，而是把原因写进 `message.refusal` 字段、把 `message.content` 置空。代码里如果不先检查 `refusal`，直接去解析 `content` 就会在下游报出莫名其妙的空字符串校验失败。

要挡住这些错账，不能把所有希望寄托在提示词里写“请仔细计算”，而要把算术核对、日期边界和币种一致性写成确定性的 Python 校验代码。

---

## 用 `Decimal` 和 `model_validator` 拦截语义错误

在工程上可以把约束拆成两层：结构层交给 Pydantic 模型和 `response_format` 约束格式；语义层通过 `@model_validator(mode="after")` 结合外部上下文 `ValidationInfo` 做确定性校验，并把所有金额统一转成 `Decimal` 再做运算。

```python
# 教学示例：用 Decimal 与 Pydantic model_validator 实现报销单业务语义校验
from datetime import date, timedelta
from decimal import Decimal, ROUND_HALF_UP
from typing import Literal
from pydantic import BaseModel, Field, ValidationInfo, field_validator, model_validator


class ExpenseClaim(BaseModel):
    invoice_no: str = Field(min_length=4, description="发票或收据编号")
    currency: Literal["CNY", "USD", "JPY"]
    subtotal: Decimal = Field(ge=Decimal("0"))
    tax_amount: Decimal = Field(ge=Decimal("0"))
    total_amount: Decimal = Field(gt=Decimal("0"))
    expense_date: date
    category: Literal["travel", "office", "hospitality"]

    @field_validator("subtotal", "tax_amount", "total_amount", mode="before")
    @classmethod
    def parse_decimal_safely(cls, raw: object) -> Decimal:
        # 先转字符串再构造 Decimal，防止 float 先天精度误差带进运算
        return Decimal(str(raw)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

    @model_validator(mode="after")
    def verify_business_semantics(self, info: ValidationInfo) -> "ExpenseClaim":
        # 1. 跨字段精确加法校验（如遇日元等无分位币种，生产代码应按币种切换精度）
        if self.subtotal + self.tax_amount != self.total_amount:
            raise ValueError(
                f"金额不平：不含税 {self.subtotal} + 税额 {self.tax_amount} "
                f"!= 总额 {self.total_amount}"
            )

        # 2. 结合外部上下文校验入职时间与报销有效期，避免污染发给模型的 Schema
        ctx = info.context or {}
        onboarding_date: date | None = ctx.get("onboarding_date")
        submit_date: date | None = ctx.get("submit_date")
        if onboarding_date and self.expense_date < onboarding_date:
            raise ValueError(f"消费日期 {self.expense_date} 早于入职日期 {onboarding_date}")
        if submit_date and (submit_date - self.expense_date) > timedelta(days=90):
            raise ValueError(f"消费日期 {self.expense_date} 距提交日 {submit_date} 已超过 90 天")
        return self
```

把 `onboarding_date` 和 `submit_date` 放在 `info.context` 而不是字段里，是因为这两个字段属于企业系统事实，不应该让模型去“抽取”或猜测，也不用把它们塞进发给模型的 JSON Schema。下游调用校验时只需要执行 `ExpenseClaim.model_validate_json(raw_json, context={...})`，既复用了同一套模型结构，又把实时业务规则挂了上去。如果财务排查发现某类单据频繁因为 `0.01` 的尾差被拦截，可以在日志里对比抽取出来的 `subtotal`、`tax_amount` 和 `total_amount` 原文，确认是发票本身存在四舍五入抹零（此时可设置 0.01 元的显式容差），还是模型把小费或附加费漏算进了 `subtotal`。

---

## 把报错原文喂回模型，做有界修正重试

校验报错之后，直接拿完全相同的请求原样重试通常没用，温度设为 `0.0` 时模型大概率还会输出一模一样的结果。更有效的做法是把确定性校验抛出的报错原文当成新一轮 `user` 消息追加进对话，让模型对照原文修正具体字段；同时必须给重试次数设定硬上限（例如最多修正 2 次），超出上限就停下来转人工复核，防止在脏单据上无限烧 token。

```python
# 教学示例：带报错反馈的有界修正重试与人工复核兜底
from openai import AsyncOpenAI
from pydantic import ValidationError

MAX_REPAIR_RETRIES = 2


async def extract_claim_with_retry(
    client: AsyncOpenAI, raw_receipt_text: str, context: dict
) -> dict:
    messages = [
        {"role": "system", "content": "你是财务票据抽取助手，严格按原文事实抽取报销字段。"},
        {"role": "user", "content": f"请抽取以下票据信息：\n{raw_receipt_text}"},
    ]
    error_history: list[str] = []

    for attempt in range(1, MAX_REPAIR_RETRIES + 2):
        resp = await client.beta.chat.completions.parse(
            model="gpt-4o-mini",
            messages=messages,
            temperature=0.0,
            response_format=ExpenseClaim,
        )
        raw_content = resp.choices[0].message.content or ""
        try:
            # 用服务端业务上下文重新校验，而不直接信任无上下文的解析对象
            claim = ExpenseClaim.model_validate_json(raw_content, context=context)
            return {"status": "verified", "claim": claim, "attempts": attempt, "errors": error_history}
        except ValidationError as exc:
            err_msg = "; ".join(err["msg"] for err in exc.errors())
            error_history.append(err_msg)
            if attempt > MAX_REPAIR_RETRIES:
                break
            # 把确定性报错原文喂回模型，要求对照原始票据重填
            messages.append({"role": "assistant", "content": raw_content})
            messages.append({"role": "user", "content": f"上次抽取未通过财务校验：{err_msg}。请核对原文修正。"})

    return {"status": "needs_human_review", "claim": None, "attempts": MAX_REPAIR_RETRIES + 1, "errors": error_history}
```

这段逻辑没有直接把 SDK 自动解析后的对象当作最终结果，而是取出原始 JSON 字符串再走一遍带 `context` 的 `model_validate_json`，确保入职日期和超期规则一定会被执行。下游财务系统只需要读取返回字典里的 `status` 字段：`verified` 才允许进入后续预算扣减和打款提案；`needs_human_review` 则连同 `error_history` 一起推进人工复核队列，审批人一眼就能看到系统拦截的具体原因，不需要重新读一遍原始发票从头排查。

至于跨币种错填（例如日元收据被抽成 `CNY`），可以在语义校验器里补充原文字面线索比对：如果传入 `context` 的原文包含 `JPY`、`日元` 或 `円` 等符号而抽取结果却是 `CNY`，直接抛出 `ValueError` 拦截；同时对 `JPY` 这类无分位币种单独按整数位做精度归整。把动态业务规则留在 Python 校验器里而不是硬塞进 JSON Schema，还能保证发给模型的结构定义长期稳定。

---

## 怎么验证与使用边界

为了避免改动提示词或校验规则后把旧问题放行，可以准备一组离线脏样本用 `pytest` 做确定性断言。每条用例只依赖固定输入与测试替身，不需要联网调用模型：

```python
# 教学示例：验证金额不平、浮点精度与日期超期的离线单元测试思路
from datetime import date
import pytest
from pydantic import ValidationError

def test_claim_semantic_validation_catches_bad_math_and_dates():
    ctx = {"onboarding_date": date(2025, 1, 15), "submit_date": date(2026, 3, 1)}
    # 1. 常见浮点精度误差组合（100.10 + 6.20）转 Decimal 后应精确相等
    valid_json = (
        '{"invoice_no":"INV-1001","currency":"CNY","subtotal":100.1,'
        '"tax_amount":6.2,"total_amount":106.3,"expense_date":"2026-02-10","category":"office"}'
    )
    claim = ExpenseClaim.model_validate_json(valid_json, context=ctx)
    assert claim.total_amount == Decimal("106.30")

    # 2. 总额算错 10 元时，Schema 虽合法但业务校验必须抛出 ValidationError
    bad_math_json = valid_json.replace('"total_amount":106.3', '"total_amount":116.3')
    with pytest.raises(ValidationError, match="金额不平"):
        ExpenseClaim.model_validate_json(bad_math_json, context=ctx)
```

上面这段测试没有启动真实大模型，而是直接构造贴近真实出错形态的 JSON 文本喂给 `ExpenseClaim.model_validate_json`。下游自动化流水线可以把所有历史错账单据沉淀成类似的回归用例集；每次调整校验阈值或币种规则时跑一遍这套离线测试，就能立刻确认没有因为修一个分支而把之前的校验漏洞重新放行。

除此之外，在有界重试流程上还需要补两组替身测试：

- **跨币种线索样本**：构造原文包含 `15000 JPY` 或 `円`、但 JSON 错填成 `CNY` 的样本，验证币种冲突检查能够拦截。
- **有界重试替身测试**：用测试替身模拟模型前两次返回错账 JSON、第三次返回正确 JSON，断言最终返回 `verified` 且 `attempts == 3`；再模拟连续三次都返回错账 JSON，断言循环严格在第 3 次结束（初始 1 次 + 最多重试 2 次）并返回 `needs_human_review`；同时补充 `message.refusal` 非空分支的用例，验证拒答时不会反复重试浪费额度。

这套有界重试机制有一个明确的前提：**原始输入里确实包含能用来改对的线索**。例如 OCR 文本里同时出现了日文“円”和金额，模型第一次误判成了 `CNY`，或者漏看了一行附加税，把报错喂回去后往往能自己纠偏。但如果是收据图片本身模糊截断、发票本来就少印了一栏税额，或者员工提交的就是一张不合规的过期票据，让模型多试两次也变不出正确数据，此时立刻停下来转人工处理比继续重试更合理。

同时也要守住 Schema 的职责边界：不要把入职日期、历史报销单列表这类动态查询结果硬塞进发给模型的 JSON Schema。Schema 只负责固定字段名、类型和基础枚举，跨字段算术核对与数据库事实校验全部留在模型返回之后的 Python 代码里完成。
