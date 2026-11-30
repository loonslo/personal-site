---
title: 工具多了如何标准化？——Model Context Protocol (MCP) Server 与跨进程授权
type: tutorial
date: 2026-11-18
updated: 2026-11-30
series: ai-app-engineering
chapter: 4.2
order: 10
summary: 基于 Model Context Protocol（MCP）标准化工具接入，并在跨进程边界落实 Scope 最小权限鉴权与沙盒隔离。
draft: false
---
当企业内部的 Agent 从单点 Demo 走向多业务线集成时，工程团队很快会陷入“工具胶水代码”的泥潭。
发票核验接口在财务部门的 Java 服务里，打卡记录在 HR 部门的 Go 服务里，客户合同又在销售部门的内部系统里。
如果每一个接入 Agent 的系统都要手工写一段 Python 包装函数，随着工具数量从几个膨胀到几十个，维护成本将呈指数级上升。
更危险的是安全边界的模糊。
一个用来查询发票真伪的只读工具，与一个真正触发网银打款的写操作工具，在代码里如果没有任何权限隔离，一旦大模型遭遇提示词注入，攻击者就能指挥只读 Agent 调用打款接口造成资金损失。

在 [Anthropic 牵头发起并开源的 Model Context Protocol 规范](https://modelcontextprotocol.io/specification/2025-06-18) 以及 [加州大学伯克利分校 Patil 等人的 Gorilla 研究](https://arxiv.org/abs/2305.15334) 中，工业界确立了开放通用的工具协议标准。
MCP 协议基于标准的 JSON-RPC 2.0，将大模型主机（Host/Client）与外部工具提供方（Server）彻底解耦。
工具服务独立部署，跨进程暴露能力，并通过统一的权限作用域（Scope）筑起安全隔离带。

这一篇我们将落地一个符合 MCP 2025-06-18 规范的企业财务 MCP Server，实现标准握手、工具动态发现、以及基于 Token Scope 的读写权限隔离。

---

## 为什么选择 MCP 而不是自建 REST API

很多团队会问：既然工具都在微服务里，直接让 Agent 调各个微服务的 REST API 不行吗？
直接调用 REST API 面临三个现实阻碍。

一是 Schema 描述不兼容。
每个业务接口的 Swagger 或者 OpenAPI 格式五花八门，很多接口包含了复杂的嵌套结构和冗余参数，直接塞进大模型的提示词上下文会迅速挤占宝贵的上下文窗口。

二是生命周期管理混乱。
业务接口随时可能增加或下线，如果客户端代码写死了工具列表，每次服务端变更都需要重启 Agent 应用。
MCP 提供了 `tools/list` 标准能力，客户端可以在启动或连接时动态拉取最新暴露的工具定义与描述。

三是传输协议与长连接机制。
MCP 规范定义了标准化的传输层，包括本地进程间的 `stdio` 通信，以及跨网络的 Streamable HTTP 协议。
两端基于相同的 JSON-RPC 2.0 格式进行双向通信，为将来的工具状态推送和事件订阅打下了标准化基础。

---

## 读写分离与 Scope 权限防线

在工具网关层面，绝不能把所有注册的工具平等对待。
必须把工具严格区分为两类：只读查询类（Read-only Tools）与副作用写操作类（Side-effect Write Tools）。

只读工具例如 `query_invoice`、`check_policy`，执行后只返回数据，不修改任何数据库状态。
写操作工具例如 `create_payment`、`modify_account`，执行后会产生不可逆的资金流向或数据变更。

在 MCP 服务端，每一个工具在注册时都必须显式声明其所需的权限作用域（Required Scope）。
当客户端发起 `tools/call` 请求时，服务端中间件必须拦截并校验调用凭证所包含的授权范围。
如果一个仅拥有 `tools:read` 权限的普通会话试图调用需要 `tools:write` 权限的打款工具，服务端直接返回 JSON-RPC -32003 权限拒绝错误，彻底切断越权路径。

---

## 企业级 MCP Server 完整实现

下面是完整的标准 MCP 服务端实现代码。

```python
from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any, Callable, Dict, List, Optional


@dataclass
class MCPTool:
    """MCP 工具契约。"""
    name: str
    description: str
    input_schema: Dict[str, Any]
    required_scope: str  # 权限范围要求：tools:read 或 tools:write
    handler: Callable[..., Any]


class MCPServer:
    """遵循 Model Context Protocol 标准规范的企业服务端实现。"""

    def __init__(self, server_name: str = "FinOps-MCP-Server", version: str = "1.0.0"):
        self.server_name = server_name
        self.version = version
        self.tools: Dict[str, MCPTool] = {}

    def register_tool(self, tool: MCPTool) -> None:
        """注册工具契约。"""
        self.tools[tool.name] = tool

    def handle_json_rpc(
        self,
        request_payload: Dict[str, Any],
        caller_token_scopes: Optional[List[str]] = None
    ) -> Dict[str, Any]:
        """处理符合 JSON-RPC 2.0 的 MCP 请求。"""
        req_id = request_payload.get("id")
        method = request_payload.get("method")
        params = request_payload.get("params", {})
        caller_scopes = caller_token_scopes or []

        # 1. 握手初始化方法
        if method == "initialize":
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {
                    "protocolVersion": "2025-06-18",
                    "capabilities": {"tools": {"listChanged": False}},
                    "serverInfo": {"name": self.server_name, "version": self.version}
                }
            }

        # 2. 动态枚举工具列表
        if method == "tools/list":
            tools_list = [
                {
                    "name": t.name,
                    "description": t.description,
                    "inputSchema": t.input_schema
                }
                for t in self.tools.values()
            ]
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {"tools": tools_list}
            }

        # 3. 工具执行调用
        if method == "tools/call":
            tool_name = params.get("name")
            arguments = params.get("arguments", {})

            if tool_name not in self.tools:
                return {
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "error": {"code": -32601, "message": f"未找到指定工具: {tool_name}"}
                }

            tool = self.tools[tool_name]

            # 跨进程权限校验：检查调用凭证的 Scope 是否满足工具要求
            if tool.required_scope not in caller_scopes:
                return {
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "error": {
                        "code": -32003,
                        "message": f"权限拒绝: 调用 '{tool_name}' 需要 '{tool.required_scope}' 权限，当前凭证未授权。"
                    }
                }

            # 执行具体函数
            try:
                result_data = tool.handler(**arguments)
                return {
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "result": {
                        "content": [
                            {"type": "text", "text": json.dumps(result_data, ensure_ascii=False)}
                        ],
                        "isError": False
                    }
                }
            except Exception as exc:
                return {
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "result": {
                        "content": [{"type": "text", "text": f"工具执行异常: {str(exc)}"}],
                        "isError": True
                    }
                }

        # 不支持的未知方法
        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "error": {"code": -32601, "message": f"不支持的 RPC 方法: {method}"}
        }
```

这段实现完整覆盖了 MCP 的核心交互协议。
在 `initialize` 阶段，服务端声明了自身遵循的协议版本号 `2025-06-18` 和自身具备的 `tools` 能力。
在 `tools/list` 阶段，服务端将各工具的入参契约按统一格式返回，客户端拿到后可以直接转化为大模型的 Function Call 声明。
在 `tools/call` 中，权限校验处于物理执行之前，权限不足时立即返回错误响应，确保写操作不会被意外穿透。
下游的 Agent 客户端在接收到 MCP 的返回包后，根据 `isError` 状态判断工具调用是成功还是报错。
线上排查接口异常时，JSON-RPC 的 `req_id` 能够完整串联客户端发出的请求与服务端的回复，日志链路清晰易读。
