"""
Registry & Discovery — 注册中心
核心概念:
  - AgentManifest  : agent 的自描述 (能力、版本、健康状态)
  - AgentRegistry  : 注册 / 按能力发现 / 健康检查

设计模式:
  能力驱动 (capability-based) 路由 — 调用方不硬编码 agent 名称，
  只声明"我需要能做 X 的 agent"，Registry 负责查找。
  新增 agent 只需注册，无需改路由逻辑。
"""
from dataclasses import dataclass, field
from enum import Enum
from typing import Optional


class HealthStatus(Enum):
    HEALTHY   = "healthy"
    DEGRADED  = "degraded"   # 响应慢但可用
    UNHEALTHY = "unhealthy"  # 不参与路由


@dataclass
class AgentManifest:
    """Agent 的自描述，注册时提交给 Registry"""
    name:         str
    version:      str
    capabilities: list[str]
    description:  str        = ""
    health:       HealthStatus = field(default=HealthStatus.HEALTHY)


class AgentRegistry:
    """
    内存注册中心。生产环境可换成 etcd / Consul / Redis。
    核心接口:
      register(agent)              — agent 启动时调用
      discover(capability)         — 按能力找第一个健康的 agent
      discover_all(capability)     — 找所有匹配的 (用于并行扇出)
      set_health(name, status)     — 健康状态变更 (心跳超时 / 主动上报)
    """

    def __init__(self):
        self._store: dict[str, tuple[AgentManifest, object]] = {}

    def register(self, agent, version: str = "1.0") -> None:
        manifest = AgentManifest(
            name=agent.name,
            version=version,
            capabilities=agent.capabilities,
            description=agent.description,
        )
        self._store[agent.name] = (manifest, agent)
        caps = ", ".join(agent.capabilities)
        print(f"  [registry] ✓ {agent.name:<20} v{version}  caps=[{caps}]")

    def discover(self, capability: str) -> Optional[object]:
        """按能力发现 agent — 返回第一个 HEALTHY 的"""
        for _, (manifest, agent) in self._store.items():
            if capability in manifest.capabilities and manifest.health == HealthStatus.HEALTHY:
                return agent
        return None

    def discover_all(self, capability: str) -> list:
        """返回所有匹配且健康的 agent (并行扇出场景)"""
        return [
            agent for _, (m, agent) in self._store.items()
            if capability in m.capabilities and m.health == HealthStatus.HEALTHY
        ]

    def set_health(self, name: str, status: HealthStatus) -> None:
        """模拟健康状态变更 (生产中由心跳 / 探针驱动)"""
        if name in self._store:
            self._store[name][0].health = status
            print(f"  [registry] health({name}) → {status.value}")

    def list_all(self) -> list[AgentManifest]:
        return [m for m, _ in self._store.values()]
