from __future__ import annotations

import argparse
import json
import math
import os
import sys
import tempfile
from pathlib import Path
from typing import List, Optional

from . import __version__
from .analysis import deduplicate, run
from .compare import compare_reports, load_report, visible_report
from .detect import CATEGORIES, PATTERNS
from .detector import load_detector
from .fetch import DEFAULT_USER_AGENT, Client, Collector, default_cache_dir, normalize_subreddit
from .local import load
from .oauth import RedditOAuth
from .models import InputError, Item, parse_date, parse_since
from .report import render


def positive_int(value: str) -> int:
    try:
        n = int(value)
    except ValueError:
        raise argparse.ArgumentTypeError("expected a positive integer")
    if n <= 0:
        raise argparse.ArgumentTypeError("expected a positive integer")
    return n


def nonnegative_int(value: str) -> int:
    try:
        n = int(value)
    except ValueError:
        raise argparse.ArgumentTypeError("expected a non-negative integer")
    if n < 0:
        raise argparse.ArgumentTypeError("expected a non-negative integer")
    return n


def nonnegative_float(value: str) -> float:
    try:
        n = float(value)
    except ValueError:
        raise argparse.ArgumentTypeError("expected a non-negative number")
    if not math.isfinite(n) or n < 0:
        raise argparse.ArgumentTypeError("expected a finite non-negative number")
    return n


def fraction(value: str) -> float:
    n = nonnegative_float(value)
    if n <= 0 or n > 1:
        raise argparse.ArgumentTypeError("expected a number greater than 0 and at most 1")
    return n


def nonempty(value: str) -> str:
    if not value.strip():
        raise argparse.ArgumentTypeError("value cannot be empty")
    return value.strip()


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="demand-radar",
        description="Find and rank unmet tool and product demand in Hacker News, Reddit, and local files.",
        epilog="With no files or source, searches Hacker News. Use '-' to read stdin.",
    )
    p.add_argument("files", nargs="*", metavar="FILE", help="local JSONL, JSON, CSV, TXT, or Markdown files; '-' for stdin")
    p.add_argument("--version", action="version", version="%(prog)s " + __version__)
    p.add_argument("-s", "--source", action="append", choices=("hn", "reddit", "all"), help="online source; repeat to combine sources with each other or with local files")
    p.add_argument("--subreddit", action="append", default=[], help="Reddit subreddit; repeatable or comma-separated; also filters local files")
    p.add_argument("-q", "--query", action="append", type=nonempty, default=[], help="topic keywords; all words must match; repeat for OR")
    p.add_argument("--phrase", action="append", type=nonempty, default=[], help="custom online search phrase replacing the default demand phrases; repeatable")
    p.add_argument("--input-format", choices=("auto", "jsonl", "json", "csv", "txt"), default="auto", help="local input format (default: detect from extension or content)")
    p.add_argument("-f", "--format", choices=("table", "markdown", "md", "json", "csv"), default="table", help="output format (default: table)")
    p.add_argument("-o", "--output", metavar="FILE", help="write report to a file instead of stdout")
    p.add_argument("--save-items", metavar="FILE", help="save collected items as normalized JSONL for offline reuse")
    p.add_argument("--min-score", type=nonnegative_float, default=0.0, help="minimum score for each demand signal (default: 0)")
    p.add_argument("--since", help="only items since 24h, 7d, 2w, or an ISO date")
    p.add_argument("-n", "--limit", type=positive_int, default=20, help="maximum opportunities to show (default: 20)")
    p.add_argument("--category", action="append", choices=CATEGORIES, help="include only this category; repeatable")
    p.add_argument("--similarity", type=fraction, default=0.40, help="clustering similarity threshold, >0 to 1 (default: 0.40)")
    p.add_argument("--no-cluster", action="store_true", help="show each demand signal as a separate opportunity")
    p.add_argument("--half-life", type=nonnegative_float, default=30.0, help="recency half-life in days (default: 30)")
    p.add_argument("--as-of", help="reference date/time for reproducible scoring and relative filters")
    p.add_argument("--fetch-limit", type=positive_int, default=30, help="results per online search page (default: 30; Reddit max 100)")
    p.add_argument("--pages", type=positive_int, default=1, help="pages per online search (default: 1)")
    p.add_argument("--comments", type=nonnegative_int, default=5, metavar="N", help="maximum detected threads to fetch comments for; 0 disables (default: 5)")
    cache = p.add_mutually_exclusive_group()
    cache.add_argument("--no-cache", action="store_true", help="do not read or write the disk cache")
    cache.add_argument("--refresh", action="store_true", help="fetch fresh responses and replace cached copies")
    cache.add_argument("--offline", action="store_true", help="never access the network; use cached responses regardless of age")
    p.add_argument("--cache-dir", type=Path, help="cache directory (default: $XDG_CACHE_HOME/demand-radar or ~/.cache/demand-radar)")
    p.add_argument("--cache-ttl", type=nonnegative_float, default=24.0, metavar="HOURS", help="cache lifetime in hours (default: 24)")
    p.add_argument("--delay", type=nonnegative_float, help="minimum seconds between requests to the same host (default: Reddit 1.0, HN 0.3)")
    p.add_argument("--timeout", type=nonnegative_float, default=20.0, help="HTTP timeout in seconds (default: 20)")
    p.add_argument("--user-agent", type=nonempty, help="custom HTTP User-Agent (or set DEMAND_RADAR_USER_AGENT)")
    p.add_argument("--compare", metavar="FILE", help="compare with a previous JSON report to show new, growing, changed and unseen opportunities")
    p.add_argument("--save-report", metavar="FILE", help="save the current report as JSON for a later --compare; may use the same file as --compare")
    p.add_argument("--only-changes", action="store_true", help="with --compare, hide unchanged opportunities in table, Markdown or CSV output")
    p.add_argument("-l", "--language", action="append", default=[], metavar="LANG", help="detection languages: en, es, fr, de, pt, or all; repeatable or comma-separated (default: en)")
    p.add_argument("--patterns", metavar="FILE", help="JSON file with custom detection patterns, disabled patterns and exclusions")
    p.add_argument("--reddit-oauth", action="store_true", help="use Reddit's authenticated API with REDDIT_CLIENT_ID and REDDIT_CLIENT_SECRET")
    p.add_argument("--list-patterns", action="store_true", help="list detection patterns and exit")
    return p


def export_items(items: List[Item]) -> str:
    lines = []
    for item in deduplicate(items):
        data = {
            "id": item.id,
            "text": item.text,
            "source": item.source,
            "title": item.title,
            "url": item.url,
            "created_at": item.created,
            "score": item.score,
            "num_comments": item.comments,
            "author": item.author,
            "parent_id": item.parent_id,
            "subreddit": item.subreddit,
        }
        lines.append(json.dumps(data, ensure_ascii=False))
    return "".join(line + "\n" for line in lines)


def same_path(a: str, b: str) -> bool:
    pa, pb = Path(a), Path(b)
    if pa.resolve() == pb.resolve():
        return True
    try:
        return pa.exists() and pb.exists() and os.path.samefile(str(pa), str(pb))
    except OSError:
        return False


def write_snapshot(path: str, content: str) -> None:
    target = Path(path)
    temp = None
    try:
        fd, temp = tempfile.mkstemp(prefix=".demand-report-", suffix=".tmp", dir=str(target.parent))
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(content)
        os.replace(temp, str(target))
    finally:
        if temp and os.path.exists(temp):
            os.unlink(temp)


def check_destinations(args: argparse.Namespace) -> None:
    destinations = [d for d in (args.output, args.save_items, args.save_report) if d and d != "-"]
    resolved = [Path(d).resolve() for d in destinations]
    inputs = {Path(f).resolve() for f in args.files if f != "-"}
    if args.patterns is not None:
        inputs.add(Path(args.patterns).resolve())
    for dest in resolved:
        if dest in inputs:
            raise InputError("output file would overwrite an input file: %s" % dest)
        for src in inputs:
            try:
                if dest.exists() and src.exists() and os.path.samefile(str(dest), str(src)):
                    raise InputError("output file would overwrite an input file: %s" % dest)
            except OSError:
                pass
    if len(resolved) != len(set(resolved)):
        if args.save_report:
            raise InputError("--output, --save-items and --save-report must use different files")
        raise InputError("--output and --save-items must use different files")
    if args.save_report == "-":
        raise InputError("--save-report requires a file; use --format json for JSON on stdout")
    if args.compare:
        for dest in (args.output, args.save_items):
            if dest and dest != "-" and same_path(dest, args.compare):
                raise InputError("output file would overwrite the previous report: %s (use --save-report to replace it)" % dest)
    if args.save_items == "-" and (not args.output or args.output == "-"):
        raise InputError("--save-items - requires --output FILE for the report")


def main(argv: Optional[List[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        detector = load_detector(args.language, args.patterns) if args.language or args.patterns is not None else None
        if args.list_patterns:
            for pattern in (PATTERNS if detector is None else detector.patterns):
                print("%-20s %s" % (pattern.category, pattern.id))
            return 0
        if args.half_life <= 0:
            raise InputError("--half-life must be greater than zero")
        if args.timeout <= 0:
            raise InputError("--timeout must be greater than zero")
        if args.offline and args.no_cache:
            raise InputError("--offline cannot be combined with --no-cache")
        if args.files.count("-") > 1:
            raise InputError("stdin can only be read once")
        check_destinations(args)
        if args.only_changes and not args.compare:
            raise InputError("--only-changes requires --compare FILE")
        if args.only_changes and args.format == "json":
            raise InputError("--only-changes supports table, markdown and csv; JSON keeps the complete report")
        previous = load_report(args.compare) if args.compare is not None else None
        subreddits: List[str] = []
        for value in args.subreddit:
            for part in value.split(","):
                sub = normalize_subreddit(part)
                if sub.lower() not in [s.lower() for s in subreddits]:
                    subreddits.append(sub)

        import time
        now = parse_date(args.as_of) if args.as_of else time.time()
        if now is None:
            raise InputError("invalid --as-of")
        since = parse_since(args.since, now) if args.since else None

        sources: List[str] = []
        for source in args.source or []:
            for expanded in (("hn", "reddit") if source == "all" else (source,)):
                if expanded not in sources:
                    sources.append(expanded)
        if not args.source:
            if subreddits and not args.files:
                sources = ["reddit"]
            elif not args.files:
                sources = ["hn"]
        if subreddits and sources and "reddit" not in sources:
            raise InputError("--subreddit requires the reddit source when an online source is selected")

        reddit_auth = None
        if args.reddit_oauth:
            if "reddit" not in sources:
                raise InputError("--reddit-oauth requires --source reddit, --source all, or --subreddit selecting Reddit")
            reddit_auth = RedditOAuth.from_env(offline=args.offline)

        items: List[Item] = []
        for path in args.files:
            items.extend(load(path, args.input_format))

        warnings: List[str] = []
        failed = False
        if sources:
            user_agent = args.user_agent or os.environ.get("DEMAND_RADAR_USER_AGENT") or DEFAULT_USER_AGENT
            if "\n" in user_agent or "\r" in user_agent:
                raise InputError("User-Agent cannot contain newlines")
            client = Client(
                cache_dir=args.cache_dir or default_cache_dir(),
                ttl=args.cache_ttl * 3600,
                use_cache=not args.no_cache,
                refresh=args.refresh,
                offline=args.offline,
                delay=args.delay,
                user_agent=user_agent,
                timeout=args.timeout,
                reddit_auth=reddit_auth,
            )
            phrases = args.phrase
            if detector is not None and not phrases:
                phrases = detector.search_phrases
                if not phrases and not args.query:
                    raise InputError("custom regex patterns need a search phrase, --phrase or --query for online searches")
            collector = Collector(
                detector=detector,
                client=client,
                sources=sources,
                now=now,
                queries=args.query,
                phrases=phrases,
                subreddits=subreddits,
                since=since,
                pages=args.pages,
                fetch_limit=args.fetch_limit,
                comment_threads=args.comments,
            )
            items.extend(collector.collect())
            warnings.extend(collector.warnings)
            failed = collector.successes == 0 and bool(collector.warnings) and not args.files

        report = run(
            items,
            now=now,
            since=since,
            queries=args.query,
            subreddits=subreddits,
            categories=args.category,
            min_score=args.min_score,
            half_life=args.half_life,
            threshold=args.similarity,
            clustering=not args.no_cluster,
            limit=args.limit,
            keep_hn_with_subreddits="hn" in sources,
            detector=detector,
        )
        undated = report["stats"]["undated_excluded"]
        if undated:
            message = "%d undated items excluded by --since" % undated
            warnings.append(message)
            print("warning: " + message, file=sys.stderr)
        report["warnings"] = warnings
        snapshot = render(report, "json") if args.save_report else ""
        if previous is not None:
            report = compare_reports(previous, report, args.similarity)
            for message in report["comparison"]["warnings"]:
                print("warning: " + message, file=sys.stderr)
        if args.save_report and (failed or (sources and collector.warnings)):
            raise InputError(
                "online collection reported warnings; --save-report was not written. "
                "Retry, or run without --save-report to inspect partial results"
            )

        rendered = render(visible_report(report) if args.only_changes else report, args.format)
        if args.save_items:
            saved = export_items(items)
            if args.save_items == "-":
                sys.stdout.write(saved)
            else:
                Path(args.save_items).write_text(saved, encoding="utf-8")
        if args.save_report:
            write_snapshot(args.save_report, snapshot)
        if args.output and args.output != "-":
            with open(args.output, "w", encoding="utf-8", newline="") as f:
                f.write(rendered)
        else:
            sys.stdout.write(rendered)
        return 1 if failed else 0
    except (InputError, OSError, UnicodeError) as exc:
        print("demand-radar: error: %s" % exc, file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        print("demand-radar: interrupted", file=sys.stderr)
        return 130
    except BrokenPipeError:
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
