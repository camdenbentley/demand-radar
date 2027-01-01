from __future__ import annotations

import copy
import json
import math
from pathlib import Path
from typing import Any, Dict, List, Set, Tuple

from .analysis import similarity
from .models import InputError, parse_date


def _number(value: Any, label: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise InputError("%s must be a number" % label)
    try:
        result = float(value)
    except OverflowError as exc:
        raise InputError("%s is out of range" % label) from exc
    if not math.isfinite(result):
        raise InputError("%s must be finite" % label)
    return result


def _signal_key(signal: Dict[str, Any]) -> Tuple[str, str]:
    return (str(signal["source"]), str(signal["id"]))


def _keys(cluster: Dict[str, Any]) -> Set[Tuple[str, str]]:
    return {_signal_key(s) for s in cluster["signals"]}


def load_report(path: str) -> Dict[str, Any]:
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8-sig"))
        if not isinstance(data, dict) or not isinstance(data.get("clusters"), list):
            raise InputError("expected a demand-radar report saved with --format json or --save-report")
        if not isinstance(data.get("generated_at"), str) or parse_date(data["generated_at"]) is None:
            raise InputError("missing or invalid generated_at")
        stats = data.get("stats", {})
        if not isinstance(stats, dict):
            raise InputError("invalid stats")
        if "clusters" in stats and (isinstance(stats["clusters"], bool) or not isinstance(stats["clusters"], int)):
            raise InputError("invalid stats.clusters")
        for ci, c in enumerate(data["clusters"], 1):
            label = "opportunity %d" % ci
            if not isinstance(c, dict):
                raise InputError("%s is not an object" % label)
            if not isinstance(c.get("id"), str) or not isinstance(c.get("title"), str):
                raise InputError("%s needs a string id and title" % label)
            _number(c.get("score"), label + " score")
            _number(c.get("agreements", 0), label + " agreements")
            signals = c.get("signals")
            if not isinstance(signals, list) or not signals:
                raise InputError("%s needs a non-empty signals list" % label)
            for s in signals:
                if not isinstance(s, dict):
                    raise InputError("%s contains an invalid signal" % label)
                for field in ("id", "source"):
                    if isinstance(s.get(field), bool) or not isinstance(s.get(field), (str, int)):
                        raise InputError("%s has a signal without %s" % (label, field))
                for field in ("quote", "url"):
                    if not isinstance(s.get(field, ""), str):
                        raise InputError("%s has a signal with invalid %s" % (label, field))
                wants = s.get("wants", [])
                if not isinstance(wants, list) or any(not isinstance(w, str) for w in wants):
                    raise InputError("%s has a signal with invalid wants" % label)
        warnings = data.get("warnings", [])
        if not isinstance(warnings, list) or any(not isinstance(w, str) for w in warnings):
            raise InputError("invalid warnings")
        return data
    except (json.JSONDecodeError, InputError, UnicodeError, RecursionError) as exc:
        raise InputError("%s: cannot compare previous report: %s" % (path, exc)) from exc


def _phrases(cluster: Dict[str, Any]) -> List[str]:
    phrases = [cluster["title"]]
    for s in cluster["signals"][:3]:
        for want in s.get("wants", [])[:3]:
            if want not in phrases:
                phrases.append(want)
    return phrases


def _brief(signal: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "id": signal["id"],
        "source": signal["source"],
        "quote": signal.get("quote", ""),
        "url": signal.get("url", ""),
    }


def compare_reports(previous: Dict[str, Any], current: Dict[str, Any], threshold: float = 0.40) -> Dict[str, Any]:
    old = previous["clusters"]
    new = current["clusters"]
    old_keys = [_keys(c) for c in old]
    new_keys = [_keys(c) for c in new]
    all_previous = set().union(*old_keys) if old_keys else set()

    candidates = []
    for ni, c in enumerate(new):
        for oi, p in enumerate(old):
            shared = old_keys[oi] & new_keys[ni]
            if shared:
                # Shared posts take priority over text similarity, even if the representative post changed.
                priority = 2.0 + len(shared) / len(old_keys[oi] | new_keys[ni])
                method = "shared-posts"
            else:
                sim = max(
                    (similarity(a, b) for a in _phrases(c) for b in _phrases(p)),
                    default=0.0,
                )
                if sim < threshold:
                    continue
                priority = sim
                method = "similarity"
            candidates.append((-priority, ni, oi, method))
    candidates.sort()

    matched: Dict[int, Tuple[int, str]] = {}
    used: Set[int] = set()
    for _, ni, oi, method in candidates:
        if ni not in matched and oi not in used:
            matched[ni] = (oi, method)
            used.add(oi)

    entries = []
    summary = {"new": 0, "growing": 0, "changed": 0, "unchanged": 0, "not_seen": 0}
    counted_new: Set[Tuple[str, str]] = set()
    for ni, c in enumerate(new):
        added = []
        for s in c["signals"]:
            key = _signal_key(s)
            if key not in all_previous and key not in counted_new:
                counted_new.add(key)
                added.append(_brief(s))
        entry: Dict[str, Any] = {
            "cluster_id": c["id"],
            "title": c["title"],
            "status": "new",
            "previous_cluster_id": None,
            "matched_by": None,
            "previous_score": None,
            "score": c["score"],
            "score_delta": None,
            "previous_count": 0,
            "count": len(c["signals"]),
            "agreement_delta": c.get("agreements", 0),
            "new_signals": added,
            "removed_signals": [],
            "url": c["signals"][0].get("url", ""),
        }
        if ni in matched:
            oi, method = matched[ni]
            p = old[oi]
            removed = [_brief(s) for s in p["signals"] if _signal_key(s) not in new_keys[ni]]
            delta = c.get("agreements", 0) - p.get("agreements", 0)
            if added or delta > 0:
                status = "growing"
            elif old_keys[oi] != new_keys[ni] or delta != 0:
                status = "changed"
            else:
                status = "unchanged"
            entry.update({
                "status": status,
                "previous_cluster_id": p["id"],
                "matched_by": method,
                "previous_score": p["score"],
                "score_delta": round(c["score"] - p["score"], 2),
                "previous_count": len(p["signals"]),
                "agreement_delta": delta,
                "removed_signals": removed,
            })
        entries.append(entry)
        summary[entry["status"]] += 1

    for oi, p in enumerate(old):
        if oi in used:
            continue
        entries.append({
            "cluster_id": None,
            "title": p["title"],
            "status": "not_seen",
            "previous_cluster_id": p["id"],
            "matched_by": None,
            "previous_score": p["score"],
            "score": None,
            "score_delta": None,
            "previous_count": len(p["signals"]),
            "count": 0,
            "agreement_delta": -p.get("agreements", 0),
            "new_signals": [],
            "removed_signals": [_brief(s) for s in p["signals"]],
            "url": p["signals"][0].get("url", ""),
        })
        summary["not_seen"] += 1

    result = copy.deepcopy(current)
    by_id = {e["cluster_id"]: e for e in entries if e["cluster_id"] is not None}
    for c in result["clusters"]:
        e = by_id[c["id"]]
        c["change"] = {
            "status": e["status"],
            "previous_score": e["previous_score"],
            "score_delta": e["score_delta"],
            "new_signals": len(e["new_signals"]),
        }
    result["comparison"] = {
        "previous_generated_at": previous["generated_at"],
        "current_generated_at": current["generated_at"],
        "summary": summary,
        "warnings": [],
        "opportunities": entries,
    }
    for name, report in (("previous", previous), ("current", current)):
        total = report.get("stats", {}).get("clusters", len(report["clusters"]))
        if total > len(report["clusters"]):
            result["comparison"]["warnings"].append(
                "%s report shows %d of %d opportunities; comparison may label hidden opportunities incorrectly; "
                "increase --limit to save all opportunities" % (name, len(report["clusters"]), total)
            )
    if previous.get("warnings"):
        result["comparison"]["warnings"].append(
            "previous report contains %d warning(s); review it before relying on this comparison"
            % len(previous["warnings"])
        )
    return result


def visible_report(report: Dict[str, Any]) -> Dict[str, Any]:
    result = copy.deepcopy(report)
    result["clusters"] = [c for c in result["clusters"] if c.get("change", {}).get("status") != "unchanged"]
    result["comparison"]["opportunities"] = [
        e for e in result["comparison"]["opportunities"] if e["status"] != "unchanged"
    ]
    result["comparison"]["only_changes"] = True
    return result
