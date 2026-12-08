"""Union-find with cannot-link constraints, used for reversible identity merges."""

from __future__ import annotations

from typing import Iterable


class UnionFind:
    def __init__(self) -> None:
        self._parent: dict[str, str] = {}

    def find(self, x: str) -> str:
        self._parent.setdefault(x, x)
        root = x
        while self._parent[root] != root:
            root = self._parent[root]
        while self._parent[x] != root:  # path compression
            self._parent[x], x = root, self._parent[x]
        return root

    def members(self, x: str) -> set[str]:
        root = self.find(x)
        return {y for y in list(self._parent) if self.find(y) == root}

    def union(self, a: str, b: str) -> None:
        ra, rb = self.find(a), self.find(b)
        if ra != rb:
            self._parent[max(ra, rb)] = min(ra, rb)

    def union_if_allowed(self, a: str, b: str, cannot_link: Iterable[tuple[str, str]]) -> bool:
        """Join a and b unless that would put any cannot-link pair in one group."""
        group = self.members(a) | self.members(b)
        for x, y in cannot_link:
            if x in group and y in group:
                return False
        self.union(a, b)
        return True
