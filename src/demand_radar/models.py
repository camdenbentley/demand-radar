from __future__ import annotations

import hashlib
import html
import math
import re
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Optional


class InputError(ValueError):
    """Invalid local input or command-line combination."""


@dataclass
class Item:
    id: str
    text: str
    source: str = "local"
    title: str = ""
    url: str = ""
    created: Optional[float] = None
    score: float = 0.0
    comments: int = 0
    author: str = ""
    parent_id: str = ""
    subreddit: str = ""


def digest(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


def clean(value: Any) -> str:
    if value is None:
        return ""
    text = str(value).replace("\r\n", "\n").replace("\r", "\n")
    text = re.sub(r"(?is)<(script|style)\b[^>]*>.*?</\1\s*>", "", text)
    text = re.sub(r"(?is)<blockquote\b[^>]*>.*?</blockquote\s*>", "\n", text)
    text = re.sub(r"(?i)<(?:p|br|div|li|ul|ol|pre|h[1-6])\b[^>]*>", "\n", text)
    text = re.sub(
        r"(?i)</?(?:a|b|i|em|strong|code|span|p|br|div|li|ul|ol|pre|h[1-6]|blockquote|sup|sub|del|s)\b[^>]*>",
        "",
        text,
    )
    text = html.unescape(text)
    text = text.replace("’", "'").replace("‘", "'").replace("\u00a0", " ")
    text = "".join(c for c in text if c in "\n\t" or (ord(c) >= 32 and ord(c) != 127))
    lines = [re.sub(r"[ \t]+", " ", line).strip() for line in text.split("\n")]
    return "\n".join(line for line in lines if line)


def parse_date(value: Any) -> Optional[float]:
    if value is None or value == "":
        return None
    if isinstance(value, bool):
        raise InputError("invalid date: %r" % (value,))
    try:
        if isinstance(value, (int, float)):
            number = float(value)
        else:
            s = str(value).strip()
            if not s:
                return None
            if re.fullmatch(r"-?\d+(?:\.\d+)?", s):
                number = float(s)
            else:
                if s.endswith(("Z", "z")):
                    s = s[:-1] + "+00:00"
                # Python 3.9 accepts only 3 or 6 fractional digits.
                s = re.sub(
                    r"\.(\d+)",
                    lambda m: "." + (m.group(1) + "000000")[:6],
                    s,
                    count=1,
                )
                dt = datetime.fromisoformat(s)
                if dt.tzinfo is None:
                    dt = dt.replace(tzinfo=timezone.utc)
                number = dt.timestamp()
        if not math.isfinite(number):
            raise ValueError("non-finite date")
        datetime.fromtimestamp(number, tz=timezone.utc)
        return number
    except (ValueError, OverflowError, OSError) as exc:
        raise InputError("invalid date: %r (use YYYY-MM-DD or an ISO timestamp)" % (value,)) from exc


def parse_since(value: str, now: float) -> float:
    m = re.fullmatch(r"(\d+(?:\.\d+)?)([hdw])", value.strip().lower())
    if m:
        units = {"h": 3600, "d": 86400, "w": 604800}
        return now - float(m.group(1)) * units[m.group(2)]
    try:
        result = parse_date(value)
    except InputError:
        result = None
    if result is None:
        raise InputError("invalid --since %r; use 24h, 7d, 2w, or YYYY-MM-DD" % value)
    return result


def iso(value: Optional[float]) -> Optional[str]:
    if value is None:
        return None
    return datetime.fromtimestamp(value, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def number(value: Any, name: str = "number") -> float:
    if value is None or value == "":
        return 0.0
    try:
        if isinstance(value, bool):
            raise ValueError()
        n = float(str(value).replace(",", "")) if isinstance(value, str) else float(value)
        if not math.isfinite(n):
            raise ValueError()
        return n
    except (TypeError, ValueError, OverflowError) as exc:
        raise InputError("invalid %s: %r" % (name, value)) from exc
