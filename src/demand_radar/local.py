from __future__ import annotations

import csv
import io
import json
import sys
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional

from .models import InputError, Item, clean, digest, number, parse_date


def first(record: Dict[str, Any], names: Iterable[str], default: Any = None) -> Any:
    for name in names:
        if name in record and record[name] is not None and record[name] != "":
            return record[name]
    return default


TEXT_FIELDS = ("text", "body", "content", "selftext", "comment_text", "story_text", "comment", "post", "message")


def normalize(record: Any, fallback_id: str, source: str = "local") -> List[Item]:
    if isinstance(record, str):
        record = {"text": record}
    if not isinstance(record, dict):
        raise InputError("each record must be an object or a string")
    title = clean(record.get("title", ""))
    raw_text = first(record, TEXT_FIELDS, "")
    if not isinstance(raw_text, str):
        raise InputError("post text must be a string")
    text = clean(raw_text)
    if not text and not title and not any(k in record for k in (*TEXT_FIELDS, "title")):
        raise InputError("missing text field (expected one of: %s, title)" % ", ".join(TEXT_FIELDS))
    src = str(record.get("source") or source)
    raw_id = record.get("id")
    item_id = str(raw_id) if raw_id is not None and raw_id != "" else fallback_id
    parent = first(record, ("parent_id", "parent"), "")
    replies = record.get("replies", [])
    if isinstance(replies, str):
        if replies.strip():
            try:
                replies = json.loads(replies)
            except json.JSONDecodeError as exc:
                raise InputError("replies must be a JSON array") from exc
        else:
            replies = []
    if replies is None:
        replies = []
    if not isinstance(replies, list):
        raise InputError("replies must be a list")
    comments_value = first(record, ("num_comments", "comment_count", "comments"), len(replies))
    if isinstance(comments_value, list):
        comments_value = len(comments_value)
    item = Item(
        id=item_id,
        text=text,
        source=src,
        title=title,
        url=str(first(record, ("url", "link", "permalink"), "")),
        created=parse_date(first(record, ("created_at", "created_utc", "created_at_i", "created", "date", "timestamp"))),
        score=number(first(record, ("score", "points", "likes", "upvotes"), 0), "score"),
        comments=max(0, int(number(comments_value, "comments"))),
        author=str(record.get("author") or ""),
        parent_id=str(parent) if parent != "" else "",
        subreddit=str(record.get("subreddit") or ""),
    )
    if item.text in ("[deleted]", "[removed]") and not item.title:
        item.text = ""
    result = [item]
    for i, reply in enumerate(replies):
        if isinstance(reply, str):
            reply = {"text": reply}
        if not isinstance(reply, dict):
            raise InputError("each reply must be a string or an object")
        copied = dict(reply)
        copied["parent_id"] = item.id
        copied.setdefault("source", src)
        if "created_at" not in copied and item.created is not None and not any(
            k in copied for k in ("created", "created_utc", "date", "timestamp")
        ):
            copied["created_at"] = item.created
        result.extend(normalize(copied, "%s:reply:%d" % (item.id, i + 1), src))
    return result


def hackernews(data: Dict[str, Any]) -> Item:
    raw_id = first(data, ("objectID", "id"))
    if raw_id is None:
        raise InputError("Hacker News record has no id")
    tags = data.get("_tags") or []
    children = data.get("children") or []
    body = first(data, ("comment_text", "story_text", "text"), "")
    parent = data.get("parent_id")
    count = data.get("num_comments")
    if count is None:
        count = len(children) if isinstance(children, list) else 0
    return Item(
        id="hn:" + str(raw_id),
        text=clean(body),
        source="hn",
        title=clean(data.get("title") or ""),
        url="https://news.ycombinator.com/item?id=" + str(raw_id),
        created=parse_date(first(data, ("created_at_i", "created_at"))),
        score=number(data.get("points"), "points"),
        comments=max(0, int(number(count, "num_comments"))),
        author=str(data.get("author") or ""),
        parent_id="hn:" + str(parent) if parent is not None else "",
    )


def reddit(data: Dict[str, Any], kind: str = "t3") -> Item:
    raw_id = data.get("id")
    if raw_id is None:
        name = data.get("name", "")
        if isinstance(name, str) and "_" in name:
            kind, raw_id = name.split("_", 1)
        else:
            raise InputError("Reddit record has no id")
    fullname = str(data.get("name") or "%s_%s" % (kind, raw_id))
    parent = str(data.get("parent_id") or "")
    permalink = str(data.get("permalink") or "")
    if permalink.startswith("/"):
        url = "https://www.reddit.com" + permalink
    elif permalink.startswith(("https://", "http://")):
        url = permalink
    else:
        url = "https://www.reddit.com/comments/" + str(data.get("link_id", "t3_" + str(raw_id))).replace("t3_", "", 1) + "/"
    return Item(
        id="reddit:" + fullname,
        text=clean(first(data, ("selftext", "body"), "")),
        source="reddit",
        title=clean(data.get("title") or ""),
        url=url,
        created=parse_date(data.get("created_utc")),
        score=number(data.get("score", data.get("ups")), "score"),
        comments=max(0, int(number(data.get("num_comments"), "num_comments"))),
        author=str(data.get("author") or ""),
        parent_id="reddit:" + parent if parent else "",
        subreddit=str(data.get("subreddit") or ""),
    )


def is_reddit(data: Any) -> bool:
    if isinstance(data, list) and data:
        return all(is_reddit(x) for x in data)
    return isinstance(data, dict) and data.get("kind") in ("Listing", "t1", "t3") and isinstance(data.get("data"), dict)


def reddit_tree(data: Any) -> List[Item]:
    result: List[Item] = []
    stack = [data]
    while stack:
        node = stack.pop()
        if isinstance(node, list):
            stack.extend(reversed(node))
            continue
        if not isinstance(node, dict):
            continue
        kind = node.get("kind")
        payload = node.get("data")
        if not isinstance(payload, dict):
            continue
        if kind == "Listing":
            stack.append(payload.get("children") or [])
        elif kind in ("t1", "t3"):
            result.append(reddit(payload, kind))
            if isinstance(payload.get("replies"), dict):
                stack.append(payload["replies"])
    return result


def hn_tree(data: Dict[str, Any]) -> List[Item]:
    result: List[Item] = []
    stack = [data]
    while stack:
        node = stack.pop()
        if not isinstance(node, dict):
            continue
        result.append(hackernews(node))
        children = node.get("children") or []
        if isinstance(children, list):
            stack.extend(reversed([c for c in children if isinstance(c, dict)]))
    return result


def infer_format(content: str) -> str:
    stripped = content.lstrip("\ufeff \t\r\n")
    if not stripped:
        return "txt"
    if stripped[0] in "[{":
        try:
            json.loads(stripped)
            return "json"
        except json.JSONDecodeError:
            return "jsonl"
    first_line = stripped.splitlines()[0]
    try:
        header = [h.strip().lower() for h in next(csv.reader([first_line]))]
    except (csv.Error, StopIteration):
        header = []
    if len(header) > 1 and any(h in (*TEXT_FIELDS, "title") for h in header):
        return "csv"
    return "txt"


EXTENSIONS = {
    ".jsonl": "jsonl", ".ndjson": "jsonl", ".json": "json",
    ".csv": "csv", ".txt": "txt", ".md": "txt", ".markdown": "txt",
}


def parse_content(content: str, fmt: str, name: str = "<input>") -> List[Item]:
    content = content.lstrip("\ufeff")
    if fmt == "auto":
        fmt = infer_format(content)
    result: List[Item] = []

    def add(record: Any, location: str) -> None:
        try:
            text = record if isinstance(record, str) else json.dumps(record, sort_keys=True, ensure_ascii=False)
            result.extend(normalize(record, "local:" + digest(text)))
        except (InputError, TypeError, ValueError, RecursionError) as exc:
            raise InputError("%s:%s: %s" % (name, location, exc)) from exc

    if fmt == "jsonl":
        for n, line in enumerate(content.splitlines(), 1):
            if not line.strip():
                continue
            try:
                record = json.loads(line)
            except json.JSONDecodeError as exc:
                raise InputError("%s:%d: invalid JSON: %s" % (name, n, exc.msg)) from exc
            add(record, str(n))
    elif fmt == "json":
        try:
            data = json.loads(content)
        except json.JSONDecodeError as exc:
            raise InputError("%s:%d: invalid JSON: %s" % (name, exc.lineno, exc.msg)) from exc
        try:
            if is_reddit(data):
                return reddit_tree(data)
            if isinstance(data, dict) and isinstance(data.get("hits"), list):
                return [hackernews(h) for h in data["hits"]]
        except (InputError, AttributeError, TypeError) as exc:
            raise InputError("%s: %s" % (name, exc)) from exc
        if isinstance(data, dict) and isinstance(data.get("items"), list):
            data = data["items"]
        if not isinstance(data, list):
            data = [data]
        for n, record in enumerate(data, 1):
            add(record, "record %d" % n)
    elif fmt == "csv":
        try:
            reader = csv.DictReader(io.StringIO(content, newline=""))
            if not reader.fieldnames:
                if not content.strip():
                    return []
                raise InputError("%s: CSV has no header" % name)
            fields = [f.strip().lower() for f in reader.fieldnames]
            if not any(f in (*TEXT_FIELDS, "title") for f in fields):
                raise InputError("%s: CSV needs a text column (text, body, content, ...) or title" % name)
            reader.fieldnames = fields
            for row in reader:
                if None in row:
                    raise InputError("%s:%d: CSV row has more fields than the header" % (name, reader.line_num))
                clean_row = {k: v for k, v in row.items() if v is not None}
                add(clean_row, str(reader.line_num))
        except csv.Error as exc:
            raise InputError("%s: invalid CSV: %s" % (name, exc)) from exc
    elif fmt == "txt":
        import re
        normalized = content.replace("\r\n", "\n").replace("\r", "\n").strip()
        if re.search(r"\n\s*\n", normalized):
            blocks = re.split(r"\n\s*\n", normalized)
        else:
            blocks = normalized.splitlines()
        for n, block in enumerate(blocks, 1):
            if block.strip():
                add(block.strip(), "entry %d" % n)
    else:
        raise InputError("unsupported input format: %s" % fmt)
    return result


def load(path: str, fmt: str = "auto", stdin: Optional[Any] = None) -> List[Item]:
    if path == "-":
        stream = stdin if stdin is not None else sys.stdin
        try:
            content = stream.read()
        except (OSError, UnicodeError) as exc:
            raise InputError("stdin: %s" % exc) from exc
        return parse_content(content, fmt, "stdin")
    p = Path(path)
    try:
        with p.open("r", encoding="utf-8-sig", newline="") as f:
            content = f.read()
    except (OSError, UnicodeError) as exc:
        raise InputError("%s: %s" % (path, exc)) from exc
    if fmt == "auto":
        fmt = EXTENSIONS.get(p.suffix.lower(), "auto")
    return parse_content(content, fmt, path)
