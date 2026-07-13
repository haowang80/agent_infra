"""
FAQ Tools — 知识库检索工具

模拟一个基于关键词匹配的客服知识库。
生产环境可替换为向量检索（RAG）或 Elasticsearch。
"""
import asyncio
from core.tools import ToolResult


# 模拟知识库：关键词 -> 答案
_KNOWLEDGE_BASE = {
    "退货": "退货政策：购买后 7 天内可无理由退货，15 天内质量问题可换货，运费由我方承担。",
    "退款": "退款将在 1-3 个工作日内原路返回。紧急退款可联系客服加急处理。",
    "支付": "支持微信支付、支付宝、银行卡、花呗分期，大额订单可申请企业对公付款。",
    "发票": "支持增值税普通发票和专用发票，下单时勾选开票选项，3 个工作日内开具。",
    "运费": "全场满 99 元包邮，不满 99 元收取 6 元运费。",
    "会员": "注册会员可享受积分抵扣、生日礼券、专属客服等权益。",
}


async def search_knowledge_base(query: str, top_k: int = 2) -> ToolResult:
    """
    根据 query 在知识库中做关键词匹配，返回最相关的 top_k 条结果。
    """
    await asyncio.sleep(0.06)

    # 简单关键词匹配：query 中包含知识库 key 即算命中
    hits = []
    for key, answer in _KNOWLEDGE_BASE.items():
        if key in query:
            hits.append({"keyword": key, "answer": answer})

    if not hits:
        return ToolResult(
            content="未在知识库中找到完全匹配的答案。建议联系人工客服。",
            success=True,
            data={"hits": [], "query": query},
        )

    hits = hits[:top_k]
    lines = [f"[{h['keyword']}] {h['answer']}" for h in hits]

    return ToolResult(
        content="从知识库找到以下相关内容：\n" + "\n".join(lines),
        success=True,
        data={"hits": hits, "query": query},
    )
