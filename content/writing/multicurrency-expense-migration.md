---
title: 两小时新增需求：如何在不破坏现有系统的前提下做跨币种报销？
type: tutorial
date: 2026-11-29
updated: 2026-11-30
series: ai-app-engineering
chapter: 7.2
order: 21
summary: 基于演进式数据模型与确定性 Decimal 汇率折算服务，在不改动既有人民币规则的前提下扩展多币种报销。
draft: false
---
在真实的企业敏捷研发中，最考验工程水准的不是从零搭建一个新系统，而是在已经上线跑满真实业务的代码库里进行限时增量迭代。
周五下午四点，财务总监发来紧急需求：
“公司海外业务刚刚谈成，下周一高管和销售团队要在东京和新加坡出差，必须支持日元（JPY）、美元（USD）和欧元（EUR）的差旅发票直接申报。下周一早晨系统必须准时支持，而且现有的国内人民币报销流程绝对不能受影响！”

面对这种突发需求，缺乏重构经验的团队往往会慌不择路：
有人想把全库所有涉及 `amount` 的字段名称全改成 `cny_amount`，引发十几处报错。
有人想在几十个提示词里大篇幅交代汇率换算逻辑，让大模型自己去做浮点数乘法，结果导致算错金额。
数据库历史表里存着几十万条老数据，如果直接修改表字段约束，线上数据库会瞬间锁表报错。

在 [Martin Fowler 提出的演进式数据库设计理念（Evolutionary Database Design）](https://martinfowler.com/articles/evodb.html) 中，高水平的工程重构遵循“平行演进与扩展开闭原则”：
通过向后兼容的字段扩充、将汇率计算收敛在独立的确定性服务内、以及将外币统一折算为基准本币（Base Amount in CNY），我们在两小时内就能优雅交付新能力，既有的人民币校验规则一行代码都不用修改。

---

## 绝对不要让大模型去算汇率

很多初学者容易有一种“大模型全能”的迷信。
他们给模型灌入提示词：“当前美元对人民币汇率是 7.25，请帮我计算 128.5 美元折合多少人民币”。
这种做法在财务系统里是绝对的自杀行为。

大模型是一个概率语言模型，它不是计算器。
面对 `128.5 * 7.25` 这种多位浮点数乘法，模型极容易在某一位上发生幻觉进位。
更致命的是，外部金融汇率每天都在波动。
如果把汇率写死在 Prompt 里，汇率一变，所有的提示词都要重新改一遍。

正确的设计模式是职责分离：
大模型只负责从发票图片或者文本中提取原始要素：币种（Currency）与原币金额（Original Amount）。
具体的汇率查询与折算，必须交由后端的确定性汇率服务（CurrencyExchangeService）使用标准 `Decimal` 运算库执行。

---

## 演进式数据模型设计：平行扩充字段

为了不破坏线上既有的存量数据和已有测试，绝不能去修改或者删除旧字段。
在 Pydantic 或数据库模型中，我们采取平行扩充策略：
保留 `original_amount` 作为原始申报金额。
新增 `currency` 字段，默认值显式指定为 `Currency.CNY`。
新增 `base_amount_cny` 字段，用于存放折算后的人民币基准金额。

通过这种设计，所有历史老单据在反序列化时，由于 `currency` 默认是 `CNY`，系统自动将其原币金额等额赋值给 `base_amount_cny`。
存量系统的所有报销上限校验、审计规则和审批流，统一面向 `base_amount_cny` 进行核验。
原本写好的“工作餐每人上限 50 元”、“打车上限 150 元”等几十条复杂规则，直接无缝继承，一条都不需要重写。

---

## 跨币种服务与平滑迁移代码实现

下面是完整的汇率换算服务与 V2 兼容模型实现代码。

```python
from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal, ROUND_HALF_UP
from enum import Enum
from typing import Dict, Optional


class Currency(str, Enum):
    CNY = "CNY"
    USD = "USD"
    EUR = "EUR"
    JPY = "JPY"


@dataclass(frozen=True)
class ExpenseClaimV2:
    """平滑升级后的 V2 版本报销单模型。
    
    保持对 V1（纯 CNY）单据的完全向后兼容。
    """
    claim_id: str
    original_amount: str
    currency: Currency = Currency.CNY
    # 折算为人民币基准的结算金额
    base_amount_cny: Optional[str] = None


class CurrencyExchangeService:
    """汇率换算服务。"""

    def __init__(self, rates_to_cny: Optional[Dict[Currency, Decimal]] = None):
        # 预设基准汇率表（相对于 1 单位外币对应的人民币元）
        self.rates = rates_to_cny or {
            Currency.CNY: Decimal("1.0000"),
            Currency.USD: Decimal("7.2500"),
            Currency.EUR: Decimal("7.8000"),
            Currency.JPY: Decimal("0.0470")
        }

    def convert_to_cny(self, amount_str: str, currency: Currency) -> Decimal:
        """将任意币种金额精确折算为人民币（CNY），保留两位小数。"""
        amt = Decimal(amount_str)
        rate = self.rates.get(currency, Decimal("1.0000"))
        cny_val = amt * rate
        # 强制四舍五入保留两位小数
        return cny_val.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

    def process_claim(self, claim: ExpenseClaimV2) -> ExpenseClaimV2:
        """为单据补充人民币基准金额，不破坏原有字段结构。"""
        cny_amount = self.convert_to_cny(claim.original_amount, claim.currency)
        return ExpenseClaimV2(
            claim_id=claim.claim_id,
            original_amount=claim.original_amount,
            currency=claim.currency,
            base_amount_cny=str(cny_amount)
        )
```

这段实现展现了演进式架构的克制之美。
在 `ExpenseClaimV2` 中，`currency` 默认等于 `Currency.CNY`，使历史存量单据无需任何数据库迁移刷数脚本就能立刻正常加载。
在 `convert_to_cny` 中，所有乘法计算全部采用 `Decimal`，并强制通过 `ROUND_HALF_UP` 规整为两位小数，排除了二进制浮点数带来的尾数抖动。
下游的合规审核逻辑只需要统一读取 `base_amount_cny` 进行标准比对。
线上排障时，查看 `original_amount`、`currency` 与 `base_amount_cny` 三个字段，可以瞬间还原出当时是按哪种外币、哪个换算基准折算得出的人民币金额。
