---
title: 从零手写制度检索器：词表倒排索引与 BM25 实现
type: tutorial
date: 2026-11-14
updated: 2026-11-30
series: ai-app-engineering
chapter: 3.1
order: 6
summary: 脱离外部向量库，纯手写按二级标题切块的制度词表倒排索引与 Lucene 风格 BM25 检索器。
draft: false
---
很多初学者做企业知识库或者制度问答时，第一步往往是打开向量数据库客户端，调一个嵌入模型把文本切块存进去。
这种做法在很多时候确实省事，但只要遇到具体的工号、发票代码或者带有明确标号的财务条款，向量检索经常召回完全不相干的内容。
出现偏差时，由于向量空间本身是个高维浮点数黑盒，开发人员很难说清楚为什么某一段文本的余弦相似度会比另一段低。

要搞清楚检索增强生成（RAG）的本质，最扎实的方式不是去调第三方向量库，而是回到经典信息检索的根基。
在 [Patrick Lewis 等人发表的 RAG 奠基论文](https://arxiv.org/abs/2005.11401) 以及 [Stanford CS329Z 课程的第一个作业规范](https://github.com/cs329z/assignment1-harness) 中，原生倒排索引与 BM25 算法都是验证检索质量的关键基线。

这一篇我们脱离任何外部向量库和重型框架，纯手写一个能够切分企业制度、建立词表倒排索引并计算 Lucene 风格 BM25 得分的检索器。

---

## 为什么简单的关键词匹配不够用

如果不用复杂的外部库，最直观的办法是在字符串里跑包含匹配，看查询词出现了几次。
这种统计词频（Term Frequency, TF）的方法很快就会遇到两个现实瓶颈。

一个是高频词与常见虚词会淹没核心实体。
在财务制度里，“报销”、“员工”、“公司”、“规范”这些词几乎在每一段都出现。
如果员工提问“普通员工报销高铁二等座需要总监邮件审批吗”，单纯看词频统计，“报销”和“员工”的出现次数最多，检索器很容易把毫无关联的通用前言排在最前面，真正决定规则的“二等座”和“总监审批”反而被稀释。

另一个瓶颈是长文档对词频的天然偏见。
一段写了三千字的综合报销办法，哪怕只是顺带提了一句高铁，它的匹配次数可能也比一段只有八十个字、专门规定差旅座席的条款还要多。
如果不把文档本身的长度拉平归一化，检索结果就会持续偏向又长又杂的段落。

这就是 BM25 算法要解决的两个核心问题。
通过引入逆文档频率（IDF），给越罕见、区分度越高的词赋予越高的权重。
同时通过长度归一化参数，消除长篇大论带来的词频虚高。

---

## 倒排索引与 BM25 打分机制

倒排索引的本质是一个字典映射。
正常的文章是“文档编号包含哪些词”，倒排索引则是“这个词出现在哪些文档编号里，分别出现了几次”。

有了这个结构，当用户输入一句话时，我们只需要把句子拆成关键词，顺着词表去字典里抓取对应的文档集合，而不需要把知识库里所有的制度从头到尾扫一遍。

打分公式遵循经典的 Okapi BM25 规范。
对于查询句子中的每一个词元，先计算它的平滑逆文档频率：

```text
IDF(q_i) = ln(1 + (N - n(q_i) + 0.5) / (n(q_i) + 0.5))
```

这里 `N` 代表知识库里的制度切片总数，`n(q_i)` 代表包含这个词的切片数量。
如果一个词在所有制度里都有，分母变大，分子变小，算出来的权重就趋近于零。
如果一个词只在特定一两张条款里出现，它就会拿到很高的辨识分值。

接下来结合词频与文档长度计算单个词的得分贡献：

```text
Score(D, Q) = Σ IDF(q_i) * (f(q_i, D) * (k1 + 1)) / (f(q_i, D) + k1 * (1 - b + b * (|D| / avgdl)))
```

公式里的 `k1` 控制词频饱和度，通常取 1.2 到 2.0 之间。
它的作用是防止某个词在文档里恶意堆叠，当出现次数达到一定阈值后，继续增加词频带来的得分收益会迅速放缓。
`b` 控制文档长度惩罚的力度，通常取 0.75。
`|D|` 是当前切片的词数，`avgdl` 是整个知识库切片的平均词数。

---

## 原生切块与倒排索引实现

下面是完整的纯 Python 实现代码。
我们先定义制度切片数据结构，将 Markdown 制度按二级标题进行物理切割，随后建立词频倒排表。

```python
from __future__ import annotations

import math
import re
from dataclasses import dataclass
from typing import Dict, List, Tuple


@dataclass
class DocumentChunk:
    """制度切片数据结构。"""
    chunk_id: str
    title: str
    content: str
    tokens: List[str]


def tokenize(text: str) -> List[str]:
    """简单分词器，提取中英文词元与数字标号。"""
    clean_text = text.lower()
    # 提取英文单词、连字条款编号以及中文词元
    tokens = re.findall(r"[a-z0-9_\-]+|[\u4e00-\u9fa5]", clean_text)
    return tokens


def chunk_policy_markdown(policy_text: str) -> List[DocumentChunk]:
    """将 Markdown 格式的报销制度文本按二级标题切分成独立语义块。"""
    lines = policy_text.strip().split("\n")
    chunks: List[DocumentChunk] = []
    
    current_title: str | None = None
    current_lines: List[str] = []
    chunk_counter = 1

    for line in lines:
        if line.startswith("## "):
            if current_title and current_lines:
                content = "\n".join(current_lines).strip()
                if content:
                    tokens = tokenize(current_title + " " + content)
                    chunks.append(DocumentChunk(
                        chunk_id=f"chunk-{chunk_counter}",
                        title=current_title,
                        content=content,
                        tokens=tokens
                    ))
                    chunk_counter += 1
            current_title = line.replace("## ", "").strip()
            current_lines = []
        elif current_title is not None:
            current_lines.append(line)

    if current_title and current_lines:
        content = "\n".join(current_lines).strip()
        if content:
            tokens = tokenize(current_title + " " + content)
            chunks.append(DocumentChunk(
                chunk_id=f"chunk-{chunk_counter}",
                title=current_title,
                content=content,
                tokens=tokens
            ))

    return chunks
```

这段切块逻辑有几个务实的工程考量。
按 Markdown 二级标题切块，保证了每一块制度都有天然的业务边界。
在切块时，我们将标题文本和正文拼在一起送入分词器，使得后续计算时，标题里包含的关键业务名词能够直接提供打分增益。
下游服务拿到切片列表后，可以直接喂给检索器建立索引。
如果在线上遇到切块内容过大或者标题丢失，检查文档是否规范使用了二级标题格式即可快速排查。

---

## BM25 检索器核心逻辑

接下来是 BM25Retriever 的完整类实现。
我们在初始化阶段一次性计算好平均文档长度、倒排索引与文档频率，在检索阶段执行打分与排序。

```python
class BM25Retriever:
    """纯原生实现 BM25 检索器。"""

    def __init__(self, chunks: List[DocumentChunk], k1: float = 1.5, b: float = 0.75):
        self.chunks = chunks
        self.k1 = k1
        self.b = b
        self.doc_count = len(chunks)
        
        # 计算文档平均长度
        total_len = sum(len(chunk.tokens) for chunk in self.chunks)
        self.avg_doc_len = total_len / self.doc_count if self.doc_count > 0 else 0.0

        # 构建倒排索引：term -> dict(chunk_id -> term_freq)
        self.inverted_index: Dict[str, Dict[str, int]] = {}
        # 记录包含每个 term 的文档总数：term -> df
        self.doc_freqs: Dict[str, int] = {}
        # 快速通过 chunk_id 查询 chunk 实体
        self.chunk_map: Dict[str, DocumentChunk] = {c.chunk_id: c for c in self.chunks}

        self._build_index()

    def _build_index(self) -> None:
        """遍历所有文档分块，构建倒排索引与词频统计。"""
        for chunk in self.chunks:
            tf_map: Dict[str, int] = {}
            for token in chunk.tokens:
                tf_map[token] = tf_map.get(token, 0) + 1

            for token, freq in tf_map.items():
                if token not in self.inverted_index:
                    self.inverted_index[token] = {}
                    self.doc_freqs[token] = 0
                self.inverted_index[token][chunk.chunk_id] = freq
                self.doc_freqs[token] += 1

    def _calculate_idf(self, term: str) -> float:
        """计算 Lucene 风格平滑 IDF（逆文档频率）。"""
        n = self.doc_freqs.get(term, 0)
        return math.log(1.0 + (self.doc_count - n + 0.5) / (n + 0.5))

    def retrieve(self, query: str, top_k: int = 3) -> List[Tuple[DocumentChunk, float]]:
        """输入查询文本，返回按 BM25 得分降序排序的切片列表。"""
        query_tokens = tokenize(query)
        if not query_tokens:
            return []

        scores: Dict[str, float] = {chunk.chunk_id: 0.0 for chunk in self.chunks}

        for token in query_tokens:
            if token not in self.inverted_index:
                continue

            idf = self._calculate_idf(token)
            posting = self.inverted_index[token]

            for chunk_id, tf in posting.items():
                chunk = self.chunk_map[chunk_id]
                doc_len = len(chunk.tokens)
                
                # BM25 词频归一化打分
                numerator = tf * (self.k1 + 1.0)
                denominator = tf + self.k1 * (1.0 - self.b + self.b * (doc_len / self.avg_doc_len))
                term_score = idf * (numerator / denominator)
                
                scores[chunk_id] += term_score

        # 过滤得分为 0 的文档并按分值倒序排序
        ranked = [(self.chunk_map[cid], score) for cid, score in scores.items() if score > 0.0]
        ranked.sort(key=lambda item: item[1], reverse=True)
        return ranked[:top_k]
```

代码中把 `inverted_index` 设计为双层字典，查询时只遍历用户提问中命中的词汇，不需要遍历全部知识库。
下游的 Prompt 组装逻辑在拿到前几个高分切片后，可以直接把 `content` 和 `title` 塞进系统提示词作为证据参考。
在排查检索问题时，每一个词的 IDF 和每篇文档的分子分母都是确定的数值，打印日志就能准确看出是哪个词给某条款加了分。
