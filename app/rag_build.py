"""CLI script to build/rebuild the FAISS RAG index from PDFs in docs/."""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

APP_DIR = Path(__file__).resolve().parent
if str(APP_DIR) not in sys.path:
    sys.path.insert(0, str(APP_DIR))

from rag import DEFAULT_DOCS_DIR, DEFAULT_INDEX_DIR, build_index  # noqa: E402


def main() -> None:
    parser = argparse.ArgumentParser(description="Build FAISS RAG index for CGWB documents.")
    parser.add_argument("--docs", default=str(DEFAULT_DOCS_DIR), help="Directory containing CGWB PDFs")
    parser.add_argument("--index", default=str(DEFAULT_INDEX_DIR), help="Output FAISS index directory")
    parser.add_argument("--provider", default=None, help="Override EMBEDDING_PROVIDER (gemini | tfidf)")
    args = parser.parse_args()

    meta = build_index(docs_dir=args.docs, index_dir=args.index, provider=args.provider)
    print(f"Built RAG index in {args.index}:")
    print(f"  provider={meta['provider']} model={meta['model']} dim={meta['dim']}")
    print(f"  pages={meta['num_pages']} chunks={meta['num_chunks']} sources={meta['sources']}")


if __name__ == "__main__":
    main()
