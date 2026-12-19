"""Sentence chunking for Chatterbox generation.

One generation call caps at roughly 40 seconds of audio, so long narration
is split into sentence chunks, generated separately and joined. Rules
carried over from the Kaggle workflow, tightened 2026-12-19 for the
2,000-word reliability requirement: target max 220 chars, hard max 250 —
smaller chunks truncate less often and a failed chunk retries cheaply.
"""
from __future__ import annotations

import re

TARGET_MAX = 220
HARD_MAX = 250
MAX_WORDS_PER_GENERATION = 2000

# Sentence terminators: Latin, Bengali danda, Devanagari danda, CJK, ellipsis.
_SENTENCE_RE = re.compile(r"[^.!?…।॥。！？\n]+(?:[.!?…।॥。！？]+[\"'”’)]*)?")
_CLAUSE_RE = re.compile(r"[^,;:—–]+[,;:—–]?")


def split_sentences(text: str) -> list[str]:
    text = re.sub(r"\s+", " ", (text or "")).strip()
    if not text:
        return []
    return [s.strip() for s in _SENTENCE_RE.findall(text) if s.strip()]


def _split_long(sentence: str, hard_max: int) -> list[str]:
    """Split an over-long sentence at clause, then word, boundaries."""
    pieces: list[str] = []
    current = ""
    clauses = [c.strip() for c in _CLAUSE_RE.findall(sentence) if c.strip()]
    for clause in clauses or [sentence]:
        while len(clause) > hard_max:  # last resort: word-boundary cut
            cut = clause.rfind(" ", 0, hard_max)
            if cut <= 0:
                cut = hard_max
            pieces.append(clause[:cut].strip())
            clause = clause[cut:].strip()
        if not current:
            current = clause
        elif len(current) + 1 + len(clause) <= hard_max:
            current = f"{current} {clause}"
        else:
            pieces.append(current)
            current = clause
    if current:
        pieces.append(current)
    return [p for p in pieces if p]


def chunk_text(text: str, target_max: int = TARGET_MAX, hard_max: int = HARD_MAX) -> list[str]:
    """Pack sentences into chunks of at most ``hard_max`` characters.

    Short neighbouring sentences are merged up to ``target_max`` so the model
    gets enough context; no chunk ever exceeds ``hard_max``.
    """
    chunks: list[str] = []
    current = ""
    for sentence in split_sentences(text):
        for piece in _split_long(sentence, hard_max) if len(sentence) > hard_max else [sentence]:
            if not current:
                current = piece
            elif len(current) + 1 + len(piece) <= target_max:
                current = f"{current} {piece}"
            else:
                chunks.append(current)
                current = piece
    if current:
        chunks.append(current)
    return chunks


def estimate_seconds(text: str, chars_per_second: float = 13.0) -> float:
    """Rough narration-duration estimate (English ~13 chars/sec)."""
    return round(len((text or "").strip()) / chars_per_second, 1) if text.strip() else 0.0


def count_words(text: str) -> int:
    """Words in a script (whitespace-separated, any language)."""
    return len((text or "").split())
