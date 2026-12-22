from __future__ import annotations

import hashlib
import math
import re
from abc import ABC, abstractmethod


class Embedder(ABC):
    dim: int

    @abstractmethod
    def embed(self, text: str) -> list[float]:
        raise NotImplementedError


class HashingEmbedder(Embedder):
    """Offline deterministic embedder for tests/dev (1024-dim, BGE-M3 compatible dimension)."""

    def __init__(self, dim: int = 1024):
        self.dim = dim

    def embed(self, text: str) -> list[float]:
        vec = [0.0] * self.dim
        normalized = re.sub(r"\s+", "", (text or "").lower())
        tokens: list[str] = []
        tokens.extend(re.findall(r"[a-z0-9]+", normalized))
        chinese = re.findall(r"[\u4e00-\u9fff]", normalized)
        tokens.extend(chinese)
        for i in range(len(chinese) - 1):
            tokens.append(chinese[i] + chinese[i + 1])
        for token in tokens:
            digest = hashlib.md5(token.encode("utf-8")).hexdigest()
            h = int(digest, 16)
            idx = h % self.dim
            sign = 1.0 if ((h >> 8) & 1) else -1.0
            vec[idx] += sign
        norm = math.sqrt(sum(v * v for v in vec))
        if norm == 0:
            return vec
        return [v / norm for v in vec]


class BGEM3Embedder(Embedder):
    """Optional BGE-M3 embedder (1024 dims). Requires sentence-transformers."""

    def __init__(self, model_name: str = "BAAI/bge-m3"):
        try:
            from sentence_transformers import SentenceTransformer
        except ImportError as exc:
            raise RuntimeError("sentence-transformers is not installed; install it or use embedding_provider=hash") from exc
        self.model = SentenceTransformer(model_name)
        self.dim = 1024

    def embed(self, text: str) -> list[float]:
        vector = self.model.encode(text, normalize_embeddings=True)
        return [float(x) for x in vector]


def cosine(a: list[float], b: list[float]) -> float:
    if not a or not b or len(a) != len(b):
        return 0.0
    dot = sum(x * y for x, y in zip(a, b))
    norm_a = math.sqrt(sum(x * x for x in a))
    norm_b = math.sqrt(sum(y * y for y in b))
    if norm_a == 0 or norm_b == 0:
        return 0.0
    return dot / (norm_a * norm_b)
