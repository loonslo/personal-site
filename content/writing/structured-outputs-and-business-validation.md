---
title: 模型输出是合法 JSON，为什么还是报销错账？——Structured Outputs 与 Decimal 防线
type: tutorial
date: 2026-11-11
updated: 2026-11-30
series: ai-app-engineering
chapter: 1.3
order: 3
summary: 用约束解码确保 JSON 结构合法后，再由 Pydantic V2 跨字段校验与 Decimal 精度防线拦住财务错账。
draft: false
---
> 代码与测试：`course/1.3/claim_models.py`、`course/1.3/claim_extractor.py`、`course/1.3/test_1_3.py`  
> 运行命令：`python -m pytest course/1.3/test_1_3.py -v`

把大模型接进报销系统，除了回答制度咨询，另一个高频任务是从员工提交的文字说明里提取结构化数据。比如把“小张和小李昨天吃加班餐一共86元，每人43”提取成单号、类别、总金额与分项明细，准备写入财务数据库。

现在的模型 API 大多支持结构化输出模式（Structured Outputs），能保证返回的内容百分之百是合法的 JSON。

但语法合法并不等于业务事实正确。在实际测试中经常会遇到一种情况：模型输出的 JSON 格式完全正确，甚至也能通过基础的字段检查。但仔细一算金额，总金额写着 86 元，下面的两笔明细却分别写着 40 元和 40 元。如果直接拿这个对象去落库，财务账目就会出现亏空。

Anthropic 在总结[智能体构建实践](https://www.anthropic.com/research/building-effective-agents)时指出，处理这类问题不能指望大模型一次性把算术做对。合理的做法是在代码层建立强类型校验，并在发现计算矛盾时带上具体错误给模型一次有界纠错的机会。

---

## 建立业务语义校验与精度防线

如果只是用简单的字典或者基础类型去接收模型返回的 JSON，后续必须在各处代码里手写大量的 `if` 判断去核验金额逻辑。

我们使用 Pydantic V2 构建报销单的校验模型。代码在 `course/1.3/claim_models.py`：

```python
# course/1.3/claim_models.py
from decimal import Decimal
from pydantic import BaseModel, Field, model_validator

class ExpenseItem(BaseModel):
    name: str = Field(min_length=1, description="消费分项名称")
    amount: Decimal = Field(gt=Decimal("0"), description="单项金额，必须大于 0")

class ExpenseClaim(BaseModel):
    claim_id: str = Field(min_length=1, description="报销单号")
    category: str = Field(description="费用类别")
    total_amount: Decimal = Field(gt=Decimal("0"), description="报销总金额")
    items: list[ExpenseItem] = Field(min_length=1, description="明细列表，至少包含一项")

    @model_validator(mode="after")
    def verify_total_matches_items(self) -> "ExpenseClaim":
        # 逐项累加明细金额，验证是否严格等于总金额
        computed = sum(item.amount for item in self.items)
        if computed != self.total_amount:
            raise ValueError(
                f"明细合计金额 ({computed}) 与报销总金额 ({self.total_amount}) 不一致，差额: {abs(computed - self.total_amount)}"
            )
        return self
```

这里所有涉及金额的字段统一使用 `Decimal`。如果用 `float`，多次加减后可能出现 `86.00000000000001` 这类微小尾差，导致等额校验被意外判为不一致。

`@model_validator(mode="after")` 会在所有基础字段类型转换完成后执行跨字段校验。只要明细项加起来对不上总额，就会抛出包含明确差额的 `ValueError`。

---

## 校验失败后的有界纠错重试

当本地代码抓到金额不匹配时，最生硬的做法是直接报错中断。但大模型往往只是在局部算术上犯了糊涂，只要把错误原因明确告诉它，它在第二次通常能准确修正。

我们在 `course/1.3/claim_extractor.py` 中实现这个提取与反馈循环：

```python
# course/1.3/claim_extractor.py
import json
from typing import Callable
from pydantic import ValidationError
from claim_models import ExpenseClaim

def extract_claim_with_retry(
    user_text: str,
    llm_caller: Callable[[list[dict[str, str]]], str],
    max_retries: int = 2
) -> ExpenseClaim:
    last_error: str | None = None
    
    for attempt in range(max_retries + 1):
        # 第一次正常构建 prompt，若之前有错误则把错误信息作为反馈追加进去
        messages = build_extract_messages(user_text, last_error)
        raw_json_str = llm_caller(messages)
        
        try:
            data = json.loads(raw_json_str)
            # 严格经过 Pydantic V2 校验
            claim = ExpenseClaim.model_validate(data)
            return claim
        except (json.JSONDecodeError, ValidationError, ValueError) as err:
            last_error = str(err)
            if attempt == max_retries:
                raise ValueError(f"经过 {max_retries} 次重试后抽取依然失败，最后错误: {last_error}") from err

    raise RuntimeError("不可达分支")
```

这里有两个设计考量：
第一，重试必须是有界的。我们设定了 `max_retries = 2`。如果模型两次纠错依然算不对账，必须直接抛出异常让系统中断或转交人工复核，不能无限期重试消耗资源。
第二，追加给模型的反馈信息必须包含具体的错误原因。比如告诉它“明细合计金额 80 与报销总金额 86 不一致”，模型看到具体数字差额后，调整分项金额的准确率会大幅提升。
