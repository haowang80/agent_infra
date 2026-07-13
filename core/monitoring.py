"""
Observability — 分布式追踪 + 指标
核心概念:
  - Span    : 单次 agent 执行的时间片段，携带 trace_id / parent_id 构成调用树
  - Tracer  : 收集所有 span，打印 trace 树 + 聚合指标
  - Metrics : 调用次数、错误率、P50/P99 延迟

生产对应: OpenTelemetry SDK → Jaeger / Tempo / Zipkin 后端
本 demo 用内存实现，概念完全一致。
"""
import time
from collections import defaultdict
from dataclasses import dataclass, field
from typing import Optional

from core.runtime import AgentContext


@dataclass
class Span:
    trace_id:   str
    span_id:    str
    parent_id:  Optional[str]
    agent_name: str
    start_ms:   float         = field(default_factory=lambda: time.time() * 1000)
    end_ms:     Optional[float] = None
    status:     str           = "running"  # "ok" | "error"

    @property
    def duration_ms(self) -> float:
        end = self.end_ms or time.time() * 1000
        return end - self.start_ms


class Tracer:
    """
    分布式追踪器。
    print_trace()   — 打印单次请求的 span 树 (展示 multi-agent 调用链)
    print_metrics() — 打印所有 agent 的聚合指标
    """

    def __init__(self):
        self._spans:   list[Span] = []
        self._metrics: dict       = defaultdict(lambda: {"calls": 0, "errors": 0, "latencies": []})

    # ── Span 生命周期 ────────────────────────────────────────────

    def start_span(self, context: AgentContext, agent_name: str) -> Span:
        span = Span(
            trace_id=context.trace_id,
            span_id=context.span_id,
            parent_id=context.parent_span_id,
            agent_name=agent_name,
        )
        self._spans.append(span)
        return span

    def end_span(self, context: AgentContext, status: str = "ok") -> None:
        for span in reversed(self._spans):  # 最近的先找到
            if span.span_id == context.span_id:
                span.end_ms = time.time() * 1000
                span.status = status
                m = self._metrics[span.agent_name]
                m["calls"] += 1
                m["latencies"].append(span.duration_ms)
                if status == "error":
                    m["errors"] += 1
                break

    # ── 可视化 ───────────────────────────────────────────────────

    def print_trace(self, trace_id: str) -> None:
        spans = [s for s in self._spans if s.trace_id == trace_id]
        if not spans:
            return

        print(f"\n  {'─'*48}")
        print(f"  Trace Tree  [{trace_id}]")
        print(f"  {'─'*48}")

        by_id = {s.span_id: s for s in spans}

        def _render(span: Span, prefix: str = "", is_last: bool = True) -> None:
            icon      = "✓" if span.status == "ok" else "✗"
            connector = "└── " if is_last else "├── "
            dur       = f"{span.duration_ms:>5.0f}ms"
            print(f"  {prefix}{connector}{span.agent_name:<20} {dur}  {icon}")
            children     = [s for s in spans if s.parent_id == span.span_id]
            child_prefix = prefix + ("    " if is_last else "│   ")
            for i, child in enumerate(children):
                _render(child, child_prefix, i == len(children) - 1)

        roots = [s for s in spans if s.parent_id is None]
        for i, root in enumerate(roots):
            _render(root, "", i == len(roots) - 1)

    def print_metrics(self) -> None:
        def percentile(lst: list[float], p: int) -> float:
            if not lst:
                return 0.0
            s = sorted(lst)
            idx = max(0, int(len(s) * p / 100) - 1)
            return s[idx]

        print(f"\n  {'─'*56}")
        print(f"  Metrics  (cumulative)")
        print(f"  {'─'*56}")
        print(f"  {'Agent':<22} {'Calls':>5} {'Err':>4} {'P50':>8} {'P99':>8}")
        print(f"  {'─'*22} {'─'*5} {'─'*4} {'─'*8} {'─'*8}")
        for name, m in self._metrics.items():
            lats = m["latencies"]
            p50  = percentile(lats, 50)
            p99  = percentile(lats, 99)
            print(f"  {name:<22} {m['calls']:>5} {m['errors']:>4} {p50:>6.0f}ms {p99:>6.0f}ms")
