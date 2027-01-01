from __future__ import annotations

import base64
import json
import math
import os
import re
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Mapping, Optional

from .models import InputError

TOKEN_URL = "https://www.reddit.com/api/v1/access_token"


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        # Never forward credentials or bearer tokens to a redirected destination.
        return None


def secure_open(request: Any, timeout: float = 20) -> Any:
    return urllib.request.build_opener(NoRedirect()).open(request, timeout=timeout)


def oauth_url(url: str) -> str:
    parsed = urllib.parse.urlsplit(url)
    if parsed.scheme == "https" and parsed.netloc == "www.reddit.com":
        path = parsed.path
        if path.endswith(".json"):
            path = path[:-5]
        return urllib.parse.urlunsplit(("https", "oauth.reddit.com", path, parsed.query, ""))
    return url


class RedditOAuth:
    def __init__(self, client_id: str = "", client_secret: str = ""):
        self.client_id = client_id
        self.client_secret = client_secret
        self.token: Optional[str] = None
        self.expires_at = 0.0
        self.failure = ""
        self.validate()

    def __repr__(self) -> str:
        return "RedditOAuth(<credentials hidden>)"

    def validate(self, required: bool = False) -> None:
        if required or self.client_id or self.client_secret:
            if not self.client_id or not self.client_secret:
                raise InputError("--reddit-oauth requires REDDIT_CLIENT_ID and REDDIT_CLIENT_SECRET environment variables")
        if ":" in self.client_id:
            raise InputError("REDDIT_CLIENT_ID must not contain a colon")
        for name, value in (("REDDIT_CLIENT_ID", self.client_id), ("REDDIT_CLIENT_SECRET", self.client_secret)):
            if any(ord(c) < 32 or ord(c) == 127 for c in value):
                raise InputError(name + " contains invalid control characters")

    @classmethod
    def from_env(cls, offline: bool = False, env: Optional[Mapping[str, str]] = None) -> "RedditOAuth":
        env = os.environ if env is None else env
        auth = cls(env.get("REDDIT_CLIENT_ID", "").strip(), env.get("REDDIT_CLIENT_SECRET", "").strip())
        auth.validate(required=not offline)
        return auth

    def access_token(self, client: Any) -> str:
        from .fetch import FetchError

        now = client.clock()
        if self.token and now < self.expires_at:
            return self.token
        if self.failure:
            raise FetchError(self.failure, blocked=True)
        try:
            if not self.client_id or not self.client_secret:
                raise FetchError("Reddit OAuth credentials are missing", blocked=True)
            credentials = (self.client_id + ":" + self.client_secret).encode("utf-8")
            request = urllib.request.Request(
                TOKEN_URL,
                data=urllib.parse.urlencode({"grant_type": "client_credentials"}).encode("ascii"),
                headers={
                    "Authorization": "Basic " + base64.b64encode(credentials).decode("ascii"),
                    "Content-Type": "application/x-www-form-urlencoded",
                    "Accept": "application/json",
                    "User-Agent": client.user_agent,
                },
                method="POST",
            )
            client._throttle("www.reddit.com")
            try:
                client.requests += 1
                with client.open_secure(request) as response:
                    raw = response.read(65537)
                if len(raw) > 65536:
                    raise ValueError("response too large")
                data = json.loads(raw.decode("utf-8"))
            finally:
                client.last_request["www.reddit.com"] = client.clock()
            if not isinstance(data, dict) or data.get("error"):
                raise ValueError("invalid token response")
            token = data.get("access_token")
            expires = data.get("expires_in")
            token_type = data.get("token_type", "bearer")
            if not isinstance(token, str) or not re.fullmatch(r"[!-~]+", token):
                raise ValueError("invalid access token")
            if isinstance(expires, bool) or not isinstance(expires, (int, float)) or not math.isfinite(expires) or expires <= 0:
                raise ValueError("invalid token lifetime")
            if not isinstance(token_type, str) or token_type.lower() != "bearer":
                raise ValueError("invalid token type")
            self.token = token
            self.expires_at = client.clock() + float(expires) - min(60.0, float(expires) / 10.0)
            return token
        except urllib.error.HTTPError as exc:
            code = exc.code
            exc.close()
            self.failure = "Reddit OAuth token request returned HTTP %d; check your Reddit app credentials and access permissions" % code
        except (ValueError, UnicodeError, RecursionError):
            self.failure = "Reddit OAuth returned an invalid token response; check your Reddit app credentials"
        except OSError:
            self.failure = "could not reach Reddit to obtain an OAuth token"
        except FetchError as exc:
            self.failure = str(exc)
        raise FetchError(self.failure, blocked=True)
