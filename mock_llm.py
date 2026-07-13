"""
Mock LLM — 模拟 LLM 调用
替代真实 Claude API，让 infra 逻辑清晰可测。
换成真实 API 只需替换这两个函数，其他代码不变。

每个函数都有 ~50ms 的模拟延迟，体现网络 IO 特性。
"""
import asyncio
import json
import re
from dataclasses import dataclass


@dataclass
class LLMResponse:
    content:      str
    input_tokens: int
    output_tokens: int
    model:        str = "mock-sonnet"


# ─── 意图分类 ─────────────────────────────────────────────────────────────────

_INTENT_RULES: dict[str, list[str]] = {
    "complex_task": ["出差", "帮我", "并且", "同时", "查一下", "再看看", "先...再"],
    "order_query":  ["订单", "快递", "发货", "物流", "包裹", "到了吗", "查询", "寄到"],
    "complaint":    ["投诉", "差评", "退款", "不满意", "坏了", "质量差", "赔偿"],
    "faq":          ["怎么", "什么", "如何", "为什么", "介绍", "说明", "帮助", "政策", "退货", "运费"],
}

async def mock_classify_intent(message: str) -> LLMResponse:
    """Router Agent 调用 — 识别用户意图，返回 capability 名称"""
    await asyncio.sleep(0.05)

    intent = "faq"  # 默认兜底
    for cap, keywords in _INTENT_RULES.items():
        if any(kw in message for kw in keywords):
            intent = cap
            break

    return LLMResponse(
        content=intent,
        input_tokens=len(message) // 2 + 30,  # system prompt + user message
        output_tokens=5,
    )


# ─── 实体抽取 ─────────────────────────────────────────────────────────────────

async def mock_extract_entities(message: str, fields: list[str]) -> LLMResponse:
    """
    模拟 LLM 从用户消息中抽取结构化实体。

    真实场景会调用 LLM function calling / JSON mode；
    这里用简单规则 + 默认值做演示，让 Agent 能把自然语言转成工具参数。
    """
    await asyncio.sleep(0.04)

    entities: dict[str, str] = {}

    # 尝试匹配订单号：2024 + 大写字母/数字
    order_match = re.search(r"(2024[A-Z]\d{3})", message)
    order_id = order_match.group(1) if order_match else "2024A001"  # 默认演示订单

    # 尝试匹配用户 ID：U + 数字
    user_match = re.search(r"(U\d{4})", message)
    user_id = user_match.group(1) if user_match else "U1001"  # 默认演示用户

    for field in fields:
        if field == "order_id":
            entities[field] = order_id
        elif field == "user_id":
            entities[field] = user_id
        elif field == "query":
            entities[field] = message
        elif field == "reason":
            # 简单提取退款/投诉原因：取“因为”“由于”之后的内容，否则用原文
            reason_match = re.search(r"(?:因为|由于|是)([^，。]+)", message)
            entities[field] = reason_match.group(1).strip() if reason_match else "用户申请"
        elif field == "issue":
            entities[field] = message

    return LLMResponse(
        content=json.dumps(entities, ensure_ascii=False),
        input_tokens=len(message) // 2 + 20,
        output_tokens=10,
    )


# ─── 各领域回答 ────────────────────────────────────────────────────────────────

_FAQ_KB: dict[str, str] = {
    "退货": "退货政策：购买后 7 天内可无理由退货，15 天内质量问题可换货，运费由我方承担。",
    "支付": "支持微信支付、支付宝、银行卡、花呗分期，大额订单可申请企业对公付款。",
    "发票": "支持增值税普通发票和专用发票，下单时勾选开票选项，3 个工作日内开具。",
    "default": "感谢您的咨询！根据我们的知识库：我们提供 7×24 小时客服服务，所有商品享有官方品质保证。",
}

_ORDER_KB: dict[str, str] = {
    "延迟": "非常抱歉，您的订单因物流原因延迟，预计后天送达，已为您申请 10 元延误补偿券。",
    "取消": "您的订单尚在备货中，可以取消。退款将在 1-3 个工作日内原路返回。",
    "default": "已查询到您的订单 #2024XXXXX，当前状态：运输中（已出库），预计明天 18:00 前送达。",
}

_COMPLAINT_KB: dict[str, str] = {
    "退款": "已为您提交紧急退款申请，金额将在 3 个工作日内原路退回。工单号：CMP20240001。",
    "default": "非常抱歉给您带来不好的体验！您的投诉已记录（工单 CMP20240001），"
               "专属客服将在 2 小时内联系您，并提供解决方案。",
}

def _lookup(kb: dict, message: str) -> str:
    for key, answer in kb.items():
        if key != "default" and key in message:
            return answer
    return kb["default"]

async def mock_answer(domain: str, message: str) -> LLMResponse:
    """Sub-agent 调用 — 根据领域知识库生成回答"""
    await asyncio.sleep(0.08)

    kb_map = {"faq": _FAQ_KB, "order_query": _ORDER_KB, "complaint": _COMPLAINT_KB}
    kb = kb_map.get(domain, _FAQ_KB)
    answer = _lookup(kb, message)

    return LLMResponse(
        content=answer,
        input_tokens=len(message) // 2 + 80,   # system prompt 较长
        output_tokens=len(answer) // 4,
        model="mock-sonnet",
    )


# ─── 复杂任务规划 ──────────────────────────────────────────────────────────────

async def mock_create_plan(
    task: str,
    available_tools: list[str],
    available_capabilities: list[str],
) -> LLMResponse:
    """
    模拟 LLM 做任务规划 — Plan-and-Execute 模式。

    生产级策略:
      优先把子任务委托给具备对应 capability 的 Agent，而不是直接调用工具。
      这样 Planner 可以复用现有业务 Agent，而不是重复实现工具逻辑。
    """
    await asyncio.sleep(0.06)

    steps = []

    # 示例任务: "我要出差去北京，查天气并看看订单发货了没"
    if "天气" in task or "出差" in task or "北京" in task:
        if "weather_query" in available_capabilities:
            # 生产级：委托给 weather agent（虽然本 demo 中是 MCP 天气工具代理）
            steps.append({
                "id": "step_1",
                "description": "查询北京天气",
                "capability": "weather_query",
                "message": "北京天气怎么样？",
            })
        elif "get_weather" in available_tools:
            # 降级：直接调用工具
            steps.append({
                "id": "step_1",
                "description": "查询Beijing天气",
                "tool": "get_weather",
                "args": {"city": "Beijing", "unit": "C"},
            })

    if "订单" in task or "发货" in task or "物流" in task:
        if "order_query" in available_capabilities:
            steps.append({
                "id": "step_2",
                "description": "查询订单发货状态",
                "capability": "order_query",
                "message": "我的订单发货了吗？",
            })
        elif "get_order_status" in available_tools:
            steps.append({
                "id": "step_2",
                "description": "查询订单状态",
                "tool": "get_order_status",
                "args": {"order_id": "2024A001"},
            })
        elif "search_orders" in available_tools:
            steps.append({
                "id": "step_2",
                "description": "查询用户订单列表",
                "tool": "search_orders",
                "args": {"user_id": "U1001", "limit": 1},
            })

    # 如果没有识别到特定动作，生成一个直接回答步骤
    if not steps:
        steps.append({
            "id": "step_1",
            "description": "直接回答用户问题",
        })

    plan = {
        "steps": steps,
        "reasoning": f"将任务拆分为 {len(steps)} 个步骤，优先委托给对应 capability 的 Agent 完成。",
    }

    content = json.dumps(plan, ensure_ascii=False)
    return LLMResponse(
        content=content,
        input_tokens=len(task) // 2 + 50,
        output_tokens=len(content) // 4,
        model="mock-sonnet",
    )


async def mock_react_think(
    task: str,
    history: list[dict],
    available_tools: list[str],
    available_capabilities: list[str],
) -> LLMResponse:
    """
    模拟 LLM 做 ReAct 推理 — 根据任务和历史决定下一步动作。

    返回格式（简化）:
      finish:<final_answer>          → 任务完成
      action:<tool_name>:<json_args> → 调用工具（降级路径）
      agent:<capability>:<message>   → 委托给具备某 capability 的 Agent（生产级首选）
    """
    await asyncio.sleep(0.05)

    # 已完成的动作数量
    completed = len([h for h in history if h.get("type") == "observation"])

    # ReAct 策略：优先按 capability 委托 agent，没有 capability 再降级到工具
    if completed == 0 and ("天气" in task or "出差" in task):
        if "weather_query" in available_capabilities:
            content = "agent:weather_query:北京天气怎么样？"
        elif "get_weather" in available_tools:
            action = json.dumps({"city": "Beijing", "unit": "C"}, ensure_ascii=False)
            content = f"action:get_weather:{action}"
        else:
            content = "finish:没有可用的天气查询能力。"
    elif completed == 1 and ("订单" in task or "发货" in task):
        if "order_query" in available_capabilities:
            content = "agent:order_query:我的订单发货了吗？"
        elif "get_order_status" in available_tools:
            action = json.dumps({"order_id": "2024A001"}, ensure_ascii=False)
            content = f"action:get_order_status:{action}"
        elif "search_orders" in available_tools:
            action = json.dumps({"user_id": "U1001", "limit": 1}, ensure_ascii=False)
            content = f"action:search_orders:{action}"
        else:
            content = "finish:已完成当前可执行步骤。"
    else:
        # 综合历史 observations 给出最终答案
        observations = [h.get("content", "") for h in history if h.get("type") == "observation"]
        summary = "；".join(observations) if observations else "已完成所有可执行步骤"
        content = f"finish:{summary}。已为您完成“{task}”的相关查询。"

    return LLMResponse(
        content=content,
        input_tokens=len(task) // 2 + len(json.dumps(history, ensure_ascii=False)) // 4 + 40,
        output_tokens=len(content) // 4,
        model="mock-sonnet",
    )
