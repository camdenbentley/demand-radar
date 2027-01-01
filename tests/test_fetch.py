import json
import tempfile
import urllib.error
from pathlib import Path
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from helpers import (NOW, Clock, OfflineTest, Response, hn_hit, http_error,
                     listing, reddit_comment, reddit_post)
from demand_radar.fetch import Client, Collector, FetchError, DEFAULT_USER_AGENT, reddit_period


class FetchTests(OfflineTest):
    def setUp(self):
        super().setUp()
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.clock = Clock()
        self.requests = []
        self.queue = []
        self.warnings = []

    def opener(self, request, timeout):
        self.requests.append(request)
        if not self.queue:
            raise AssertionError("unexpected request: " + request.full_url)
        value = self.queue.pop(0)
        if isinstance(value, Exception):
            raise value
        if isinstance(value, Response):
            return value
        return Response(value)

    def client(self, **kw):
        return Client(cache_dir=Path(self.tmp.name), sleep=self.clock.sleep, clock=self.clock.time,
                      opener=self.opener, warn=self.warnings.append, **kw)

    def collector(self, sources=None, client=None, **kw):
        options = dict(sources=sources or ["hn"], now=NOW, phrases=["is there a tool"], comment_threads=0)
        options.update(kw)
        return Collector(client or self.client(), **options)

    def params(self, index=0):
        return parse_qs(urlsplit(self.requests[index].full_url).query)

    def test_cache_persistence_and_expiry(self):
        url = "https://hn.algolia.com/api/v1/items/1"
        self.queue = [{"id": 1}, {"id": 2}]
        self.assertEqual(self.client().get(url), {"id": 1})
        c = self.client()
        self.assertEqual(c.get(url), {"id": 1})
        self.assertEqual(c.cache_hits, 1)
        self.clock.now += 86401
        self.assertEqual(self.client().get(url), {"id": 2})
        self.assertEqual(len(self.requests), 2)

    def test_offline_refresh_and_no_cache(self):
        url = "https://hn.algolia.com/api/v1/items/1"
        with self.assertRaises(FetchError):
            self.client(offline=True).get(url)
        self.queue = [{"v": 1}, {"v": 2}, {"v": 3}]
        self.client().get(url)
        self.clock.now += 999999
        self.assertEqual(self.client(offline=True).get(url), {"v": 1})
        self.assertEqual(self.client(refresh=True).get(url), {"v": 2})
        self.assertEqual(self.client(use_cache=False).get(url), {"v": 3})
        self.assertEqual(self.client(offline=True).get(url), {"v": 2})

    def test_corrupt_cache(self):
        url = "https://hn.algolia.com/api/v1/items/1"
        c = self.client()
        c.cache_path(url).write_text("broken", encoding="utf-8")
        self.queue = [{"ok": True}]
        self.assertEqual(c.get(url), {"ok": True})

    def test_cache_write_failure_is_nonfatal(self):
        p = Path(self.tmp.name) / "file"
        p.write_text("not a directory", encoding="utf-8")
        c = self.client()
        c.cache_dir = p
        self.queue = [{"ok": True}]
        self.assertEqual(c.get("https://hn.algolia.com/x"), {"ok": True})
        self.assertIn("could not write cache", self.warnings[0])

    def test_user_agent_and_throttling(self):
        self.queue = [{}, {}, {}]
        c = self.client()
        c.get("https://www.reddit.com/a")
        c.get("https://www.reddit.com/b")
        c.get("https://hn.algolia.com/c")
        self.assertEqual(self.requests[0].get_header("User-agent"), DEFAULT_USER_AGENT)
        self.assertEqual(self.clock.sleeps, [1.0])

    def test_retry_429(self):
        self.queue = [http_error(429, {"Retry-After": "3"}), {"ok": True}]
        self.assertEqual(self.client().get("https://www.reddit.com/a"), {"ok": True})
        self.assertEqual(len(self.requests), 2)
        self.assertGreaterEqual(sum(self.clock.sleeps), 3)

    def test_long_retry_after_stops(self):
        self.queue = [http_error(429, {"Retry-After": "120"})]
        c = self.collector(["reddit"], phrases=["one", "two"])
        self.assertEqual(c.collect(), [])
        self.assertEqual(len(self.requests), 1)
        self.assertIn("429", self.warnings[0])
        self.assertEqual(self.clock.sleeps, [])

    def test_reddit_header_rate_limit(self):
        self.queue = [Response({}, {"X-Ratelimit-Remaining": "0", "X-Ratelimit-Reset": "5"}), {}]
        c = self.client()
        c.get("https://www.reddit.com/a")
        c.get("https://www.reddit.com/b")
        self.assertEqual(self.clock.sleeps, [5.0])

    def test_forbidden_preserves_other_sources(self):
        self.queue = [
            {"hits": [hn_hit()], "nbPages": 1},
            http_error(403),
        ]
        c = self.collector(["hn", "reddit"])
        items = c.collect()
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0].source, "hn")
        self.assertIn("403", c.warnings[0])
        self.assertIn("reddit", c.blocked)

    def test_forbidden_stops_reddit(self):
        self.queue = [http_error(403)]
        c = self.collector(["reddit"], phrases=["one", "two", "three"])
        self.assertEqual(c.collect(), [])
        self.assertEqual(len(self.requests), 1)

    def test_html_response(self):
        self.queue = [Response(b"<html>blocked</html>")]
        c = self.collector(["reddit"], phrases=["one", "two"])
        self.assertEqual(c.collect(), [])
        self.assertIn("non-JSON", c.warnings[0])
        self.assertEqual(len(self.requests), 1)

    def test_network_and_server_retries(self):
        self.queue = [urllib.error.URLError("temporary"), http_error(503), {"ok": 1}]
        self.assertEqual(self.client().get("https://hn.algolia.com/a"), {"ok": 1})
        self.queue = [http_error(404)]
        with self.assertRaises(FetchError) as ctx:
            self.client().get("https://hn.algolia.com/missing")
        self.assertFalse(ctx.exception.blocked)

    def test_hn_search_pagination_and_comments(self):
        self.queue = [
            {"hits": [hn_hit("1", children=[2])], "nbPages": 2},
            {"hits": [hn_hit("3")], "nbPages": 2},
            {"id": 1, "text": "Is there a tool for tracking freelance invoices?", "author": "alice",
             "created_at_i": NOW, "children": [
                 {"id": 2, "text": "Same here!", "parent_id": 1, "author": "bob", "children": []}
             ]},
        ]
        c = self.collector(pages=2, comment_threads=1, since=NOW - 7 * 86400, fetch_limit=5)
        items = c.collect()
        self.assertEqual([i.id for i in items], ["hn:1", "hn:3", "hn:1", "hn:2"])
        self.assertEqual(items[-1].parent_id, "hn:1")
        p = self.params()
        self.assertEqual(p["query"], ['"is there a tool"'])
        self.assertEqual(p["hitsPerPage"], ["5"])
        self.assertIn("created_at_i>=", p["numericFilters"][0])
        self.assertEqual(self.params(1)["page"], ["1"])
        self.assertTrue(self.requests[0].full_url.startswith("https://hn.algolia.com/api/v1/search_by_date?"))

    def test_reddit_search_pagination_and_comments(self):
        nested = listing([reddit_comment("n", "nested", parent="t1_c1")])
        self.queue = [
            listing([reddit_post()], after="t3_abc"),
            listing([]),
            [listing([reddit_post()]), listing([reddit_comment("c1", "+1", replies=nested)])],
        ]
        c = self.collector(["reddit"], subreddits=["freelance"], pages=2, comment_threads=1,
                           queries=["invoices"])
        items = c.collect()
        self.assertEqual(urlsplit(self.requests[0].full_url).path, "/r/freelance/search.json")
        p = self.params()
        self.assertEqual(p["restrict_sr"], ["1"])
        self.assertEqual(p["sort"], ["new"])
        self.assertEqual(p["t"], ["month"])
        self.assertEqual(p["q"], ["invoices"])
        self.assertEqual(self.params(1)["after"], ["t3_abc"])
        self.assertEqual(urlsplit(self.requests[2].full_url).path, "/comments/abc.json")
        self.assertEqual(items[-1].id, "reddit:t1_n")
        self.assertEqual(items[-1].parent_id, "reddit:t1_c1")

    def test_global_reddit_and_disabled_comments(self):
        self.queue = [listing([reddit_post()])]
        items = self.collector(["reddit"]).collect()
        self.assertEqual(len(items), 1)
        self.assertEqual(urlsplit(self.requests[0].full_url).path, "/search.json")
        self.assertNotIn("restrict_sr", self.params())

    def test_malformed_remote_records(self):
        self.queue = [{"hits": [{}, hn_hit()], "nbPages": 1}]
        c = self.collector()
        self.assertEqual(len(c.collect()), 1)
        self.assertIn("malformed", c.warnings[0])
        self.queue = [{"unexpected": True}]
        c = self.collector(["reddit"])
        self.assertEqual(c.collect(), [])
        self.assertTrue(c.warnings)

    def test_reddit_periods(self):
        self.assertEqual(reddit_period(None, NOW), "month")
        self.assertEqual(reddit_period(NOW - 3600, NOW), "hour")
        self.assertEqual(reddit_period(NOW - 86400, NOW), "day")
        self.assertEqual(reddit_period(NOW - 7 * 86400, NOW), "week")
        self.assertEqual(reddit_period(NOW - 100 * 86400, NOW), "year")
        self.assertEqual(reddit_period(NOW - 1000 * 86400, NOW), "all")

    def test_cli_online_partial_and_total_failure(self):
        self.queue = [{"hits": [hn_hit()], "nbPages": 1}, http_error(403)]
        with patch("urllib.request.urlopen", side_effect=self.opener):
            code, out, err = self.cli("--source", "all", "--phrase", "is there a tool", "--comments", "0",
                                      "--no-cache", "--delay", "0", "-f", "json", "--as-of", "2026-12-31")
        self.assertEqual(code, 0, err)
        self.assertEqual(json.loads(out)["stats"]["signals"], 1)
        self.queue = [http_error(403)]
        with patch("urllib.request.urlopen", side_effect=self.opener):
            code, _, err = self.cli("--subreddit", "freelance", "--comments", "0", "--no-cache")
        self.assertEqual(code, 1)
        self.assertIn("403", err)

    def test_cli_default_source_and_offline_replay(self):
        self.queue = [{"hits": [hn_hit()], "nbPages": 1}]
        args = ["--phrase", "is there a tool", "--comments", "0", "--cache-dir", self.tmp.name,
                "-f", "json", "--as-of", "2026-12-31"]
        with patch("urllib.request.urlopen", side_effect=self.opener):
            code, a, err = self.cli(*args)
        self.assertEqual(code, 0, err)
        code, b, err = self.cli(*args, "--offline")
        self.assertEqual(code, 0, err)
        self.assertEqual(a, b)
