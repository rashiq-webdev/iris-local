"""Offline retrieval over memories: BM25 in pure Python, with recency and importance weighting (Intelligence 2.0, M5).

No model, no network, standard library only. Tamil, Tanglish (Tamil written in Latin letters) and English work by exact
term overlap: the tokenizer keeps Tamil letters AND their vowel signs together (Python's \\w drops the signs, which
cuts Tamil words into pieces), folds case, and normalises to NFC. An optional `embed_fn(list_of_texts) -> list of
vectors` can be supplied by the caller (for example a local Ollama embedding model); the default is none, and a failing
hook falls back to lexical scores, never to an error.

Scoring: relevance = BM25 normalised to 0..1 (blended with cosine similarity when embeddings are given). A document with
no relevance is never returned, so importance and recency can only re-rank relevant documents, never surface
irrelevant ones:  score = relevance * (1 + IMPORTANCE_WEIGHT * importance + RECENCY_WEIGHT * recency).
"""
from dataclasses import dataclass, field
from datetime import datetime, timezone
import math
import re
import unicodedata

K1, B = 1.5, 0.75
IMPORTANCE_WEIGHT = 0.5      # importance 0..1 can lift a relevant document by up to 50 %
RECENCY_WEIGHT = 0.3         # a brand-new document by up to 30 %; the lift halves every HALF_LIFE_DAYS
HALF_LIFE_DAYS = 30.0
# Latin/digits/underscore words, or a run of Tamil letters with their vowel signs (U+0B80..U+0BFF), joiners dropped.
TOKEN = re.compile(r"[0-9A-Za-z_\u00C0-\u024F]+|[\u0B80-\u0BFF]+")
JOINERS = dict.fromkeys(map(ord, "\u200b\u200c\u200d\u2060\ufeff"))
STOPWORDS = frozenset(
    "a an and are as at be but by do does for from had has have how i if in is it its me my of on or our so than that "
    "the their them then there these they this to us was we were what when where which who why will with you your "
    "am can could did should would".split())


def tokenize(text):
    """Lower-case terms of a text, stop words removed; the same function indexes documents and queries."""
    text = unicodedata.normalize("NFC", str(text or "")).translate(JOINERS).casefold()
    return [term for term in TOKEN.findall(text) if term not in STOPWORDS and (len(term) > 1 or term.isdigit() or not term.isascii())]


@dataclass
class Document:
    id: object
    text: str
    created: object = None     # ISO time string, datetime or epoch seconds; None = unknown (no recency lift)
    importance: float = 0.5    # 0..1
    meta: dict = field(default_factory=dict)


def _epoch(value):
    if value is None or value == "":
        return None
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, datetime):
        moment = value
    else:
        try:
            moment = datetime.fromisoformat(str(value))
        except ValueError:
            return None
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return moment.timestamp()


class BM25Index:
    def __init__(self, documents, tokenizer=tokenize):
        self.documents = list(documents)
        self.tokenizer = tokenizer
        self.terms = [self.tokenizer(document.text) for document in self.documents]
        self.lengths = [len(terms) for terms in self.terms]
        self.average = (sum(self.lengths) / len(self.lengths)) if self.lengths else 0.0
        self.frequency = {}
        for terms in self.terms:
            for term in set(terms):
                self.frequency[term] = self.frequency.get(term, 0) + 1

    def scores(self, query):
        """Raw BM25 score per document (same order). Always >= 0: the IDF form never goes negative."""
        wanted = list(dict.fromkeys(self.tokenizer(query)))
        total = len(self.documents)
        result = [0.0] * total
        for term in wanted:
            documents_with = self.frequency.get(term, 0)
            if not documents_with:
                continue
            idf = math.log(1.0 + (total - documents_with + 0.5) / (documents_with + 0.5))
            for index, terms in enumerate(self.terms):
                count = terms.count(term)
                if count:
                    norm = 1.0 - B + B * (self.lengths[index] / (self.average or 1.0))
                    result[index] += idf * (count * (K1 + 1.0)) / (count + K1 * norm)
        return result


def _cosine(left, right):
    dot = sum(a * b for a, b in zip(left, right))
    norm = math.sqrt(sum(a * a for a in left)) * math.sqrt(sum(b * b for b in right))
    return dot / norm if norm else 0.0


def recency(created, now, half_life_days=HALF_LIFE_DAYS):
    """1.0 for now (or a time slightly in the future: clock skew), 0.5 one half-life ago, towards 0; 0.0 when unknown."""
    moment, current = _epoch(created), _epoch(now)
    if moment is None or current is None or moment > current:
        return 1.0 if moment is not None and current is not None else 0.0
    return 0.5 ** (((current - moment) / 86400.0) / half_life_days)


def retrieve(query, documents, *, limit=5, now=None, embed_fn=None, min_relevance=0.0, tokenizer=tokenize):
    """The documents relevant to `query`, best first: [(Document, score)]. Deterministic (ties: newer, then input order)."""
    documents = list(documents)
    if not documents or not str(query or "").strip() or limit < 1:
        return []
    now = _epoch(now) if now is not None else datetime.now(timezone.utc).timestamp()
    index = BM25Index(documents, tokenizer)
    raw = index.scores(query)
    top = max(raw) or 0.0
    relevance = [value / top if top else 0.0 for value in raw]
    if embed_fn is not None:
        try:
            vectors = embed_fn([str(query)] + [document.text for document in documents])
            if len(vectors) == len(documents) + 1:
                asked = vectors[0]
                relevance = [0.5 * lexical + 0.5 * max(0.0, _cosine(asked, vector))
                             for lexical, vector in zip(relevance, vectors[1:])]
        except Exception:  # noqa: BLE001 - a broken embedding hook only costs the semantic part
            pass
    ranked = []
    for position, (document, rel) in enumerate(zip(documents, relevance)):
        if rel <= min_relevance:
            continue
        importance = min(1.0, max(0.0, float(document.importance if document.importance is not None else 0.5)))
        lift = 1.0 + IMPORTANCE_WEIGHT * importance + RECENCY_WEIGHT * recency(document.created, now)
        ranked.append((rel * lift, _epoch(document.created) or 0.0, -position, document))
    ranked.sort(key=lambda item: (item[0], item[1], item[2]), reverse=True)
    return [(document, round(score, 6)) for score, _, _, document in ranked[:limit]]
