from __future__ import annotations

import csv
import html
import io
import json
import re
import shutil
from typing import Any, Dict, List

from .detect import shorten


def terminal(text: Any) -> str:
    return re.sub(r"[\x00-\x1f\x7f-\x9f]", " ", str(text))


def md(text: Any) -> str:
    s = html.escape(re.sub(r"\s+", " ", str(text)).strip(), quote=False)
    special = set("\\<>*_[]{}()#+!|") | {chr(96)}
    return "".join("\\" + c if c in special else c for c in s)


def link(url: str) -> str:
    if not url:
        return ""
    if url.startswith(("https://", "http://")):
        safe = url.replace(" ", "%20").replace("<", "%3C").replace(">", "%3E")
        safe = re.sub(r"[\r\n]", "", safe)
        return "<%s>" % safe
    return md(url)


def table(report: Dict[str, Any], width: int = 0) -> str:
    clusters = report["clusters"]
    stats = report["stats"]
    if not clusters:
        if report.get("comparison", {}).get("only_changes"):
            return "No changed opportunities to show.\n"
        return "No demand signals found (%d items scanned).\n" % stats["items"]
    width = width or shutil.get_terminal_size((120, 24)).columns
    width = max(70, min(width, 160))
    fixed = 4 + 6 + 5 + 4 + 25 + 5 * 2
    available = max(25, width - fixed)
    headers = ["#", "Score", "Posts", "Same", "Categories", "Opportunity"]
    rows = []
    for c in clusters:
        cats = ", ".join("pay" if x == "willingness-to-pay" else x for x in c["categories"])
        rows.append([
            str(c["rank"]), "%.1f" % c["score"], str(c["count"]), str(c["agreements"]),
            shorten(cats, 25), shorten(terminal(c["title"]), available),
        ])
    sizes = [max(len(headers[i]), *(len(r[i]) for r in rows)) for i in range(len(headers))]

    def line(row: List[str]) -> str:
        return "  ".join(
            value.rjust(sizes[i]) if i < 4 else value.ljust(sizes[i])
            for i, value in enumerate(row)
        ).rstrip()

    output = [line(headers), "  ".join("-" * size for size in sizes)]
    output.extend(line(row) for row in rows)
    output.extend([
        "",
        "%d opportunities shown; %d demand signals from %d items."
        % (len(clusters), stats["signals"], stats["items"]),
        "",
        "Representative quotes:",
    ])
    for c in clusters:
        s = c["signals"][0]
        output.append('%d. "%s"' % (c["rank"], shorten(terminal(s["quote"]), 180)))
        if s["url"]:
            output.append("   " + terminal(s["url"]))
    return "\n".join(output) + "\n"


def markdown(report: Dict[str, Any]) -> str:
    stats = report["stats"]
    out = [
        "# Demand radar",
        "",
        "Generated: %s" % report["generated_at"],
        "",
        "%d demand signals from %d items; showing %d of %d opportunities."
        % (stats["signals"], stats["items"], len(report["clusters"]), stats["clusters"]),
        "",
    ]
    if not report["clusters"]:
        message = "No changed opportunities to show." if report.get("comparison", {}).get("only_changes") else "No demand signals found."
        out.extend([message, ""])
    else:
        out.extend([
            "| # | Opportunity | Score | Posts | Agreement replies |",
            "|---|---|---:|---:|---:|",
        ])
        for c in report["clusters"]:
            out.append("| %d | %s | %.1f | %d | %d |" % (
                c["rank"], md(c["title"]), c["score"], c["count"], c["agreements"]
            ))
        out.append("")
    for c in report["clusters"]:
        out.extend([
            "## %d. %s" % (c["rank"], md(c["title"])),
            "",
            "**Score:** %.1f · **Categories:** %s · **Sources:** %s" % (
                c["score"], ", ".join(c["categories"]), ", ".join(md(s) for s in c["sources"])
            ),
            "",
        ])
        for s in c["signals"][:3]:
            out.extend(["> " + md(s["quote"]), ""])
            details = "%s · score %.1f · %d agreement replies" % (md(s["source"]), s["score"], s["agreements"])
            if s["created_at"]:
                details += " · " + s["created_at"][:10]
            if s["url"]:
                details += " · " + link(s["url"])
            out.extend(["— " + details, ""])
        if len(c["signals"]) > 3:
            out.extend(["Other source posts:", ""])
            for s in c["signals"][3:]:
                out.append("- %s %s" % (md(shorten(s["quote"], 120)), link(s["url"])))
            out.append("")
    if report.get("warnings"):
        out.extend(["## Warnings", ""])
        out.extend("- " + md(w) for w in report["warnings"])
        out.append("")
    return "\n".join(out).rstrip() + "\n"


def spreadsheet_safe(value: Any) -> Any:
    if isinstance(value, str):
        if value.lstrip().startswith(("=", "+", "-", "@")) or value.startswith(("\t", "\r", "\n")):
            return "'" + value
    return value


def csv_report(report: Dict[str, Any]) -> str:
    stream = io.StringIO(newline="")
    fields = [
        "rank", "cluster_id", "opportunity", "cluster_score", "cluster_posts",
        "item_id", "signal_score", "categories", "source", "created_at",
        "agreements", "url", "quote",
    ]
    if report.get("comparison"):
        fields.extend(["change", "score_delta"])
    writer = csv.DictWriter(stream, fieldnames=fields, lineterminator="\n")
    writer.writeheader()
    for c in report["clusters"]:
        for s in c["signals"]:
            row = {
                "rank": c["rank"],
                "cluster_id": c["id"],
                "opportunity": c["title"],
                "cluster_score": c["score"],
                "cluster_posts": c["count"],
                "item_id": s["id"],
                "signal_score": s["score"],
                "categories": ";".join(s["categories"]),
                "source": s["source"],
                "created_at": s["created_at"] or "",
                "agreements": s["agreements"],
                "url": s["url"],
                "quote": s["quote"],
            }
            if report.get("comparison"):
                change = c.get("change", {})
                row["change"] = change.get("status", "")
                delta = change.get("score_delta")
                row["score_delta"] = "" if delta is None else delta
            writer.writerow({k: spreadsheet_safe(v) for k, v in row.items()})
    if report.get("comparison"):
        for e in report["comparison"]["opportunities"]:
            if e["status"] == "not_seen":
                s = e["removed_signals"][0] if e["removed_signals"] else {}
                row = {
                    "cluster_id": e["previous_cluster_id"],
                    "opportunity": e["title"],
                    "cluster_score": e["previous_score"],
                    "cluster_posts": e["previous_count"],
                    "item_id": s.get("id", ""),
                    "source": s.get("source", ""),
                    "url": s.get("url", ""),
                    "quote": s.get("quote", ""),
                    "change": "not_seen",
                    "score_delta": "",
                }
                writer.writerow({k: spreadsheet_safe(v) for k, v in row.items()})
    return stream.getvalue()


STATUS_LABELS = {
    "new": "New",
    "growing": "Growing",
    "changed": "Changed",
    "unchanged": "Unchanged",
    "not_seen": "Not seen",
}


def comparison_text(report: Dict[str, Any], markdown_output: bool = False) -> str:
    comparison = report.get("comparison")
    if not comparison:
        return ""
    escape = md if markdown_output else terminal
    summary = comparison["summary"]
    out = [
        "## Changes since previous report" if markdown_output else "Changes since previous report",
        "",
        "Previous: %s; current: %s." % (escape(comparison["previous_generated_at"]), escape(comparison["current_generated_at"])),
        "",
    ]
    out.append(", ".join("%d %s" % (summary.get(k, 0), label.lower()) for k, label in STATUS_LABELS.items()) + ".")
    out.append("")
    entries = comparison["opportunities"]
    if not entries:
        out.extend(["No changes to show." if comparison.get("only_changes") else "No opportunities in either report.", ""])
    elif markdown_output:
        out.extend([
            "| Change | Opportunity | Score | Score change | New posts |",
            "|---|---|---:|---:|---:|",
        ])
        for e in entries:
            out.append("| %s | %s | %s | %s | %d |" % (
                STATUS_LABELS[e["status"]], md(e["title"]),
                "%.1f" % e["score"] if e["score"] is not None else "-",
                "%+.1f" % e["score_delta"] if e["score_delta"] is not None else "-",
                len(e["new_signals"]),
            ))
        out.append("")
    else:
        for e in entries:
            delta = " (score %+.1f)" % e["score_delta"] if e["score_delta"] is not None else ""
            out.append("- %s: %s%s; new posts: %d" % (
                STATUS_LABELS[e["status"]], shorten(terminal(e["title"]), 120), delta, len(e["new_signals"])
            ))
            if e["status"] == "not_seen" and e.get("url"):
                out.append("  " + terminal(e["url"]))
        out.append("")
    if markdown_output:
        for e in entries:
            if e["status"] == "not_seen" and e.get("url"):
                out.append("- Previously seen: %s · %s" % (md(e["title"]), link(e["url"])))
        if any(e["status"] == "not_seen" and e.get("url") for e in entries):
            out.append("")
    if summary.get("not_seen"):
        out.extend(["Not seen means absent from the current report, not necessarily resolved.", ""])
    for warning in comparison.get("warnings", []):
        out.append(("> Warning: " if markdown_output else "Warning: ") + escape(warning))
    if comparison.get("warnings"):
        out.append("")
    return "\n".join(out) + "\n"


def render(report: Dict[str, Any], fmt: str) -> str:
    if report.get("comparison") and fmt in ("table", "markdown", "md"):
        if fmt == "table":
            return comparison_text(report) + table(report)
        base = markdown(report)
        head, sep, rest = base.partition("\n\n")
        return head + sep + comparison_text(report, True) + rest if sep else base + "\n" + comparison_text(report, True)
    if fmt == "table":
        return table(report)
    if fmt in ("markdown", "md"):
        return markdown(report)
    if fmt == "json":
        return json.dumps(report, indent=2, ensure_ascii=False) + "\n"
    if fmt == "csv":
        return csv_report(report)
    raise ValueError("unknown output format: %s" % fmt)
