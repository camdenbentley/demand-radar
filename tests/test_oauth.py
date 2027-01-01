import base64
import json
import os
import tempfile
from pathlib import Path
from unittest.mock import patch

from helpers import NOW, Clock, OfflineTest, Response, http_error, listing, reddit_post

from demand_radar.fetch import Client, Collector, FetchError
from demand_radar.oauth import RedditOAuth, TOKEN_URL, NoRedirect, oauth_url

SEARCH = "https://www.reddit.com/search.json?q=tool"


class OAuthTests(OfflineTest):
    def setUp(self):
        super().setUp()
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.cache = Path(tmp.name)
        self.clock = Clock()
        self.calls = []
        self.fail_tokens = False
        self.unauthorized = 0
        self.token_data = None

    def opener(self, request, timeout):
        self.calls.append(request)
        if request.full_url == TOKEN_URL:
            if self.fail_tokens:
                raise http_error(401)
            n = sum(r.full_url == TOKEN_URL for r in self.calls)
            return Response(self.token_data if self.token_data is not None else {
                "access_token": "token-%d" % n, "token_type": "bearer", "expires_in": 3600,
            })
        if self.unauthorized:
            self.unauthorized -= 1
            raise http_error(401)
        if "/comments/" in request.full_url:
            return Response([listing([reddit_post()]), listing([])])
        return Response(listing([reddit_post(num_comments=0)]))

    def client(self, **kw):
        kw.setdefault("reddit_auth", RedditOAuth("client-id", "client-secret"))
        return Client(cache_dir=self.cache, delay=0, opener=self.opener,
                      sleep=self.clock.sleep, clock=self.clock.time, **kw)

    def test_token_request_cache_and_isolation(self):
        c = self.client()
        c.get(SEARCH)
        token, data = self.calls
        self.assertEqual(token.full_url, TOKEN_URL)
        self.assertEqual(token.get_method(), "POST")
        self.assertEqual(token.data, b"grant_type=client_credentials")
        expected = base64.b64encode(b"client-id:client-secret").decode()
        self.assertEqual(token.get_header("Authorization"), "Basic " + expected)
        self.assertEqual(data.full_url, "https://oauth.reddit.com/search?q=tool")
        self.assertEqual(data.get_header("Authorization"), "Bearer token-1")

        c.get(SEARCH + "&after=x")
        self.assertEqual(sum(r.full_url == TOKEN_URL for r in self.calls), 1)
        cached = "".join(p.read_text() for p in self.cache.iterdir())
        for secret in ("client-secret", "token-1", "client-id"):
            self.assertNotIn(secret, cached)

        hn = "https://hn.algolia.com/api/v1/search"
        c.get(hn)
        self.assertIsNone(self.calls[-1].get_header("Authorization"))

        self.calls.clear()
        offline = self.client(offline=True, reddit_auth=RedditOAuth())
        offline.get(SEARCH)
        self.assertEqual(self.calls, [])
        with self.assertRaises(FetchError):
            self.client(offline=True, reddit_auth=None).get(SEARCH)

        public = self.client(reddit_auth=None)
        public.get(SEARCH)
        self.assertEqual(self.calls[0].full_url, SEARCH)
        self.assertIsNone(self.calls[0].get_header("Authorization"))

    def test_expiry_and_single_refresh_after_401(self):
        c = self.client()
        c.get(SEARCH)
        self.clock.now += 3600
        c.get(SEARCH + "&page=2")
        self.assertEqual(self.calls[-1].get_header("Authorization"), "Bearer token-2")

        self.unauthorized = 1
        c.get(SEARCH + "&page=3")
        self.assertEqual(self.calls[-1].get_header("Authorization"), "Bearer token-3")

        self.calls.clear()
        self.unauthorized = 5
        with self.assertRaises(FetchError) as caught:
            c.get(SEARCH + "&page=4")
        self.assertTrue(caught.exception.blocked)
        self.assertEqual(len(self.calls), 3)
        self.assertTrue(all(r.full_url != SEARCH for r in self.calls))

    def test_token_failures_stop_reddit(self):
        for failure in ("http", "json"):
            with self.subTest(failure=failure):
                self.calls.clear()
                self.fail_tokens = failure == "http"
                self.token_data = {"error": "client-secret"} if failure == "json" else None
                c = self.client(use_cache=False)
                collector = Collector(c, ["reddit"], now=NOW, subreddits=["smallbusiness"])
                collector.client.warn = lambda msg: None
                self.assertEqual(collector.collect(), [])
                self.assertEqual(len(self.calls), 1)
                self.assertIn("reddit", collector.blocked)
                self.assertNotIn("client-secret", " ".join(collector.warnings))

    def test_authenticated_search_and_comments(self):
        c = self.client()
        collector = Collector(c, ["reddit"], now=NOW, subreddits=["freelance"], phrases=["is there a tool"], comment_threads=1)
        original = self.opener

        def with_comments(request, timeout):
            response = original(request, timeout)
            if "/search?" in request.full_url:
                return Response(listing([reddit_post(num_comments=1)]))
            return response

        c.opener = with_comments
        collector.collect()
        urls = [r.full_url for r in self.calls]
        self.assertTrue(any(u.startswith("https://oauth.reddit.com/r/freelance/search?") for u in urls))
        self.assertTrue(any(u.startswith("https://oauth.reddit.com/comments/") for u in urls))
        for r in self.calls[1:]:
            self.assertEqual(r.get_header("Authorization"), "Bearer token-1")

    def test_cli_credentials_and_usage(self):
        with patch.dict(os.environ, {}, clear=True):
            code, _, err = self.cli("--source", "reddit", "--reddit-oauth")
            self.assertEqual(code, 2)
            self.assertIn("REDDIT_CLIENT_ID", err)
            code, _, err = self.cli("--source", "reddit", "--reddit-oauth", "--offline", "--cache-dir", str(self.cache), "--phrase", "tool")
            self.assertEqual(code, 1)
        with patch.dict(os.environ, {"REDDIT_CLIENT_ID": "client-id", "REDDIT_CLIENT_SECRET": "client-secret"}, clear=True):
            code, _, err = self.cli("--source", "hn", "--reddit-oauth")
            self.assertEqual(code, 2)
            self.assertIn("--reddit-oauth requires", err)
            with patch("demand_radar.oauth.secure_open", side_effect=self.opener):
                code, out, err = self.cli("--source", "reddit", "--reddit-oauth", "--no-cache", "--delay", "0",
                                          "--phrase", "tool", "--comments", "0", "-f", "json")
            self.assertEqual(code, 0, err)
            self.assertEqual(json.loads(out)["stats"]["signals"], 1)
        with patch.dict(os.environ, {"REDDIT_CLIENT_ID": "only-one"}, clear=True):
            self.assertEqual(self.cli("--source", "reddit", "--reddit-oauth")[0], 2)

    def test_redirects_and_unrelated_urls(self):
        self.assertIsNone(NoRedirect().redirect_request(None, None, 302, "", {}, "https://example.com"))
        for url in ("https://www.reddit.com.example.com/search.json", "http://www.reddit.com/search.json", "https://example.com/"):
            self.assertEqual(oauth_url(url), url)
        self.assertNotIn("client-secret", repr(RedditOAuth("client-id", "client-secret")))
