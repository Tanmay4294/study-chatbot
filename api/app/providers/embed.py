import hashlib
from typing import Protocol
import numpy as np

class Embedder(Protocol):
    dim: int
    name: str
    def embed(self, texts: list[str]) -> list[list[float]]: ...

class FakeEmbedder:
    name, dim = "fake", 384

    def embed(self, texts):
        vectors = []
        for text in texts:
            vector = np.zeros(self.dim)
            for word in text.lower().split():
                index = int.from_bytes(hashlib.sha256(word.encode()).digest()[:4], "big")
                vector[index % self.dim] += 1
            vectors.append((vector / (np.linalg.norm(vector) or 1)).tolist())
        return vectors

class STEmbedder:
    def __init__(self, name, dim):
        from sentence_transformers import SentenceTransformer
        self.name, self.dim = name, dim
        self.model = SentenceTransformer(name)

    def embed(self, texts):
        return self.model.encode(texts, normalize_embeddings=True).tolist()
