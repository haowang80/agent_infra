# Agent Infra — 轻量级多 Agent 客服系统基础设施

这是一个**纯 Python 标准库实现**的 Agent 平台基础设施 Demo。它展示了一个生产级 Agent 系统所需的核心工程能力：路由、执行、工具调用、MCP 协议适配、记忆、熔断、追踪、计费、并发扇出。

项目本身不是一个完整 LLM 应用，而是一个**可扩展的运行时骨架**。业务 Agent 只写业务逻辑，所有横切关注点（tracing、billing、tool execution、memory、MCP）都通过基础设施层解耦注入。

---

## 目录

- [快速开始](#快速开始)
- [项目结构](#项目结构)
- [核心设计](#核心设计)
  - [1. Capability-based 路由](#1-capability-based-路由)
  - [2. Hook 机制](#2-hook-机制)
  - [3. Tool System](#3-tool-system)
  - [4. MCP 协议适配](#4-mcp-协议适配)
  - [5. 记忆系统](#5-记忆系统)
  - [5.1. 语义记忆](#51-语义记忆)
  - [6. 熔断器](#6-熔断器)
  - [7. 分布式追踪](#7-分布式追踪)
  - [8. 计费与预算](#8-计费与预算)
  - [9. Planner 规划器](#9-planner-规划器)
- [执行流程](#执行流程)
- [Demo 场景](#demo-场景)
- [扩展方向](#扩展方向)

---

## 快速开始

```bash
# 进入项目目录
cd agent_infra

# 运行完整演示（需要 Python 3.11+）
python3 demo.py
```

项目**无第三方依赖**，所有功能基于 Python 标准库实现。

---

## 项目结构

```
agent_infra/
├── agents/                 # 业务 Agent 层
│   ├── base.py            # BaseAgent 基类契约
│   ├── router.py          # 路由 Agent：意图分类 + capability 路由
│   ├── faq.py             # FAQ 业务 Agent
│   ├── order.py           # 订单/物流业务 Agent
│   ├── complaint.py       # 投诉/退款业务 Agent
│   ├── weather.py         # 天气查询 Agent（被 Planner 委托）
│   └── planner.py         # 复杂任务规划 Agent
├── core/                   # 基础设施层
│   ├── runtime.py         # Agent 执行引擎：上下文、超时、重试、并发
│   ├── harness.py         # 执行框架：Hook + 熔断器
│   ├── registry.py        # Agent 注册中心：capability-based 发现
│   ├── tools.py           # 本地工具系统
│   ├── mcp.py             # MCP（Model Context Protocol）协议适配层
│   ├── memory.py          # 记忆存储抽象与实现
│   ├── semantic_memory.py # 语义记忆：Embedding + 向量检索
│   ├── planner.py         # 复杂任务规划：Plan-and-Execute / ReAct / capability 委托
│   ├── monitoring.py      # 分布式追踪 + 聚合指标
│   └── billing.py         # Token 计费 + 预算控制
├── tools/                  # 本地业务工具集合
│   ├── __init__.py        # 工具统一注册入口
│   ├── order_tools.py     # 订单/物流工具
│   ├── faq_tools.py       # 知识库检索工具
│   ├── complaint_tools.py # 退款/工单工具
│   └── memory_tools.py    # 记忆保存/检索工具
├── mcp_servers/            # MCP Server 示例
│   └── weather_server.py  # 天气查询 MCP Server（stdio 协议）
├── mock_llm.py            # Mock LLM：模拟延迟、意图分类、实体抽取、领域回答
└── demo.py                # 完整演示入口
```

---

## 核心设计

### 1. Capability-based 路由

调用方不硬编码 Agent 名称，而是声明“我需要能做 X 的 Agent”。

- [`AgentManifest`](core/registry.py) 描述每个 Agent 的 `capabilities`。
- [`AgentRegistry.discover(capability)`](core/registry.py) 返回第一个健康的匹配 Agent。
- 新增业务 Agent 只需 `registry.register(agent)`，无需修改路由逻辑。

例如：RouterAgent 识别到意图 `order_query` 后，直接调用 `registry.discover("order_query")` 找到 `OrderAgent`。

### 2. Hook 机制

[`Harness`](core/harness.py) 提供 `pre_execute` / `post_execute` / `on_error` 三个生命周期钩子。

- Tracing、Billing、预算检查等横切逻辑通过 Hook 注入。
- Agent 业务代码完全无感知，无需修改即可添加或移除能力。

```python
harness.add_hook("pre_execute",  hook_trace_pre)
harness.add_hook("post_execute", hook_trace_post)
harness.add_hook("on_error",     hook_trace_error)
harness.add_hook("post_execute", hook_billing_post)
```

### 3. Tool System

[`core/tools.py`](core/tools.py) 定义了本地工具框架：

- `Tool`：工具定义（name / fn / schema / required / tags）
- `ToolRegistry`：工具注册中心
- `ToolExecutor`：参数校验、超时控制、错误隔离
- `ToolResult`：统一返回格式

业务 Agent 在 `__init__` 中声明依赖的工具：

```python
super().__init__(
    name="OrderAgent",
    capabilities=["order_query", "logistics"],
    tools=["search_orders", "track_logistics", "get_order_status"],
)
```

运行前由基础设施注入 `ToolExecutor`：

```python
agent.set_tool_executor(tool_executor)
```

### 4. MCP 协议适配

MCP（Model Context Protocol）是 Anthropic 提出的开放协议，用于让 LLM 应用安全连接外部服务。

[`core/mcp.py`](core/mcp.py) 实现了最小可用的 MCP Tools 适配：

- `StdioMCPTransport`：通过子进程 stdio 与 MCP Server 通信
- `MCPClient`：处理 JSON-RPC 握手、`tools/list`、`tools/call`
- `MCPAdapter`：把远程 MCP 工具镜像为本地 `Tool` 对象，注册到 `ToolRegistry`

关键设计：**MCP 工具对 Agent 完全透明**。Adapter 注册后，`ToolExecutor` 以同样方式调用本地工具和 MCP 工具。

示例 MCP Server：[`mcp_servers/weather_server.py`](mcp_servers/weather_server.py) 暴露 `get_weather(city, unit)`。

### 5. 记忆系统

[`core/memory.py`](core/memory.py) 提供记忆存储抽象：

- `MemoryStore`：抽象接口（save / recall / get / delete）
- `InMemoryMemoryStore`：内存实现，适合 Demo 和测试
- `FileMemoryStore`：JSONL 持久化，进程重启后记忆不丢失
- `MemoryScope`：作用域（`session` / `user` / `global`）

使用方式：

```python
# 直接调用
await agent.remember("address", "上海", scope=MemoryScope.SESSION, scope_id=ctx.session_id)
items = await agent.recall("地址", scope=MemoryScope.SESSION, scope_id=ctx.session_id)

# 或通过工具调用
await tool_executor.execute("save_memory", args={"key": "language", "value": "chinese"})
```

#### 5.1. 语义记忆

[`core/semantic_memory.py`](core/semantic_memory.py) 在普通记忆之上增加**向量语义检索**：

- `EmbeddingProvider`：文本嵌入模型抽象
- `MockEmbeddingProvider`：零依赖 Demo 嵌入模型（基于 token 哈希生成确定性向量）
- `SemanticMemoryStore`：保存记忆时生成向量，recall 时按余弦相似度返回 top_k 结果
- 生产环境只需实现真实的 `EmbeddingProvider`（OpenAI / HuggingFace / 自研模型）并注入

```python
from core.semantic_memory import SemanticMemoryStore, MockEmbeddingProvider

semantic_memory = SemanticMemoryStore(embedding_provider=MockEmbeddingProvider(dim=64))
await semantic_memory.save("city", "城市是北京", scope=MemoryScope.USER, scope_id="U1001")
hits = await semantic_memory.recall("城市", scope=MemoryScope.USER, scope_id="U1001", top_k=1)
```

### 6. 熔断器

[`CircuitBreaker`](core/harness.py) 标准三态实现：

- `CLOSED`：正常放行
- `OPEN`：连续失败达到阈值，快速失败
- `HALF_OPEN`：超时后允许一个试探请求

集成在 [`Harness.run()`](core/harness.py) 中，防止单个 Agent 故障扩散。

### 7. 分布式追踪

[`Tracer`](core/monitoring.py) 基于 `AgentContext` 的 `trace_id` / `span_id` / `parent_span_id` 构建调用树。

- `start_span()` / `end_span()` 通过 Hook 自动触发
- `print_trace()` 可视化单次请求的 Agent 调用链
- `print_metrics()` 输出 P50/P99 延迟、调用次数、错误数

### 8. 计费与预算

[`BillingTracker`](core/billing.py) 按 Agent / Session 归因 Token 成本：

- `record()` 通过 `post_execute` Hook 自动记录
- `print_report()` 输出账单汇总
- `check_budget()` 可在 `pre_execute` Hook 中拦截超预算请求

### 9. Planner 规划器

[`core/planner.py`](core/planner.py) 提供复杂任务规划与执行框架：

- `Plan` / `PlanStep` / `PlanResult`：计划、步骤、结果的数据模型
- `StepExecutor`：步骤执行抽象，统一工具调用与 capability 委托
- `PlanAndExecutePlanner`：先一次性生成完整计划，再顺序执行
- `ReActPlanner`：每一步先思考（Thought）→ 行动（Action）→ 观察（Observation），循环直到完成
- `PlannerAgent`：把 Planner 包装成普通 Agent，复用 Harness / Tracing / Billing

生产级关键设计：**Planner 不直接调用工具，而是按 capability 委托给其他 Agent**。
这样 Planner 可以复用现有业务 Agent（如 `WeatherAgent`、`OrderAgent`），而不是重复实现工具逻辑。

```python
from core.planner import PlanAndExecutePlanner, ReActPlanner
from agents.planner import PlannerAgent
from mock_llm import mock_create_plan, mock_react_think

pe_planner = PlanAndExecutePlanner(plan_fn=mock_create_plan, synthesize_fn=...)
pe_agent = PlannerAgent(
    planner=pe_planner,
    tool_executor=tool_executor,
    harness=harness,
    registry=registry,
    available_tools=["get_weather", "get_order_status"],
    available_capabilities=["weather_query", "order_query"],
)
```

执行时生成的调用树：

```
RouterAgent
└── PlannerAgent(PE)
    ├── WeatherAgent
    └── OrderAgent
```

两种模式对比：

| 模式 | 特点 | 适用场景 |
|------|------|----------|
| **Plan-and-Execute** | 先规划后执行，结构清晰 | 步骤可预先确定、容错要求不高的任务 |
| **ReAct** | 边思考边执行，动态调整 | 需要根据中间结果决策的开放式任务 |

真实场景下，`mock_create_plan` / `mock_react_think` 会替换为真实 LLM 调用。

---

## 执行流程

以一条复杂任务（出差查天气 + 查订单）为例：

1. `demo.py` 创建 `AgentContext`，调用 `harness.run(router, message, ctx)`
2. `Harness` 触发 `pre_execute` Hook → `Tracer.start_span()`
3. `RouterAgent` 调用 `mock_classify_intent()` 得到意图 `complex_task`
4. `registry.discover("complex_task")` 返回 `PlannerAgent(PE)`
5. `RouterAgent` 用 `ctx.child()` 创建子上下文，调用 `harness.run(PlannerAgent, ...)`
6. `PlannerAgent` 生成 Plan：
   - Step 1: 委托 `weather_query` → `WeatherAgent`
   - Step 2: 委托 `order_query` → `OrderAgent`
7. `PlannerAgent` 通过 `AgentStepExecutor` 调用 `harness.run(WeatherAgent, ...)` 和 `harness.run(OrderAgent, ...)`
8. 每个子 Agent 的调用都经过 Harness，自动触发 Tracing / Billing / Circuit Breaker
9. 结果返回给 PlannerAgent 综合，再返回 RouterAgent，最后返回外层

最终形成如下调用树：

```
RouterAgent
└── PlannerAgent(PE)
    ├── WeatherAgent
    │   └── get_weather (MCP Tool)
    └── OrderAgent
        └── search_orders / get_order_status (Tool)
```

---

## Demo 场景

[`demo.py`](demo.py) 演示了 10 个场景：

| 场景 | 说明 |
|------|------|
| 1 FAQ 查询 | 基础 capability 路由 + 知识库工具 |
| 2 订单查询 | 路由到 OrderAgent，调用物流工具 |
| 3 投诉退款 | 路由到 ComplaintAgent，组合退款计算 + 工单工具 |
| 4 Circuit Breaker | 把 OrderAgent 标记为 UNHEALTHY，触发 fallback |
| 5 并行扇出 | `runtime.execute_parallel()` 同时执行多个 Agent |
| 6 工具参数校验 | ToolExecutor 拦截缺参、类型错误 |
| 7 MCP 外部工具 | 通过 stdio 连接 weather MCP Server 并调用 `get_weather` |
| 8 Memory 记忆 | 跨轮次保存/检索用户偏好 |
| 9 Semantic Memory | 基于 Embedding + 向量相似度的语义检索 |
| 10 Planner | 复杂任务拆解：Plan-and-Execute 与 ReAct |

---

## 扩展方向

| 能力 | 说明 |
|------|------|
| **Sandbox** | 为代码生成类 Agent 提供安全执行环境 |
| **Guardrails** | 输入/输出/动作安全策略，防止注入和误操作 |
| **Human-in-the-Loop** | 高风险操作的人工审批节点 |
| **Eval Framework** | 测试数据集、成功率、成本、延迟指标 |
| **Multi-Tenancy** | 租户隔离、配额管理、命名空间注册 |
| **RAG** | 向量检索 + Embedding，替代关键词知识库 |
| **持久化** | Trace / Billing 数据落盘到 OLAP 或日志系统 |

---

## 设计原则

1. **业务与基础设施解耦**：Agent 只写业务逻辑，tracing/billing/tools/MCP 通过基础设施注入。
2. **Capability-based 发现**：调用方按能力找 Agent/Tool，不硬编码名称。
3. **协议透明**：MCP 工具注册后，调用方式与本地工具完全一致。
4. **渐进式扩展**：每个能力都是可选插件，按需启用。
5. **教学友好**：纯标准库、注释详尽、概念清晰，便于理解 Agent 平台核心机制。
