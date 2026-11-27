---
title: 检索到了制度片段，模型为什么还是答错或乱标来源？——最小 RAG、引用绑定与无证据拒答
type: tutorial
date: 2026-11-12
series: ai-app-engineering
chapter: 2.1
order: 7
summary: 守住段落切分、上下文预算裁剪、程序绑定引用来源和无证据明确拒答四道工程边界。
draft: false
---

在企业报销问答场景里，把制度文档塞进向量库并接上大模型之后，上线初期经常出现几类让人困惑的错误：制度里明明写着“一线城市出差餐补每天 150 元”，模型却回答“所有员工每天都能报 150 元”；或者回答里附带了看起来很像那么回事的条款来源，点开原文档却根本找不到这个编号。

这类问题多数不是模型推理能力不够，而是检索与拼装上下文的工程边界没有守住。具体排查下来，最常见的是三件事：切分时在句子中间断开、拼装上下文时超预算截断了关键信息、把“是否引用来源”交给了模型自由发挥。

---

## 为什么检索到了片段还是答错

### 1. 截断在句子中间，丢掉了前置条件

很多最小脚本会直接按固定长度（例如每 300 个字符）硬切文本。假如一条报销规则写的是“非一线城市出差且未提供住宿发票时，补贴按每日 80 元封顶”，硬切一刀刚好落在“且未提供住宿发票时，”后面，下一块就只剩“补贴按每日 80 元封顶”。检索把这后半块送进模型，模型看不到前提条件，就会给出错误结论。

### 2. 上下文塞满超预算或无关片段

另一个常见写法是固定取 `top_k=5` 个片段直接用换行符拼接塞给模型。一方面，如果几篇制度片段都很长，拼起来超过了上下文窗口或预设预算，截断往往发生在末尾，或者无意中把后面带引用编号的标头截掉；另一方面，如果查询在库里匹配度很低，硬凑 5 条低相关片段进去，无关文字会干扰模型判断，反而诱导模型从里面强行拼凑答案。

### 3. 模型在没有证据时硬编条款编号

把一段不相关的制度文本和用户问题一起发给模型，Prompt 里又要求“必须给出引用来源编号”，模型往往会顺着格式要求硬答：一面凑出看似合理的结论，一面自己捏造一个符合命名规范的来源，比如 `travel_policy.md#chunk_12`。单靠在系统提示词里写“不知道就不要编造”，在没有程序前置拦截的情况下往往靠不住。

---

## 切分时保住段落与句子边界

要减少前提条件被切断，切分文档时不能只数字符，而是应该按“段落 -> 中文句末标点 -> 空白或长度兜底”的顺序逐级切分，并保留少量重叠（overlap），让相邻片段在边界处留有衔接上下文。

```python
import re
from dataclasses import dataclass

@dataclass(frozen=True)
class PolicyChunk:
    source_id: str      # 文档唯一标识，如 "travel_policy_2026.md"
    chunk_index: int    # 当前片段在文档内的序号，从 0 开始
    text: str           # 切分后的片段正文

def split_policy_text(
    source_id: str, raw_text: str, *, max_chars: int = 300, overlap_chars: int = 40
) -> list[PolicyChunk]:
    """按段落与中文句末标点保边界切分制度文本，避免在句子中间截断前提条件。"""
    # 先按空行切出自然段，再按中文句末标点拆成完整句子并保留标点
    paragraphs = [p.strip() for p in re.split(r"\n\s*\n", raw_text) if p.strip()]
    units = [s.strip() for p in paragraphs for s in re.split(r"(?<=[。！？；\n])", p) if s.strip()]

    chunks: list[PolicyChunk] = []
    buf: list[str] = []
    buf_len = 0
    for unit in units:
        if buf and buf_len + len(unit) > max_chars:
            chunk_text = "".join(buf)
            chunks.append(PolicyChunk(source_id=source_id, chunk_index=len(chunks), text=chunk_text))
            # 截取上一块末尾作为衔接上下文，减少跨块代词指代丢失
            tail = chunk_text[-overlap_chars:] if overlap_chars > 0 else ""
            buf, buf_len = ([tail], len(tail)) if tail else ([], 0)
        buf.append(unit)
        buf_len += len(unit)

    if buf:
        chunks.append(PolicyChunk(source_id=source_id, chunk_index=len(chunks), text="".join(buf)))
    return chunks
```

这样写的原因在于把切分粒度对齐到业务语义单元：只要句子长度在 `max_chars` 以内，前提条件和结论就不会被生硬劈开；单句超长时单独保留，防止静默截断数据。

在下游流水线里，`PolicyChunk` 中的 `source_id` 和 `chunk_index` 会一起写入向量数据库或全文检索表的元数据字段，用来唯一对应某份制度里的某一段。如果线上排查时发现模型漏掉了某条规则的前半句，先通过这两个字段调出对应片段原文和相邻的 `chunk_index - 1` 内容，就能立刻判断是 `max_chars` 设得太小导致上下文割裂，还是 `overlap_chars` 不足以覆盖跨句指代。

---

## 预算裁剪、程序绑定引用与无证据拒答

拿到向量召回的候选片段后，生成前要做三道控制：

1. **相关性阈值过滤与无证据短路**：先过滤掉低于最低相似度阈值的候选片段。如果过滤后一条不剩，说明知识库里没有相关依据，直接由程序返回固定拒答提示，根本不发起大模型请求。这样既省掉了无效调用费用，也从源头消除了无证据时的编造行为。
2. **把标签一并算进上下文预算**：拼装上下文时，每条片段前面都会加上 `[source_id#chunk_index]\n` 这样的定位标签。预算检查必须计算“标签 + 正文 + 分隔符”的总长度（接入具体模型时建议换成对应 tokenizer 的 token 数），超出预算的候选直接停止追加，不能先拼好再对整个字符串粗暴切片。
3. **由程序绑定 `sources`，不让模型自报**：返回给调用方的引用列表 `sources`，必须由业务代码根据**实际送入 Prompt 的片段**生成。模型只需要在正文里回答问题，最终响应结构里的 `sources` 完全由服务端代码确定性填充。

```python
@dataclass(frozen=True)
class RetrievedChunk:
    source_id: str
    chunk_index: int
    text: str
    score: float  # 向量相似度得分，约定越大越相关

def answer_with_grounding(
    query: str,
    candidates: list[RetrievedChunk],
    llm_call: Callable[[str], str],
    *,
    min_score: float = 0.35,
    max_context_chars: int = 1500,
) -> dict[str, object]:
    """过滤低分候选、按预算拼装上下文，并由程序绑定真实来源；无证据时短路拒答。"""
    # 第一道防线：剔除低于门槛的噪声片段；全部淘汰则直接拒答，不调用模型
    qualified = [c for c in candidates if c.score >= min_score]
    if not qualified:
        return {"answered": False, "text": "知识库中未找到足够依据，请联系财务核对制度原文。", "sources": []}

    context_blocks: list[str] = []
    bound_sources: list[str] = []
    used_chars = 0
    for item in qualified:
        ref = f"{item.source_id}#{item.chunk_index}"
        block = f"[{ref}]\n{item.text}\n"
        # 把定位标签和换行符一起计入预算，防止末尾片段被截断或标签残缺
        if used_chars + len(block) > max_context_chars:
            break
        context_blocks.append(block)
        bound_sources.append(ref)
        used_chars += len(block)

    if not context_blocks:
        return {"answered": False, "text": "检索到的制度片段超出上下文预算限制，暂无法安全作答。", "sources": []}

    prompt = f"请仅依据下方制度片段回答，若不足以得出结论请说明无法确认。\n\n{''.join(context_blocks)}\n问题：{query}"
    return {"answered": True, "text": llm_call(prompt), "sources": bound_sources}
```

这段逻辑的工程权衡很明确：宁可在候选不足或首块超限时安全拒答，也不把残缺上下文送进模型冒险。函数返回的字典在下游有两个直接用途：

1. **前端渲染与原文跳转**：前端依据 `answered` 决定将 `text` 渲染为正常回答还是“未找到依据”的提示条，并遍历 `sources` 生成可点击的原文定位标签，避免让用户去核对模型自己瞎编的条款号。
2. **审计与问题排查**：服务端把 `bound_sources` 和当时候选最高分一起写入审计日志。如果员工反馈某次回答把无关文件当成了依据，只要对照日志里的 `sources` 与 `min_score` 配置，就能分清是召回门槛太低放进了噪声，还是片段本身找对了但模型理解出错。

如果业务要求在正文段落里精确标注每一句话对应的编号（句级引用），可以把 `[source_id#chunk_index]` 标号写进提示词规则里要求模型在句末复用这些编号，再由程序做一次白名单校验——凡是不在 `bound_sources` 集合内的编号一律剔除或降级报错。

---

## 如何验证与最小离线评测口径

要验证这套机制是否可靠，不能只看单条问答的文字通顺度，离线测试建议同时覆盖单元测试断言与离线评测指标：

1. **单元测试断言**：
   - 保边界切分测试：构造一条带前置条件的制度文本，调整 `max_chars` 让总长度略大于单句，断言前后两个切片都不会把那句话从中间断开，且 `chunk_index` 连续递增。
   - 预算与引用绑定测试：传入 3 条累计长度超过总预算的片段，断言 `sources` 只包含实际拼进 Prompt 的前几条，且拼装后总字符数不超过 `max_context_chars`。
   - 短路拒答测试：传入 `score` 全低于 `min_score` 的候选列表，同时注入一个一旦被调用就会抛出异常的假 `llm_call`，断言函数正常返回 `answered=False` 且 `sources == []`。
2. **最小离线评价口径**：
   - **Hit@K**：在有明确标准答案的问题集上，检查前 `K` 个被召回的片段里，包含标准答案对应 `source_id`（或标准条款片段）的问题占比，即 `命中标准依据的问题数 / 有答案问题总数`。通常按 `Hit@3` 或 `Hit@5` 追踪检索阶段是否把依据送进了候选窗口。
   - **拒答准确率**：准备一批知识库明确未覆盖的问题（例如“境外私人旅游机票能不能报销”），统计系统正确返回 `answered=False` 的比例（`正确拒答数 / 无依据问题总数`）；同时在有明确依据的问题集上统计误拒答率，防止为了追求零幻觉而把 `min_score` 调得过高，导致正常问题也答不出来。

---

## 边界说明

上述示例用字符数 `max_context_chars` 做预算估算，适合离线验证截断与绑定逻辑；接入具体大模型时，中文、英文和数字的字符与 token 换算比例不同，应替换为对应模型的 tokenizer 计费长度，并额外预留出系统提示词与模型输出所需的 token 空间。

在切分参数上，`overlap_chars` 必须严格小于 `max_chars`，且生产实现里应对单个超长表格或超长条款增加硬上限保护，避免出现无意义的极小重叠循环；另外，`min_score` 的具体取值强依赖所使用的 Embedding 模型与距离度量方式（余弦相似度、点积或欧氏距离的数值区间各不相同），不能直接照抄示例中的 `0.35`，必须在自己的标准测试集上先统计正负样本的分数分布，再结合误拒答率要求标定阈值。
