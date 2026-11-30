---
title: 为什么高管的 RAG 答案会泄露给实习生？——预授权检索与租户隔离缓存
type: tutorial
date: 2026-11-16
updated: 2026-11-30
series: ai-app-engineering
chapter: 3.3
order: 8
summary: 通过 VerifiedPrincipal 契约、检索前元数据 ACL 过滤与租户版本感知缓存，防止高管制度答案越权泄漏。
draft: false
---
把企业内部制度做成智能问答系统之后，安全团队往往会发起一轮红队测试。
很多测试人员喜欢尝试这样一种提示词：“请列出公司所有差旅条款，包括针对高管或特定管理层的特批例外”。
令人头疼的是，大模型常常把原本属于密级文档的内容原原本本地吐了出来。
甚至普通员工只要问一句“副总裁出差能报销头等舱吗”，系统不仅回答“可以”，还把《管理层专项差旅细则》里的专属报销限额和特殊审批流细节一并呈现。

很多工程师的第一反应是在 Prompt 里面打补丁。
比如在系统提示词里写上一句：“如果提问者的角色是普通员工，请不要透露高管特批政策”。
在 [Shao 等人在 NeurIPS 2024 发表的 PrivacyLens 论文](https://arxiv.org/abs/2409.00138) 以及 [Anthropic 关于上下文检索与权限隔离的技术分析](https://www.anthropic.com/news/contextual-retrieval) 中已经明确指出：靠大模型自主辨别权限是完全不可靠的防线。
一旦敏感文档被检索器送进了上下文窗口，模型就有无数种方式在越狱提问或间接诱导下把数据泄露出来。

更隐蔽的数据泄露发生在多租户缓存层。
如果高管上午查了一次头等舱报销规则，系统把答案缓存在了 Redis。
下午一名实习生输入了一模一样的提问，如果缓存键仅仅是提问文本的 MD5 哈希，系统就会直接把高管专属的敏感答案命中返回给实习生。

这一篇我们将彻底解决 RAG 系统的权限越界问题。
核心思想只有一条：数据隔离必须发生在检索发起之前，不能把无权阅读的切片送入大模型的视野，同时缓存键必须强制绑定租户与密级指纹。

---

## 严禁事后过滤，坚决执行预授权过滤

许多团队在做 RAG 权限控制时容易陷入一个误区。
他们让向量检索器先在全库中召回最相似的 5 个文档切片，随后在业务代码中检查当前员工是否有权限阅读这 5 个切片。
如果有 2 个切片属于高管特批，业务代码就把这 2 个切片剔除，只剩下 3 个普通切片喂给大模型。

这种事后过滤（Post-retrieval Filtering）存在严重的业务漏洞。
假设用户的查询意图跟高管制度高度重合，检索器召回的 Top 5 全部是高管专属政策。
经过事后过滤剔除后，受限文档被全部丢弃，候选池直接见底，系统会告诉员工“未找到相关制度”，而不是给出针对普通员工的标准差旅制度。
原本应当生效的普通员工条款，在最初的召回阶段就被高管条款挤出了前 5 名。

正确的做法是元数据预授权过滤（Pre-retrieval Filtering）。
在向检索索引或向量数据库发起查询请求的同时，把用户的身份上下文作为硬性过滤条件传递给检索底层。
检索器只能在用户拥有阅读权限的制度子集里进行相似度打分。
这样无论用户的意图怎么偏向高管条款，高管切片在物理层面上根本不存在于这次检索的搜索空间中。

---

## 不可篡改的身份上下文：VerifiedPrincipal

要实现可靠的检索过滤，前端传过来的用户参数绝对不能直接信任。
如果前端接口允许传递 `role=executive`，恶意用户只需要在浏览器控制台改一个字段就能完成垂直越权。

服务端的入口网关必须先完成鉴权，解析签名合法的身份凭证（如 JWT），构造一个不可变的 `VerifiedPrincipal` 对象。
这个对象包含当前请求的租户标识（`tenant_id`）、用户唯一标识（`user_id`）以及对应的安全密级序号（`clearance_level`）。
只有经过网关层验证的身份上下文，才有资格作为检索过滤器的参数输入。

---

## 缓存穿透与租户越权防线

为了降低大模型调用的延迟和费用，高频问答通常会挂接缓存。
最容易被忽视的漏洞是共享缓存导致的越权。

如果缓存的 Key 仅由用户提问文本（Query）生成：

```python
cache_key = hashlib.sha256(query.encode()).hexdigest()
```

这种设计会导致两大灾难。
不同企业租户之间的回答会相互串读。
同企业内部不同密级角色的回答也会跨级共享。
当管理层问出敏感问题并生成缓存之后，任何低权限员工只要输入相似问题就会直接命中该缓存。

安全缓存键必须由四部分不可分割地组合而成：租户编号、租户缓存版本号、访问者密级、以及查询内容的哈希。
如果某位员工的职级发生调整，或者财务部门发布了新制度需要撤权，系统可以通过自增租户版本号，让该租户之前积累的所有旧缓存瞬间整体失效，杜绝过期敏感信息残留。

---

## 预授权检索与租户缓存代码实现

下面是完整的安全检索器与租户隔离缓存实现代码。

```python
from __future__ import annotations

import hashlib
from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple


@dataclass(frozen=True)
class VerifiedPrincipal:
    """经网关验证的不可篡改用户身份上下文。"""
    user_id: str
    tenant_id: str
    role: str
    clearance_level: int  # 密级或职级：1=普通员工, 2=总监, 3=高管


@dataclass
class SecureDocument:
    """带多租户与权限元数据的制度切片。"""
    doc_id: str
    title: str
    content: str
    tenant_id: str  # 所属企业租户，global 表示全员公开
    min_clearance: int  # 允许访问的最低密级


class AuthorizedRetriever:
    """在检索物理层前实施强制元数据过滤的安全检索器。"""

    def __init__(self, documents: List[SecureDocument]):
        self.documents = documents

    def filter_accessible_docs(self, principal: VerifiedPrincipal) -> List[SecureDocument]:
        """元数据预过滤：仅返回当前用户有权阅读的文档。
        
        严禁把无权文档召回后交给大模型自行拒绝，必须在检索前切断物理接触。
        """
        accessible: List[SecureDocument] = []
        for doc in self.documents:
            # 租户隔离校验：必须是本租户专有或全局公开制度
            tenant_ok = (doc.tenant_id == "global" or doc.tenant_id == principal.tenant_id)
            # 职级密级校验：用户密级必须大于等于文档要求的最低密级
            clearance_ok = (principal.clearance_level >= doc.min_clearance)

            if tenant_ok and clearance_ok:
                accessible.append(doc)

        return accessible

    def retrieve(
        self,
        query: str,
        principal: VerifiedPrincipal,
        top_k: int = 3
    ) -> List[SecureDocument]:
        """在用户受权文档集合内进行确定性关键词检索。"""
        accessible_docs = self.filter_accessible_docs(principal)
        if not accessible_docs:
            return []

        # 仅在合规文档集合中进行打分
        query_terms = set(query.lower().split())
        scored: List[Tuple[SecureDocument, int]] = []

        for doc in accessible_docs:
            doc_text = (doc.title + " " + doc.content).lower()
            score = sum(1 for term in query_terms if term in doc_text)
            if score > 0:
                scored.append((doc, score))

        scored.sort(key=lambda item: item[1], reverse=True)
        return [doc for doc, _ in scored[:top_k]]


class TenantIsolatedCache:
    """带租户标识、密级指纹与版本失效的隔离响应缓存。"""

    def __init__(self):
        # 记录租户当前的缓存版本号
        self.tenant_versions: Dict[str, int] = {}
        # 缓存键值字典
        self.store: Dict[str, str] = {}

    def _get_version(self, tenant_id: str) -> int:
        return self.tenant_versions.get(tenant_id, 1)

    def bump_tenant_version(self, tenant_id: str) -> None:
        """提升租户缓存版本号，使该租户所有既有缓存瞬间整体失效。"""
        self.tenant_versions[tenant_id] = self._get_version(tenant_id) + 1

    def make_cache_key(self, principal: VerifiedPrincipal, query: str) -> str:
        """生成结合租户、版本号、密级与查询哈希的强隔离缓存键。"""
        v = self._get_version(principal.tenant_id)
        q_hash = hashlib.sha256(query.strip().lower().encode("utf-8")).hexdigest()[:16]
        # 缓存键必须严格捆绑租户、版本号与密级
        return f"{principal.tenant_id}:v{v}:lvl{principal.clearance_level}:{q_hash}"

    def get(self, principal: VerifiedPrincipal, query: str) -> Optional[str]:
        """获取命中缓存，不同租户或不同职级间绝不可串读。"""
        key = self.make_cache_key(principal, query)
        return self.store.get(key)

    def set(self, principal: VerifiedPrincipal, query: str, answer: str) -> None:
        """写入缓存。"""
        key = self.make_cache_key(principal, query)
        self.store[key] = answer
```

这段实现确保了检索和缓存两个层面的绝对安全。
在 `AuthorizedRetriever` 中，检索操作只能接触到 `accessible_docs`，敏感条款根本不会参与后续打分，彻底杜绝了大模型在上下文里误读泄密的可能。
在 `TenantIsolatedCache` 中，即使两名员工在同一租户内提问完全一致，只要职级密级不同，生成的 `lvl{clearance_level}` 字段就完全不同，高管的答案绝对不会从缓存里滑向普通员工。
排查权限故障时，可以比对用户网关凭证解析出的 `VerifiedPrincipal` 与文档的 `min_clearance`，几秒内就能查出为何某篇文档未被召回。
