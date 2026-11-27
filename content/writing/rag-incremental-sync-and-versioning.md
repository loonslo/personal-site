---
title: 报销制度改版了，为什么机器人还在按旧规矩答？——增量同步、知识版本与旧块清理
type: tutorial
date: 2026-11-14
series: ai-app-engineering
chapter: 2.3
order: 9
summary: 用内容与切分参数联合哈希定义 source_version 和幂等 Chunk ID，确保增删改同步清理旧块。
draft: false
---

财务部发布了 2026 年新版差旅报销制度，把一线城市住宿费上限从 500 元上调到 600 元，顺手还下线了一项旧的项目津贴文件。知识库管理员把新文档放进目录，重跑了一遍入库脚本。结果员工来问“一线城市出差住宿最多报多少”，机器人一会儿答 500，一会儿答 600；问那项已废止的津贴时，机器人依然能给出具体报销流程。

出现这种新旧条款并存、甚至废止文档“幽灵复活”的问题，原因几乎都在同一个地方：入库管线只管往向量库里 `append`（追加），没有把文档版本和旧块生命周期管起来。

---

## 新旧答案打架是怎么发生的

把一次制度改版的同步时间线拆开来看，问题出在三个环节：

1. **只增不删，新旧条款同库共存**：第一周入库 2025 版差旅制度时，切出来的切片用 `uuid.uuid4()` 当主键写进向量库；第二周财务部把一线城市住宿标准改成 600 元，管理员把新文档再跑一遍 `append` 或 `upsert`。因为新生成的随机 UUID 和上周完全不重叠，向量库里同时保留了“500 元”和“600 元”两套切片。
2. **检索同时召回新旧版本**：两段文字除了金额数字外表述几乎一致，向量相似度极高，检索结果往往把两条一块排进 Top-K。大模型面对两段自相矛盾的参考资料，回答就会随着片段排序变化在 500 和 600 之间来回摆动。
3. **删文档与改权限不留痕迹**：如果同步脚本只扫描磁盘上“现存的文档”，已被下线的旧制度文件就成了库里无人认领的孤儿切片；另一种隐蔽故障是文档正文没改，但旁边的 `.acl.json` 权限配置变了（例如从全员可读改为仅财务可读），或者调整了切分长度与 Embedding 模型。如果脚本只检查正文哈希，就会跳过同步，导致旧权限或跨模型向量继续在线上生效。

---

## 用联合哈希定义 `source_version` 与幂等 Chunk ID

要让知识同步具备确定性，必须先明确两件事：**什么变化算作文档需要重新入库**，以及**如何让同一版本切片的主键可重复计算**。

一方面，用“文档正文 + 配套 `.acl.json` 权限配置 + 切分与 Embedding 管线配置”共同计算出一个 `source_version` 哈希，只要其中任意一项变了，版本号就变；另一方面，用 `SHA-256(tenant|source_id|content_hash|page|chunk_index)` 生成确定性的 `chunk_id`，避免每次切分产生随机主键：

```python
import hashlib
import json
from dataclasses import asdict, dataclass

@dataclass(frozen=True)
class PipelineConfig:
    chunk_size: int
    overlap: int
    embedding_model: str

def compute_source_version(body_bytes: bytes, acl_bytes: bytes, pipeline_cfg: PipelineConfig) -> str:
    """联合计算文档正文、ACL 权限与管线配置的哈希，作为唯一知识版本号。"""
    cfg_payload = json.dumps(asdict(pipeline_cfg), sort_keys=True).encode("utf-8")
    # 使用空字节分隔三段输入，任意一项改动都会生成新的 source_version
    digest = hashlib.sha256()
    digest.update(body_bytes + b"\x00" + acl_bytes + b"\x00" + cfg_payload)
    return digest.hexdigest()

def build_deterministic_chunk_id(
    *, tenant: str, source_id: str, content_hash: str, page: int, chunk_index: int
) -> str:
    """生成幂等 Chunk ID，保证相同租户、文档内容与位置永远得到同一主键。"""
    raw = f"{tenant}|{source_id}|{content_hash}|{page}|{chunk_index}".encode("utf-8")
    return hashlib.sha256(raw).hexdigest()
```

把 `acl_bytes` 和 `pipeline_cfg` 一起放进 `compute_source_version`，是为了堵住“文档文字没变但权限或切片参数变了”的漏网之鱼；而在 `build_deterministic_chunk_id` 里同时纳入 `tenant`、`source_id`、`content_hash`、`page` 和 `chunk_index`，有两重作用：

1. **防跨租户与跨页碰撞**：不同租户上传同名文件 `policy.md` 时，`tenant` 字段保证主键互不覆盖；多页 PDF 里的空白页或相同页脚文字，`page` 与 `chunk_index` 也能避免不同位置算出同一个 `chunk_id`。
2. **网络重试幂等**：同版本任务因超时重跑时，每个切片算出的 `chunk_id` 完全一致，写入向量库时直接覆盖原记录，不会因为重跑而多出冗余副本。

在下游建库与排查时，`source_version` 存入切片的元数据列，同时作为版本台账的比对基准。如果管理员修改了 `.acl.json` 却发现权限未生效，直接对比磁盘新算出的 `source_version` 与台账里存的版本哈希，就能立刻分辨是同步任务未触发，还是版本计算漏掉了权限文件。

---

## 增量同步与旧块清理管线

有了 `source_version` 和台账记录（记录每个 `source_id` 当前已生效的版本），增量同步的状态流转可以固定为下表四类动作：

| 文档状态 | 台账与当前版本对比 | 向量库执行动作 | 台账更新 |
|---|---|---|---|
| 未变更 | `old_version == new_version` | 不调用切分与 Embedding | 保持不变 |
| 新增文档 | `old_version is None` | 写入带新版本标记的切片 | 写入 `new_version` |
| 改版或改权限 | `old_version != new_version` | 先写入新切片，再按 `source_version != new_version` 删旧块 | 更新为 `new_version` |
| 源文件已删除 | 存在于台账、磁盘已移除 | 按 `source_id` 删除全部关联切片 | 从台账移除该 `source_id` |

这里特意区分了切片级的 `content_hash` 和文档级的 `source_version`：前者只管切片正文内容与主键幂等，后者则绑定文档正文、权限和管线配置，决定整篇文档是否需要重新入库并清理历史版本。

```python
from dataclasses import dataclass
from typing import Protocol

class VectorIndex(Protocol):
    def upsert_chunks(self, source_id: str, source_version: str, chunks: list[dict]) -> None: ...
    def delete_stale_chunks(self, source_id: str, *, keep_version: str | None) -> int: ...

@dataclass(frozen=True)
class SyncReport:
    added: int
    updated: int
    deleted: int
    skipped: int

def sync_documents(
    current_docs: dict[str, tuple[str, list[dict]]],  # source_id -> (source_version, chunks)
    version_ledger: dict[str, str],                    # 已入库台账：source_id -> source_version
    index: VectorIndex,
) -> SyncReport:
    """比对当前文档清单与历史版本台账，执行跳过、增量更新与孤儿切片清理。"""
    added = updated = deleted = skipped = 0
    # 1. 先清理已从源目录移除的文档切片，防止变成孤儿切片继续被召回
    for stale_id in list(version_ledger.keys()):
        if stale_id not in current_docs:
            index.delete_stale_chunks(stale_id, keep_version=None)
            del version_ledger[stale_id]
            deleted += 1

    # 2. 对新增或版本号变更的文档，先写新版本再按 source_id 清理非当前版本的旧块
    for source_id, (new_version, chunks) in current_docs.items():
        old_version = version_ledger.get(source_id)
        if old_version == new_version:
            skipped += 1
            continue
        index.upsert_chunks(source_id, new_version, chunks)
        index.delete_stale_chunks(source_id, keep_version=new_version)
        version_ledger[source_id] = new_version
        added += int(old_version is None)
        updated += int(old_version is not None)
    return SyncReport(added=added, updated=updated, deleted=deleted, skipped=skipped)
```

这里采用“先写新版本切片、再按 `keep_version != new_version` 删旧块”的顺序，目的是避免在不支持跨步事务的外部向量库里，先删后写造成同步窗口期短时间内搜不到这份文档。写入向量库的每条切片都必须带上 `source_id` 和 `source_version` 元数据字段：
- 当 `keep_version` 为 `None`（文档已删除）时，按 `source_id = :sid` 删除全部历史切片；
- 当 `keep_version` 为新版本哈希（文档改版）时，按 `source_id = :sid AND source_version != :new_ver` 删除旧块。

由于 `chunk_id` 里已经包含了 `content_hash`，正文改版的那几段会算出全新的主键，而未改动文本、但 `.acl.json` 权限或页码顺序不变的切片虽然可能复用同一 `chunk_id`，也会在 `upsert_chunks` 中把新的 `source_version` 和新 ACL 元数据覆盖上去，不会在删旧块时被误删。

在真实服务中，`version_ledger` 不应只放在进程内存里，而应持久化在数据库表（例如 `doc_sync_ledger(source_id PRIMARY KEY, source_version, updated_at)`）中，并且把更新 `version_ledger` 放在 `upsert_chunks` 和 `delete_stale_chunks` 都成功之后执行。这样即使同步任务在删旧块前意外中断，台账里保留的仍是旧版本号；下次定时任务重跑时，依然会判定该文档需要更新，利用幂等 `chunk_id` 覆写新块并补齐清理动作。

下游调度脚本可以把 `SyncReport` 记进定时任务日志，并联动检索缓存版本号：只要 `added + updated + deleted > 0`，就同步刷新全局 `knowledge_version`，让依赖旧制度的问答缓存失效。如果线上依然出现新旧答案混杂，直接去库里按 `source_id` 分组统计 `COUNT(DISTINCT source_version)`，只要大于 1 就说明某次 `delete_stale_chunks` 失败或中断后没有补跑。

---

## 如何验证

这套同步管线在离线回归测试中，可以用内存假索引验证五条核心断言：
1. **幂等跳过**：同一份文档连续跑两次 `sync_documents`，第二次返回 `skipped == 1`，索引总块数不变。
2. **改版清理**：把正文里的“500 元”改成“600 元”再同步，断言返回 `updated == 1`，且索引中不再存在包含“500 元”的旧切片。
3. **仅改权限触发更新**：正文不变、只修改 `.acl.json` 内容，`source_version` 改变并触发 `updated == 1`。
4. **删文件不留孤儿**：从 `current_docs` 移除某文档后同步，断言该 `source_id` 在索引里的切片数为 0。
5. **中断恢复测试**：模拟 `delete_stale_chunks` 抛异常中断一次后再次运行 `sync_documents`，断言最终台账更新成功且旧块被清零。

---

## 适用边界：什么时候必须全量重建

按 `source_id` 做增量清理，只适用于**文档增删、正文改版或权限变更**的场景。遇到以下三种情况时，增量更新无法替代全量重建或额外保护措施：

1. **切分参数或 Embedding 模型变更**：如果你把 `chunk_size` 从 300 改成 500，或者更换了 Embedding 模型，不同配置或不同模型生成的向量空间完全不可比较。此时不能只做局部增量更新，而必须触发**全量重建索引**——先新建集合写入全量切片，验证后再切换读取别名，避免新旧向量混在同一索引里造成召回退化。
2. **超大文档的分批写入**：如果单篇超大文档切分出上千个切片，单次 `upsert_chunks` 写入可能受限于向量库单批请求上限，需要按固定批次拆分写入，但台账提交仍要放在所有批次写完且旧块清理之后，确保整篇文档的 `source_version` 统一切换。
3. **并发同步锁保护**：在定时任务与人工触发并存的环境里，同一时间只允许一个同步进程持有目录锁或分布式锁执行 `sync_documents`，防止两个并发任务交错写入和删除同一份 `source_id` 的切片。

把版本哈希、幂等主键和旧块清理拆清后，制度改版才不会在索引层留下历史残留；剩下需要全量重建的，就只有切分策略和底层向量模型本身发生变更的时刻。
