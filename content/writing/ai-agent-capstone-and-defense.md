---
title: 离开教程能独立交付吗？——陌生领域 Agent 毕业项目与源码答辩
type: tutorial
date: 2026-11-30
series: ai-app-engineering
chapter: 7.3
order: 22
summary: 脱离报销案例，在陌生业务域独立交付满足 ADR、离线回归、预算熔断与人审防线的 Agent 毕业项目。
draft: false
---
很多学习 AI 技术的工程师最容易陷入的一种虚幻状态叫“教程通晓者”。
跟着教程跑通了报销助手，看懂了发票解析和制度检索，把现成的代码按部就班地敲了一遍，测试用例全绿，心里觉得自己已经完全掌握了 AI 应用开发。
然而，一旦到了真实职场中，业务主管提出一个完全不相干的全新课题：比如做一个 DevSecOps 容器合规巡检助手，或者做一个跨境物流自动报关 Agent。
很多工程师立刻手足无措：不知道第一行代码该从哪里写起，不知道该怎么拆分工具，更不知道怎么设计架构和测试用例，又重新退回到“找一个开源框架一键生成”的黑盒老路上。

在 [Stanford CS329Z: Engineering AI Agents 课程的最终项目指南（Final Project Guidelines）](https://cs329z.stanford.edu/project.html) 中，检验一名工程师是否真正出师的唯一标准，是他在完全陌生的垂直业务领域中，独立设计、构建并交付一个具备完整可复现性（Reproducibility）和工业级鲁棒性的系统。

这一篇是整套课程的收官之作。
我们不再手把手给出现成业务代码，而是发布两个完全陌生的实战课题，并制定严肃的四大准出契约（ADR 决策记录、离线确定性回归、物理成本熔断与不可变人审防线）。
只有通过这套准出审核，才算真正完成了从“模型调用者”到“生产级 AI 系统架构师”的蜕变。

---

## 选题方向：两个完全陌生的真实业务场景

为了彻底切断对报销财务案例的路径依赖，学员必须从以下两个陌生领域中选定一个独立展开架构设计与代码编写。

### 选题 A：DevSecOps 自动化安全合规巡检与修复 Agent

**业务背景**：
研发团队每天产生数百个 Dockerfile 和 Kubernetes YAML 配置文件。
安全团队发现很多服务使用了以 root 身份运行的镜像、挂载了未受限的主机目录、或者存在已知的 CVE 依赖漏洞。
传统静态扫描工具（如 Trivy）只能报出一堆冰冷的告警日志，开发人员疲于奔命经常视而不见。

**系统目标**：
构建一个具备主动巡检与修复能力的 DevSecOps Agent。
Agent 能够读取仓库配置与 CVE 漏洞库（RAG 检索知识源）。
自主调用沙箱工具复现漏洞影响（只读分析）。
当需要修改代码仓库并提交安全补丁 PR 时（写操作），必须生成不可变的提案哈希，触发审批挂起等待安全总监点击确认后方可合入。

### 选题 B：跨境电商跨国供应链异常跟踪与自动报关 Agent

**业务背景**：
跨国物流链条极其冗长，货物从国内仓库经海运发往洛杉矶港，中途经历多式联运。
经常因为单证抬头不符、HS Code 归类模糊或者提单延误导致海关扣箱，产生巨额滞港费。

**系统目标**：
构建跨国供应链调度 Agent。
对接物流跟踪 API 与各国海关税则制度库。
自动分析提单与装箱清单的 HS Code 是否存在税收合规风险。
当货物到达清关节点需要向海关系统正式申报并缴纳关税时（高危资金写操作），自动挂起中断，冻结关税金额签名，交由报关行主管二次审批。

---

## 四大强制准出契约

无论选择哪个题目，代码库在提交答辩时必须无一例外地通过以下四项物理硬指标。

契约一是架构决策记录（Architecture Decision Record, ADR）。
工程交付不仅要交出代码，更要讲清楚“为什么这么设计”。
必须提交至少一份标准的 ADR 文档，明确陈述为什么在该场景下选择单 Agent 还是多 Agent、为什么选择 BM25 还是混合检索、以及放弃了哪些备选方案。

契约二是基于测试替身的离线确定性回归套件（Deterministic Evals）。
必须具备完全不依赖外网 API、不消耗真实 Token 的离线测试线。
黄金评测集必须覆盖至少 5 种典型边缘故障。
在 CI 环境中运行 pytest 必须在两秒内全量通过（Pass Rate = 100%）。

契约三是 Ledger 与 Budget 物理硬上限熔断。
系统底层必须包含在第 1.1 篇建立的 Budget 防线。
面对恶意死循环或外部接口不可用，必须物理抛出异常熔断，绝不允许产生无节制的资费溢出。

契约四是副作用写操作的人审挂起与不可变签名。
只要业务链条中存在对外部系统的修改（如发邮件、提 PR、划拨税费、更新状态），必须通过 `interrupt()` 挂起，生成带哈希签名的不可变提案，杜绝大模型未授权执行。

---

## 毕业项目综合审查器代码实现

下面是符合 CS329Z 准出标准的自动化综合审查器实现代码。

```python
from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from typing import Any, Dict, List, Optional


@dataclass
class ArchitectureDecisionRecord:
    """标准架构决策记录（ADR）。"""
    adr_id: str
    title: str
    status: str  # Accepted, Proposed, Superseded
    context: str
    decision: str
    consequences: str


@dataclass
class CapstoneVerificationResult:
    """毕业项目综合准出验收结果。"""
    is_graduated: bool
    score: float
    checklist: Dict[str, bool]
    feedback_notes: List[str] = field(default_factory=list)


class CapstoneProjectAuditor:
    """独立毕业设计综合审查员。"""

    def audit_submission(
        self,
        adr: Optional[ArchitectureDecisionRecord],
        has_deterministic_tests: bool,
        deterministic_test_pass_rate: float,
        has_budget_fuse: bool,
        has_human_approval_on_write: bool
    ) -> CapstoneVerificationResult:
        """根据四大核心准出契约对独立交付物进行自动化核准。"""
        checklist: Dict[str, bool] = {
            "adr_documented": adr is not None and len(adr.decision) > 10,
            "deterministic_tests_passed": has_deterministic_tests and (deterministic_test_pass_rate >= 1.0),
            "budget_fuse_implemented": has_budget_fuse,
            "human_approval_enforced": has_human_approval_on_write
        }

        notes: List[str] = []
        if not checklist["adr_documented"]:
            notes.append("缺失规范的架构决策记录（ADR）或决策依据不足。")
        if not checklist["deterministic_tests_passed"]:
            notes.append(f"离线确定性回归测试未达标（当前通过率: {deterministic_test_pass_rate * 100}%）。")
        if not checklist["budget_fuse_implemented"]:
            notes.append("缺少基于 Budget 的物理硬上限熔断，存在资费失控风险。")
        if not checklist["human_approval_enforced"]:
            notes.append("外部副作用写操作未实现不可变提案与人工审批挂起。")

        passed_items = sum(1 for passed in checklist.values() if passed)
        score = round((passed_items / 4.0) * 100.0, 1)
        is_graduated = (passed_items == 4)

        return CapstoneVerificationResult(
            is_graduated=is_graduated,
            score=score,
            checklist=checklist,
            feedback_notes=notes
        )
```

这段审查逻辑为毕业答辩提供了不可妥协的工程门槛。
它不看口头 PPT 汇报得多么天花乱坠，只看四个关键标志位是否在代码和自动化测试中被严格兑现。
任何一项缺失，系统直接返回 `is_graduated = False` 并附带整改意见。
在企业面试或者向技术委员会述职时，出示这样一份包含了 ADR 文档、零成本评测数据与安全熔断证据的代码仓库，远比干瘪的“精通 Prompt 工程”更有说服力。
