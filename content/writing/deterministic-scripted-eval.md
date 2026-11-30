---
title: 离线不花钱怎么测 Agent？——基于 ScriptedLM 的确定性断言与 Docker 隔离测试
type: tutorial
date: 2026-11-25
updated: 2026-11-30
series: ai-app-engineering
chapter: 6.2
order: 17
summary: 用可回放的 ScriptedLM 测试替身与容器隔离环境做毫秒级、零成本的离线确定性回归断言。
draft: false
---
在传统软件工程中，执行一次单元测试套件通常只需要几百毫秒，而且完全在本地 CPU 上运行，不产生任何网络流量和外部账单。
但在引入大模型之后，很多团队的自动化测试体系被彻底打乱：
运行一次包含 50 条测试用例的端到端评测，必须向云端大模型 API 发起 50 次甚至数百次网络请求。
遇到外网机房抖动或者并发限流（429 Too Many Requests），整套测试经常莫名挂掉。
更让人难以承受的是财务成本：如果团队每天有数十次代码提交，每次提交在 CI 流水线里都要花掉几十美元的 API Token 费用，一个月下来测试费用甚至超过了业务服务器本身。
由于模型天生具备采样随机性（Temperature 波动），相同的用例上午测是绿的，下午测可能就红了，导致开发者对自动化测试完全丧失信任。

在 [Stanford CS329Z 课程的评测架构设计](https://github.com/cs329z/assignment1-harness) 以及现代容器化开发规范中，工业界提出了“确定性分层测试”的核心范式：
将评测严格切分为离线确定性测试（Deterministic Tests）与线上抽样评测（Live Tests）。
日常的代码回归、CI 门禁与业务逻辑校验，强制基于可回放的 `ScriptedLM` 替身在本地容器中离线运行，做到零网络依赖、零 API 成本、以及毫秒级的绝对确定性。

---

## 为什么我们能用 ScriptedLM 测 Agent

很多初学者存在一个误区，以为测试 Agent 就必须每次都让真实大模型去“思考”。
这个想法混淆了“测试业务宿主系统的正确性”与“评估基础模型的智商”。

在第 4 阶段中我们已经看到，Agent 的核心是由外部 Python 宿主程序驱动的控制循环：
解析发票、校验入参、调用数据库、比对条款、行级加锁、计算金额。
这套复杂的宿主逻辑和业务防线，必须通过数以百计的测试用例反复检验。
如果每次都依赖真实大模型，不仅慢且贵，更无法稳定构造边界异常：
你怎么通过 Prompt 强迫真实模型在第 2 步一定犯一个特定的参数格式错误来检验你的自愈逻辑？
怎么强迫模型连续死循环 10 次来检验你的步数熔断器？

`ScriptedLM` 就是为了解决这一痛点而生的测试替身。
它是一个轻量级的模拟客户端，内部持有一个预设的动作字典。
当宿主程序传入特定的用户提问或上下文时，`ScriptedLM` 像录像机一样回放预设的模型回复与工具调用意图。
通过编写不同的回放脚本，我们可以在本地完全确定地模拟出模型的任意行为：完美回答、漏传参数、调用未知工具、以及死循环。

---

## 确定性断言的三大硬指标

在离线确定性评测中，不能看模糊的主观感受，必须计算可量化的硬指标。

指标一是最终业务状态一致性（Pass Rate）。
发票该批准的单据是否进入了 `approved`，该挂起人工审核的大额单据是否准确进入了 `awaiting_approval`，违规单据是否被驳回。

指标二是制度条款引用召回率（Citation Accuracy）。
业务决策依据的制度条款号（如 `MEAL-02/v2`）是否被检索器准确召回并作为证据绑定。
即使最终决策蒙对了，只要引用的条款号错了，该用例依然判定为不通过。

指标三是工具调用准确率（Tool Call Accuracy）。
Agent 在执行过程中调用的工具序列是否与基准用例完全一致，有没有遗漏必调的核验接口，有没有多调不该碰的写操作。

---

## 评测运行器与统计报表代码实现

下面是完整的 `DeterministicEvalHarness` 实现代码。
它负责读取第 6.1 篇生成的黄金测试集，驱动宿主应用与 `ScriptedLM` 协作，并输出标准化的评测报表。

```python
from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional


@dataclass
class EvalMetricSummary:
    """自动化评测统计报表。"""
    total_cases: int
    passed_cases: int
    pass_rate: float
    citation_accuracy: float
    tool_call_accuracy: float


class ScriptedLM:
    """脚本化回放模型替身，根据输入中的关键词确定性命中预设回复。"""

    def __init__(self, reply_map: Dict[str, Dict[str, Any]]):
        self.reply_map = reply_map
        self.call_history: List[str] = []

    def generate(self, prompt: str) -> Dict[str, Any]:
        """确定性匹配回放动作。"""
        self.call_history.append(prompt)
        for key, canned in self.reply_map.items():
            if key in prompt:
                return canned
        return {"content": "默认无法识别", "tool_calls": []}


class DeterministicEvalHarness:
    """离线确定性评测测试线。"""

    def __init__(
        self,
        scripted_lm: ScriptedLM,
        app_executor: Callable[[str, ScriptedLM], Dict[str, Any]]
    ):
        self.scripted_lm = scripted_lm
        self.app_executor = app_executor

    def run_eval_dataset(self, jsonl_path: str) -> EvalMetricSummary:
        """读取黄金测试集，逐条运行应用并统计各维度准确率。"""
        dataset_file = Path(jsonl_path)
        if not dataset_file.exists():
            raise FileNotFoundError(f"评测集文件不存在: {jsonl_path}")

        cases: List[Dict[str, Any]] = []
        with open(dataset_file, "r", encoding="utf-8") as f:
            for line in f:
                if line.strip():
                    cases.append(json.loads(line.strip()))

        total = len(cases)
        if total == 0:
            return EvalMetricSummary(0, 0, 0.0, 0.0, 0.0)

        passed_count = 0
        citation_matches = 0
        tool_matches = 0

        for case in cases:
            query = case["user_query"]
            expected_citations = set(case.get("expected_citations", []))
            expected_tools = set(case.get("expected_tool_calls", []))
            expected_status = case.get("expected_final_status")

            # 驱动被测应用
            result = self.app_executor(query, self.scripted_lm)

            actual_citations = set(result.get("citations", []))
            actual_tools = set(result.get("tools_called", []))
            actual_status = result.get("final_status")

            # 断言条款引用合规性
            c_ok = expected_citations.issubset(actual_citations)
            if c_ok:
                citation_matches += 1

            # 断言工具调用路径合规性
            t_ok = expected_tools.issubset(actual_tools)
            if t_ok:
                tool_matches += 1

            # 综合状态核对
            if c_ok and t_ok and (actual_status == expected_status):
                passed_count += 1

        return EvalMetricSummary(
            total_cases=total,
            passed_cases=passed_count,
            pass_rate=round(passed_count / total, 4),
            citation_accuracy=round(citation_matches / total, 4),
            tool_call_accuracy=round(tool_matches / total, 4)
        )
```

这段代码为 CI 流水线提供了坚实的底座。
在 `run_eval_dataset` 运行期间，所有数据均在内存中流转，读取本地预设好的黄金测试集，不需要任何 API 密钥或代理服务器。
统计出的 `pass_rate`、`citation_accuracy` 和 `tool_call_accuracy` 是完全客观的数学比值，运行一百次结果绝无二致。
下游的自动化门禁只要设定 `summary.pass_rate == 1.0`，就可以把破坏业务规则的代码严密拦截在上线之前。
在排查不通过的用例时，由于所有回放内容均在代码字典里，可以设置断点单步跟踪整个系统的状态跃迁。
