---
title: 回答错了，为什么不该先改 Prompt？——从 Trace 到错误归因分类与黄金评测集构建
type: tutorial
date: 2026-11-24
updated: 2026-11-30
series: ai-app-engineering
chapter: 6.1
order: 16
summary: 通过 Trace 链路记录与 Open Coding 根因分类定位失败阶段，建设可复现的 Golden Dataset 黄金评测集。
draft: false
---
在日常的 AI 应用维护中，最常见也最危险的调试习惯莫过于“玄学改 Prompt”。
业务人员反馈了一个线上 Bad Case：“员工报销高铁二等座，模型居然回答需要副总裁特批，审核被错误驳回了”。
工程师听到反馈后，立刻打开代码库里的系统提示词文件，顺手在末尾加上一句强调：
“注意：二等座是普通员工标准，不需要副总裁审批！”
改完之后在本地随手测了两个句子，发现修好了，直接提交上线。

几天之后，新的客诉接踵而至：普通员工乘坐商务舱的申请被模型直接判定为合规通过。
工程师为了按下葫芦，又在 Prompt 里追加补丁。
提示词越改越长，堆砌了几十条相互冲突的特例，模型面对长上下文开始顾此失彼。
最后整个团队陷入了死循环：修好一个 Bug，引发两个旧功能回归，谁也不敢再碰那段脆弱的提示词。

在 [Anthropic 2026 年重磅发布的《Demystifying Evals for AI Agents》](https://www.anthropic.com/engineering/demystifying-evals-for-ai-agents) 以及 [Shankar 关于大模型数据飞轮的研究](https://sh-reya.github.io/data-flywheels/) 中，工业界给出了清晰的治理法则：
大模型应用出现错误时，绝对不该第一步就去改 Prompt。
必须先顺着调用链 Trace 进行质性归因，搞清楚故障究竟发生在复合系统的哪个物理环节，并将真实的线上失败案例蒸馏沉淀为“黄金评测集”（Golden Dataset）。

---

## 错误归因的四大物理层次

复合 AI 系统由多个子系统串联而成。
模型最终输出了一句错误的文字，根因可能完全不在模型的语言生成上。
必须建立四级排查分类法（Error Taxonomy）。

第一级是检索失败（RETRIEVAL_FAILURE）。
查看 Trace 链路里的知识召回结果。
如果用户提问高铁标准，检索器根本没有把《差旅管理办法第二条》召回进上下文，而是召回了一堆办公用品采购规范。
上下文里根本没有正确的知识，模型巧妇难为无米之炊，只能靠预训练记忆胡编乱造。
此时去改 Prompt 是南辕北辙，真正该优化的是分词器、倒排索引或者混合检索权重。

第二级是结构化抽取错误（EXTRACTION_ERROR）。
发票识别节点把发票金额 450 元提取成了 45 元，或者把销售方少看了一个字。
上游输入本身就是脏数据，下游基于错误数据展开推导，自然得出荒谬结论。
此时应该排查 OCR 模型或者 Pydantic 校验层，而不是改文字提示词。

第三级是工具违规（TOOL_VIOLATION）。
Agent 在执行过程中试图调用一个不存在的函数，或者传入了非法格式的参数导致接口抛出 500。
这属于工具契约与 Schema 描述层面的问题。

第四级才是推理逻辑偏差（REASONING_ERROR）。
只有当正确的制度切片被准确召回、输入的发票数据完全精准、工具调用毫无差错，但模型依然把字面意思理解反了，才属于模型本身的推理偏差。
只有到了这一步，才有针对性地调整提示词或者升级模型参数量。

---

## 黄金评测集（Golden Dataset）的沉淀飞轮

靠人工在网页对话框里随手试两个输入，永远无法衡量系统的真实质量。
每一个被用户投诉的线上失败案例，都是千金难买的宝贵资产。

标准的工程做法是建立数据飞轮机制：
将线上脱敏后的真实失败样本提取出来，经过人工校验打标，固化为一条条标准的基准测试用例。
用例中明确约定输入提问、必须命中的制度条款编号（Expected Citations）、期望触发的工具清单（Expected Tools）、以及最终的审核状态期望值。

这份用例集一旦建立，就成为了整个团队的“安全气囊”。
后续任何人想要修改 Prompt、调整检索算法或者替换大模型版本，必须在黄金测试集上自动化运行打分。
只有当整体准确率超越基线且核心用例零回归时，代码才被允许合并。

---

## 归因分析器与评测集导出代码实现

下面是完整的链路错误归因分类器与黄金数据集管理代码。

```python
from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from enum import Enum
from pathlib import Path
from typing import Any, Dict, List, Optional


class ErrorCategory(str, Enum):
    """四大核心错误归因枚举。"""
    RETRIEVAL_FAILURE = "RETRIEVAL_FAILURE"    # 检索未召回目标条款
    EXTRACTION_ERROR = "EXTRACTION_ERROR"      # 数据抽取数值不符
    REASONING_ERROR = "REASONING_ERROR"        # 知识齐备但逻辑推导出错
    TOOL_VIOLATION = "TOOL_VIOLATION"          # 工具不存在或参数越权


@dataclass
class GoldenTestCase:
    """标准黄金测试用例契约。"""
    case_id: str
    user_query: str
    expected_citations: List[str]
    expected_tool_calls: List[str]
    expected_final_status: str  # approved, rejected, awaiting_approval


class TraceErrorAnalyzer:
    """分析执行轨迹并定位根因。"""

    def analyze_trace(self, trace_log: Dict[str, Any]) -> ErrorCategory:
        """根据链路中的关键标志位判定错误归因。"""
        # 1. 优先检查工具执行层
        tool_errors = trace_log.get("tool_errors", [])
        if tool_errors:
            return ErrorCategory.TOOL_VIOLATION

        # 2. 检查知识检索层
        citations = trace_log.get("retrieved_citations", [])
        required_clause = trace_log.get("target_clause")
        if required_clause and required_clause not in citations:
            return ErrorCategory.RETRIEVAL_FAILURE

        # 3. 检查数据抽取层数值一致性
        parsed_amount = trace_log.get("parsed_amount")
        ground_truth_amount = trace_log.get("actual_amount")
        if parsed_amount is not None and ground_truth_amount is not None:
            if abs(float(parsed_amount) - float(ground_truth_amount)) > 0.001:
                return ErrorCategory.EXTRACTION_ERROR

        # 4. 前置步骤均合规，归结为模型推理偏差
        return ErrorCategory.REASONING_ERROR

    def export_golden_dataset(self, cases: List[GoldenTestCase], output_path: str) -> None:
        """导出 JSONL 格式的黄金测试集。"""
        out_file = Path(output_path)
        out_file.parent.mkdir(parents=True, exist_ok=True)
        with open(out_file, "w", encoding="utf-8") as f:
            for case in cases:
                line = json.dumps(asdict(case), ensure_ascii=False)
                f.write(line + "\n")
```

这段实现把模糊的情绪化反馈转变成了严谨的工程指标。
在 `analyze_trace` 中，函数逐层检查工具报错、条款召回、数值偏差，排查顺序严格对应系统的数据流向。
在 `export_golden_dataset` 中，测试集被存为行分隔的 JSONL 格式，便于流式读取和版本控制工具（如 Git）进行差异追踪。
下游的 CI 流水线在收到新的 Pull Request 时，可以直接加载该文件进行自动化回归比对。
线上排障时，查看该分类结果就能瞬间明确到底该找算法团队修检索，还是找后端团队修工具入参。
