"""
Memory System — Agent 记忆能力

核心概念:
  - MemoryStore    : 记忆存储抽象接口
  - InMemoryMemory : 内存实现，适合单进程 Demo / 测试
  - FileMemory     : 文件持久化实现，进程重启后记忆不丢失
  - MemoryScope    : 记忆作用域（session / user / global）

设计思路:
  Agent 调用 memory.save() 存储事实，调用 memory.recall() 检索相关事实。
  存储时可指定 scope，实现：
    - session : 仅当前会话可见（短期记忆）
    - user    : 同一用户跨会话可见（长期记忆）
    - global  : 所有用户共享（全局知识/配置）

生产中可替换为 Redis / PostgreSQL / Vector DB，接口保持不变。
"""
import json
import os
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any, Optional


class MemoryScope:
    """记忆作用域常量"""
    SESSION = "session"
    USER    = "user"
    GLOBAL  = "global"


@dataclass
class MemoryItem:
    """单条记忆条目"""
    key:   str
    value: Any
    scope: str
    scope_id: str
    timestamp: float = field(default_factory=lambda: __import__("time").time())


class MemoryStore(ABC):
    """
    记忆存储抽象。

    核心接口:
      save(key, value, scope, scope_id)  — 保存记忆
      recall(query, scope, scope_id)     — 按关键词检索记忆
      get(key, scope, scope_id)          — 精确读取
      delete(key, scope, scope_id)       — 删除
    """

    @abstractmethod
    async def save(
        self,
        key: str,
        value: Any,
        scope: str = MemoryScope.SESSION,
        scope_id: str = "",
    ) -> None:
        ...

    @abstractmethod
    async def recall(
        self,
        query: str,
        scope: str = MemoryScope.SESSION,
        scope_id: str = "",
        top_k: int = 5,
    ) -> list[MemoryItem]:
        """
        简化版检索：返回 key 或 value 中包含 query 的记忆条目。
        生产环境可替换为向量相似度检索。
        """
        ...

    @abstractmethod
    async def get(
        self,
        key: str,
        scope: str = MemoryScope.SESSION,
        scope_id: str = "",
    ) -> Optional[Any]:
        ...

    @abstractmethod
    async def delete(
        self,
        key: str,
        scope: str = MemoryScope.SESSION,
        scope_id: str = "",
    ) -> bool:
        ...


class InMemoryMemoryStore(MemoryStore):
    """
    内存记忆存储。

    数据结构: dict[(scope, scope_id, key)] -> MemoryItem
    简单、快速，适合 Demo 和单测。
    """

    def __init__(self):
        self._data: dict[tuple[str, str, str], MemoryItem] = {}

    async def save(
        self,
        key: str,
        value: Any,
        scope: str = MemoryScope.SESSION,
        scope_id: str = "",
    ) -> None:
        self._data[(scope, scope_id, key)] = MemoryItem(
            key=key, value=value, scope=scope, scope_id=scope_id
        )

    async def recall(
        self,
        query: str,
        scope: str = MemoryScope.SESSION,
        scope_id: str = "",
        top_k: int = 5,
    ) -> list[MemoryItem]:
        query = query.lower()
        matches = []
        for item in self._data.values():
            if item.scope != scope or item.scope_id != scope_id:
                continue
            text = f"{item.key} {self._value_to_text(item.value)}".lower()
            if query in text:
                matches.append(item)
        matches.sort(key=lambda x: x.timestamp, reverse=True)
        return matches[:top_k]

    async def get(
        self,
        key: str,
        scope: str = MemoryScope.SESSION,
        scope_id: str = "",
    ) -> Optional[Any]:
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
            return True
        return False

    @staticmethod
    def _value_to_text(value: Any) -> str:
        if isinstance(value, str):
            return value
        try:
            return json.dumps(value, ensure_ascii=False)
        except Exception:
            return str(value)


class FileMemoryStore(MemoryStore):
    """
    文件持久化记忆存储。

    每条记忆以 JSON 行（JSONL）追加写入文件，进程重启后可重新加载。
    适合轻量级持久化场景。
    """

    def __init__(self, filepath: str = ".memory.jsonl"):
        self.filepath = filepath
        self._memory = InMemoryMemoryStore()
        self._load()

    def _load(self) -> None:
        if not os.path.exists(self.filepath):
            return
        with open(self.filepath, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    raw = json.loads(line)
                    item = MemoryItem(
                        key=raw["key"],
                        value=raw["value"],
                        scope=raw["scope"],
                        scope_id=raw["scope_id"],
                        timestamp=raw.get("timestamp", 0.0),
                    )
                    self._memory._data[(item.scope, item.scope_id, item.key)] = item
                except (json.JSONDecodeError, KeyError):
                    continue

    def _append(self, item: MemoryItem) -> None:
        with open(self.filepath, "a", encoding="utf-8") as f:
            f.write(json.dumps({
                "key": item.key,
                "value": item.value,
                "scope": item.scope,
                "scope_id": item.scope_id,
                "timestamp": item.timestamp,
            }, ensure_ascii=False) + "\n")

    async def save(
        self,
        key: str,
        value: Any,
        scope: str = MemoryScope.SESSION,
        scope_id: str = "",
    ) -> None:
        await self._memory.save(key, value, scope, scope_id)
        item = self._memory._data[(scope, scope_id, key)]
        self._append(item)

    async def recall(
        self,
        query: str,
        scope: str = MemoryScope.SESSION,
        scope_id: str = "",
        top_k: int = 5,
    ) -> list[MemoryItem]:
        return await self._memory.recall(query, scope, scope_id, top_k)

    async def get(
        self,
        key: str,
        scope: str = MemoryScope.SESSION,
        scope_id: str = "",
    ) -> Optional[Any]:
        return await self._memory.get(key, scope, scope_id)

    async def delete(
        self,
        key: str,
        scope: str = MemoryScope.SESSION,
        scope_id: str = "",
    ) -> bool:
        # 简单实现：从内存删除，不重新写文件
        return await self._memory.delete(key, scope, scope_id)
