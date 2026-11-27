---
title: 为什么高管的制度答案会泄露给实习生？——检索前 ACL、撤权失效与安全缓存
type: tutorial
date: 2026-11-15
series: ai-app-engineering
chapter: 2.4
order: 10
summary: 用服务端 VerifiedPrincipal 做检索前权限过滤，并构建权限与版本感知的撤权失效缓存。
draft: false
---

企业报销知识库通常会把所有制度放在一起索引：里面既有面向全员的普通差旅标准，也有仅限财务审计看的风控规则，以及只对高管开放的专享补贴细则。如果权限控制只是在原型里简单补了一层逻辑，上线后很容易出两类事故：要么实习生一问“差旅补贴”，直接拿到了高管的标准金额；要么为了防泄露临时加了段过滤代码，结果普通员工问正常报销规则时，系统却频频提示“未找到相关制度”。

这两类故障分别指向权限链路上的三个常见破口：信任前端传来的身份字段、在检索后才做过滤（Post-filtering）、以及不区分权限状态的全局问答缓存。

---

## 越权泄露与误拒答是怎么发生的

### 1. 接口信任了请求体里自报的 `role` 和 `tenant_id`

不少演示接口会在 POST 请求体里定义 `{"query": "...", "tenant_id": "acme", "role": "intern"}`。只要请求体没有经过服务端签名或 Token 验真，任何调用方在浏览器开发者工具里把 `role` 改成 `"executive"`，就能直接套取高管制度。

### 2. 检索后过滤（Post-filtering）导致误拒答或泄露

另一种常见做法是先去向量库拿 `top_k=5` 条结果，再在 Python 代码里循环过滤，把当前用户无权查看的片段删掉。假如“差旅补贴”这个词在高管制度里匹配度排在前 5，而普通员工制度排在第 6 位，检索后过滤就会把那 5 条全部删光，返回给实习生一个空列表，导致明明有普通员工条款却触发了误拒答。更麻烦的是，如果链路里把过滤前的候选先送去做摘要缓存或写入追踪日志，高管制度片段就会在过滤之前泄露出边界。

### 3. 缓存只按 `query` 建键，或者撤权后不失效

为了省大模型费用，服务端经常会加一层 Redis 缓存，直接用问题文本的哈希当缓存键。高管上午刚问过“差旅住宿补贴怎么报”，缓存记下了“实报实销不设上限”；下午实习生问一模一样的问题，直接命中缓存拿走了高管答案。此外，当员工离职或被调离敏感部门（撤权）时，如果缓存还在有效期内，旧权限下生成的回答依然会被继续放行。

即便是在多部门协作场景下，如果只按 `user_id` 缓存而不绑定权限版本，或者跨部门共用同一套摘要缓存，依然会在权限调整后发生跨边界复用。

---

## 防线一与防线二：服务端 `VerifiedPrincipal` 与检索前过滤（Pre-filtering）

权限边界必须在检索发生之前就收紧：先由认证中间件验证服务端签名后的 JWT（校验签名、签发者、受众与过期时间）或服务端 Session，再从实时权限存储中查询当前用户的最新角色和 `acl_epoch`，构造不可伪造的 `VerifiedPrincipal`。即使客户端在请求体里附带了 `role` 或 `tenant_id`，接口层也一律丢弃，不将其作为鉴权依据。

把 `acl_epoch` 和实时角色放在服务端查询，而不是只信 JWT 载荷里的静态角色，是因为 JWT 在有效期内通常无法主动收回：一旦员工在 Token 过期前被调离高管秘书岗位，服务端实时查询能让新角色和新的 `acl_epoch` 立刻生效，不留权限空窗期。

如果同一名员工同时兼任两个部门或拥有多个角色，`roles` 使用 `frozenset` 表达完整角色集合，检索和缓存都会基于同一份标准化后的集合处理。进入检索阶段后，执行**检索前过滤（Pre-filtering）**和**默认缺省拒绝**：
- **向量检索**：把 `tenant_id` 和当前主体角色交集作为元数据 Filter 传给向量库，确保 Top-K 全部从当前用户有权访问的片段里挑选，不会被高管文档挤占名额。
- **BM25 / 词法检索**：只在当前主体有权限的文档子集上建索引或执行 `WHERE` 子句筛选；如果文档根本没配置 ACL 标签，或者主体角色集合为空，默认一律不可见（Deny by default）。

```python
from dataclasses import dataclass


@dataclass(frozen=True)
class VerifiedPrincipal:
    user_id: str
    tenant_id: str
    department: str
    roles: frozenset[str]   # 仅由服务端认证层解析 JWT 后填充，不读取客户端请求体
    acl_epoch: int          # 权限版本计数，人员调岗或撤权时递增


@dataclass(frozen=True)
class PolicyDoc:
    chunk_id: str
    tenant_id: str
    acl_roles: frozenset[str]  # 允许访问的角色集合；为空时按默认拒绝处理
    sensitivity: str           # "normal" 或 "restricted"
    text: str


def is_doc_visible(doc: PolicyDoc, principal: VerifiedPrincipal) -> bool:
    """检索前可见性判定：强制隔离租户，且缺少 ACL 或角色无交集时默认拒绝。"""
    if not principal.roles or not doc.acl_roles:
        return False
    if doc.tenant_id != principal.tenant_id:
        return False
    return bool(principal.roles & doc.acl_roles)


def prefilter_candidates(
    corpus: list[PolicyDoc],
    principal: VerifiedPrincipal,
) -> list[PolicyDoc]:
    """为 BM25 构造当前主体的授权文档子集，并同步生成向量检索的元数据过滤条件。"""
    # 生产向量库查询时应把 {"tenant_id": ..., "acl_roles": {"$in": list(principal.roles)}} 传给引擎层
    return [doc for doc in corpus if is_doc_visible(doc, principal)]
```

这样写把“租户隔离”和“空 ACL 默认拒绝”收口在唯一入口 `is_doc_visible` 里：哪怕管理员忘了给某份新上传的机密制度填 `acl_roles`，系统也不会把它误放成全员公开，而是默认拦截。

在检索链路下游，`prefilter_candidates` 产生的授权子集或过滤条件会同时传给两路检索器：
- **对向量检索**：将 `tenant_id` 和 `acl_roles` 交集直接下推到向量数据库的元数据 Filter 参数中，由存储引擎在计算 Top-K 之前剔除无权文档。这样即便排在前 5 的高管文档全部不可见，第 6 位的普通员工文档依然能顺利进入 Top-5，不会发生误拒答。
- **对 BM25 词法检索**：只在当前用户有权访问的子集文档上建索引或做打分，避免高管文档的词频拉高普通查询的候选权重。

实际接入 PostgreSQL 或专用向量数据库时，不要在应用内存里拉全表跑列表推导，而要把等价条件写进 SQL `WHERE tenant_id = :tid AND acl_roles && :roles` 里一次性完成过滤和召回。如果测试员工反馈“搜不到明明该看的公开文档”，排查顺序应是先查文档元数据里是否漏配了 `acl_roles`（例如缺少 `"employee"`），再检查认证中间件解析出的 `principal.roles` 是否为空，而不是急着放宽检索阈值。

---

## 防线三：权限与知识版本感知缓存、撤权失效

只要回答里引用了受权限约束的文档，缓存键就不能只绑问题文本，必须把权限上下文和知识状态一起写进缓存键。同时，对于高敏感制度（如标记了 `sensitivity="restricted"` 的高管或审计制度），直接禁止写入共享缓存。

```python
import hashlib
import json


def build_safe_cache_key(
    *,
    query: str,
    principal: VerifiedPrincipal,
    model_name: str,
    knowledge_version: str,
    has_restricted_source: bool,
) -> str | None:
    """构造绑定租户、角色、部门、模型与知识版本的缓存键；高敏感问答返回 None 禁止缓存。"""
    # 高敏感制度直接跳过缓存，避免跨用户复用或撤权窗口期残留风险
    if has_restricted_source:
        return None

    payload = {
        "q": query.strip(),
        "tenant": principal.tenant_id,
        "dept": principal.department,
        # 对角色集合排序后序列化，保证同一组角色不会因顺序不同产生多个缓存副本
        "roles": sorted(principal.roles),
        "acl_epoch": principal.acl_epoch,
        "model": model_name,
        "kv": knowledge_version,
    }
    raw = json.dumps(payload, sort_keys=True, ensure_ascii=False).encode("utf-8")
    return "rag:ans:" + hashlib.sha256(raw).hexdigest()
```

这个设计在工程上兼顾了命中率与撤权即时性：
1. **同权限安全复用**：同租户、同部门、同角色集合的普通员工可以安全复用常见制度问答缓存，而不会串给高管或外部门；把 `roles` 排序后再序列化，也能避免 `["employee", "finance"]` 和 `["finance", "employee"]` 生成两条重复缓存。
2. **撤权与改版即时失效**：当员工被撤权、调岗，或者部门权限规则调整时，只要把服务端对应主体的 `acl_epoch` 加 1，或在制度更新时刷新 `knowledge_version`，新请求算出的缓存键就会立刻改变，旧缓存自动失去命中机会，不需要去 Redis 里做全量模糊扫描删 key。
3. **高敏感零残留**：执行顺序上，建议把“检索前过滤”放在缓存查重之前，先拿到本次命中的授权片段集合，再检查其中是否包含 `sensitivity="restricted"` 的文档；一旦命中高敏感文档，`build_safe_cache_key` 返回 `None`，跳过写入和读取缓存，只省去重复的大模型生成开销或彻底不留缓存痕迹，避免敏感内容在缓存层跨请求留存。

排查“为什么撤权后还能看到旧答案”时，重点核对请求日志里的 `acl_epoch` 和 `knowledge_version` 是否已经随权限变更同步刷新，并确认鉴权中心变更角色后是否触发了主体 `acl_epoch` 递增；同时确认对持有高管或审计角色的主体是否走到了高敏感禁缓存分支。

---

## 如何验证

权限隔离不能只靠人工抽查一两条对话，建议在自动化回归测试里固定覆盖四组断言：
1. **越权拦截**：仅存一份 `acl_roles={"executive"}` 的高管补贴文档，用 `roles={"intern"}` 检索，断言授权子集为空、最终回答拒答且输出中不出现高管补贴金额。
2. **Pre-filtering 防误拒答**：构造 5 份与查询最相似的高管文档和 1 份排在第 6 位的普通员工文档，以普通员工身份检索 `top_k=5`，断言仍能命中那 1 份普通员工文档。
3. **缓存隔离与高敏感禁缓存**：高管和实习生对同一 `query` 生成缓存键，断言两者的缓存键不相等；当引用结果包含 `restricted` 文档时，断言 `build_safe_cache_key` 返回 `None`。
4. **撤权立即失效**：把测试主体的 `acl_epoch` 从 `1` 递增到 `2`，断言新请求算出的缓存键与 `acl_epoch=1` 时不同，无法命中历史缓存。

---

## 适用边界

在性能与架构边界上需要注意三件事：

1. **大库场景下把 BM25 过滤下推到存储层**：示例中为演示逻辑在内存里用列表推导过滤 BM25 语料，当知识库增长到数万甚至数十万切片时，每次请求动态在内存重建倒排索引会产生明显的 CPU 和内存开销。生产环境应改用原生支持前置过滤的检索后端，例如在 PostgreSQL FTS 里把 `WHERE tenant_id = ... AND acl_roles && ...` 与 `ts_rank` 排序放进同一条 SQL 查询计划内（配合 GIN 倒排索引），或使用支持文档级 Filter 的专用搜索引擎。
2. **日志与可观测性脱敏**：权限检查不仅要拦住返回给前端的“最终回答”，也要拦住中间的日志与追踪面板——高敏感制度原文不应直接明文打进所有研发人员都能查看的通用日志里。
3. **语义缓存的额外风险**：除了精确缓存键，有些系统还会按问题向量相似度做“语义近似缓存”。在多租户、多角色场景下，两条提问字面接近但提问者角色或限制条件不同，语义缓存极易发生跨权限误命中；没有严格的前置权限隔离条件时，不应在多权限知识库上开启跨用户语义缓存。
