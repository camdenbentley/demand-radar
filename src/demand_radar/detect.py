from __future__ import annotations

import re
from dataclasses import dataclass
from typing import List, Optional, Tuple

CATEGORIES = ("willingness-to-pay", "request", "workaround", "complaint")
WEIGHTS = {"willingness-to-pay": 50.0, "request": 30.0, "workaround": 25.0, "complaint": 20.0}

TOOLS = r"(?:tools?|apps?|applications?|software|services?|websites?|sites?|plugins?|extensions?|platforms?|programs?|solutions?|utilities|utility|scripts?|libraries|library|bots?|alternatives?)"
MODS = r"(?:(?:a|an|any|some|the|good|great|simple|free|best|easy|decent|better|existing|open[- ]source|affordable|cheap|reliable|lightweight|single|other|online|mobile|desktop|useful)\s+){0,6}"
THING = MODS + TOOLS


@dataclass(frozen=True)
class Pattern:
    id: str
    category: str
    regex: str
    extract: str = "after"


PATTERNS: Tuple[Pattern, ...] = (
    Pattern("would-pay", "willingness-to-pay", r"\b(?:i|we)(?:'d|'ll|\s+would|\s+will)\s+(?:(?:happily|gladly|definitely|actually|even|easily|literally|absolutely)\s+)?(?:pay|subscribe)(?:\s+(?:good money|real money|anything|(?:up to\s+)?[$€£]\s?\d[\d,.]*\s*(?:(?:/|per|a)\s*(?:month|year|week|mo|yr))?|\d+\s*(?:dollars|euros|bucks)(?:\s+(?:per|a)\s+month)?))?\s+(?:for|to have|to get|if)\b"),
    Pattern("willing-to-pay", "willingness-to-pay", r"\b(?:willing|happy|glad|prepared)\s+to\s+pay(?:\s+[$€£]\s?\d[\d,.]*)?\s+(?:for|to have)\b"),
    Pattern("would-buy", "willingness-to-pay", r"\bi(?:'d| would)\s+(?:(?:happily|gladly|instantly|definitely)\s+)?(?:buy|purchase)\s+(?=" + THING + r"\b)"),
    Pattern("take-my-money", "willingness-to-pay", r"\btake my money\b", "whole"),

    Pattern("is-there-a-tool", "request", r"\b(?:is|are)\s+there\s+(?=" + THING + r"\b)"),
    Pattern("anyone-know", "request", r"\b(?:(?:does|do)\s+)?(?:anyone|anybody|any of you)\s+(?:know(?:\s+of)?|have|use|recommend)\s+(?=" + THING + r"\b)"),
    Pattern("wish-there-was", "request", r"\b(?:i\s+)?(?:really\s+)?wish(?:ed)?\s+there\s+(?:was|were|is|existed|exists)\b"),
    Pattern("why-no-tool", "request", r"\bwhy\s+(?:is\s+there\s+no|isn't\s+there\s+(?:a|an|any)|are\s+there\s+no|aren't\s+there(?:\s+any)?|doesn't\s+(?:anyone|somebody|someone))\b"),
    Pattern("someone-should-build", "request", r"\b(?:someone|somebody)\s+(?:really\s+)?(?:should|needs to|ought to|could)\s+(?:build|make|create|develop|write|design)\b"),
    Pattern("should-exist", "request", r"\bthere\s+(?:really\s+)?(?:should|needs to|ought to)\s+(?:be|exist)\s+(?=" + THING + r"\b)"),
    Pattern("surprised-no-tool", "request", r"\b(?:surprised|shocked|amazed)\s+(?:that\s+)?(?:there\s+(?:isn't|is no|aren't|are no)|no\s*one\s+has\s+(?:built|made))\b"),
    Pattern("looking-for", "request", r"\b(?:looking for|searching for|in search of|need|i want|i'd like)\s+(?=" + THING + r"\b)"),
    Pattern("recommend-tool", "request", r"\b(?:(?:can|could)\s+(?:anyone|you)|any)\s+(?:recommend|recommendations?(?:\s+for)?|suggestions?(?:\s+for)?)\s+(?:me\s+)?(?=" + THING + r"\b)"),
    Pattern("cant-find", "request", r"\b(?:can't|cannot|couldn't|could not|unable to)\s+find\s+(?=" + THING + r"\b)"),
    Pattern("what-tool", "request", r"\b(?:what|which)\s+" + TOOLS + r"\s+(?:can|could|should)\s+(?:i|we)\s+use\s+(?:to|for)\b"),
    Pattern("any-tool", "request", r"\bany\s+(?=" + MODS + TOOLS + r"\s+(?:for|that|to)\b)"),

    Pattern("have-to-manually", "workaround", r"\b(?:i|we)\s+(?:still\s+)?(?:have to|need to|must)\s+(?:manually\b|[^.!?]{0,80}?\b(?:manually|by hand)\b)", "whole"),
    Pattern("manually-do", "workaround", r"\b(?:i|we)(?:'m|'re|\s+am|\s+are)?\s+(?:still\s+)?manually\b", "whole"),
    Pattern("manual-recurring", "workaround", r"\b(?:manually|by hand)\b.{0,80}?\b(?:every\s+(?:single\s+)?(?:day|morning|evening|night|week|month)|each\s+(?:day|week|month)|daily|weekly|monthly|again and again)\b", "whole"),
    Pattern("recurring-manual", "workaround", r"\b(?:every\s+(?:single\s+)?(?:day|morning|evening|night|week|month)|each\s+(?:day|week|month)|daily|weekly|monthly)\b.{0,80}?\b(?:manually|by hand)\b", "whole"),
    Pattern("spend-time", "workaround", r"\b(?:i|we)\s+(?:still\s+)?(?:spend|waste)\s+(?:(?:\d+|a|an|one|two|three|several|many|so many|too many)\s+)?(?:hours?|minutes?|time|days?)\b", "whole"),
    Pattern("do-by-hand", "workaround", r"\b(?:do|doing|update|updating|copy|copying|track|tracking|enter|entering)\b.{0,50}?\bby hand\b", "whole"),
    Pattern("current-workaround", "workaround", r"\b(?:my|our|current|only)\s+workaround\s+(?:is|involves)\b"),
    Pattern("copy-paste-repeated", "workaround", r"\b(?:copy(?:ing)?[ -](?:and|&)[ -]past(?:e|ing)|copy-paste)\b.{0,60}?\b(?:every|each|all day|daily|weekly|constantly|repeatedly)\b", "whole"),

    Pattern("tedious", "complaint", r"\b(?:so|very|really|extremely|incredibly|too|super|quite|painfully)\s+(?:tedious|time[- ]consuming|annoying|frustrating|cumbersome|repetitive|laborious|inefficient)\b", "whole"),
    Pattern("tedious-work", "complaint", r"\b(?:tedious|time[- ]consuming|cumbersome|laborious)\s+(?:task|process|work|workflow|chore|job)\b", "whole"),
    Pattern("pain-to", "complaint", r"\b(?:(?:a\s+(?:real\s+|huge\s+|major\s+)?(?:pain|nightmare|hassle|headache))|painful)\s+(?:to|in the (?:ass|neck|butt))\b", "whole"),
    Pattern("tired-of", "complaint", r"\b(?:tired|sick|fed up)\s+(?:of|with)\b"),
    Pattern("hate-having", "complaint", r"\b(?:i|we)\s+(?:really\s+)?(?:hate|can't stand)\s+(?:having to|that i have to|manually)\b"),
    Pattern("frustrating", "complaint", r"\b(?:it's|it is|so|really|very)\s+(?:frustrating|annoying)\s+(?:that|to|when)\b"),
    Pattern("waste-time", "complaint", r"\b(?:a\s+)?(?:huge\s+|complete\s+)?waste\s+of\s+(?:my\s+|our\s+)?time\b", "whole"),
    Pattern("drives-crazy", "complaint", r"\bdrives?\s+(?:me|us)\s+(?:crazy|nuts|insane)\b", "whole"),
    Pattern("frustrated-with", "complaint", r"\b(?:i'm|i am|we're|we are)\s+(?:really\s+|so\s+)?frustrated\s+(?:with|by)\b"),
)

COMPILED = [(p, re.compile(p.regex, re.I)) for p in PATTERNS]

AD = re.compile(
    r"\b(?:sponsored(?:\s+post|\s+content)?|affiliate\s+link|use\s+(?:my|our)\s+(?:promo\s+)?code|"
    r"promo\s+code|discount\s+code|limited[- ]time\s+offer|buy\s+now|sign\s+up\s+today|"
    r"check\s+out\s+(?:my|our)\s+(?:new\s+)?(?:app|tool|product|website|startup|service)|"
    r"(?:i|we)\s+(?:just\s+)?(?:built|made|created|launched)\s+(?:a|an|my|our)\s+" + MODS + TOOLS + r"|"
    r"(?:i'm|i am|we're|we are)\s+(?:building|launching|selling)\s+(?:a|an|my|our)\s+" + MODS + TOOLS + r"|"
    r"dm\s+me\s+(?:for|to)|link\s+in\s+(?:my\s+)?bio|"
    r"shameless\s+(?:plug|self[- ]promotion))\b"
    r"|(?:^|\n)\s*(?:show\s*hn\s*:|launch\s*hn\s*:|\[(?:ad|ads|promo|promotion|self[- ]promo)\])",
    re.I,
)

RESOLVED = re.compile(
    r"\b(?:never\s*mind[,!. ]+(?:i\s+)?(?:found|figured|solved)|"
    r"(?:edit|update)\s*:\s*(?:solved|resolved|fixed|found|i found)|"
    r"\[(?:solved|resolved)\])",
    re.I,
)

NEGATIVE_BEFORE = re.compile(
    r"\b(?:don't|do not|doesn't|does not|didn't|did not|never|not|no longer|"
    r"can't say|cannot say|hardly)\s+(?:(?:really|ever|actually|even|think|say|that|i|am|i'm|currently)\s+)*$",
    re.I,
)

FALSE_POSITIVE = re.compile(
    r"\b(?:(?<!wish )(?<!wished )(?<!if )there\s+(?:was|were|used to be|is already|already is)\s+" + THING + r"|"
    r"not\s+(?:so|very|really|too|that)\s+(?:tedious|annoying|frustrating|time[- ]consuming)|"
    r"(?:isn't|is not|wasn't|aren't|never)\s+(?:so\s+|very\s+|really\s+|too\s+)?(?:tedious|annoying|frustrating|time[- ]consuming|a\s+pain)|"
    r"(?:don't|do not|didn't|no longer|never)\s+(?:have|need)\s+to\b.{0,60}\b(?:manually|by hand)|"
    r"used\s+to\s+(?:spend|manually)|"
    r"(?:no longer|don't|do not)\s+(?:spend|manually|waste)|"
    r"wish\s+there\s+(?:was|were)\s+(?:more time|enough time|a way to go back)"
    r")\b",
    re.I,
)


@dataclass
class Detection:
    categories: List[str]
    patterns: List[str]
    wants: List[str]
    quotes: List[str]


def split_sentences(text: str) -> List[str]:
    result = []
    fenced = False
    for line in text.splitlines():
        line = line.strip()
        if line.startswith("~~~") or line.startswith(chr(96) * 3):
            fenced = not fenced
            continue
        if fenced or not line or line.startswith(">"):
            continue
        # Keep an ellipsis inside a sentence rather than truncating the request.
        marker = "\ue000"
        line = re.sub(r"\.{2,}|…", marker, line)
        parts = re.split(r"(?<=[.!?;])\s+", line)
        for part in parts:
            part = part.replace(marker, "...").strip()
            if part:
                result.append(part)
    return result


def shorten(text: str, limit: int) -> str:
    text = re.sub(r"\s+", " ", text).strip()
    if len(text) <= limit:
        return text
    cut = text[: limit - 1]
    if " " in cut:
        cut = cut.rsplit(" ", 1)[0]
    return cut.rstrip(" ,;:-") + "…"


def extract_phrase(sentence: str, match: re.Match, mode: str) -> str:
    if mode == "after":
        phrase = sentence[match.end():]
        phrase = phrase.split(";", 1)[0]
        phrase = re.split(r"\s+(?:but|because|thanks in advance|thank you|any help)\b", phrase, maxsplit=1, flags=re.I)[0]
        # A comma often ends the request, but keep following text when the first clause is incomplete.
        head = phrase.split(",", 1)[0]
        if len(head.split()) >= 4 and not re.search(r"\b(?:for|to|a|an|the|that|of|with|in)$", head.strip(), re.I):
            phrase = head
        phrase = phrase.strip(" \t\"'“”?!.,:-")
        phrase = re.sub(r"\s+(?:please|thanks|thank you|anyone)$", "", phrase, flags=re.I)
        phrase = re.sub(r"(?:\s+(?:a|an|the|to|for|of|with|and|or))+$", "", phrase, flags=re.I)
        phrase = re.sub(r"\b(a|an|any)\s+(tool|app)\s+out there\b", r"\1 \2", phrase, flags=re.I)
        phrase = add_missing_article(match, phrase)
        if len(phrase.split()) >= 2:
            return shorten(phrase, 160)
    return shorten(sentence.strip(" \t\"'“”?!.,:-"), 160)


def add_missing_article(match: re.Match, phrase: str) -> str:
    if re.match(r"why\s+(?:is\s+there\s+no|are\s+there\s+no)", match.group(0), re.I):
        first_word = phrase.split()[0].lower() if phrase.split() else ""
        if re.fullmatch(TOOLS, first_word, re.I) and not first_word.endswith("s"):
            return ("an " if first_word[0] in "aeiou" else "a ") + phrase
    return phrase


def exclusion_reason(text: str, title: str = "") -> str:
    combined = (title + "\n" + text).strip()
    if AD.search(combined):
        return "advertisement or self-promotion"
    if RESOLVED.search(combined):
        return "resolved request"
    return ""


def analyze(text: str, title: str = "", detector=None) -> Tuple[Optional[Detection], str]:
    reason = exclusion_reason(text, title)
    if reason:
        return None, reason

    categories: List[str] = []
    patterns: List[str] = []
    wants: List[Tuple[str, str]] = []
    quotes: List[Tuple[str, str]] = []
    filtered = ""

    compiled = COMPILED if detector is None else detector.compiled
    segments = split_sentences(title) + split_sentences(text)
    for sentence in segments:
        if FALSE_POSITIVE.search(sentence):
            if any(rx.search(sentence) for _, rx in compiled):
                filtered = "negated or historical statement"
            continue
        matches = []
        for p, rx in compiled:
            m = rx.search(sentence)
            if not m:
                continue
            if detector is not None and m.start() == m.end():
                m = next((candidate for candidate in rx.finditer(sentence) if candidate.end() > candidate.start()), None)
                if m is None:
                    continue
            before = sentence[:m.start()]
            translated = detector is not None and detector.multilingual and p.id.split("-", 1)[0] in ("es", "fr", "de", "pt")
            if NEGATIVE_BEFORE.search(before) or (translated and detector.negation.search(before)):
                filtered = "negated or historical statement"
                continue
            if p.id == "why-no-tool":
                tail = sentence[m.end():]
                if not re.search(r"\b(?:" + TOOLS + r"|build|make|create|built|made|created|invented)\b", tail, re.I):
                    continue
            matches.append((p, m))
        if not matches:
            continue

        matches.sort(key=lambda pm: (CATEGORIES.index(pm[0].category), pm[1].start()))
        for p, _ in matches:
            if p.category not in categories:
                categories.append(p.category)
            if p.id not in patterns:
                patterns.append(p.id)
        primary_p, primary_m = matches[0]
        phrase = extract_phrase(sentence, primary_m, primary_p.extract)
        if detector is not None and primary_p.extract == "after" and primary_p.id.split("-", 1)[0] in ("es", "fr", "de", "pt"):
            if phrase != shorten(sentence.strip(" " + chr(34) + "'“”?!.,:-"), 160):
                phrase = re.sub(r"^(?:por|para|pour|für|pela|pelo|per)\s+", "", phrase, flags=re.I)
                if primary_p.id == "de-would-pay-for":
                    phrase = re.sub(r"\s+(?:bezahlen|zahlen)$", "", phrase, flags=re.I)
        if sentence not in [q[1] for q in quotes]:
            quotes.append((primary_p.category, sentence))
        if phrase and phrase.lower() not in [w[1].lower() for w in wants]:
            wants.append((primary_p.category, phrase))

    if not categories:
        return None, filtered
    categories.sort(key=CATEGORIES.index)
    wants.sort(key=lambda w: CATEGORIES.index(w[0]))
    quotes.sort(key=lambda q: CATEGORIES.index(q[0]))
    return Detection(categories, patterns, [w[1] for w in wants], [q[1] for q in quotes]), ""


def detect(text: str, title: str = "") -> Optional[Detection]:
    return analyze(text, title)[0]


AGREEMENT = re.compile(
    r"(?:"
    r"\+\s?1(?:\s+(?:to|for)\s+(?:this|that))?"
    r"|same(?:\s+(?:here|for me|problem|issue|question|thing))?"
    r"|me too|ditto|this(?:\s+one)?"
    r"|i agree|agree|agreed|exactly|yes(?:\s+please)?"
    r"|i(?:'m| am) (?:also )?looking for (?:this|the same thing|something like this)(?: too| as well)?"
    r"|also looking for (?:this|the same thing)"
    r"|i (?:also )?(?:need|want) (?:this|that|one)(?: too| as well)?"
    r"|i (?:need|want) this too"
    r"|i(?:'d| would) (?:also )?(?:use|pay for|buy|love) (?:this|that|it)(?: too| as well)?"
    r"|i have (?:the )?same (?:problem|issue)"
    r"|following(?: this)?"
    r"|count me in|seconded|i second this"
    r")",
    re.I,
)


def is_agreement(text: str) -> bool:
    s = re.sub(r"\s+", " ", text.strip().lower())
    if not s or len(s) > 160:
        return False
    m = AGREEMENT.match(s)
    if not m:
        return False
    rest = s[m.end():]
    if rest and (rest[0].isalnum() or rest[0] == "_"):
        return False
    if re.search(r"\b(?:not|don't|doesn't|never|disagree|but|no|instead|already)\b", rest):
        return False
    rest = re.sub(r"[.!?,:;—\-\s👍❤️🙏🙌]+", " ", rest).strip()
    if not rest:
        return True
    return bool(AGREEMENT.fullmatch(re.sub(r"^(?:and|also|please)\s+", "", rest))) or rest in {
        "please", "too", "as well", "exactly", "here", "for me", "i'd pay for that",
        "and i'd pay for it", "i need this too",
    }
