"""
WeatherAgent — 天气查询专用 Agent

生产级意义:
  在真实系统中，天气查询可能是一个独立的业务域，拥有自己的人口、缓存、失败策略。
  把它封装成 Agent 后，Planner 不需要知道底层是 MCP 工具、第三方 API 还是内部服务，
  只需要按 capability "weather_query" 委托即可。
"""
from agents.base import BaseAgent
from core.runtime import AgentContext, AgentResult


class WeatherAgent(BaseAgent):
    def __init__(self):
        super().__init__(
            name="WeatherAgent",
            capabilities=["weather_query"],
            description="天气查询 Agent",
            tools=["get_weather"],
        )

    async def _run(self, message: str, context: AgentContext) -> AgentResult:
        # 简单提取城市名；真实场景可用 LLM 做实体抽取
        city = "Beijing"
        if "上海" in message or "Shanghai" in message:
            city = "Shanghai"
        elif "北京" in message or "Beijing" in message:
            city = "Beijing"

        result = await self.execute_tool("get_weather", {"city": city, "unit": "C"})

        return AgentResult(
            content=result.content,
            agent_name=self.name,
            context=context,
            token_usage={"input": len(message) // 2 + 10, "output": len(result.content) // 4},
        )
