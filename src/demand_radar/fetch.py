from __future__ import annotations

import email.utils
import hashlib
import json
import os
import re
import socket
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Set

from . import __version__
from .detect import detect
from .local import hackernews, hn_tree, reddit_tree
from .models import InputError, Item

DEFAULT_USER_AGENT = "demand-radar/%s (https://github.com/camdenbentley/demand-radar)" % __version__
DEFAULT_PHRASES = (
    "is there a tool",
    "I wish there was",
    "I'd pay for",
    "someone should build",
    "anyone know an app",
    "manually every day",
)
MAX_RESPONSE = 10 * 1024 * 1024


class FetchError(Exception):
    def __init__(self, message: str, blocked: bool = False):
        super().__init__(message)
        self.blocked = blocked


def default_cache_dir() -> Path:
    root = os.environ.get("XDG_CACHE_HOME")
    if root and os.path.isabs(root):
        return Path(root) / "demand-radar"
    return Path.home() / ".cache" / "demand-radar"


def retry_after(value: Optional[str], fallback: float) -> float:
    if value:
        try:
            return max(0.0, float(value))
        except ValueError:
            try:
                dt = email.utils.parsedate_to_datetime(value)
                return max(0.0, dt.timestamp() - time.time())
            except (TypeError, ValueError, OverflowError):
                pass
    return fallback


class Client:
    def __init__(
        self,
        cache_dir: Optional[Path] = None,
        ttl: float = 86400,
        use_cache: bool = True,
        refresh: bool = False,
        offline: bool = False,
        delay: Optional[float] = None,
        user_agent: str = DEFAULT_USER_AGENT,
        timeout: float = 20,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.time,
        opener: Optional[Callable[..., Any]] = None,
        warn: Optional[Callable[[str], None]] = None,
        reddit_auth: Optional[Any] = None,
    ):
        self.reddit_auth = reddit_auth
        self.cache_dir = Path(cache_dir) if cache_dir is not None else default_cache_dir()
        self.ttl = ttl
        self.use_cache = use_cache
        self.refresh = refresh
        self.offline = offline
        self.delay = delay
        self.user_agent = user_agent
        self.timeout = timeout
        self.sleep = sleep
        self.clock = clock
        self.opener = opener or urllib.request.urlopen
        self.warn = warn or (lambda msg: print("warning: " + msg, file=sys.stderr))
        self.last_request: Dict[str, float] = {}
        self.host_wait: Dict[str, float] = {}
        self.requests = 0
        self.cache_hits = 0
        self.cache_warned = False
        self.memory: Dict[str, Any] = {}

    def cache_path(self, url: str) -> Path:
        return self.cache_dir / (hashlib.sha256(url.encode("utf-8")).hexdigest() + ".json")

    def _read_cache(self, url: str) -> Optional[Dict[str, Any]]:
        if not self.use_cache or (self.refresh and not self.offline):
            return None
        try:
            with self.cache_path(url).open("r", encoding="utf-8") as f:
                entry = json.load(f)
            if not isinstance(entry, dict) or entry.get("url") != url or "data" not in entry:
                return None
            age = self.clock() - float(entry["fetched_at"])
            if not self.offline and (age < 0 or age >= self.ttl):
                return None
            return entry
        except (OSError, ValueError, KeyError, TypeError):
            return None

    def _write_cache(self, url: str, data: Any) -> None:
        if not self.use_cache:
            return
        temp = None
        try:
            self.cache_dir.mkdir(parents=True, exist_ok=True)
            fd, temp = tempfile.mkstemp(prefix=".demand-", suffix=".tmp", dir=str(self.cache_dir))
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump({"url": url, "fetched_at": self.clock(), "data": data}, f, ensure_ascii=False)
            os.replace(temp, str(self.cache_path(url)))
        except OSError as exc:
            if not self.cache_warned:
                self.warn("could not write cache: %s" % exc)
                self.cache_warned = True
            if temp:
                try:
                    os.unlink(temp)
                except OSError:
                    pass

    def _throttle(self, host: str) -> None:
        wait = self.host_wait.pop(host, 0.0)
        interval = self.delay if self.delay is not None else (1.0 if host.endswith("reddit.com") else 0.3)
        if host in self.last_request:
            wait = max(wait, interval - (self.clock() - self.last_request[host]))
        if wait > 30:
            raise FetchError("%s rate limit requires waiting %.0f seconds; try again later" % (host, wait), blocked=True)
        if wait > 0:
            self.sleep(wait)
        self.last_request[host] = self.clock()

    def open_secure(self, request: urllib.request.Request) -> Any:
        from .oauth import secure_open
        if self.opener is urllib.request.urlopen:
            return secure_open(request, timeout=self.timeout)
        return self.opener(request, timeout=self.timeout)

    def get(self, url: str) -> Any:
        if self.reddit_auth is not None:
            from .oauth import oauth_url
            url = oauth_url(url)
        if url in self.memory:
            self.cache_hits += 1
            return self.memory[url]
        cached = self._read_cache(url)
        if cached is not None:
            self.cache_hits += 1
            self.memory[url] = cached["data"]
            return cached["data"]
        if self.offline:
            raise FetchError("offline mode: response is not cached for %s" % url)

        host = urllib.parse.urlsplit(url).netloc
        authenticated = self.reddit_auth is not None and url.startswith("https://oauth.reddit.com/")
        refreshed = False
        last_error = "request failed"
        attempt = -1
        skip_increment = False
        while True:
            if not skip_increment:
                attempt += 1
            skip_increment = False
            if attempt >= 3:
                break
            headers_out = {"User-Agent": self.user_agent, "Accept": "application/json"}
            if authenticated:
                headers_out["Authorization"] = "Bearer " + self.reddit_auth.access_token(self)
            self._throttle(host)
            request = urllib.request.Request(url, headers=headers_out)
            try:
                self.requests += 1
                opener = (lambda req, timeout: self.open_secure(req)) if authenticated else self.opener
                with opener(request, timeout=self.timeout) as response:
                    raw = response.read(MAX_RESPONSE + 1)
                    headers = response.headers
                if len(raw) > MAX_RESPONSE:
                    raise FetchError("%s returned a response larger than 10 MB" % host)
                try:
                    data = json.loads(raw.decode("utf-8"))
                except (UnicodeError, ValueError) as exc:
                    raise FetchError(
                        "%s returned a non-JSON response (possibly a login or blocking page)" % host,
                        blocked=True,
                    ) from exc
                try:
                    remaining = float(headers.get("X-Ratelimit-Remaining", "100"))
                    reset = float(headers.get("X-Ratelimit-Reset", "0"))
                    if remaining < 1 and reset > 0:
                        if reset > 30:
                            self._write_cache(url, data)
                            self.memory[url] = data
                            self.host_wait[host] = reset
                        else:
                            self.host_wait[host] = reset
                except (TypeError, ValueError, AttributeError):
                    pass
                self._write_cache(url, data)
                self.memory[url] = data
                return data
            except urllib.error.HTTPError as exc:
                code = exc.code
                headers = exc.headers or {}
                exc.close()
                if code == 401 and authenticated and not refreshed:
                    refreshed = True
                    self.reddit_auth.token = None
                    skip_increment = True
                    continue
                if code in (401, 403):
                    raise FetchError(
                        "%s returned HTTP %d; skipping further requests to this source. "
                        "Use local exported files instead." % (host, code),
                        blocked=True,
                    ) from exc
                if code == 429 or 500 <= code <= 599:
                    delay = retry_after(headers.get("Retry-After"), float(2 ** (attempt + 1)))
                    last_error = "%s returned HTTP %d" % (host, code)
                    if delay > 30 or attempt == 2:
                        raise FetchError(last_error + "; stopping requests to this source", blocked=True) from exc
                    self.host_wait[host] = max(self.host_wait.get(host, 0), delay)
                    continue
                raise FetchError("%s returned HTTP %d" % (host, code)) from exc
            except (urllib.error.URLError, socket.timeout, TimeoutError, ConnectionError, OSError) as exc:
                last_error = "could not reach %s: %s" % (host, exc)
                if attempt == 2:
                    raise FetchError(last_error, blocked=True) from exc
                self.host_wait[host] = float(2 ** (attempt + 1))
            finally:
                self.last_request[host] = self.clock()
        raise FetchError(last_error)


def build_url(base: str, params: Dict[str, Any]) -> str:
    return base + "?" + urllib.parse.urlencode(params)


def reddit_period(since: Optional[float], now: float) -> str:
    if since is None:
        return "month"
    age = max(0, now - since)
    for name, seconds in (("hour", 3600), ("day", 86400), ("week", 604800), ("month", 2678400), ("year", 31536000)):
        if age <= seconds:
            return name
    return "all"


def normalize_subreddit(value: str) -> str:
    value = value.strip()
    value = re.sub(r"^/?r/", "", value, flags=re.I)
    if not re.fullmatch(r"[A-Za-z0-9_]{1,50}", value):
        raise InputError("invalid subreddit: %r" % value)
    return value


class Collector:
    def __init__(
        self,
        client: Client,
        sources: List[str],
        now: float,
        queries: Optional[List[str]] = None,
        phrases: Optional[List[str]] = None,
        subreddits: Optional[List[str]] = None,
        since: Optional[float] = None,
        pages: int = 1,
        fetch_limit: int = 30,
        comment_threads: int = 5,
        detector: Optional[Any] = None,
    ):
        self.client = client
        self.sources = sources
        self.now = now
        self.queries = queries or []
        self.phrases = phrases or list(DEFAULT_PHRASES)
        self.subreddits = subreddits or []
        self.since = since
        self.pages = pages
        self.fetch_limit = fetch_limit
        self.comment_threads = comment_threads
        self.detector = detector
        self.warnings: List[str] = []
        self.blocked: Set[str] = set()
        self.successes = 0

    def warning(self, message: str) -> None:
        self.warnings.append(message)
        self.client.warn(message)

    def call(self, source: str, url: str) -> Any:
        try:
            data = self.client.get(url)
            self.successes += 1
            return data
        except FetchError as exc:
            self.warning("%s: %s" % (source, exc))
            if exc.blocked:
                self.blocked.add(source)
            return None

    def terms(self) -> List[str]:
        if self.queries:
            return self.queries
        return ['"%s"' % p if not p.startswith('"') else p for p in self.phrases]

    def collect(self) -> List[Item]:
        items: List[Item] = []
        for source in self.sources:
            if source == "hn":
                for term in self.terms():
                    self.hn_search(term, items)
                    if source in self.blocked:
                        break
            elif source == "reddit":
                for sub in self.subreddits or [""]:
                    for term in self.terms():
                        self.reddit_search(sub, term, items)
                        if source in self.blocked:
                            break
                    if source in self.blocked:
                        break
        return self.add_comments(items)

    def hn_search(self, term: str, items: List[Item]) -> None:
        for page in range(self.pages):
            params: Dict[str, Any] = {
                "query": term,
                "tags": "(story,comment)",
                "hitsPerPage": min(self.fetch_limit, 1000),
                "page": page,
                "advancedSyntax": "true",
                "attributesToRetrieve": "objectID,title,story_text,comment_text,created_at,created_at_i,points,num_comments,author,parent_id,children,_tags",
                "attributesToHighlight": "",
            }
            if self.since is not None:
                # Round to the hour so relative windows can reuse cached responses.
                since = int(self.since // 3600) * 3600
                params["numericFilters"] = "created_at_i>=%d" % since
            data = self.call("hn", build_url("https://hn.algolia.com/api/v1/search_by_date", params))
            if data is None:
                return
            if not isinstance(data, dict) or not isinstance(data.get("hits"), list):
                self.warning("hn: unexpected search response")
                return
            for hit in data["hits"]:
                try:
                    items.append(hackernews(hit))
                except (InputError, TypeError, AttributeError, ValueError) as exc:
                    self.warning("hn: skipped malformed record: %s" % exc)
            try:
                total_pages = int(data.get("nbPages", 0))
            except (TypeError, ValueError):
                total_pages = 0
            if not data["hits"] or page + 1 >= total_pages:
                return

    def reddit_search(self, sub: str, term: str, items: List[Item]) -> None:
        after = ""
        base = "https://www.reddit.com/r/%s/search.json" % sub if sub else "https://www.reddit.com/search.json"
        for _ in range(self.pages):
            params: Dict[str, Any] = {
                "q": term,
                "sort": "new",
                "t": reddit_period(self.since, self.now),
                "limit": min(self.fetch_limit, 100),
                "raw_json": 1,
            }
            if sub:
                params["restrict_sr"] = 1
            if after:
                params["after"] = after
            data = self.call("reddit", build_url(base, params))
            if data is None:
                return
            if not isinstance(data, dict) or not isinstance(data.get("data"), dict):
                self.warning("reddit: unexpected search response")
                self.blocked.add("reddit")
                return
            try:
                items.extend(reddit_tree(data))
            except (InputError, TypeError, ValueError) as exc:
                self.warning("reddit: malformed search response: %s" % exc)
                return
            after = str(data["data"].get("after") or "")
            if not after:
                return

    def add_comments(self, items: List[Item]) -> List[Item]:
        if self.comment_threads <= 0:
            return items
        seen: Set[str] = set()
        candidates: List[Item] = []
        unique = []
        for item in items:
            if item.id not in seen:
                seen.add(item.id)
                unique.append(item)
                detector = detect if self.detector is None else self.detector.detect
                if item.comments > 0 and detector(item.text, item.title):
                    if self.since is None or item.created is None or item.created >= self.since:
                        candidates.append(item)
        # Prioritize recent, engaged candidate discussions.
        candidates.sort(key=lambda i: (-(max(0, i.score) + i.comments), -(i.created or 0), i.id))
        fetched = 0
        all_items = list(items)
        for item in candidates:
            if fetched >= self.comment_threads:
                break
            if item.source in self.blocked:
                continue
            fetched += 1
            try:
                if item.source == "hn":
                    raw_id = item.id.split(":", 1)[1]
                    data = self.call("hn", "https://hn.algolia.com/api/v1/items/" + urllib.parse.quote(raw_id, safe=""))
                    if data is None:
                        continue
                    if not isinstance(data, dict):
                        raise InputError("unexpected comment response")
                    thread = hn_tree(data)
                else:
                    _, fullname = item.id.split(":", 1)
                    post_id = fullname
                    if fullname.startswith("t3_"):
                        post_id = fullname[3:]
                    elif item.parent_id.startswith("reddit:t3_"):
                        post_id = item.parent_id.split("t3_", 1)[1]
                    else:
                        continue
                    url = build_url(
                        "https://www.reddit.com/comments/%s.json" % urllib.parse.quote(post_id, safe=""),
                        {"limit": 100, "raw_json": 1, "sort": "top"},
                    )
                    data = self.call("reddit", url)
                    if data is None:
                        continue
                    if not isinstance(data, list):
                        raise InputError("unexpected comment response")
                    thread = reddit_tree(data)
                all_items.extend(thread)
            except (InputError, TypeError, ValueError) as exc:
                self.warning("%s: malformed comment response: %s" % (item.source, exc))
        return all_items
