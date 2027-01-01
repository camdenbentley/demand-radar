import io
import json
import sys
import unittest
import urllib.error
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from demand_radar.cli import main
from demand_radar.models import parse_date

NOW = parse_date("2026-12-31T00:00:00Z")


class OfflineTest(unittest.TestCase):
    def setUp(self):
        super().setUp()
        for name in ("socket.socket.connect", "socket.create_connection", "socket.getaddrinfo"):
            guard = patch(name, side_effect=AssertionError("network access is forbidden in tests"))
            guard.start()
            self.addCleanup(guard.stop)

    def cli(self, *args, stdin=""):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err), patch("sys.stdin", io.StringIO(stdin)):
            try:
                code = main(list(args))
            except SystemExit as exc:
                code = exc.code
        return code, out.getvalue(), err.getvalue()


class Response:
    def __init__(self, data, headers=None):
        self.raw = data if isinstance(data, bytes) else json.dumps(data).encode("utf-8")
        self.headers = headers or {}

    def read(self, size=-1):
        return self.raw if size < 0 else self.raw[:size]

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


def http_error(code, headers=None):
    return urllib.error.HTTPError("https://example.com", code, "error", headers or {}, io.BytesIO(b""))


class Clock:
    def __init__(self):
        self.now = float(NOW)
        self.sleeps = []

    def time(self):
        return self.now

    def sleep(self, seconds):
        self.sleeps.append(seconds)
        self.now += seconds


def reddit_post(id="abc", title="Invoice tracking", body="Is there a tool for tracking freelance invoices?", **extra):
    data = {
        "id": id,
        "name": "t3_" + id,
        "title": title,
        "selftext": body,
        "score": 20,
        "num_comments": 2,
        "created_utc": NOW - 3600,
        "permalink": "/r/freelance/comments/%s/invoice/" % id,
        "author": "alice",
        "subreddit": "freelance",
    }
    data.update(extra)
    return {"kind": "t3", "data": data}


def reddit_comment(id, body, parent="t3_abc", author="bob", replies=""):
    return {
        "kind": "t1",
        "data": {
            "id": id,
            "name": "t1_" + id,
            "body": body,
            "parent_id": parent,
            "author": author,
            "score": 1,
            "created_utc": NOW - 1800,
            "subreddit": "freelance",
            "permalink": "/r/freelance/comments/abc/invoice/%s/" % id,
            "replies": replies,
        },
    }


def listing(children, after=None):
    return {"kind": "Listing", "data": {"children": children, "after": after}}


def hn_hit(id="1", text="Is there a tool for tracking freelance invoices?", **extra):
    data = {
        "objectID": str(id),
        "comment_text": text,
        "created_at_i": NOW - 3600,
        "author": "alice",
        "children": [],
    }
    data.update(extra)
    return data
