# demand-radar

Find unmet demand for tools and products in Hacker News, Reddit, and exported discussions. demand-radar detects requests, offers to pay, complaints, and manual workarounds, then groups similar posts into ranked opportunities with quotes and source links.

Python 3.9+, standard library only. No API keys or AI service required. Local files work completely offline.

## Why

People often search comment sections for product ideas by hand, looking for phrases such as "is there a tool that…" or "I'd pay for…". These posts describe that workflow:

- [Finding SaaS ideas in complaint comment sections](https://x.com/i/status/2131448983541395836)
- [Searching Reddit for problems people would pay to solve](https://x.com/i/status/2136680909575426414)
- [Finding "I wish there was an app" posts and ranking them by agreement](https://x.com/i/status/2133160459394293765)

demand-radar automates the collection, filtering, and ranking. The results are a starting point for customer research; read the linked discussions before deciding what to build.

## Install

```sh
pip install git+https://github.com/camdenbentley/demand-radar
```

From a checkout:

```sh
pip install .
# Or run without installing:
PYTHONPATH=src python3 -m demand_radar examples/discussions.jsonl
```

## Usage

```sh
demand-radar examples/discussions.jsonl --as-of 2026-12-31
```

The included examples are fictional. Actual output:

```text
#  Score  Posts  Same  Categories           Opportunity
-  -----  -----  ----  -------------------  -----------------------------------------------------------------
1  106.9      3     3  pay, request         an app that tracks freelance invoices and sends payment reminders
2   67.7      2     2  request, workaround  I copy customer orders into my inventory spreadsheet manually…
3   62.5      1     2  request              an app to share pet medication schedules with dog sitters
4   27.2      1     0  complaint            Comparing rental lease agreements is so tedious
5   24.4      1     0  request              an app for planning restaurant staff shifts around availability

5 opportunities shown; 8 demand signals from 19 items.

Representative quotes:
1. "I'd pay $10/month for an app that tracks freelance invoices and sends payment reminders."
   https://example.com/discussions/1
2. "I copy customer orders into my inventory spreadsheet manually every day."
   https://example.com/discussions/4
3. "Why is there no app to share pet medication schedules with dog sitters?"
   https://example.com/discussions/6
4. "Comparing rental lease agreements is so tedious."
   https://example.com/discussions/7
5. "Does anyone know an app for planning restaurant staff shifts around availability?"
   https://example.com/discussions/8
```

More examples:

```sh
# Search Hacker News (the default when no files are given)
demand-radar --source hn --since 30d --limit 10

# Search HN for a topic
demand-radar --source hn --query invoices --since 2026-12-01

# Search one or more subreddits
demand-radar --subreddit freelance --subreddit smallbusiness --query invoices

# Combine both online sources and save collected posts for later
demand-radar --source all --subreddit smallbusiness --save-items collected.jsonl

# Write a Markdown report
demand-radar examples/discussions.jsonl --format markdown --output demand-radar-report.md

# Filter local data
demand-radar examples/discussions.jsonl --category willingness-to-pay --min-score 40 --format csv

# Combine several local files
demand-radar examples/posts.csv examples/notes.txt --format json

# Read stdin
cat examples/notes.txt | demand-radar -

# Reanalyze previously collected data offline with different clustering
demand-radar collected.jsonl --similarity 0.5

# Replay an earlier online search entirely from cache, using the same search options
demand-radar --source hn --offline --as-of 2026-12-31
```

## Local input

The input format is inferred from the file extension. Use `--input-format` to override it. Stdin format is inferred from its content.

| Format | Behavior |
|---|---|
| JSONL / NDJSON (`.jsonl`, `.ndjson`) | One JSON object or string per line. |
| CSV (`.csv`) | Header row with a text or title column. Multiline quoted fields are supported. |
| Plain text (`.txt`, `.md`) | Paragraphs separated by blank lines; if there are no blank lines, each line is a separate post. |
| JSON (`.json`) | An object, an array, an `{"items": [...]}` object, or a saved Reddit listing or HN Algolia search response. |

Only text or a title is required. All other fields are optional:

```json
{"id": "p1", "text": "I wish there was an app for tracking freelance invoices.", "url": "https://example.com/1", "created_at": "2026-12-30", "score": 12, "author": "alice", "replies": ["same", {"text": "+1", "author": "bob"}]}
```

| Field | Accepted names |
|---|---|
| Post text | `text`, `body`, `content`, `selftext`, `comment_text`, `story_text`, `comment`, `post`, `message` |
| Replies | Nested `replies` list, or separate records whose `parent_id` matches another record's `id`. CSV replies must be a JSON-encoded array. |
| Date | `created_at`, `created_utc`, `created_at_i`, `created`, `date`, `timestamp`; ISO dates or Unix seconds. Dates without a timezone are UTC. |
| Engagement | `score`, `points`, `likes`, `upvotes`; `num_comments`, `comment_count`, `comments` |
| Link | `url`, `link`, `permalink` |
| Other | `id`, `title`, `author`, `source`, `subreddit` |

## How it works

### Detection

A curated library of English phrase patterns assigns matches to four categories (see below for other languages and custom patterns):

- `willingness-to-pay`: "I'd pay for", "willing to pay for"
- `request`: "is there a tool", "I wish there was", "someone should build"
- `workaround`: "manually every day", "I spend hours"
- `complaint`: "so tedious", "I'm tired of"

Run `demand-radar --list-patterns` to see the pattern names. Each result includes the matching sentence and an extracted phrase describing what the person wants.

The detector skips advertisements and self-promotion, explicitly resolved requests, quoted text, fenced code, and some negated or historical statements such as "there was a tool but…". These are heuristics, so some false positives and missed requests are expected.

### Scoring

Each demand signal starts with a weight based on its strongest category: willingness to pay 50, request 30, workaround 25, or complaint 20. Each additional category adds 5, up to 10.

- Votes: `3 × log2(1 + score)`, capped at 20.
- Comments: `2.5 × log2(1 + comments)`, capped at 12.
- Agreement: `10 × log2(1 + agreements)`, capped at 30. Only short, direct replies such as "same", "me too", and "+1" count. Self-replies and repeated replies from the same author are ignored.
- Recency: the sum is multiplied by `0.25 + 0.75 × 0.5^(age / half-life)`. The default half-life is 30 days. Undated posts receive no decay.

JSON output includes the score breakdown for every signal.

### Clustering

The extracted phrases are normalized and compared using token overlap, containment, and character-trigram Jaccard similarity. Each signal joins the best matching cluster if its similarity to that cluster's highest-scoring signal meets `--similarity` (default 0.40). Comparing against one representative limits chaining between unrelated topics.

A cluster's score is its highest signal score plus `8 × log2(number of distinct authors)`, with the bonus capped at 30. Posts without authors count individually. Lexical clustering can miss requests that describe the same need with different words; use `--no-cluster` to see individual signals.

## Tracking demand over time

Save each run as JSON and compare later runs to see how demand changes:

```sh
demand-radar examples/previous-week.jsonl -f json -o previous.json
demand-radar examples/discussions.jsonl --compare previous.json -f markdown -o changes.md --save-report latest.json

# Show only opportunities that are new, growing, changed or no longer seen
demand-radar examples/discussions.jsonl --compare previous.json --only-changes

# Replace a rolling snapshot after comparing against it
demand-radar examples/discussions.jsonl --compare latest.json --save-report latest.json
```

Opportunities are matched first by shared source and post IDs, then by similar wording. The similarity threshold is `--similarity`. Cluster IDs can change between runs, so matching does not depend on them. Each opportunity is matched at most once; merged or split opportunities may therefore appear as new or not seen.

- **New:** no matching opportunity in the previous report.
- **Growing:** additional posts that were absent from the whole previous report, or more agreement replies.
- **Changed:** posts moved between opportunities or disappeared, or agreement replies decreased.
- **Unchanged:** the same posts and agreement count. Score changes, including recency decay, are still shown but do not by themselves change the status.
- **Not seen:** an opportunity from the previous report that is absent now. It may have fallen outside the date window or been ranked below `--limit`; this does not mean the need was solved.

Use the same sources and filters for both runs and a high `--limit` (the default is 20). Warnings report truncated reports. JSON output adds a `comparison` object and a `change` field to each opportunity. CSV adds `change` and `score_delta` columns and includes previous opportunities that are not seen now.

`--save-report FILE` saves the current report as JSON regardless of `--format`, and writes it atomically. The previous report is otherwise protected from being overwritten. If online collection reports warnings, the snapshot is not replaced. `--only-changes` does not remove unchanged opportunities from the saved snapshot.

## Languages and custom patterns

Detection uses English by default. Enable Spanish, French, German or Portuguese with `--language`:

```sh
demand-radar examples/multilingual.jsonl --language all
demand-radar examples/multilingual.jsonl --language en,es,fr --patterns examples/patterns.json
demand-radar --source hn --language es --query facturas
demand-radar --language de --patterns examples/patterns.json --list-patterns
```

Repeat `--language` or separate languages with commas. The selected languages replace the default; include `en` to keep English alongside other languages. `all` enables all five. Language selection is not automatic language detection. Clustering still compares words within the original text and does not translate between languages.

A custom pattern file can add literal phrases or Python regular expressions, disable built-in patterns, and exclude posts:

```json
{
  "patterns": [
    {"id": "shopify-integration", "category": "request", "phrase": "how can I connect", "search": "how can I connect Shopify"},
    {"id": "inventory-desync", "category": "complaint", "regex": "\\binventory\\b.{0,40}\\bout of sync\\b", "extract": "whole", "search": "inventory out of sync"}
  ],
  "disabled": ["tedious"],
  "exclude": ["hiring a developer"],
  "replace_builtin": false
}
```

See `examples/patterns.json`. Each custom pattern needs a unique `id`, a `category`, and exactly one of `phrase` or `regex`. Matching is case-insensitive. Literal phrases match whole words and allow flexible whitespace. `extract` is `after` (text following the match, with fallback to the sentence) or `whole` (the entire sentence). `exclude` contains literal phrases; any matching post is removed. Set `replace_builtin` to `true` to use only custom patterns. Use regular expressions only from trusted configuration files, because complex expressions can take a long time to run.

Online searches add three search phrases per additional language, the custom literal phrases, and any explicit `search` values. Each search phrase makes additional requests, so choose fewer languages or use `--query` to reduce requests. `--phrase` and `--query` keep their existing precedence over these defaults. An online search using only custom regular expressions needs `search`, `--phrase`, or `--query`.

## Online sources and caching

By default, online searches use six demand phrases. `--query` searches for a topic instead and keeps posts containing all of its words. `--phrase` replaces the default search phrases. Hacker News uses the public [Algolia API](https://hn.algolia.com/api). Reddit uses public search and comment JSON endpoints.

The tool fetches comments for up to five of the most engaged detected posts. Increase `--comments` for more coverage or set it to 0 to skip comments. Online searches are samples, not exhaustive collections.

Requests send an identifying User-Agent and are spaced at least 0.3 seconds apart for HN and 1 second apart for Reddit. HTTP 429 responses are retried with respect to Retry-After, up to a 30-second wait. On HTTP 403, that source is skipped for the rest of the run. Warnings go to stderr, and results from other sources are retained.

**Reddit availability:** during a live check on December 31, 2026, Reddit's public search JSON returned HTTP 403 to the build environment, while Hacker News worked normally. Reddit may also refuse requests from other environments. Export or save the discussions and pass the files to demand-radar instead. The tool does not attempt to bypass access restrictions.

### Optional Reddit OAuth

To use Reddit's official authenticated API, create your own Reddit application at [Reddit app preferences](https://www.reddit.com/prefs/apps) and set its credentials in the environment:

```sh
export REDDIT_CLIENT_ID="your-client-id"
export REDDIT_CLIENT_SECRET="your-client-secret"
export DEMAND_RADAR_USER_AGENT="python:demand-radar:0.2.0 (by /u/your-reddit-username)"
demand-radar --source reddit --subreddit smallbusiness --reddit-oauth
```

This uses the application-only client credentials flow for read-only requests to `oauth.reddit.com`, for both searches and comments. It is enabled only by `--reddit-oauth`. Credentials and access tokens stay in memory; only discussion responses are cached, separately from public Reddit responses. Authenticated requests do not follow redirects. If Reddit rejects an access token with HTTP 401, the tool requests a new token once. It never falls back to the public endpoint after an authentication failure. Offline mode reuses cached authenticated responses without requiring credentials unless the response is missing from cache.

Responses are cached for 24 hours in `$XDG_CACHE_HOME/demand-radar` (if XDG_CACHE_HOME is an absolute path), otherwise `~/.cache/demand-radar`. HN date filters are rounded down to the hour on the server to improve cache reuse; exact date filtering is applied locally. Local input alone never uses the network or cache.

## Options

| Option | Description |
|---|---|
| `FILE ...` | Local files; `-` reads stdin. |
| `-s, --source {hn,reddit,all}` | Online source. Repeatable; combine with files to merge results. |
| `--subreddit NAME` | Reddit subreddit, with or without `r/`. Repeatable or comma-separated. Selects Reddit when no files or source are given. Also filters local records. HN remains included when both HN and Reddit are explicitly selected. |
| `-q, --query TEXT` | Require all query words in a post. Repeat for OR across queries. |
| `--phrase TEXT` | Custom online search phrase. Repeatable. |
| `--input-format FORMAT` | `auto`, `jsonl`, `json`, `csv`, or `txt`. |
| `-f, --format FORMAT` | `table` (default), `markdown` (or `md`), `json`, or `csv`. |
| `-o, --output FILE` | Write the report to a file. Refuses to overwrite an input file. |
| `--save-items FILE` | Save collected items as normalized JSONL. Write the report to a file with `--output` if you send saved items to stdout. |
| `--compare FILE` | Compare with a previous JSON report. |
| `--save-report FILE` | Save the current report as JSON; can replace the same file used by `--compare`. |
| `--only-changes` | With `--compare`, hide unchanged opportunities (table, Markdown and CSV). |
| `--min-score N` | Minimum score of each individual signal; default 0. |
| `--since WHEN` | `24h`, `7d`, `2w`, or an ISO date. Excludes undated items and warns. Without this option, Reddit searches default to the past month and HN has no date restriction. |
| `-n, --limit N` | Maximum opportunities displayed; default 20. |
| `--category CATEGORY` | Filter by `willingness-to-pay`, `request`, `workaround`, or `complaint`. Repeatable. |
| `--similarity N` | Clustering threshold greater than 0 and at most 1; default 0.40. |
| `--no-cluster` | Show every signal separately. |
| `--half-life DAYS` | Recency half-life; default 30. |
| `--as-of DATE` | Reference time for reproducible scores and relative filters. |
| `--fetch-limit N` | Results per search page; default 30. Maximum 100 for Reddit and 1000 for HN. |
| `--pages N` | Pages per search; default 1. |
| `--comments N` | Maximum detected threads whose comments are fetched; default 5. Use 0 to disable. |
| `--cache-dir DIR` | Custom cache directory. |
| `--cache-ttl HOURS` | Cache lifetime; default 24. |
| `--no-cache` | Disable disk caching. |
| `--refresh` | Ignore existing cache entries and fetch fresh data. |
| `--offline` | Never access the network; use cached responses even if expired. |
| `--delay SECONDS` | Minimum delay between requests to the same host. Use a lower value only if the service permits it. |
| `--timeout SECONDS` | HTTP timeout; default 20. |
| `--reddit-oauth` | Use Reddit OAuth with `REDDIT_CLIENT_ID` and `REDDIT_CLIENT_SECRET` from the environment. |
| `--user-agent TEXT` | Custom User-Agent; also configurable with `DEMAND_RADAR_USER_AGENT`. |
| `-l, --language LANG` | Detection languages: `en`, `es`, `fr`, `de`, `pt`, or `all`. Repeatable or comma-separated; default `en`. |
| `--patterns FILE` | JSON file with custom detection patterns, disabled patterns and exclusions. |
| `--list-patterns` | List detection patterns and exit. |
| `--version` | Show the version. |

CSV output has one row per signal. Cells that could be interpreted as spreadsheet formulas are prefixed with an apostrophe.

Exit codes: `0` success, including no matches or a partial online failure; `1` all online requests failed and no local files were provided; `2` invalid input or usage; `130` interrupted.

## Python API

```python
from pathlib import Path

from demand_radar.analysis import run
from demand_radar.local import load
from demand_radar.models import parse_date
from demand_radar.report import render

items = load(str(Path("examples/discussions.jsonl")))
report = run(items, now=parse_date("2026-12-31"))
print(render(report, "markdown"))
```

For multilingual or custom detection from Python, pass a detector to `run`:

```python
from demand_radar.analysis import run
from demand_radar.detector import load_detector
from demand_radar.local import load
from demand_radar.models import parse_date

detector = load_detector(["es", "fr", "de", "pt"], "examples/patterns.json")
report = run(load("examples/multilingual.jsonl"), now=parse_date("2026-12-31"), detector=detector)
print(len(report["clusters"]))
```

## Contributing

Issues and pull requests are welcome. To add a detection pattern, edit `PATTERNS` in `src/demand_radar/detect.py` and add examples of texts that should and should not match. Keep the project compatible with Python 3.9 and free of runtime dependencies.

```sh
python3 -m unittest discover -s tests -v
python3.9 -m unittest discover -s tests -v
```

Tests use offline fixtures and block network access. Do not include private or personal data from real discussions in fixtures; use synthetic examples.

## License

[MIT](LICENSE) © 2026 Camden Bentley
