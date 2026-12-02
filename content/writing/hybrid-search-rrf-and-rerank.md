---
title: 为什么搜索报销条款号却找不到制度？——从向量检索到 Hybrid 混合重排与版本失效
type: tutorial
date: 2026-11-15
updated: 2026-12-02
series: ai-app-engineering
chapter: 3.2
order: 7
summary: 结合 BM25 精确匹配与稠密向量语义召回，用 RRF 倒数排序融合与软删除版本治理解决条款漏检与过期污染。
draft: false
---
做知识库或者问答系统上线之后，很多团队都会遇到一个尴尬的现象。
业务人员在系统里搜索非常具体的条款号，例如“MEAL-02”或者“发票代码 044002100111”，系统反而给出了一堆语义看似接近但完全不相干的差旅或者日常报销解释。
而在搜索“晚上肚子饿了吃夜宵给报吗”这种口语时，系统反而能蒙对。

这种现象的原因在于纯向量嵌入模型的特性。
在向量空间中，“MEAL-02”通常会被切成几个离散的 subword token，它在语义空间里没有丰满的上下文支撑，计算出来的余弦相似度极低。
相反，词表检索（BM25）对精确字符串具备极强的敏感度。
但如果我们完全退回到 BM25，口语化表达又会因为关键词不重合而全面扑空。

除了召回精度的矛盾，企业制度还存在更致命的“版本污染”。
去年公司规定工作餐补贴上限是 30 元，今年发文调整为 50 元。
如果向量数据库里历史切片没有软删除或者版本隔离，模型就会同时检索出两份相互冲突的条款，导致给员工解答时张冠李戴。

在 [Karpukhin 等人关于稠密检索（DPR）的研究](https://arxiv.org/abs/2004.04906) 以及 [Khattab 与 Zaharia 提出的 ColBERT 后期交互思想](https://arxiv.org/abs/2004.12832) 中，工业界对检索架构达成了共识：单一检索方式无法同时满足精确匹配与语义泛化。
真正的生产级知识库必须采用稠密与稀疏双路召回，通过倒数排序融合（Reciprocal Rank Fusion, RRF）重排，并配合生命周期版本治理。

![Hybrid 混合召回与版本治理架构：先以 is_active 过滤旧版本制度，再通过 BM25 与向量双路 RRF 融合排序](/shots/hybrid-rrf-version-governance.svg)
*先剔除废止制度版本，再对 BM25 稀疏路与向量稠密路执行 RRF 倒数排序融合*

---

## 稠密与稀疏的天然互补

稀疏检索（如 BM25）擅长捕捉低频词、专有名词、业务单号与代码编号。
它的匹配依据是字面的精确共现，只要用户输入了准确的“MEAL-02”，倒排索引就能直接定位到对应的文档条目。

稠密检索（Dense Retrieval）依赖预训练语言模型将文本映射到连续向量空间。
它擅长泛化同义词、口语转述和意图理解。
当用户提问“晚上在工位加餐有补助吗”，即便制度原文通篇只有“延时误餐补贴”，稠密向量也能凭借高维空间的方向对齐把这条制度捞出来。

把这两路召回结合起来，并不需要把两边的原始分值强行加在一起。
BM25 的得分上限由文档长度和词频决定，往往是 0 到几十不等的浮点数。
而向量检索的余弦相似度范围在 -1 到 1 之间。
两种得分的分布形态完全不同，直接加权平均非常脆弱，权重调高一点或者调低一点都会导致另一路完全失效。

---

## 倒数排序融合（RRF）的工作原理

倒数排序融合（Reciprocal Rank Fusion, RRF）是一种无需得分归一化、只看相对位次的经典算法。
它的计算公式非常朴素：

```text
RRF(d) = Σ 1 / (k + r_m(d))   (对各检索通路 m ∈ M 求和)
```

这里的 `M` 代表参与召回的检索通路集合，通常包括 BM25 稀疏路和 Embedding 稠密路。
`r_m(d)` 代表文档 `d` 在第 `m` 条召回通路里的位次排名，排在第一名则位次为 1。
`k` 是一个平滑常数，在经典的学术论文和工业实践中通常取 60。

这个常数的作用是平滑顶级位次与次级位次之间的落差。
如果一个条款在稀疏路排在第 1 名，在稠密路也排在第 1 名，它的得分就是：

```text
1 / (60 + 1) + 1 / (60 + 1) = 2 / 61 ≈ 0.0328
```

如果另一篇文档只在一路里拿到了第 1 名，另一路甚至没能进入前列，它的得分就只有大约 0.0164。
RRF 会天然奖励在多条通路上同时获得好名次的文档，有效压制单一通路的偶发噪点。

---

## 制度切片的版本治理防线

很多知识库之所以报销错账，不是检索模型算不准，而是过期的废弃制度依然停留在数据库里。
当财务发布《2026 年新版差旅规范》时，如果只是简单把新文档写进去，历史上的《2024 年旧版规范》依然会被向量召回。
大模型看到两份都在强调“标准”的段落，无法分辨时间效力，很容易把已经废止的低额度报给员工。

在数据结构层面，每一个制度条款都必须附带 `clause_code`（业务条款标识）、`version`（版本序号）与 `is_active`（有效状态标记）。
当新版本发布时，索引管理器必须提供软删除方法，将该条款编码下小于目标版本的历史切片全部置为 `is_active = False`，并在重新构建检索索引时物理剔除。

---

## 混合检索器与版本治理代码实现

下面是完整的 `HybridRetriever` 实现。
我们复用上一篇的原生 BM25 检索能力作为稀疏路，同时引入向量检索通路与版本控制逻辑。

```python
from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Callable, Dict, List, Optional, Tuple

import sys
from pathlib import Path

# 复用上一篇的原生分词与 BM25 实现
sys.path.insert(0, str(Path(__file__).parent.parent / "3.1"))
from bm25_retriever import BM25Retriever, DocumentChunk, tokenize


@dataclass
class PolicyClause:
    """带版本控制的企业制度条款。"""
    clause_id: str
    clause_code: str  # 业务条款号，例如 "MEAL-02"
    version: int      # 版本序号，例如 1 或 2
    title: str
    content: str
    is_active: bool = True  # 软删除标记，旧版本标记为 False
    dense_vector: List[float] = field(default_factory=list)


def cosine_similarity(vec_a: List[float], vec_b: List[float]) -> float:
    """计算两个稠密向量之间的余弦相似度。"""
    if not vec_a or not vec_b or len(vec_a) != len(vec_b):
        return 0.0
    dot_product = sum(a * b for a, b in zip(vec_a, vec_b))
    norm_a = math.sqrt(sum(a * a for a in vec_a))
    norm_b = math.sqrt(sum(b * b for b in vec_b))
    if norm_a == 0.0 or norm_b == 0.0:
        return 0.0
    return dot_product / (norm_a * norm_b)


class HybridRetriever:
    """支持多路召回、RRF 融合重排与版本治理的混合检索器。"""

    def __init__(
        self,
        clauses: List[PolicyClause],
        embedding_fn: Optional[Callable[[str], List[float]]] = None,
        rrf_k: int = 60
    ):
        self.all_clauses = clauses
        self.embedding_fn = embedding_fn
        self.rrf_k = rrf_k
        self._refresh_indexes()

    def _refresh_indexes(self) -> None:
        """根据当前有效条款构建稀疏与稠密索引，自动剔除软删除条目。"""
        # 仅索引激活状态的最新有效版本
        self.active_clauses = [c for c in self.all_clauses if c.is_active]
        self.clause_map = {c.clause_id: c for c in self.active_clauses}

        # 转换为 BM25 切片格式并刷新稀疏倒排索引
        chunks = [
            DocumentChunk(
                chunk_id=c.clause_id,
                title=f"{c.clause_code} {c.title}",
                content=c.content,
                tokens=tokenize(f"{c.clause_code} {c.title} {c.content}")
            )
            for c in self.active_clauses
        ]
        self.bm25 = BM25Retriever(chunks)

    def deactivate_old_versions(self, clause_code: str, retain_version: int) -> int:
        """软删除指定条款编码下除 retain_version 以外的旧版本。"""
        deactivated_count = 0
        for clause in self.all_clauses:
            if clause.clause_code == clause_code and clause.version < retain_version and clause.is_active:
                clause.is_active = False
                deactivated_count += 1
        
        if deactivated_count > 0:
            self._refresh_indexes()
        return deactivated_count

    def search_sparse(self, query: str, top_k: int = 5) -> List[Tuple[PolicyClause, float]]:
        """稀疏 BM25 检索。"""
        results = self.bm25.retrieve(query, top_k=top_k)
        return [(self.clause_map[chunk.chunk_id], score) for chunk, score in results if chunk.chunk_id in self.clause_map]

    def search_dense(self, query: str, top_k: int = 5) -> List[Tuple[PolicyClause, float]]:
        """稠密向量余弦相似度检索。"""
        if not self.embedding_fn:
            return []

        query_vec = self.embedding_fn(query)
        scored: List[Tuple[PolicyClause, float]] = []

        for clause in self.active_clauses:
            if clause.dense_vector:
                sim = cosine_similarity(query_vec, clause.dense_vector)
                scored.append((clause, sim))

        scored.sort(key=lambda item: item[1], reverse=True)
        return scored[:top_k]

    def retrieve_hybrid(self, query: str, top_k: int = 3) -> List[Tuple[PolicyClause, float]]:
        """执行稠密与稀疏双路召回，并使用 RRF（倒数排序融合）合并打分。"""
        sparse_hits = self.search_sparse(query, top_k=top_k * 2)
        dense_hits = self.search_dense(query, top_k=top_k * 2)

        rrf_scores: Dict[str, float] = {}

        # 稀疏路计分
        for rank, (clause, _) in enumerate(sparse_hits, start=1):
            rrf_scores[clause.clause_id] = rrf_scores.get(clause.clause_id, 0.0) + (1.0 / (self.rrf_k + rank))

        # 稠密路计分
        for rank, (clause, _) in enumerate(dense_hits, start=1):
            rrf_scores[clause.clause_id] = rrf_scores.get(clause.clause_id, 0.0) + (1.0 / (self.rrf_k + rank))

        # 排序输出最终结果
        ranked = [(self.clause_map[cid], score) for cid, score in rrf_scores.items() if cid in self.clause_map]
        ranked.sort(key=lambda item: item[1], reverse=True)
        return ranked[:top_k]
```

这段代码的核心是 `_refresh_indexes` 与 `retrieve_hybrid`。
当调用 `deactivate_old_versions` 标记历史版本为失效时，系统会重新筛选 `self.active_clauses` 并重建倒排索引，旧条款不再具备被召回的物理可能。
下游的 LLM 调用链在拿到 `retrieve_hybrid` 返回的条款后，可以直接将条款编号、版本号以及正文一起拼接进 Prompt，同时作为结构化证据（Citations）存入审核日志。
线上排障时，如果发现某次问答参考了过期政策，只要检查条款对象的 `is_active` 与 `version` 是否被正确更新即可。
