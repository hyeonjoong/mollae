"""Decide whether a sentence talks about a decision: the same number near the same subject, or the same name."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from functools import cache, lru_cache

# What a setting is about, by the words in its name, and the words people use for it.
CONCEPTS: dict[str, tuple[set[str], str]] = {
    "seed": ({"seed", "random_state"}, r"seeds?|random.?state|reproducib\w*|시드|난수"),
    "timeout": (
        {"timeout", "wait", "delay", "interval", "ttl", "expiry", "expires", "expire", "backoff", "cooldown", "debounce", "deadline", "sleep"},
        r"time[sd]?.?out|wait\w*|delay\w*|interval|ttl|expir\w*|back.?off|cool.?down|debounce|deadline|sleep\w*|pause\w*|give up|every|how (?:long|often)|seconds?|minutes?|타임아웃|시간|대기|기다|간격|만료|마다",
    ),
    "retries": ({"retry", "retries", "attempts", "tries"}, r"retr(?:y|ies|ied)|attempts?|tries|times|again|재시도|번|횟수"),
    "threshold": (
        {"threshold", "cutoff", "tolerance", "alpha", "tol", "confidence", "epsilon"},
        r"threshold|cut.?off|toleran\w*|alpha|\u03b1|confidence|significan\w*|at least|above|below|over|under|less than|more than|기준|임계|역치|이상|이하|미만|초과|유의",
    ),
    "sample size": (
        {"sample", "samples", "nrows", "splits", "folds", "test_size", "epochs", "iterations", "estimators", "fraction", "ratio", "boot", "bootstrap", "bootstraps", "permutations"},
        r"samples?|rows|splits?|folds?|test (?:set|size)|hold.?out|epochs?|iterations?|estimators|trees|fraction|ratio|percent|bootstraps?|resampl\w*|permutations?|표본|샘플|비율|회|반복|에폭",
    ),
    "workers": ({"workers", "threads", "concurrency", "parallelism", "n_jobs", "jobs"}, r"workers?|threads?|concurren\w*|parallel|at once|jobs|동시|병렬|스레드|워커"),
    "port": ({"port"}, r"ports?|포트"),
    "size": ({"size", "batch", "chunk", "page", "bytes", "mb"}, r"sizes?|batch\w*|chunks?|pages?|per page|[kmg]b|bytes|크기|용량|배치|씩|페이지|개"),
    "limit": (
        {"max", "maximum", "min", "minimum", "limit", "cap", "top", "quota", "capacity"},
        r"max\w*|min\w*|limit\w*|cap(?:ped)?|top|quota|at most|at least|up to|no more than|first|last|most|least|latest|newest|above|below|over|under|\w+er than|less than|more than|최대|최소|상위|제한|한도|까지|이상|이하|이내|미만|초과|넘",
    ),
    "encoding": ({"encoding"}, r"encod\w*|인코딩"),
}
LOOKS = {"figure", "fig", "font", "width", "height", "line", "indent", "dpi", "padding", "margin", "color", "linewidth", "fontsize", "figsize"}
DISTINCT = {"seed", "timeout", "retries", "threshold", "workers", "port"}

UNITS = [
    (r"(?:milliseconds?|ms|밀리초)(?![A-Za-z])", (1, 0.001)),
    (r"(?:seconds?|secs?|s(?![A-Za-z])|초)", (1, 1000)),
    (r"(?:minutes?|mins?|m(?![A-Za-z])|분)", (1, 60, 60000)),
    (r"(?:hours?|hrs?|h(?![A-Za-z])|시간)", (1, 60, 3600, 3600000)),
    (r"(?:days?|일)", (1, 24, 1440, 86400, 86400000)),
    (r"(?:weeks?|주)", (1, 7, 168, 604800)),
    (r"(?:%|percent|퍼센트|프로)", (1, 0.01)),
    (r"(?:kb|kib)(?![A-Za-z])", (1, 1000, 1024)),
    (r"(?:mb|mib|megabytes?|메가)", (1, 10**6, 2**20, 1000, 1024)),
    (r"(?:gb|gib|gigabytes?|기가)", (1, 10**9, 2**30, 1000, 1024)),
    (r"(?:k(?![A-Za-z])|thousand|천)", (1000,)),
    (r"(?:만)", (10000,)),
]
WORDS = {w: i for i, w in enumerate("zero one two three four five six seven eight nine ten eleven twelve".split())} | {"twenty": 20, "thirty": 30, "fifty": 50, "hundred": 100, "once": 1, "twice": 2}
KOREAN = {"한": 1, "두": 2, "세": 3, "네": 4, "다섯": 5, "여섯": 6, "일곱": 7, "여덟": 8, "아홉": 9, "열": 10}

ALIASES = {
    "sklearn": "scikit-learn", "yaml": "pyyaml", "cv2": "opencv-python", "opencv": "opencv-python", "bs4": "beautifulsoup4", "beautifulsoup": "beautifulsoup4",
    "pil": "pillow", "dotenv": "python-dotenv", "dateutil": "python-dateutil", "skimage": "scikit-image", "jwt": "pyjwt", "psycopg": "psycopg2",
}  # fmt: skip

EXCLUDE = re.compile(
    r"\b(?:drop\w*|skip\w*|remov\w*|ignor\w*|exclud\w*|filter\w*|discard\w*|without|only|omit\w*|leave out|left out|throw\w* (?:out|away)|dedup\w*|unique|keep|kept|treat\w*|fill\w*|replac\w*)\b"
    r"|제외|제거|빼|뺀|뺐|건너|무시|버리|버렸|버려|걸러|삭제|지우|지워|남기|만\s|채우|채웠|채워",
    re.I,
)
REMOVE = re.compile(
    r"\b(?:remov\w*|delet\w*|drop\w*|replac\w*|renam\w*|clean\w*[ -]?(?:up|out)|get rid|rid of|uninstall\w*|discard\w*|revert\w*|reset\w*|undo|restor\w*|roll\w* back|put\b.{0,30}\bback)\b|삭제|제거|지우|지워|지웠|없애|없앴|교체|바꿔|바꾸|바꿨|되돌|원래대로",
    re.I,
)
SIGNATURE = re.compile(r"\b(?:param\w*|arg(?:ument)?s?|signature|renam\w*|takes?|accepts?|option\w*)\b|인자|인수|매개변수|이름", re.I)
SORTS = {
    "blank": r"blank|empty|missing|null|nan|n/a|no value|incomplete|빈|비어|없는|결측|누락|공백",
    "duplicate": r"duplicat\w*|dedup\w*|unique|repeated|중복",
    "bad": r"malformed|invalid|bad|broken|corrupt\w*|unparse?able|non.?numeric|not (?:a )?numbers?|cannot be (?:read|parsed)|can't be (?:read|parsed)|errors?|fail\w*|잘못|깨진|오류|숫자가 아닌|읽을 수 없",
}


@dataclass
class Topic:
    """How a decision can be spoken of."""

    names: set[str] = field(default_factory=set)
    numbers: set[float] = field(default_factory=set)
    concept: str = ""
    sort: str = ""  # for data rules: blank, duplicate, bad or value
    needs: str = ""  # "exclude", "remove" or "signature": the sentence must also have such a word


# A long session compares hundreds of decisions with the same sentences, so the parts are remembered.
@lru_cache(maxsize=256)
def sentences(text: str) -> tuple[str, ...]:
    return tuple(p.strip() for p in re.split(r"\n+|(?<=[.!?])\s+", text) if p.strip())


def concept_of(name: str) -> str:
    low = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", "_", name).lower().strip("-_").replace("-", "_")
    tokens = set(low.split("_"))
    if tokens & LOOKS:
        return ""
    for concept, (words, _) in CONCEPTS.items():
        if tokens & words or low in words:
            return concept
    return ""


@lru_cache(maxsize=100_000)
def numbers_in(text: str) -> set[float]:
    out: set[float] = set()
    # 1,000 is one number and 8080,8081 are two. Also .05 and 1e-6.
    for m in re.finditer(r"(?<![\w.])-?((?:\d{1,3}(?:,\d{3})+(?!\d)|\d[\d_]*)(?:\.\d+)?|\.\d+)(e[+-]?\d{1,2}(?!\w))?", text, re.I):
        v = float(m[1].replace(",", "").replace("_", "") + (m[2] or ""))
        out |= {v, -v} if m[0].startswith("-") else {v}
        rest = text[m.end() :].lstrip(" -")
        for pattern, factors in UNITS:
            if re.match(pattern, rest, re.I):
                out |= {round(v * f, 9) for f in factors}
                break
    for m in re.finditer(r"[a-z]+", text.lower()):
        if m[0] in WORDS:
            v = WORDS[m[0]]
            out.add(float(v))
            rest = text[m.end() :].lstrip(" -")
            for pattern, factors in UNITS:
                if len(rest) > 2 and re.match(pattern, rest, re.I):
                    out |= {round(float(v * f), 9) for f in factors}
                    break
    for m in re.finditer(r"(다섯|여섯|일곱|여덟|아홉|한|두|세|네|열)\s?(?:번|개|명|초|분|시간|줄|건|차례)", text):
        out.add(float(KOREAN[m[1]]))
    return out


def canonical(package: str) -> str:
    p = re.split(r"[\[<>=~!;@ ]", package.strip().lower().replace("_", "-"), maxsplit=1)[0]
    return ALIASES.get(p, p)


def has_name(name: str, text: str) -> bool:
    if len(name) < 2 or name.lower() not in text.lower():
        return False
    tail = r"(?![A-Za-z0-9_])" if re.match(r"\w", name[-1]) else ""
    return re.search(rf"(?<![A-Za-z0-9_]){re.escape(name)}{tail}", text, re.I) is not None


def _speaks(t: Topic, s: str) -> str:
    """What spoken_of says about one sentence."""
    if t.numbers and t.needs != "exclude":
        same = bool(numbers_in(s) & t.numbers)
        if same and not t.concept:
            return "yes"
        named = any(has_name(n, s) for n in t.names)
        about = bool(t.concept) and (same or t.concept in DISTINCT) and _about(t.concept).search(s) is not None
        if same and (named or about):
            return "yes"
        return "partly" if named or about else ""
    named = any(has_name(n, s) for n in t.names)
    if t.needs == "exclude":
        if not EXCLUDE.search(s):
            return ""
        if t.numbers:
            return "yes" if numbers_in(s) & t.numbers else "partly" if named else ""
        of_sort = bool(t.sort in SORTS and re.search(SORTS[t.sort], s, re.I))
        return "yes" if of_sort or (named and t.sort != "duplicate") else ""
    if not named:
        return ""
    if t.needs == "remove":
        return "yes" if REMOVE.search(s) else "partly"
    if t.needs == "signature":
        return "yes" if SIGNATURE.search(s) else ""
    return "yes"


@cache
def _about(concept: str) -> re.Pattern:
    return re.compile(rf"(?:(?<![A-Za-z])|(?=[가-힣]))(?:{CONCEPTS[concept][1]})(?![A-Za-z])", re.I)


def spoken_of(t: Topic, text: str) -> str:
    """ "yes" when a sentence gives the choice, "partly" when it only touches the subject, else ""."""
    partly = False
    for s in sentences(text):
        if partly and t.numbers and not numbers_in(s) & t.numbers:
            continue
        found = _speaks(t, s)
        if found == "yes":
            return "yes"
        partly = partly or bool(found)
    return "partly" if partly else ""


NOT = r"\b(?:don't|do not|dont|never|must not|should not|shouldn't|without|avoid)\s+(?:(?:ever|just|please|actually|also|yet|\w+,?\s+(?:or|and)|\w+,)\s+){0,2}"
NOT_KO = r"[은는을를도]?\s?(?:\w{0,3}\s?)?지\s?[는도]?\s?(?:말|마|않)"
REFUSABLE = {
    "remove": (r"(?:remov|delet|drop|clean|get rid|uninstall|discard|revert|reset|undo|touch)", r"(?:삭제|제거|지우|없애|버리|정리|건드리|되돌리)"),
    "exclude": (r"(?:drop|skip|remov|ignor|exclud|filter|discard|delet|omit|throw)", r"(?:삭제|제거|지우|버리|빼|제외|건너뛰|무시)"),
    "signature": (r"(?:renam|chang|touch)", r"(?:바꾸|변경|건드리)"),
}


def refused(t: Topic, sentence: str) -> bool:
    """Whether the sentence forbids the thing: "don't push", "do not delete old.html", "푸시는 하지 말고"."""
    s = sentence.replace("\u2019", "'")
    for clause in re.split(r"[,;]\s|\bbut\b|고\s", s):
        if t.needs in REFUSABLE:
            english, korean = REFUSABLE[t.needs]
            if (re.search(NOT + english, clause, re.I) or re.search(korean + NOT_KO, clause)) and (t.needs == "exclude" or any(has_name(n, clause) for n in t.names)):
                return True
            continue
        if t.numbers:
            continue
        for n in t.names:
            if not has_name(n, clause):
                continue
            name = re.escape(n)
            if re.search(rf"(?:{NOT}(?:(?:use|using|add|adding|install|installing|import|importing|need|want)\s+)?|\b(?:no|not)\s+){name}(?![A-Za-z0-9_])", clause, re.I) or re.search(rf"{name}(?:{NOT_KO}|\s?(?:없이|말|금지))", clause, re.I):
                return True
    return False


def asked_for(t: Topic, text: str) -> bool:
    """Whether the person gave the choice. A sentence that forbids it does not count."""
    for s in sentences(text):
        if t.numbers and not numbers_in(s) & t.numbers:
            continue
        if _speaks(t, s) == "yes" and not refused(t, s):
            return True
    return False


SECRET = re.compile(
    r"(?P<url>://)[^/\s@\"']+(?=@)"
    r"|(?P<scheme>\b(?:Bearer|Basic)\s+)[\w.+/=~-]{6,}"
    r"|\b(?:sk-[\w-]{12,}|gh[pousr]_\w{16,}|github_pat_\w{16,}|glpat-[\w-]{12,}|npm_\w{16,}|hf_\w{16,}|xox[a-z]-[\w-]{10,}|A(?:KIA|SIA)[0-9A-Z]{12,}|AIza[\w-]{20,}|eyJ[\w-]{8,}\.[\w.-]+)"
    r"|(?P<name>(?:passw(?:or)?d|passphrase|pwd|secret|token|api[_-]?key|access[_-]?key|private[_-]?key|비밀번호|암호)[\"']?\s*(?:[:=]\s*|(?:is|은|는)\s+(?=\S*\d)))(?!\d{1,6}\b)(?:\"[^\"]*\"?|'[^']*'?|[^\s,;)}\"']+)"
    r"|(?P<flag>(?:--(?:password|token|secret|api-key)|_authToken|_password)\s+)[^\s]+",
    re.I,
)


def hide(text: str) -> str:
    """Replace keys, tokens and passwords in the forms people commonly use. Not every secret has such a form."""
    return SECRET.sub(lambda m: (m["url"] or m["scheme"] or m["name"] or m["flag"] or "") + "[hidden]", text)
