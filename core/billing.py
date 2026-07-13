"""
Billing & Cost Management — 计费与成本归因
核心概念:
  - TokenUsage     : 单次 agent 调用的 token 消耗记录
  - BillingTracker : 按 agent / session 归因成本，生成账单报告
  - Budget Guard   : session 级预算上限，超出时拒绝执行

生产对应: 计费数据写入 ClickHouse / BigQuery，对接财务系统 / 告警
"""
from collections import defaultdict
from dataclasses import dataclass, field

# ─── 定价表 (每千 token, USD) — 模拟不同模型的差异化定价 ────────────────
PRICING: dict[str, dict[str, float]] = {
    "mock-opus":   {"input": 0.015,   "output": 0.075},
    "mock-sonnet": {"input": 0.003,   "output": 0.015},
    "mock-haiku":  {"input": 0.00025, "output": 0.00125},
    "default":     {"input": 0.003,   "output": 0.015},
}


@dataclass
class TokenUsage:
    agent_name:    str
    session_id:    str
    input_tokens:  int
    output_tokens: int
    model:         str = "default"

    @property
    def cost_usd(self) -> float:
        p = PRICING.get(self.model, PRICING["default"])
        return (self.input_tokens * p["input"] + self.output_tokens * p["output"]) / 1000


class BudgetExceeded(Exception):
    pass


class BillingTracker:
    """
    计费追踪器。
    record()             — 记录一次调用的 token 消耗
    check_budget()       — 检查 session 是否超出预算 (在 harness pre_hook 中调用)
    print_report()       — 打印账单 (按 agent 归因)
    """

    def __init__(self, session_budget_usd: float = 0.10):
        self._records: list[TokenUsage]         = []
        self._session_budget                    = session_budget_usd
        self._session_spend: dict[str, float]   = defaultdict(float)

    def record(self, agent_name: str, session_id: str,
               input_tokens: int, output_tokens: int, model: str = "default") -> None:
        usage = TokenUsage(agent_name, session_id, input_tokens, output_tokens, model)
        self._records.append(usage)
        self._session_spend[session_id] += usage.cost_usd

    def check_budget(self, session_id: str) -> None:
        """在 pre_execute hook 中调用，超预算抛出异常阻止执行"""
        spent = self._session_spend.get(session_id, 0.0)
        if spent >= self._session_budget:
            raise BudgetExceeded(
                f"Session {session_id} spent ${spent:.5f}, budget ${self._session_budget:.2f}"
            )

    def print_report(self, session_id: str = None) -> None:
        records = self._records if not session_id else [
            r for r in self._records if r.session_id == session_id
        ]
        label = f"  session:{session_id}" if session_id else "  all sessions"

        by_agent: dict = defaultdict(lambda: {"input": 0, "output": 0, "cost": 0.0})
        for r in records:
            by_agent[r.agent_name]["input"]  += r.input_tokens
            by_agent[r.agent_name]["output"] += r.output_tokens
            by_agent[r.agent_name]["cost"]   += r.cost_usd

        total_cost = sum(v["cost"] for v in by_agent.values())
        total_in   = sum(v["input"] for v in by_agent.values())
        total_out  = sum(v["output"] for v in by_agent.values())

        print(f"\n  {'─'*58}")
        print(f"  Billing Report  [{label}]")
        print(f"  {'─'*58}")
        print(f"  {'Agent':<22} {'In tok':>7} {'Out tok':>8} {'Cost (USD)':>12}")
        print(f"  {'─'*22} {'─'*7} {'─'*8} {'─'*12}")
        for name, v in by_agent.items():
            print(f"  {name:<22} {v['input']:>7} {v['output']:>8}  ${v['cost']:>9.6f}")
        print(f"  {'─'*22} {'─'*7} {'─'*8} {'─'*12}")
        print(f"  {'TOTAL':<22} {total_in:>7} {total_out:>8}  ${total_cost:>9.6f}")
