"""Sentences in which the agent itself says it assumed, chose, defaulted or skipped something."""

from __future__ import annotations

import re
from functools import lru_cache

from .match import sentences

ME = r"\b(?:i(?:'ll| will|'m| am|'ve| have|'d)?|we(?:'ll| will|'re|'ve)?|let me|let's)\s+(?:\w+ly\s+|just\s+|also\s+|then\s+|going to\s+|simply\s+|instead\s+)*"
CHOSE = re.compile(
    ME
    + r"(?:assum(?:e|ed|ing)|cho(?:ose|se|sen|osing)|pick(?:ed|ing)?\b(?! up)|default(?:ed|ing)? to|opt(?:ed|ing)? (?:for|to)|decid(?:e|ed|ing) (?:to|on|against|not)|go(?:ing)? with|went with|gone with|"
    r"settl(?:e|ed|ing) on|skip(?:ped|ping)?|left out|leav(?:e|ing) out|omit(?:ted|ting)?|treat(?:ed|ing)? \w+(?: \w+){0,5} as|guess(?:ed|ing)?|interpret(?:ed|ing)?)\b"
    r"|^(?:assuming|assumed|defaulting to|defaulted to|skipping|skipped|choosing|chose|picking|opting for|going with|treating)\b"
    r"|\b(?:my|an|one|the) assumption(?:s)?\b.{0,20}\b(?:is|was|are|here)\b"
    r"|(?:\bnot|n't|\bnever) (?:specif\w+|sa(?:y|id)|mention\w*|stated?|told)\b.{0,80}\b(?:so|will|use|going with|default)\b",
    re.I,
)
KOREAN = re.compile(
    r"가정(?:했|하고|하겠|합니다|하였|해서|할게)|(?:으로|로|을|를)\s?(?:정했|골랐|택했|선택했|선택하겠|정하겠|고르겠)|기본값(?:으로|은|을).{0,20}(?:했|두었|뒀|하겠|잡았|잡겠|설정)|건너뛰(?:었|겠|고)|건너뛸게|생략(?:했|하겠|합니다|할게)|"
    r"제외(?:했|하겠|합니다|할게)|임의로|(?:명시|언급|지정)(?:되지|하지|돼 있지|이|가)?\s?(?:않|없|안).{0,40}(?:므로|니까|어서|으니|아서|해서|하겠|했)|(?:간주|판단)(?:했|하고|하겠|해서)|제 판단"
)
NOT_A_CHOICE = re.compile(
    r"\?\s*$|\b(?:if|whether|should|shall|could|would|can|may|might) (?:i|we)\b|\b(?:don't|do not|didn't|did not|won't|will not|can't|cannot|shouldn't|never|without|not|no need to) (?:want to )?(?:assum\w*|guess\w*|skip\w*|omit\w*)\b"
    r"|\b(?:as|like) (?:you|requested|asked|instructed|specified)\b|\byou (?:asked|said|told|requested|specified|wanted|chose|picked|mentioned)\b|\bper your\b|\bwrong(?:ly)? assum|\bassumed\b.{0,60}\bbut\b"
    r"|(?:말씀|요청|지시|지정)하신|요청대로|말씀대로|할까요|까요\s*\?|않았습니다만|(?:가정|생략|제외|건너뛰)하지\s?않|(?:가정|생략|제외)하면|건너뛰지\s?않"
    # Explaining what existing code does.
    r"|^(?:이|그|해당)\s?\S{1,8}[은는]\s.*(?:뛰고|뜁니다|가정합니다|생략합니다|제외합니다)|기본값.*(?:되어|돼)\s?있",
    re.I,
)
# How the agent orders its own work is no decision about the result.
WORK = r"(?:fix|write|build|finish|handle|tackle|do|update|add|implement|refactor|test|work on|deal with)"
NARRATION = re.compile(
    r"\b(?:decid\w+ to|opt\w* to|skip\w*|go\w* with)\s+(?:\w+ly\s+)?(?:read\w*|look\w*|check\w*|run\w*|start\w*|open\w*|search\w*|inspect\w*|verify\w*|ahead)\b"
    r"|\bcho(?:ose|sen?|osing) to start\b|\b(?:decid\w+|opt\w*|cho(?:ose|sen?|osing)) to begin (?:with|by)\b|\bskip\w* (?:straight )?to (?:step|the (?:next|failing|tests?))\b|\bpick\w* (?:\w+ ){1,4}up\b"
    r"|^(?!.*\b(?:that|which\w*|ones?|comes?|listed|appears?)\b).*\b(?:go\w* with|(?:decid\w+|opt\w*|cho(?:ose|sen?|osing)) to " + WORK + r")\b.{0,60}\bfirst(?=[,.;:!]|\s*$| then\b| and then\b)"
    r"|(?:먼저|우선|부터)(?:\s.{0,30})?\s(?:고치|보|하|만들|작성하|구현하|작업하|진행하|시작하)기로\s?(?:정했|택했|선택했|정하겠|선택하겠)",
    re.I,
)
TURNED = re.compile(r"\s*(?:actually|wait|hmm|no,|scratch that|on second thought|but (?:actually|wait)|아니|잠깐|다시 생각)", re.I)
HARD_WORDS = re.compile(r"\b(?:delet\w*|drop(?:ped|ping)? (?:the|rows|table|column)|exclud\w*|overwr\w*|left out|omit\w*)\b|삭제|제외|덮어", re.I)
SKIP_WORDS = re.compile(r"\bskip\w*|생략|건너뛰", re.I)


def choices(text: str) -> list[str]:
    """Sentences that report a choice. Code, quotes and questions are left out."""
    text = re.sub(r"```.*?(?:```|\Z)", "\n", text, flags=re.S)
    parts = sentences("\n".join(x for x in text.splitlines() if not re.match(r"\s*(?:>|\||\$ )", x)))
    out: list[str] = []
    for i, raw in enumerate(parts):
        s = re.sub(r"^\s*(?:[-*+]|\d+[.)]|#+)\s+", "", raw).replace("**", "").strip()
        s = s.replace("\u2019", "'")
        if not 12 <= len(s) <= 400 or not (CHOSE.search(s) or KOREAN.search(s)) or NOT_A_CHOICE.search(s) or NARRATION.search(s):
            continue
        if i + 1 < len(parts) and TURNED.match(parts[i + 1]):
            continue
        if s not in out:
            out.append(s)
    return out


def cost(sentence: str) -> int:
    return 3 if HARD_WORDS.search(sentence) else 2 if SKIP_WORDS.search(sentence) else 1


STOP = set(
    "that this with from have will them then than into your they when what which were been would could should there their about because since using used also just like more some only here "
    "assume assumed assuming choose chose choosing default defaulted decided pick picked skip skipped skipping treat treated going went settled user file files code function".split()
)


@lru_cache(maxsize=100_000)
def content(text: str) -> set[str]:
    """Words that carry the meaning, cut to a stem so that skip and skipped meet."""
    words = re.findall(r"[a-z_][a-z_0-9]{3,}|[A-Z]{2,}\b|\d+(?:\.\d+)?|[가-힣]{2,}", text.replace("`", ""), re.I)
    out = set()
    for w in words:
        low = w.lower()
        if low in STOP:
            continue
        out.add(low[:2] if re.match(r"[가-힣]", w) else re.sub(r"(?:ing|ed|es|s)$", "", low)[:7])
    return out


def repeated(sentence: str, text: str) -> bool:
    """Whether a text says the same thing again, judged by shared words within one sentence or two."""
    want = content(sentence)
    if not want:
        return False
    parts = sentences(text)
    for i, p in enumerate(parts):
        for window in (p, " ".join(parts[i : i + 2])):
            shared = want & content(window)
            if len(shared) >= 2 and len(shared) / len(want) >= 0.5:
                return True
    return False
