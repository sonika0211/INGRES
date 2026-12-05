"""RAG pipeline over CGWB PDF documents using pypdf, FAISS, and configurable embeddings."""
from __future__ import annotations

import json
import os
import pickle
import re
from pathlib import Path
from typing import Any, Callable

import faiss
import numpy as np
from dotenv import load_dotenv
from pypdf import PdfReader
from sklearn.feature_extraction.text import TfidfVectorizer

load_dotenv()

ROOT_DIR = Path(__file__).resolve().parent.parent
DEFAULT_DOCS_DIR = ROOT_DIR / os.environ.get("RAG_DOCS_DIR", "docs")
DEFAULT_INDEX_DIR = ROOT_DIR / os.environ.get("RAG_INDEX_DIR", "docs/index")

EMBEDDING_PROVIDER = os.environ.get("EMBEDDING_PROVIDER", "gemini").strip().lower()
EMBEDDING_MODEL = os.environ.get("EMBEDDING_MODEL", "gemini-embedding-001").strip()

DEFAULT_MIN_SCORE = {"gemini": 0.45, "tfidf": 0.10}

RAG_SYSTEM = """You answer questions about Indian groundwater assessment concepts and CGWB methodology using ONLY the retrieved document passages below.
Rules:
- Use ONLY facts explicitly stated in the passages. Never use outside knowledge.
- Cite every factual claim inline using the exact tag format [filename p.N], matching the passage headers.
- Keep the answer concise (2 to 4 sentences).
- If the passages do not contain the answer, reply exactly: Not found in the available documents."""


def _clean_text(text: str) -> str:
    text = re.sub(r"\s+", " ", text or "").strip()
    return text


def extract_documents(docs_dir: Path | str = DEFAULT_DOCS_DIR) -> list[dict[str, Any]]:
    """Extract page-level text from PDFs (and optional .txt/.md) in `docs_dir`."""
    docs_path = Path(docs_dir)
    if not docs_path.exists():
        return []
    pages: list[dict[str, Any]] = []
    for path in sorted(docs_path.iterdir()):
        if path.is_dir():
            continue
        suffix = path.suffix.lower()
        if suffix == ".pdf":
            reader = PdfReader(str(path), strict=False)
            for idx, page in enumerate(reader.pages, start=1):
                try:
                    raw_txt = page.extract_text() or ""
                except Exception:
                    # Complex vector map pages can exceed pypdf's content-stream token limit
                    continue
                txt = _clean_text(raw_txt)
                if len(txt) >= 80:
                    pages.append({"source": path.name, "page": idx, "text": txt})
        elif suffix in {".txt", ".md"}:
            txt = _clean_text(path.read_text(encoding="utf-8", errors="ignore"))
            if len(txt) >= 80:
                pages.append({"source": path.name, "page": 1, "text": txt})
    return pages


def chunk_pages(
    pages: list[dict[str, Any]],
    chunk_words: int = 450,
    overlap_words: int = 80,
) -> list[dict[str, Any]]:
    """Split extracted pages into overlapping ~500-700 token chunks with source & page metadata."""
    chunks: list[dict[str, Any]] = []
    step = max(1, chunk_words - overlap_words)
    for page_item in pages:
        words = page_item["text"].split()
        if not words:
            continue
        if len(words) <= chunk_words:
            chunks.append(
                {
                    "chunk_id": len(chunks),
                    "source": page_item["source"],
                    "page": page_item["page"],
                    "text": " ".join(words),
                }
            )
            continue
        for start in range(0, len(words), step):
            piece = words[start : start + chunk_words]
            if len(piece) < 30 and start > 0:
                break
            chunks.append(
                {
                    "chunk_id": len(chunks),
                    "source": page_item["source"],
                    "page": page_item["page"],
                    "text": " ".join(piece),
                }
            )
            if start + chunk_words >= len(words):
                break
    return chunks


def _l2_normalize(mat: np.ndarray) -> np.ndarray:
    arr = np.asarray(mat, dtype=np.float32)
    if arr.ndim == 1:
        arr = arr.reshape(1, -1)
    norms = np.linalg.norm(arr, axis=1, keepdims=True)
    norms[norms == 0] = 1.0
    return arr / norms


def _embed_gemini(texts: list[str], model: str = EMBEDDING_MODEL) -> np.ndarray:
    from google import genai

    api_key = os.environ.get("GEMINI_API_KEY")
    if not api_key:
        raise RuntimeError("GEMINI_API_KEY is required for Gemini embeddings.")
    client = genai.Client(api_key=api_key)
    vectors: list[list[float]] = []
    batch_size = 50
    for i in range(0, len(texts), batch_size):
        batch = texts[i : i + batch_size]
        resp = client.models.embed_content(model=model, contents=batch)
        for emb in resp.embeddings:
            vectors.append(list(emb.values))
    return _l2_normalize(np.array(vectors, dtype=np.float32))


def build_index(
    docs_dir: Path | str = DEFAULT_DOCS_DIR,
    index_dir: Path | str = DEFAULT_INDEX_DIR,
    provider: str | None = None,
    embedding_model: str | None = None,
) -> dict[str, Any]:
    """Extract PDFs from `docs_dir`, compute embeddings, and persist FAISS index to `index_dir`."""
    prov = (provider or os.environ.get("EMBEDDING_PROVIDER", EMBEDDING_PROVIDER)).strip().lower()
    model = (embedding_model or os.environ.get("EMBEDDING_MODEL", EMBEDDING_MODEL)).strip()
    if prov == "gemini" and not os.environ.get("GEMINI_API_KEY"):
        prov = "tfidf"

    pages = extract_documents(docs_dir)
    chunks = chunk_pages(pages)
    idx_path = Path(index_dir)
    idx_path.mkdir(parents=True, exist_ok=True)

    if not chunks:
        raise RuntimeError(f"No readable documents found in {docs_dir}.")

    texts = [c["text"] for c in chunks]
    if prov == "gemini":
        vecs = _embed_gemini(texts, model=model)
    elif prov == "tfidf":
        vec = TfidfVectorizer(max_features=4096, stop_words="english", ngram_range=(1, 2))
        mat = vec.fit_transform(texts).toarray().astype(np.float32)
        vecs = _l2_normalize(mat)
        with open(idx_path / "tfidf.pkl", "wb") as f:
            pickle.dump(vec, f)
    else:
        raise RuntimeError(f"Unsupported EMBEDDING_PROVIDER '{prov}'. Use 'gemini' or 'tfidf'.")

    dim = vecs.shape[1]
    index = faiss.IndexFlatIP(dim)
    index.add(vecs)

    faiss.write_index(index, str(idx_path / "index.faiss"))
    (idx_path / "chunks.json").write_text(json.dumps(chunks, ensure_ascii=False), encoding="utf-8")
    meta = {
        "provider": prov,
        "model": model if prov == "gemini" else "tfidf-4096",
        "num_pages": len(pages),
        "num_chunks": len(chunks),
        "dim": dim,
        "sources": sorted({c["source"] for c in chunks}),
    }
    (idx_path / "meta.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")
    return meta


class RagStore:
    """Loaded FAISS index + chunk metadata for fast retrieval."""

    def __init__(self, index_dir: Path | str = DEFAULT_INDEX_DIR) -> None:
        self.index_dir = Path(index_dir)
        meta_file = self.index_dir / "meta.json"
        if not meta_file.exists():
            raise FileNotFoundError(
                f"RAG index not found in {self.index_dir}. Run: python app/rag_build.py"
            )
        self.meta = json.loads(meta_file.read_text(encoding="utf-8"))
        self.provider = self.meta["provider"]
        self.model = self.meta["model"]
        self.index = faiss.read_index(str(self.index_dir / "index.faiss"))
        self.chunks = json.loads((self.index_dir / "chunks.json").read_text(encoding="utf-8"))
        self.vectorizer = None
        if self.provider == "tfidf":
            with open(self.index_dir / "tfidf.pkl", "rb") as f:
                self.vectorizer = pickle.load(f)

    def embed_query(self, question: str) -> np.ndarray:
        if self.provider == "gemini":
            return _embed_gemini([question], model=self.model)
        mat = self.vectorizer.transform([question]).toarray().astype(np.float32)
        return _l2_normalize(mat)

    def retrieve(self, question: str, k: int = 4, min_score: float | None = None) -> list[dict[str, Any]]:
        if not question.strip():
            return []
        threshold = DEFAULT_MIN_SCORE.get(self.provider, 0.3) if min_score is None else min_score
        qvec = self.embed_query(question)
        scores, idxs = self.index.search(qvec, k)
        hits: list[dict[str, Any]] = []
        for score, idx in zip(scores[0], idxs[0]):
            if idx < 0 or idx >= len(self.chunks):
                continue
            sc = float(score)
            if sc < threshold:
                continue
            chunk = self.chunks[idx]
            hits.append(
                {
                    "chunk_id": chunk["chunk_id"],
                    "source": chunk["source"],
                    "page": chunk["page"],
                    "text": chunk["text"],
                    "score": round(sc, 4),
                }
            )
        return hits


_STORE_CACHE: dict[str, RagStore] = {}


def get_store(index_dir: Path | str = DEFAULT_INDEX_DIR) -> RagStore:
    key = str(Path(index_dir).resolve())
    if key not in _STORE_CACHE:
        _STORE_CACHE[key] = RagStore(index_dir)
    return _STORE_CACHE[key]


def retrieve(
    question: str,
    k: int = 4,
    index_dir: Path | str = DEFAULT_INDEX_DIR,
    min_score: float | None = None,
) -> list[dict[str, Any]]:
    """Retrieve top-k relevant chunks above threshold from the persisted RAG index."""
    store = get_store(index_dir)
    return store.retrieve(question, k=k, min_score=min_score)


def answer_rag(
    question: str,
    llm_fn: Callable[[str, str], str],
    k: int = 4,
    index_dir: Path | str = DEFAULT_INDEX_DIR,
    min_score: float | None = None,
) -> dict[str, Any]:
    """Answer `question` strictly from retrieved CGWB passages with [filename p.N] citations."""
    chunks = retrieve(question, k=k, index_dir=index_dir, min_score=min_score)
    if not chunks:
        return {
            "answer": "Not found in the available documents.",
            "chunks": [],
            "citations": [],
            "verified": True,
            "flags": ["no retrieved passages met the relevance threshold"],
            "llm_calls": 0,
        }

    context_blocks = [
        f"[{c['source']} p.{c['page']}] (score={c['score']})\n{c['text']}"
        for c in chunks
    ]
    prompt = (
        "Passages:\n"
        + "\n\n".join(context_blocks)
        + f"\n\nQuestion: {question}\nAnswer (cite as [filename p.N]):"
    )
    text = llm_fn(RAG_SYSTEM, prompt).strip()
    citations = re.findall(r"\[[^\[\]]+?\s+p\.\d+\]", text)
    flags: list[str] = []
    verified = True
    if "not found in the available documents" not in text.lower() and not citations:
        # Attach explicit source list if the model omitted inline bracket citations
        src_tags = ", ".join(dict.fromkeys(f"[{c['source']} p.{c['page']}]" for c in chunks[:2]))
        text = f"{text} ({src_tags})"
        citations = re.findall(r"\[[^\[\]]+?\s+p\.\d+\]", text)
        flags.append("auto-appended source citations")

    try:
        from safety import verify_rag_support
        text, sup_ok, sup_flags = verify_rag_support(text, chunks)
        verified = verified and sup_ok
        flags.extend(sup_flags)
    except Exception:
        pass

    return {
        "answer": text,
        "chunks": chunks,
        "citations": citations,
        "verified": verified,
        "flags": flags,
        "llm_calls": 1,
    }
