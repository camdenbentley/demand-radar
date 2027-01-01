from __future__ import annotations

import json
import re
import warnings
from pathlib import Path
from typing import Any, List, Optional, Sequence, Tuple

from . import languages
from .detect import CATEGORIES, COMPILED, PATTERNS, Detection, Pattern, analyze
from .models import InputError

DEFAULT_SEARCH = (
    "is there a tool",
    "I wish there was",
    "I'd pay for",
    "someone should build",
    "anyone know an app",
    "manually every day",
)
CUSTOM_FIELDS = {"patterns", "disabled", "exclude", "replace_builtin"}
PATTERN_FIELDS = {"id", "category", "phrase", "regex", "extract", "search"}


def normalize(text: str) -> str:
    return text.replace("’", "'").replace("‘", "'").replace("\u00a0", " ")


def literal(text: str) -> str:
    text = normalize(text.strip())
    body = r"\s+".join(re.escape(word) for word in text.split())
    if re.match(r"\w", text[0]):
        body = r"(?<!\w)" + body
    if re.match(r"\w", text[-1]):
        body += r"(?!\w)"
    return body


def _string(value: Any, label: str, maximum: int = 500) -> str:
    if not isinstance(value, str) or not value.strip():
        raise InputError("%s must be a non-empty string" % label)
    if len(value) > maximum:
        raise InputError("%s is too long (maximum %d characters)" % (label, maximum))
    return normalize(value.strip())


def parse_languages(values: Optional[Sequence[str]]) -> List[str]:
    result: List[str] = []
    for value in values or []:
        for part in value.split(","):
            lang = part.strip().lower()
            if lang == "all":
                selected = list(languages.LANGUAGES)
            elif lang in languages.LANGUAGES:
                selected = [lang]
            else:
                raise InputError("unknown language %r; choose from %s, or all" % (part, ", ".join(languages.LANGUAGES)))
            for item in selected:
                if item not in result:
                    result.append(item)
    return result or ["en"]


class Detector:
    def __init__(self, langs: Optional[Sequence[str]] = None, config: Optional[dict] = None):
        self.langs = parse_languages(langs)
        config = {} if config is None else config
        if not isinstance(config, dict):
            raise InputError("pattern configuration must be a JSON object")
        unknown = set(config) - CUSTOM_FIELDS
        if unknown:
            raise InputError("unknown pattern configuration fields: " + ", ".join(sorted(map(str, unknown))))
        replace = config.get("replace_builtin", False)
        if not isinstance(replace, bool):
            raise InputError("replace_builtin must be true or false")

        base: List[Tuple[Pattern, Any]] = []
        if not replace:
            if "en" in self.langs:
                base.extend(COMPILED)
            for lang in self.langs:
                for p in languages.LANGUAGE_PATTERNS.get(lang, ()):
                    base.append((p, re.compile(p.regex, re.I)))

        disabled = config.get("disabled", [])
        if not isinstance(disabled, list) or any(not isinstance(x, str) for x in disabled):
            raise InputError("disabled must be a list of pattern IDs")
        known = {p.id for p in PATTERNS}
        known.update(p.id for group in languages.LANGUAGE_PATTERNS.values() for p in group)
        unknown_disabled = [x for x in disabled if x not in known]
        if unknown_disabled:
            raise InputError("unknown disabled pattern: " + ", ".join(unknown_disabled))
        self.compiled = [(p, rx) for p, rx in base if p.id not in disabled]

        entries = config.get("patterns", [])
        if not isinstance(entries, list):
            raise InputError("patterns must be a list")
        if len(entries) > 200:
            raise InputError("at most 200 custom patterns are supported")
        custom_search: List[str] = []
        seen = set(known)
        for index, entry in enumerate(entries, 1):
            label = "custom pattern %d" % index
            if not isinstance(entry, dict):
                raise InputError(label + " must be an object")
            extra = set(entry) - PATTERN_FIELDS
            if extra:
                raise InputError(label + " has unknown fields: " + ", ".join(sorted(map(str, extra))))
            pid = _string(entry.get("id"), label + " id", 80)
            if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]*", pid):
                raise InputError(label + " id must contain only letters, numbers, hyphens and underscores")
            if pid.split("-", 1)[0] in ("es", "fr", "de", "pt") and "-" in pid:
                raise InputError(label + " id uses a prefix reserved for built-in language patterns: " + pid)
            if pid in seen:
                raise InputError("duplicate pattern id: " + pid)
            seen.add(pid)
            category = entry.get("category")
            if category not in CATEGORIES:
                raise InputError(label + " category must be one of " + ", ".join(CATEGORIES))
            if ("phrase" in entry) == ("regex" in entry):
                raise InputError(label + " must specify exactly one of phrase or regex")
            extract = entry.get("extract", "after")
            if extract not in ("after", "whole"):
                raise InputError(label + " extract must be after or whole")
            if "phrase" in entry:
                phrase = _string(entry["phrase"], label + " phrase")
                expression = literal(phrase)
                custom_search.append(phrase)
            else:
                expression = _string(entry["regex"], label + " regex", 1000)
            if "search" in entry:
                search = _string(entry["search"], label + " search")
                if "phrase" in entry:
                    custom_search.pop()
                custom_search.append(search)
            try:
                with warnings.catch_warnings():
                    warnings.simplefilter("error", FutureWarning)
                    rx = re.compile(expression, re.I)
            except (re.error, FutureWarning, OverflowError, RecursionError) as exc:
                raise InputError("%s: invalid regular expression: %s" % (label, exc)) from exc
            if rx.search(""):
                raise InputError(label + " regular expression must not match empty text")
            self.compiled.append((Pattern(pid, category, expression, extract), rx))

        exclusions = config.get("exclude", [])
        if not isinstance(exclusions, list):
            raise InputError("exclude must be a list of literal phrases")
        self.exclude = [
            re.compile(literal(_string(x, "exclude phrase")), re.I) for x in exclusions
        ]
        if not self.compiled:
            raise InputError("no detection patterns are enabled")

        search_phrases: List[str] = []
        if not replace:
            for lang in self.langs:
                search_phrases.extend(DEFAULT_SEARCH if lang == "en" else languages.SEARCH_PHRASES[lang])
        search_phrases.extend(custom_search)
        self.search_phrases = list(dict.fromkeys(search_phrases))
        self.replace_builtin = replace
        self.multilingual = any(lang != "en" for lang in self.langs)
        self.negation = re.compile(r"\b" + languages.NEGATIONS + r"\s+(?:(?:le|la|lo|das|dafür|más|mais|vraiment|jamais)\s+)?$", re.I)
        self.ad = re.compile(languages.ADVERTISEMENTS, re.I)
        self.resolved = re.compile(languages.RESOLVED_PHRASES, re.I)

    @property
    def patterns(self) -> List[Pattern]:
        return [p for p, _ in self.compiled]

    def analyze(self, text: str, title: str = "") -> Tuple[Optional[Detection], str]:
        combined = (title + "\n" + text).strip()
        normalized = normalize(combined)
        if any(rx.search(normalized) for rx in self.exclude):
            return None, "custom exclusion"
        if self.multilingual:
            if self.ad.search(normalized):
                return None, "advertisement or self-promotion"
            if self.resolved.search(normalized):
                return None, "resolved request"
        return analyze(normalize(text), normalize(title), detector=self)

    def detect(self, text: str, title: str = "") -> Optional[Detection]:
        return self.analyze(text, title)[0]


def load_detector(langs: Optional[Sequence[str]] = None, path: Optional[str] = None) -> Detector:
    config = None
    if path is not None:
        try:
            raw = Path(path).read_text(encoding="utf-8-sig")
            config = json.loads(raw)
        except (json.JSONDecodeError, UnicodeError, RecursionError) as exc:
            raise InputError("%s: invalid pattern configuration: %s" % (path, exc)) from exc
        if not isinstance(config, dict):
            raise InputError("%s: pattern configuration must be a JSON object" % path)
    try:
        return Detector(langs, config)
    except InputError as exc:
        if path is not None:
            raise InputError("%s: %s" % (path, exc)) from exc
        raise
