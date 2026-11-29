"""Whole-line retake detection.

A retake is when the speaker abandons a sentence and says it again, often after
some chatter ("sorry, let me redo that") and sometimes many seconds later:

    "So today we're going to talk about the—  ugh.  So today we're going to
     talk about our new release."

Ported from the cut-video skill's full-line retake rule: sentences within a
time window that share an opener and mostly match are grouped as takes of the
same line, and the last take is the suggested keeper.

Every take in a group gets a `retake` Edit carrying the same `group_id`, so
the UI can offer "keep this take" per group. Earlier takes are enabled only if
RETAKE_DEFAULT_ENABLED is set; the last take is always created disabled.
Consumes only the internal Transcript schema, like every other detector.
"""
from __future__ import annotations

import re
import uuid
from bisect import bisect_left
from dataclasses import dataclass, field
from difflib import SequenceMatcher
from typing import Dict, List, Optional

from app.config import settings
from app.models.schemas import Edit, Transcript, Word
from app.services.filler_detection import normalize_word

_SENTENCE_END_RE = re.compile(r"[.?!…]+[\"')\]]*$")


@dataclass
class _Token:
    word: Word
    normalized: str


@dataclass
class Sentence:
    tokens: List[_Token] = field(default_factory=list)
    # Normalized words with fillers stripped — what similarity is computed on.
    content: List[str] = field(default_factory=list)

    @property
    def start(self) -> float:
        return self.tokens[0].word.start  # type: ignore[return-value]

    @property
    def end(self) -> float:
        return self.tokens[-1].word.end  # type: ignore[return-value]

    @property
    def text(self) -> str:
        return " ".join(t.word.text.strip() for t in self.tokens)


def _timed_tokens(transcript: Transcript) -> List[_Token]:
    out: List[_Token] = []
    for segment in transcript.segments:
        for word in segment.words:
            if word.start is None or word.end is None or not word.aligned:
                continue
            normalized = normalize_word(word.text)
            if normalized:
                out.append(_Token(word=word, normalized=normalized))
    return out


def split_sentences(
    tokens: List[_Token],
    filler_words: List[str],
    max_gap: float = settings.RETAKE_SENTENCE_GAP,
) -> List[Sentence]:
    """Split on sentence-ending punctuation or a silence longer than `max_gap`.

    Whisper segment boundaries are deliberately ignored: they often fall
    mid-sentence, which would split a take in two and hide the match.
    """
    fillers = {normalize_word(w) for w in filler_words}
    sentences: List[Sentence] = []
    current = Sentence()

    def flush() -> None:
        nonlocal current
        if current.tokens:
            sentences.append(current)
        current = Sentence()

    for token in tokens:
        if current.tokens and token.word.start - current.tokens[-1].word.end > max_gap:
            flush()
        current.tokens.append(token)
        if token.normalized not in fillers:
            current.content.append(token.normalized)
        if _SENTENCE_END_RE.search(token.word.text.strip()):
            flush()
    flush()
    return sentences


def take_similarity(a: Sentence, b: Sentence, against_shorter: bool = True) -> float:
    """Share of one sentence's words that appear, in order, in the other.

    Against the *shorter* sentence, an abandoned, truncated first take
    ("So today we're going to") still fully matches its complete retake.
    Against the *longer* one, the line has to be substantially re-said.
    """
    lengths = (len(a.content), len(b.content))
    base = min(lengths) if against_shorter else max(lengths)
    if base == 0:
        return 0.0
    matcher = SequenceMatcher(None, a.content, b.content, autojunk=False)
    matched = sum(block.size for block in matcher.get_matching_blocks())
    return matched / base


def _is_retake_pair(
    a: Sentence,
    b: Sentence,
    words_between: int,
    min_words: int,
    opener_words: int,
    min_similarity: float,
    near_words: int,
) -> bool:
    if min(len(a.content), len(b.content)) < max(min_words, opener_words):
        return False
    if a.content[:opener_words] != b.content[:opener_words]:
        return False
    return take_similarity(a, b, against_shorter=words_between <= near_words) >= min_similarity


def _find(parent: List[int], i: int) -> int:
    while parent[i] != i:
        parent[i] = parent[parent[i]]
        i = parent[i]
    return i


def detect_retakes(
    transcript: Transcript,
    window: float = settings.RETAKE_WINDOW,
    min_similarity: float = settings.RETAKE_SIMILARITY,
    min_words: int = settings.RETAKE_MIN_WORDS,
    opener_words: int = settings.RETAKE_OPENER_WORDS,
    sentence_gap: float = settings.RETAKE_SENTENCE_GAP,
    max_bridge_words: int = settings.RETAKE_MAX_BRIDGE_WORDS,
    near_words: int = settings.RETAKE_NEAR_WORDS,
    default_enabled: bool = settings.RETAKE_DEFAULT_ENABLED,
    filler_words: Optional[List[str]] = None,
) -> List[Edit]:
    tokens = _timed_tokens(transcript)
    sentences = split_sentences(
        tokens, filler_words if filler_words is not None else settings.FILLER_WORDS, sentence_gap
    )
    n = len(sentences)
    parent = list(range(n))
    token_starts = [t.word.start for t in tokens]

    for i in range(n):
        for j in range(i + 1, n):
            if sentences[j].start - sentences[i].start > window:
                break
            words_between = bisect_left(token_starts, sentences[j].start) - bisect_left(
                token_starts, sentences[i].end
            )
            if _is_retake_pair(
                sentences[i],
                sentences[j],
                words_between,
                min_words,
                opener_words,
                min_similarity,
                near_words,
            ):
                ri, rj = _find(parent, i), _find(parent, j)
                if ri != rj:
                    parent[rj] = ri

    groups: Dict[int, List[int]] = {}
    for i in range(n):
        groups.setdefault(_find(parent, i), []).append(i)

    edits: List[Edit] = []
    for members in groups.values():
        if len(members) < 2:
            continue
        members.sort(key=lambda k: sentences[k].start)
        group_id = f"retake_{uuid.uuid4().hex[:8]}"

        for pos, k in enumerate(members):
            take = sentences[k]
            is_last = pos == len(members) - 1
            end = take.end
            if not is_last:
                # Fold short chatter between this take and the next one
                # ("ugh, sorry") into this take's cut.
                next_start = sentences[members[pos + 1]].start
                lo = bisect_left(token_starts, take.end)
                hi = bisect_left(token_starts, next_start)
                bridge = tokens[lo:hi]
                if bridge and len(bridge) <= max_bridge_words:
                    end = max(end, bridge[-1].word.end)  # type: ignore[type-var]
            edits.append(
                Edit(
                    id=f"edit_{uuid.uuid4().hex[:8]}",
                    type="retake",
                    text=take.text,
                    start=float(take.start),
                    end=float(end),
                    enabled=default_enabled and not is_last,
                    group_id=group_id,
                )
            )

    edits.sort(key=lambda e: e.start)
    return edits
