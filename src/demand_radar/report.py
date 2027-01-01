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
        out.extend(["No demand signals found.", ""])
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
            writer.writerow({k: spreadsheet_safe(v) for k, v in row.items()})
    return stream.getvalue()


def render(report: Dict[str, Any], fmt: str) -> str:
    if fmt == "table":
        return table(report)
    if fmt in ("markdown", "md"):
        return markdown(report)
    if fmt == "json":
        return json.dumps(report, indent=2, ensure_ascii=False) + "\n"
    if fmt == "csv":
        return csv_report(report)
    raise ValueError("unknown output format: %s" % fmt)
