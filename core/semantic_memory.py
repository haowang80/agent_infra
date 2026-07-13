"""
Semantic Memory — 基于向量相似度的语义记忆

核心概念:
  - EmbeddingProvider : 把文本转成向量的抽象接口
  - SemanticMemoryStore : 存储记忆 + 向量，按语义相似度检索

设计思路:
  生产环境会接入 OpenAI / HuggingFace / 自研 Embedding 模型。
  本 Demo 为了零依赖，实现了一个 MockEmbeddingProvider：
    - 用确定性哈希把 token 映射成固定维度向量
    - 对句子中所有 token 的向量取平均，得到句子向量
    - 语义效果当然不如真实模型，但完整展示了语义记忆的架构和流程。

替换真实模型时，只需实现一个 EmbeddingProvider 子类并传入即可。
"""
import math
import re
from abc import ABC, abstractmethod
from typing import Optional

from core.memory import MemoryItem, MemoryScope, MemoryStore


class EmbeddingProvider(ABC):
    """文本嵌入模型抽象"""

    @abstractmethod
    async def embed(self, text: str) -> list[float]:
        """把文本转成稠密向量"""
        ...


class MockEmbeddingProvider(EmbeddingProvider):
    """
    零依赖的 Demo 嵌入模型。

    实现方式:
      1. 把文本拆成 token（中文单字/英文单词）
      2. 每个 token 用 hash 生成一个固定维度向量
      3. 对句子所有 token 的向量取平均

    结果是确定性的：相同文本总是得到相同向量。
    不同文本之间的余弦相似度可以粗略反映“有多少共同 token”。
    """

    def __init__(self, dim: int = 64):
        self.dim = dim

    @staticmethod
    def _tokenize(text: str) -> list[str]:
        """简单分词：保留中文字符，提取英文单词"""
        # 中文按单字切分
        tokens = []
        for ch in text:
            if "\u4e00" <= ch <= "\u9fff":
                tokens.append(ch)
        # 英文按单词切分
        tokens.extend(re.findall(r"[a-zA-Z0-9]+", text))
        return tokens

    def _vector_for_token(self, token: str) -> list[float]:
        """用 token 的 hash 生成固定维度向量"""
        # 用 hash 作为随机种子，生成 [-1, 1] 之间的小数
        h = hash(token) & 0xFFFFFFFF
        vec = []
        for i in range(self.dim):
            # 线性同余生成伪随机数，再归一化到 [-1, 1]
            h = (h * 1103515245 + 12345) & 0xFFFFFFFF
            vec.append((h / 0xFFFFFFFF) * 2 - 1)
        return vec

    async def embed(self, text: str) -> list[float]:
        tokens = self._tokenize(text)
        if not tokens:
            return [0.0] * self.dim

        # 对所有 token 向量取平均
        vec_sum = [0.0] * self.dim
        for token in tokens:
            tv = self._vector_for_token(token)
            for i in range(self.dim):
                vec_sum[i] += tv[i]

        return [v / len(tokens) for v in vec_sum]


def cosine_similarity(a: list[float], b: list[float]) -> float:
    """计算两个向量的余弦相似度"""
    if len(a) != len(b) or len(a) == 0:
        return 0.0

    dot = sum(x * y for x, y in zip(a, b))
    norm_a = math.sqrt(sum(x * x for x in a))
    norm_b = math.sqrt(sum(x * x for x in b))

    if norm_a == 0 or norm_b == 0:
        return 0.0

    return dot / (norm_a * norm_b)


class SemanticMemoryStore(MemoryStore):
    """
    语义记忆存储。

    在普通记忆存储基础上，为每条记忆生成向量嵌入。
    recall() 时把 query 也转成向量，按余弦相似度返回最相关的 top_k 条。

    当前实现把所有向量存在内存中；生产环境应使用向量数据库（如 Chroma / Milvus / pgvector）。
    """

    def __init__(
        self,
        embedding_provider: Optional[EmbeddingProvider] = None,
        similarity_threshold: float = 0.0,
    ):
        self._provider = embedding_provider or MockEmbeddingProvider()
        self._threshold = similarity_threshold
        self._data: dict[tuple[str, str, str], MemoryItem] = {}
        self._vectors: dict[tuple[str, str, str], list[float]] = {}

    async def save(
        self,
        key: str,
        value: str,
        scope: str = MemoryScope.SESSION,
        scope_id: str = "",
    ) -> None:
        item = MemoryItem(key=key, value=value, scope=scope, scope_id=scope_id)
        k = (scope, scope_id, key)
        self._data[k] = item
        self._vectors[k] = await self._provider.embed(f"{key} {value}")

    async def recall(
        self,
        query: str,
        scope: str = MemoryScope.SESSION,
        scope_id: str = "",
        top_k: int = 5,
    ) -> list[MemoryItem]:
        query_vec = await self._provider.embed(query)

        scored = []
        for k, item in self._data.items():
            if item.scope != scope or item.scope_id != scope_id:
                continue
            vec = self._vectors.get(k)
            if vec is None:
                continue
            sim = cosine_similarity(query_vec, vec)
            if sim >= self._threshold:
                scored.append((sim, item))

        scored.sort(key=lambda x: x[0], reverse=True)
        return [item for _, item in scored[:top_k]]

    async def get(
        self,
        key: str,
        scope: str = MemoryScope.SESSION,
        scope_id: str = "",
    ) -> Optional[str]:
        item = self._data.get((scope, scope_id, key))
        return item.value if item else None

    async def delete(
        self,
        key: str,
        scope: str = MemoryScope.SESSION,
        scope_id: str = "",
    ) -> bool:
        k = (scope, scope_id, key)
        if k in self._data:
            del self._data[k]
            del self._vectors[k]
            return True
        return False
