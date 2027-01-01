from __future__ import annotations

import math
import re
from collections import Counter
from dataclasses import dataclass, field, replace
from typing import Any, Dict, Iterable, List, Optional, Set, Tuple

from .detect import CATEGORIES, WEIGHTS, Detection, analyze, is_agreement, shorten
from .models import Item, digest, iso

STOPWORDS = set("""
a an the and or but if to for of in on at by with from as into onto about
i me my we our you your they their it its this that these those there here
is are was were be been being am do does did doing have has had having
can could would should will shall may might must
what which who whom why how when where any anyone anybody someone somebody
some all every each one more most much many very really so too just only
also other another out up down over again
wish wished want need needs looking search searching find know knows use using
recommend recommendations suggestion suggestions tool tools app apps application
applications software service services website websites site sites plugin plugins
good great simple free best easy decent better existing able get gets got
let lets allow allows help helps make makes build builds create creates
pay paid buy purchase willing happy please thanks actually even still
manually manual hand day days daily every week weekly month monthly hours hour
time spend spending tedious annoying frustrating tired sick hate
myself thing things way ways something anything people person
""".split())


def stem(word: str) -> str:
    if len(word) > 4 and word.endswith("ies"):
        return word[:-3] + "y"
    if len(word) > 5 and word.endswith("ing"):
        word = word[:-3]
        if len(word) > 3 and word[-1] == word[-2] and word[-1] not in "lsz":
            word = word[:-1]
    elif len(word) > 4 and word.endswith("ed") and not word.endswith("eed"):
        word = word[:-2]
    elif len(word) > 3 and word.endswith("es") and word[:-2].endswith(("ch", "sh", "x", "ss", "zz")):
        word = word[:-2]
    elif len(word) > 3 and word.endswith("s") and not word.endswith(("ss", "us", "is")):
        word = word[:-1]
    if len(word) > 4 and word.endswith("e"):
        word = word[:-1]
    return word


def tokens(text: str) -> List[str]:
    words = re.findall(r"[^\W_]+", text.lower().replace("'", ""), flags=re.UNICODE)
    return [stem(w) for w in words if w not in STOPWORDS and len(w) > 1]


def jaccard(a: Set[Any], b: Set[Any]) -> float:
    if not a and not b:
        return 0.0
    return len(a & b) / len(a | b)


def similarity(a: str, b: str) -> float:
    ta, tb = tokens(a), tokens(b)
    sa, sb = set(ta), set(tb)
    if not sa or not sb:
        return 1.0 if a.strip() and a.strip().lower() == b.strip().lower() else 0.0
    if ta == tb:
        return 1.0
    token_score = jaccard(sa, sb)
    shared = len(sa & sb)
    containment = shared / min(len(sa), len(sb)) if shared >= 2 else 0.0

    def shingles(ts: List[str]) -> Set[str]:
        text = " ".join(ts)
        return {text[i:i + 3] for i in range(max(0, len(text) - 2))}

    shingle_score = jaccard(shingles(ta), shingles(tb))
    return min(1.0, 0.45 * token_score + 0.35 * containment + 0.20 * shingle_score)


@dataclass
class Signal:
    item: Item
    detection: Detection
    score: float = 0.0
    agreements: int = 0
    agreement_quotes: List[Dict[str, str]] = field(default_factory=list)
    breakdown: Dict[str, float] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        i = self.item
        return {
            "id": i.id,
            "score": self.score,
            "categories": self.detection.categories,
            "patterns": self.detection.patterns,
            "wants": self.detection.wants,
            "quote": self.detection.quotes[0],
            "quotes": self.detection.quotes,
            "source": i.source,
            "url": i.url,
            "title": i.title,
            "subreddit": i.subreddit,
            "created_at": iso(i.created),
            "engagement": {"score": i.score, "comments": i.comments},
            "agreements": self.agreements,
            "agreement_replies": self.agreement_quotes,
            "score_breakdown": self.breakdown,
        }


def deduplicate(items: Iterable[Item]) -> List[Item]:
    result: Dict[str, Item] = {}
    for original in items:
        if original.text in ("[deleted]", "[removed]"):
            original = replace(original, text="")
        key = original.source + "\0" + original.id
        if key in result:
            old = result[key]
            result[key] = replace(
                old,
                text=old.text or original.text,
                title=old.title or original.title,
                url=old.url or original.url,
                created=old.created if old.created is not None else original.created,
                score=max(old.score, original.score),
                comments=max(old.comments, original.comments),
                author=old.author or original.author,
                parent_id=old.parent_id or original.parent_id,
                subreddit=old.subreddit or original.subreddit,
            )
        else:
            result[key] = replace(original)
    return list(result.values())


def score_signal(signal: Signal, now: float, half_life: float = 30.0) -> None:
    item = signal.item
    categories = signal.detection.categories
    base = max(WEIGHTS[c] for c in categories)
    extra = min(10.0, 5.0 * (len(categories) - 1))
    votes = min(20.0, 3.0 * math.log2(1.0 + max(0.0, item.score)))
    comments = min(12.0, 2.5 * math.log2(1.0 + max(0, item.comments)))
    agreement = min(30.0, 10.0 * math.log2(1.0 + signal.agreements))
    decay = 1.0
    if item.created is not None:
        age = max(0.0, (now - item.created) / 86400.0)
        decay = 0.25 + 0.75 * (0.5 ** (age / half_life))
    signal.score = round((base + extra + votes + comments + agreement) * decay, 2)
    signal.breakdown = {
        "base": round(base, 2),
        "additional_categories": round(extra, 2),
        "engagement_score": round(votes, 2),
        "engagement_comments": round(comments, 2),
        "agreement": round(agreement, 2),
        "recency_factor": round(decay, 4),
    }


def query_match(item: Item, queries: List[str]) -> bool:
    if not queries:
        return True
    haystack = (item.title + "\n" + item.text).lower()
    words = set(re.findall(r"[^\W_]+", haystack.replace("'", "")))
    stems = {stem(w) for w in words}
    for query in queries:
        terms = re.findall(r"[^\W_]+", query.lower().replace("'", ""))
        if terms and all(t in words or stem(t) in stems for t in terms):
            return True
    return False


def cluster_signals(signals: List[Signal], threshold: float = 0.40, enabled: bool = True) -> List[Dict[str, Any]]:
    groups: List[List[Signal]] = []
    for signal in sorted(signals, key=lambda s: (-s.score, s.item.id, s.item.source)):
        best = -1
        best_score = 0.0
        if enabled:
            for index, group in enumerate(groups):
                # Compare with the highest-scoring member to avoid chaining unrelated requests.
                representative = group[0]
                sim = max(
                    (similarity(a, b) for a in signal.detection.wants[:3] for b in representative.detection.wants[:3]),
                    default=0.0,
                )
                if sim >= threshold and sim > best_score:
                    best, best_score = index, sim
        if best < 0:
            groups.append([signal])
        else:
            groups[best].append(signal)

    clusters = []
    for group in groups:
        rep = group[0]
        supporters: Set[str] = set()
        for index, s in enumerate(group):
            author = s.item.author.strip().lower()
            if author and author not in ("[deleted]", "[removed]", "anonymous"):
                supporters.add(s.item.source + ":author:" + author)
            else:
                supporters.add(s.item.source + ":item:" + s.item.id + ":" + str(index))
        boost = min(30.0, 8.0 * math.log2(max(1, len(supporters))))
        categories = [c for c in CATEGORIES if any(c in s.detection.categories for s in group)]
        keyword_counts: Counter = Counter()
        for s in group:
            keyword_counts.update(set(tokens(s.detection.wants[0])))
        keywords = [word for word, _ in sorted(keyword_counts.items(), key=lambda kv: (-kv[1], kv[0]))[:6]]
        dates = [s.item.created for s in group if s.item.created is not None]
        clusters.append({
            "id": "opp-" + digest("|".join(sorted(s.item.source + ":" + s.item.id for s in group)))[:10],
            "title": shorten(rep.detection.wants[0], 120),
            "score": round(max(s.score for s in group) + boost, 2),
            "count": len(group),
            "distinct_authors_or_posts": len(supporters),
            "agreements": sum(s.agreements for s in group),
            "categories": categories,
            "keywords": keywords,
            "sources": sorted(set(s.item.source for s in group)),
            "latest_at": iso(max(dates)) if dates else None,
            "signals": [s.to_dict() for s in group],
        })
    clusters.sort(key=lambda c: (-c["score"], -c["count"], c["title"].lower(), c["id"]))
    for rank, cluster in enumerate(clusters, 1):
        cluster["rank"] = rank
    return clusters


def run(
    items: Iterable[Item],
    now: float,
    since: Optional[float] = None,
    queries: Optional[List[str]] = None,
    subreddits: Optional[List[str]] = None,
    categories: Optional[List[str]] = None,
    min_score: float = 0.0,
    half_life: float = 30.0,
    threshold: float = 0.40,
    clustering: bool = True,
    limit: int = 20,
    keep_hn_with_subreddits: bool = False,
    detector: Any = None,
) -> Dict[str, Any]:
    unique = deduplicate(items)
    by_key = {(item.source, item.id): item for item in unique}
    children: Dict[Tuple[str, str], List[Item]] = {}
    for item in unique:
        if item.parent_id:
            children.setdefault((item.source, item.parent_id), []).append(item)

    stats = {
        "items": len(unique),
        "filtered_advertisements": 0,
        "filtered_other": 0,
        "undated_excluded": 0,
        "signals": 0,
        "clusters": 0,
    }
    wanted_subs = {s.lower() for s in (subreddits or [])}
    signals: List[Signal] = []
    for item in unique:
        if since is not None:
            if item.created is None:
                stats["undated_excluded"] += 1
                continue
            if item.created < since:
                continue
        if wanted_subs and not (item.source == "hn" and keep_hn_with_subreddits):
            sub = item.subreddit
            current = item
            seen = {item.id}
            while not sub and current.parent_id and current.parent_id not in seen:
                seen.add(current.parent_id)
                parent = by_key.get((current.source, current.parent_id))
                if parent is None:
                    break
                current = parent
                sub = current.subreddit
            if sub.lower() not in wanted_subs:
                continue
        if not query_match(item, queries or []):
            continue
        detection, reason = analyze(item.text, item.title) if detector is None else detector.analyze(item.text, item.title)
        if detection is None:
            if reason == "advertisement or self-promotion":
                stats["filtered_advertisements"] += 1
            elif reason:
                stats["filtered_other"] += 1
            continue
        if categories and not set(categories).intersection(detection.categories):
            continue

        agreements = 0
        agreement_quotes = []
        counted_authors: Set[str] = set()
        for reply in children.get((item.source, item.id), []):
            if reply.id == item.id or not is_agreement(reply.text):
                continue
            author = reply.author.lower().strip()
            if author and author not in ("[deleted]", "[removed]"):
                if author == item.author.lower().strip() or author in counted_authors:
                    continue
                counted_authors.add(author)
            agreements += 1
            agreement_quotes.append({"text": reply.text, "url": reply.url})
        signal = Signal(item, detection, agreements=agreements, agreement_quotes=agreement_quotes)
        score_signal(signal, now, half_life)
        if signal.score >= min_score:
            signals.append(signal)

    clusters = cluster_signals(signals, threshold, clustering)
    stats["signals"] = len(signals)
    stats["clusters"] = len(clusters)
    return {
        "generated_at": iso(now),
        "stats": stats,
        "clusters": clusters[:limit],
        "warnings": [],
    }
