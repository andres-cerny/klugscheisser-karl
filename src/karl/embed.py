"""Embeddings. The demo uses a hashed bag of words: deterministic, no key, no download. The private project uses a
hosted multilingual model behind the same two methods."""

from __future__ import annotations

import hashlib
import math
from itertools import pairwise
from typing import Protocol

from karl.models import EMBEDDING_DIM
from karl.names import normalize


class Embedder(Protocol):
    model: str

    def embed(self, text: str) -> list[float]: ...


class HashEmbedder:
    model = f"hash-{EMBEDDING_DIM}"

    def embed(self, text: str) -> list[float]:
        v = [0.0] * EMBEDDING_DIM
        tokens = normalize(text).split()
        for tok in tokens + [a + b for a, b in pairwise(tokens)]:
            h = int(hashlib.sha256(tok.encode()).hexdigest(), 16)
            v[h % EMBEDDING_DIM] += 1.0 if (h >> 12) % 2 else -1.0
        norm = math.sqrt(sum(x * x for x in v)) or 1.0
        return [x / norm for x in v]
