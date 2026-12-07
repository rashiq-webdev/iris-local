"""Offline search over the Help Center knowledge base. Pure stdlib: no network, no model, no LLM.

Engine: an in-memory SQLite FTS5 index built from the KB at load time (fields weighted by bm25). If this Python's
SQLite has no FTS5, a small built-in scorer with the same field weights is used instead (``index.engine`` says which).
On top of either engine:
  - beginner phrases are normalised (stop words dropped, light stemming, phrase and word synonyms as lower-weight terms);
  - a near-exact match with an article's title or related questions adds a coverage bonus;
  - an error code in the query (ECONNREFUSED, 403, HTTP_401 ...) puts the articles that list it first;
  - the current screen/feature in `context` boosts matching articles; filters narrow by category, platform, difficulty,
    experimental flag and app version;
  - language en / ta / mixed: Tamil text is searched whenever it exists; display falls back to English when an
    article has no Tamil text, and the hit says so (``tamil_fallback``).
User text never reaches the FTS MATCH expression raw: it is reduced to quoted word tokens, so no FTS operator,
column filter or quote in a query can change its meaning. Results are deterministic (score, then article id).
"""
from dataclasses import dataclass, field
import math
import re
import sqlite3

from . import help_kb

MAX_QUERY_CHARS = 300
MAX_QUERY_TOKENS = 24
FETCH = 60
SECONDARY_WEIGHT = 0.35
COVERAGE_BONUS = 6.0
CONTEXT_FEATURE_BOOST = 1.35
CONTEXT_PLATFORM_BOOST = 1.1
CONTEXT_PLATFORM_PENALTY = 0.8
ERROR_CODE_PRIORITY = 1000.0

TOKEN_RE = re.compile("[a-z0-9]+|[஀-௿]+")
CODE_TOKEN_RE = re.compile(r"\b(?:HTTP[ _-]?)?([45]\d\d)\b|\b(E[A-Z]{3,14}|WinError[ _]?\d+)\b|\b([A-Z][A-Z0-9_]{3,39})\b")

STOPWORDS = frozenset("""a an the my your our their his her its i me we you he she it they this that these those is are was
were be been am do does did have has had to of in on at for from with by as and or but if then so than too very just also
can could would should will shall may might must not no cannot cant cant dont doesnt isnt wont wasnt didnt how what why
when where which who whom there here please help get got want need like about into out up down some any all more most""".split())

FIELDS = ("title", "keywords", "questions", "summary", "body", "tags", "title_ta", "text_ta", "keywords_ta", "errors")
WEIGHTS = (8.0, 6.0, 6.0, 3.0, 1.0, 2.0, 8.0, 1.5, 6.0, 10.0)

SYNONYM_GROUPS = (
    ("ai", "model", "brain", "engine", "ollama", "llm"),
    ("phone", "android", "mobile"),
    ("computer", "pc", "laptop", "machine"),
    ("connect", "connection", "pair", "link", "reach", "disconnect"),
    ("hear", "listen", "microphone", "mic", "voice", "audio"),
    ("see", "view", "display", "screen", "remote"),
    ("floating", "orb", "overlay", "bubble"),
    ("disappear", "vanish", "missing", "gone", "hidden", "lost"),
    ("download", "pull", "install", "fetch"),
    ("stuck", "frozen", "freeze", "hang", "stall", "interrupt", "resume", "stopped"),
    ("slow", "lag", "laggy", "sluggish", "delay"),
    ("error", "fail", "failure", "broken", "problem", "issue", "wrong", "crash", "unavailable"),
    ("update", "upgrade"),
    ("private", "privacy", "secure", "security", "safe"),
    ("delete", "remove", "uninstall"),
    ("free", "cost", "price", "paid", "pay"),
    ("storage", "disk", "space", "drive"),
    ("memory", "ram", "vram"),
    ("battery", "background", "power"),
    ("migrate", "move", "transfer", "rename", "rebrand"),
    ("jarvis", "iris"),
)
PHRASE_SYNONYMS = (
    ("not working", ("error", "problem", "fail", "broken")),
    ("doesnt work", ("error", "problem", "fail", "broken")),
    ("hear me", ("microphone", "mic", "voice", "listen")),
    ("cant hear", ("microphone", "mic", "voice", "listen")),
    ("wont start", ("startup", "launch", "open", "crash")),
    ("how much", ("cost", "free", "price")),
    ("very slow", ("lag", "memory", "performance")),
    ("blank screen", ("blank", "black", "dark", "privacy")),
    ("black screen", ("blank", "black", "dark", "privacy")),
    ("hey iris", ("wake", "phrase", "hey", "jarvis")),
    ("what happened", ("rename", "rebrand", "jarvis", "iris")),
)


def fts5_available():
    try:
        connection = sqlite3.connect(":memory:")
        try:
            connection.execute("CREATE VIRTUAL TABLE probe USING fts5(a)")
            return True
        finally:
            connection.close()
    except sqlite3.Error:
        return False


def stem(token):
    if token.isascii() and token.isalpha():
        if len(token) > 5 and token.endswith("ing"):
            return token[:-3]
        if len(token) > 4 and token.endswith("ed"):
            return token[:-2]
        if len(token) > 3 and token.endswith("s") and not token.endswith("ss"):
            return token[:-1]
    return token


def tokenize(text):
    """Lower-cased word tokens: ASCII words and Tamil words (own tokenizer: SQLite's unicode61 splits Tamil)."""
    text = str(text).lower().replace("'", "").replace("’", "")
    return TOKEN_RE.findall(text)


def terms(text):
    return [stem(t) for t in tokenize(text)]


_GROUP_OF = {}
for _group in SYNONYM_GROUPS:
    for _word in _group:
        _GROUP_OF.setdefault(stem(_word), set()).update(stem(w) for w in _group)


def analyse(query):
    """(primary terms, secondary terms) for a query: stop words removed, synonyms as secondary terms."""
    text = str(query)[:MAX_QUERY_CHARS]
    words = tokenize(text)
    flat = " ".join(words)
    primary = []
    for word in words:
        if word in STOPWORDS:
            continue
        s = stem(word)
        if s not in primary:
            primary.append(s)
    primary = primary[:MAX_QUERY_TOKENS]
    secondary = []
    for phrase, extra in PHRASE_SYNONYMS:
        if phrase in flat:
            secondary.extend(stem(e) for e in extra)
    for term in primary:
        secondary.extend(sorted(_GROUP_OF.get(term, ())))
    seen = set(primary)
    ordered = []
    for term in secondary:
        if term not in seen:
            seen.add(term)
            ordered.append(term)
    return primary, ordered[:MAX_QUERY_TOKENS * 2]


def _match_expression(term_list):
    """Quoted tokens OR-ed together. Tamil words match by prefix (a crude stem: Tamil suffixes pile up on the end)."""
    parts = []
    for term in term_list:
        if not term:
            continue
        if not term.isascii() and len(term) >= 5:
            parts.append('"' + term[:max(3, len(term) - 2)] + '"*')
        else:
            parts.append('"' + term + '"')
    return " OR ".join(parts)


def _error_codes_in(query):
    found = []
    text = str(query)[:MAX_QUERY_CHARS]
    for match in CODE_TOKEN_RE.finditer(text):
        status, errno_name, other = match.groups()
        code = f"HTTP_{status}" if status else (errno_name or other)
        if code:
            code = code.replace(" ", "_").replace("-", "_").upper()
            found.append(code)
    return found


@dataclass
class Hit:
    id: str
    title: str
    category: str
    score: float
    summary: str
    experimental: bool
    match: list = field(default_factory=list)
    language_shown: str = "en"
    tamil_fallback: bool = False
    tamil_reviewed: bool = False

    def as_dict(self):
        return {"id": self.id, "title": self.title, "category": self.category, "score": round(self.score, 3),
                "summary": self.summary, "experimental": self.experimental, "match": list(self.match),
                "language_shown": self.language_shown, "tamil_fallback": self.tamil_fallback,
                "tamil_reviewed": self.tamil_reviewed}


def _fields_of(article):
    en = article.content["en"]
    ta = article.content.get("ta", {})
    return {
        "title": article.title.get("en", ""),
        "keywords": " ".join(article.keywords),
        "questions": " ".join(article.related_questions),
        "summary": en["summary"],
        "body": " ".join([en["body"], *en["steps"], *(t.get("en", "") for t in article.troubleshooting)]),
        "tags": " ".join([article.feature_id.replace("_", " ").replace("-", " "), article.category.replace("-", " "),
                          article.platform]),
        "title_ta": article.title.get("ta", ""),
        "text_ta": " ".join([ta.get("summary", ""), ta.get("body", ""), *ta.get("steps", []),
                             *(t.get("ta", "") for t in article.troubleshooting)]),
        "keywords_ta": " ".join(article.keywords_ta),
        "errors": " ".join(c.replace("_", " ") + " " + c for c in article.error_codes),
    }


class SearchIndex:
    def __init__(self, kb, *, force_fallback=False):
        self.kb = kb
        self.articles = list(kb.articles.values())
        self.engine = "fallback"
        self._connection = None
        self._tokens = [{name: terms(text) for name, text in _fields_of(a).items()} for a in self.articles]
        self._phrases = [[set(terms(q)) for q in (a.title.get("en", ""), *a.related_questions) if q] for a in self.articles]
        self.error_index = {}
        for article in self.articles:
            for code in article.error_codes:
                self.error_index.setdefault(code, []).append(article.id)
        document_frequency = {}
        for fields in self._tokens:
            for term in {t for tokens in fields.values() for t in tokens}:
                document_frequency[term] = document_frequency.get(term, 0) + 1
        count = max(1, len(self.articles))
        self._idf = {t: math.log(1 + (count - n + 0.5) / (n + 0.5)) for t, n in document_frequency.items()}
        self._default_idf = math.log(1 + count)
        if not force_fallback and fts5_available():
            self._build_fts()

    # -- build ------------------------------------------------------------------------------------------------------
    def _build_fts(self):
        connection = sqlite3.connect(":memory:", check_same_thread=False)
        connection.execute(f"CREATE VIRTUAL TABLE docs USING fts5({', '.join(FIELDS)}, tokenize='ascii')")
        rows = [(i, *(" ".join(fields[name]) for name in FIELDS)) for i, fields in enumerate(self._tokens)]
        connection.executemany(f"INSERT INTO docs(rowid, {', '.join(FIELDS)}) VALUES (?{', ?' * len(FIELDS)})", rows)
        self._connection = connection
        self.engine = "fts5"
        self._weights = ", ".join(str(w) for w in WEIGHTS)

    def close(self):
        if self._connection is not None:
            self._connection.close()
            self._connection = None

    # -- scoring ----------------------------------------------------------------------------------------------------
    def _fts_scores(self, term_list):
        expression = _match_expression(term_list)
        if not expression:
            return {}
        try:
            rows = self._connection.execute(
                f"SELECT rowid, bm25(docs, {self._weights}) FROM docs WHERE docs MATCH ? ORDER BY 2 LIMIT {FETCH}",
                (expression,)).fetchall()
        except sqlite3.Error:
            return {}
        return {rowid: -score for rowid, score in rows}

    def _fallback_scores(self, term_list):
        scores = {}
        for index, fields in enumerate(self._tokens):
            total = 0.0
            for term in term_list:
                idf = self._idf.get(term, 0.0)
                if not idf:
                    continue
                for name, weight in zip(FIELDS, WEIGHTS):
                    tokens = fields[name]
                    if not tokens:
                        continue
                    if term in tokens:
                        total += idf * weight * (1 + math.log(tokens.count(term))) / (1 + 0.15 * math.log(1 + len(tokens)))
                    elif not term.isascii() and len(term) >= 5:
                        prefix = term[:max(3, len(term) - 2)]
                        if any(t.startswith(prefix) for t in tokens):
                            total += idf * weight * 0.8 / (1 + 0.15 * math.log(1 + len(tokens)))
            if total:
                scores[index] = total
        return scores

    def _scores(self, term_list):
        return self._fts_scores(term_list) if self._connection is not None else self._fallback_scores(term_list)

    # -- search -----------------------------------------------------------------------------------------------------
    def search(self, query, *, lang="en", context=None, filters=None, limit=5):
        """Ranked hits (list of Hit) for a natural-language query. Never raises on odd input."""
        if not isinstance(query, str):
            return []
        primary, secondary = analyse(query)
        context = context if isinstance(context, dict) else {}
        filters = filters if isinstance(filters, dict) else {}
        codes = _error_codes_in(query)
        base = {}
        if primary:
            for index, score in self._scores(primary).items():
                base[index] = base.get(index, 0.0) + score
        if secondary and primary:
            for index, score in self._scores(secondary).items():
                base[index] = base.get(index, 0.0) + SECONDARY_WEIGHT * score
        reasons = {}
        for index, score in list(base.items()):
            reasons[index] = ["text"]
            # coverage of the query by the title or one related question: a near-exact question match
            query_terms = set(primary)
            if len(query_terms) >= 2:
                best = max((len(query_terms & phrase) / len(query_terms) for phrase in self._phrases[index]), default=0.0)
                if best >= 0.6:
                    base[index] = score + COVERAGE_BONUS * best * max(1.0, score / 4)
                    reasons[index].append("question")
        for code in codes:
            for article_id in self.error_index.get(code, ()):
                index = self._position(article_id)
                if index is not None:
                    base[index] = base.get(index, 0.0) + ERROR_CODE_PRIORITY
                    reasons.setdefault(index, []).append("error_code")
        hits = []
        for index, score in base.items():
            article = self.articles[index]
            if not self._allowed(article, filters):
                continue
            multiplier = 1.0
            ctx_feature = context.get("feature_id") or context.get("screen") or context.get("feature")
            if ctx_feature and ctx_feature == article.feature_id:
                multiplier *= CONTEXT_FEATURE_BOOST
                reasons[index].append("context")
            if context.get("category") == article.category:
                multiplier *= 1.1
            ctx_platform = context.get("platform")
            if ctx_platform in ("windows", "android") and article.platform != "both":
                multiplier *= CONTEXT_PLATFORM_BOOST if article.platform == ctx_platform else CONTEXT_PLATFORM_PENALTY
            hits.append((score * multiplier, article, reasons[index]))
        hits.sort(key=lambda item: (-item[0], item[1].id))
        return [self._hit(article, score, why, lang) for score, article, why in hits[:max(0, int(limit))]]

    def _position(self, article_id):
        if not hasattr(self, "_by_id"):
            self._by_id = {a.id: i for i, a in enumerate(self.articles)}
        return self._by_id.get(article_id)

    @staticmethod
    def _allowed(article, filters):
        if filters.get("category") and article.category != filters["category"]:
            return False
        if filters.get("difficulty") and article.difficulty != filters["difficulty"]:
            return False
        if filters.get("experimental") is False and article.experimental:
            return False
        if filters.get("experimental") is True and not article.experimental:
            return False
        return article.applies_to(filters.get("app_version"), filters.get("platform"))

    def _hit(self, article, score, why, lang):
        view = article.render(lang)
        return Hit(article.id, view["title"], article.category, score, view["summary"], article.experimental, list(why),
                   view["language_shown"], view["tamil_fallback"], article.tamil_reviewed and article.has_tamil)

    # -- other lookups -----------------------------------------------------------------------------------------------
    def lookup_error_code(self, code, lang="en"):
        """Articles that list this error code (exact, case-insensitive; 'http 403' and '403' both work)."""
        found = []
        for candidate in _error_codes_in(str(code).upper()) or [str(code).upper().replace(" ", "_")]:
            for article_id in self.error_index.get(candidate, ()):
                if article_id not in found:
                    found.append(article_id)
        return [self._hit(self.kb.articles[i], ERROR_CODE_PRIORITY, ["error_code"], lang) for i in found]

    def related(self, article_id, *, lang="en", limit=5):
        """Related articles: the article's own related list first, then same feature, then same category."""
        article = self.kb.articles.get(article_id)
        if article is None:
            return []
        order = list(article.related)
        order += [a.id for a in self.articles if a.id != article.id and a.feature_id == article.feature_id and a.id not in order]
        order += [a.id for a in self.articles if a.id != article.id and a.category == article.category and a.id not in order]
        return [self._hit(self.kb.articles[i], 0.0, ["related"], lang) for i in order[:limit]]

    def for_context(self, context, *, lang="en", limit=5, filters=None):
        """The articles about what the user is looking at now (screen or feature id), beginners first."""
        context = context if isinstance(context, dict) else {}
        target = context.get("feature_id") or context.get("screen")
        rank = {"beginner": 0, "standard": 1, "advanced": 2}
        pool = [a for a in self.articles if a.feature_id == target and self._allowed(a, filters or {})]
        pool.sort(key=lambda a: (rank[a.difficulty], a.id))
        return [self._hit(a, 0.0, ["context"], lang) for a in pool[:limit]]
