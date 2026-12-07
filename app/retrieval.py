"""Team-scoped retrieval: dense search -> cross-encoder rerank.

Every read path (search, get_section, list_sources) goes through `_visible`, so a
document outside the caller's team does not exist for that caller.
"""

import hashlib
import os
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from fastembed import TextEmbedding
from fastembed.rerank.cross_encoder import TextCrossEncoder

from app.ingest import Section, load_sections

EMBED_MODEL = os.getenv("EMBED_MODEL", "BAAI/bge-base-en-v1.5")
RERANK_MODEL = os.getenv("RERANK_MODEL", "Xenova/ms-marco-MiniLM-L-12-v2")
CANDIDATES = 30          # dense candidates passed to the reranker
REFERENCE_PENALTY = 2.0  # rerank-logit demotion for glossary/FAQ/appendix sections
RELEVANCE_THRESHOLD = 1.0  # below this a hit is treated as "nothing relevant" (tuned in eval)


def allowed_teams(team: str) -> set[str]:
    return {team, "all"}


@dataclass
class Hit:
    section: Section
    score: float


class KnowledgeBase:
    def __init__(self, data_dir: str, level: str = "subsection", cache_dir: str | None = None):
        self.sections = load_sections(data_dir, level)
        self.embedder = TextEmbedding(EMBED_MODEL, cache_dir=cache_dir)
        self.reranker = TextCrossEncoder(RERANK_MODEL, cache_dir=cache_dir)
        self.vectors = self._embed_passages([s.embed_text for s in self.sections], cache_dir)
        self.teams = np.array([s.team for s in self.sections])

    def _embed_passages(self, texts: list[str], cache_dir: str | None) -> np.ndarray:
        """Normalised passage vectors, cached on disk by a hash of model + texts."""
        key = hashlib.sha256("\n\0".join([EMBED_MODEL, *texts]).encode()).hexdigest()[:16]
        path = Path(cache_dir or ".") / f"vectors-{key}.npy"
        if path.exists():
            return np.load(path)
        vectors = np.array(list(self.embedder.passage_embed(texts, batch_size=16)))  # small batches keep RAM low
        vectors /= np.linalg.norm(vectors, axis=1, keepdims=True)
        path.parent.mkdir(parents=True, exist_ok=True)
        np.save(path, vectors)
        return vectors

    def _visible(self, team: str) -> np.ndarray:
        return np.isin(self.teams, list(allowed_teams(team)))

    def search(self, query: str, team: str, k: int = 5) -> list[Hit]:
        q = np.array(next(iter(self.embedder.query_embed([query]))))
        sims = self.vectors @ (q / np.linalg.norm(q))
        sims[~self._visible(team)] = -np.inf  # access filter applied before ranking
        idx = [i for i in np.argsort(-sims)[:CANDIDATES] if np.isfinite(sims[i])]
        if not idx:
            return []
        scores = self.reranker.rerank(query, [self.sections[i].embed_text for i in idx])
        hits = [
            Hit(self.sections[i], float(s) - (REFERENCE_PENALTY if self.sections[i].reference else 0.0))
            for i, s in zip(idx, scores)
        ]
        return sorted(hits, key=lambda h: h.score, reverse=True)[:k]

    def get_section(self, doc_id: str, section_id: str, team: str) -> Section | None:
        visible = allowed_teams(team)
        return next(
            (s for s in self.sections
             if s.team in visible and s.doc_id == doc_id and s.section_id == section_id),
            None,
        )

    def list_sources(self, team: str) -> list[dict]:
        visible = allowed_teams(team)
        docs: dict[str, dict] = {}
        for s in self.sections:
            if s.team in visible:
                doc = docs.setdefault(s.doc_id, {
                    "doc_id": s.doc_id, "title": s.title, "team": s.team,
                    "version": s.version, "date": s.date, "sections": [],
                })
                doc["sections"].append(s.section_id)
        return list(docs.values())
