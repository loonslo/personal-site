---
title: 为什么搜“条款 T-104”或 PDF 表格总是漏掉？——混合检索、RRF 融合与重排（Rerank）
type: tutorial
date: 2026-11-13
series: ai-app-engineering
chapter: 2.2
order: 8
summary: 保留 PDF 跨页表格结构，结合词法与向量两路召回、RRF 倒数排名融合及重排降级。
draft: false
---

在企业报销知识库里，员工的提问通常分为两种：一种是口语化表达，比如“去上海出差住酒店最多能报多少钱”；另一种则是直接拿着审计意见或系统报错来查精确条款，比如“条款 T-104 具体怎么规定”或者“P0-2026 预算冻结流程”。同时，财务制度里有大量核心数字（如《差旅住宿城市分级标准》）放在多页 PDF 表格里。

如果只用纯语义向量检索加上通用纯文本切分，这两类查询很容易同时失灵。

---

## 漏检是怎么发生的

### 1. 语义向量对精确编号和专有代号不敏感

双塔结构的 Embedding 模型擅长捕捉“酒店住宿上限”和“差旅房费标准”之间的语义相似性，但对 `T-104`、`P0-2026` 这类内部编号几乎没有先验语义。向量化时，这些字母数字组合容易被周围的常见词（如“报销”“规定”“条款”）稀释，导致包含 `T-104` 的正文块在余弦相似度排序中掉出 Top-K。

### 2. PDF 跨页表格被纯文本提取器切碎

普通 PDF 文本提取工具遇到双栏或表格时，常把单元格按阅读顺序拍扁成一串零散单词；跨页表格在第二页如果没有重复表头，按固定字符切分后，后半页只剩“二类城市 450 500”这样的孤立行，既丢失了列名（淡季/旺季），也不知道最初出自第几页，检索和溯源都会失效。

---

## 先修数据源：PDF 按页保留表格 Markdown 与页码

混合检索之前，先把进入索引的文档块格式固定下来。解析 PDF 时，建议按页识别表格区域并转为 Markdown 表格，同时保留 `page_number` 和 `block_type` 元数据；遇到跨页表格时，给续表补齐上一页的表头，尽量保证单个表格切片语义自洽：

```python
from dataclasses import dataclass


@dataclass(frozen=True)
class PdfParsedBlock:
    chunk_id: str
    source_id: str
    page_number: int    # 原 PDF 页码，从 1 开始，用于前端精确溯源
    block_type: str     # "prose" 或 "table"，区分正文段落与表格块
    markdown_text: str  # 表格保留为 "| 城市级别 | 淡季上限 | 旺季上限 |" 结构


def build_table_chunk_text(
    title: str,
    headers: list[str],
    rows: list[list[str]],
) -> str:
    """将跨页或单页 PDF 表格拼装为带表头的 Markdown 块，避免表头与数据行分离。"""
    # 为每一段表格切片显式带上表名和表头，防止第二页续表失去列名含义
    header_line = "| " + " | ".join(headers) + " |"
    sep_line = "| " + " | ".join("---" for _ in headers) + " |"
    body_lines = ["| " + " | ".join(cell.strip() for cell in row) + " |" for row in rows]
    return "\n".join([f"表格名称：{title}", header_line, sep_line, *body_lines])
```

这样处理的权衡是单个表格切片会比普通段落稍长，略微增加每次建索引的字符量，但能保住行列对应关系。下游引用组件拿到 `PdfParsedBlock` 后，可以直接把 `source_id` 和 `page_number` 渲染成“《差旅标准.pdf》第 3 页”。如果线上发现模型把淡旺季数字答反，先按 `chunk_id` 查看 `markdown_text`，就能确认是原始 PDF 表格解析错位，还是后面检索排序没排上来。

---

## 两路互补召回与 RRF 融合

词法检索和向量检索各自覆盖一类问题：
- **语义向量检索**：负责召回同义改写，比如用“住宿费上限”搜出“酒店房费报销标准”。
- **BM25 或 PostgreSQL FTS（全文检索）**：负责精确命中词条与编号，只要文档里出现 `T-104` 或 `P0-2026`，就能在词频和逆文档频率打分中排到最前面。

把两路结果合并时，不能直接把向量余弦相似度（通常在 `0~1`）和 BM25 分数（无界正实数，可能从几到几十不等）直接相加，因为量纲不同会导致某一路长期压制另一路。工程上常用 **RRF（Reciprocal Rank Fusion，倒数排名融合）**，完全丢弃原始分数绝对值，只看文档在各自列表里的名次：

```text
RRF(d) = Σ 1 / (k + rank_r(d))
```

其中 `k` 通常取 `60`，用来平滑第一名和第二名之间的差距，同时让两路都排在前列的文档获得更高的叠加分。

```python
from collections import defaultdict


def rrf_fuse(
    vector_ranked_ids: list[str],
    lexical_ranked_ids: list[str],
    *,
    k: int = 60,
) -> list[tuple[str, float]]:
    """使用倒数排名融合（RRF）合并向量检索与词法检索结果，消除两路分数量纲差异。"""
    scores: dict[str, float] = defaultdict(float)

    # 仅依赖排序名次（从 1 开始），不直接比较余弦相似度与 BM25 原始分值
    for rank, doc_id in enumerate(vector_ranked_ids, start=1):
        scores[doc_id] += 1.0 / (k + rank)

    for rank, doc_id in enumerate(lexical_ranked_ids, start=1):
        scores[doc_id] += 1.0 / (k + rank)

    # 按融合得分从高到低排序，作为后续重排或直接截断的候选池
    return sorted(scores.items(), key=lambda item: item[1], reverse=True)
```

使用名次而非归一化分数的好处是不需要针对不同语料重新调缩放系数；当某次查询包含 `T-104` 时，即便它在向量路排到第 40 名甚至落选，只要在 BM25 排到第 1 名，就能稳定获得 `1/61` 的高权重进入候选池。调试排序异常时，可以记录下目标文档在 `vector_ranked_ids` 和 `lexical_ranked_ids` 中的各自名次：如果词法路根本没排到，通常要检查分词器（例如 `T-104` 是否被按连字符拆碎，或中文词库未覆盖专有名词）。

---

## Cross-Encoder 重排精筛与超时降级

RRF 融合把两路候选收拢到了一个较小集合（例如前 20 条），但双塔向量和 BM25 都属于“各自独立编码后算相似度”，无法让问题中的限制条件和候选块里的每一个字做深度交互。在最终取 Top-K 送给大模型之前，可以加上一层 **Cross-Encoder 重排（Rerank）**：把 `(query, chunk_text)` 成对送入重排模型直接打相关性分，按重排分数取前 `top_k`。

```python
from typing import Protocol


class Reranker(Protocol):
    def score_pairs(self, query: str, texts: list[str], *, timeout_s: float) -> list[float]: ...


def hybrid_retrieve_with_rerank(
    query: str,
    vector_ids: list[str],
    lexical_ids: list[str],
    chunk_store: dict[str, str],
    reranker: Reranker,
    *,
    rerank_pool_size: int = 20,
    top_k: int = 5,
    rerank_timeout_s: float = 0.8,
) -> dict[str, object]:
    """先做两路 RRF 融合，再对候选池做 Cross-Encoder 重排；重排超时时降级回退 RRF。"""
    fused = rrf_fuse(vector_ids, lexical_ids)[:rerank_pool_size]
    candidate_ids = [doc_id for doc_id, _ in fused if doc_id in chunk_store]
    if not candidate_ids:
        return {"items": [], "degraded": False}

    try:
        texts = [chunk_store[doc_id] for doc_id in candidate_ids]
        rerank_scores = reranker.score_pairs(query, texts, timeout_s=rerank_timeout_s)
        ranked = sorted(
            zip(candidate_ids, rerank_scores),
            key=lambda pair: pair[1],
            reverse=True,
        )
        return {"items": ranked[:top_k], "degraded": False}
    except TimeoutError:
        # 重排引入额外推理耗时；超时或模型异常时回退到 RRF 排序，保障主链路可用
        return {"items": fused[:top_k], "degraded": True}
```

把 Cross-Encoder 放在最后只处理 `rerank_pool_size=20` 条，是因为它必须把查询和每条文本拼接后逐对前向计算，算力开销随候选数线性上升。在没有 GPU 加速或远程重排 API 抖动时，这一步往往是整个检索链路耗时最长的一环。返回的 `degraded` 字段在下游可以写入监控指标和响应追踪字段：一旦观测到 `degraded=True` 比例升高，说明重排服务算力吃紧或 `rerank_pool_size` 设得过大，可以临时调小候选池或直接开关降级，而不至于拖垮整个问答接口。

---

## 如何验证

验证混合检索与重排是否真正有效，建议分两层测试：

1. **逻辑与降级单元测试**：
   - **表格保结构测试**：对跨页表格续页调用 `build_table_chunk_text`，断言输出包含完整表头与 `| --- |` 分隔行，且 `PdfParsedBlock` 保留了正确的 `page_number`。
   - **RRF 排序测试**：构造只出现在 BM25 第 1 名、但未进向量前 10 的 `T-104` 文档，断言 `rrf_fuse` 后该文档排位明显提升并进入候选池。
   - **超时降级测试**：传入抛出 `TimeoutError` 的假 `Reranker`，断言 `hybrid_retrieve_with_rerank` 不崩溃，返回 `degraded=True` 且结果与 RRF 前 `top_k` 一致。
2. **离线消融对比集**：
   构造包含精确编号查询（如 `T-104`、`P0-2026`）、口语同义改写查询、跨页表格数值查询的三类评测样本，分别统计四组配置的 `Hit@K` 与单次检索耗时：纯向量检索、纯 BM25 / FTS 检索、向量 + BM25 + RRF、以及加上 Cross-Encoder 重排。通过对比每一步的召回增益与延迟代价，再决定线上是否默认开启重排。

---

## 适用边界

在落地前需要明确两个工程约束：第一，Cross-Encoder 会增加额外的推理延迟和算力成本，如果业务场景对首字返回延迟要求极严、且文档本身短小清晰，未必需要默认开启重排，或者必须保留超时自动降级；第二，BM25 在中文场景下依赖合适的分词器（如 `jieba` 配合财务业务词典，或 PostgreSQL 中文分词插件 `zhparser`），对于 `T-104` 这类带连字符的编号，还应专门检查分词器是否把字母、数字和连字符拆散，否则精确召回同样会漏掉。
