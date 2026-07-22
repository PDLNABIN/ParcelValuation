from __future__ import annotations

from typing import Any


class JinaEmbedder:
    def __init__(self, model_name: str = "jangedoo/all-MiniLM-L6-v3-nepali", truncate_dim: int | None = None):
        from sentence_transformers import SentenceTransformer  # deferred import

        self.model = SentenceTransformer(model_name, trust_remote_code=True)
        self.truncate_dim = truncate_dim

    def embed_passages(self, texts: list[str]) -> list[list[float]]:
        kwargs = {"normalize_embeddings": True, "batch_size": 4}
        if self.truncate_dim is not None:
            kwargs["truncate_dim"] = self.truncate_dim
            
        vecs = self.model.encode(texts, **kwargs)
        return vecs.tolist()

    def embed_query(self, text: str) -> list[float]:
        kwargs = {"normalize_embeddings": True, "batch_size": 1}
        if self.truncate_dim is not None:
            kwargs["truncate_dim"] = self.truncate_dim
            
        vec = self.model.encode([text], **kwargs)
        return vec[0].tolist()


def get_collection(chroma_path: str = "./chroma_db", collection_name: str = "valuation_docs_raw"):
    import chromadb

    client = chromadb.PersistentClient(path=chroma_path)
    return client.get_or_create_collection(
        name=collection_name,
        metadata={"hnsw:space": "cosine"},
    )


def index_chunks(chunks: list[dict[str, Any]], embedder: JinaEmbedder, batch_size: int = 32, chroma_path: str = "./chroma_db", collection_name: str = "valuation_docs_raw") -> None:
    collection = get_collection(chroma_path, collection_name)

    for start in range(0, len(chunks), batch_size):
        batch = chunks[start : start + batch_size]
        texts = [c["full_text"] for c in batch]
        embeddings = embedder.embed_passages(texts)
        collection.upsert(
            ids=[c["chunk_id"] for c in batch],
            embeddings=embeddings,
            documents=texts,
            metadatas=[
                {"source_file": c["source_file"], "heading": c["heading"], "chunk_index": c["chunk_index"]}
                for c in batch
            ],
        )
    print(f"Indexed {len(chunks):,} raw markdown chunks into Chroma collection '{collection_name}' at {chroma_path}")
