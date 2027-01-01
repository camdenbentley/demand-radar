import json

from helpers import NOW, ROOT, OfflineTest
from demand_radar.analysis import deduplicate, run, similarity, tokens
from demand_radar.local import load
from demand_radar.models import InputError, Item, parse_date, parse_since


def item(id="1", text="Is there a tool for tracking freelance invoices?", **kw):
    kw.setdefault("created", NOW)
    return Item(id=id, text=text, **kw)


def signals(report):
    return [s for c in report["clusters"] for s in c["signals"]]


class AnalysisTests(OfflineTest):
    def score(self, **kw):
        return signals(run([item(**kw)], now=NOW))[0]["score"]

    def test_engagement_increases_score(self):
        self.assertGreater(self.score(score=100), self.score())
        self.assertGreater(self.score(comments=20), self.score())
        self.assertEqual(self.score(score=-5), self.score())

    def test_recency_decay_and_floor(self):
        fresh = self.score()
        old = self.score(created=NOW - 30 * 86400)
        ancient = self.score(created=NOW - 3650 * 86400)
        self.assertEqual(fresh, 30)
        self.assertEqual(old, 18.75)
        self.assertEqual(ancient, 7.5)
        self.assertEqual(self.score(created=None), fresh)
        self.assertEqual(self.score(created=NOW + 100), fresh)

    def test_payment_boost(self):
        paid = self.score(text="I'd pay for a tool for tracking freelance invoices.")
        self.assertGreater(paid, self.score())

    def test_agreement_counts_direct_distinct_replies(self):
        items = [
            item("p", author="alice"),
            item("r1", "same", parent_id="p", author="bob"),
            item("r2", "+1", parent_id="p", author="bob"),
            item("r3", "me too", parent_id="p", author="alice"),
            item("r4", "+1", parent_id="p", author="carol"),
            item("r5", "same", parent_id="r1", author="dan"),
            item("r6", "This is useless", parent_id="p", author="eve"),
        ]
        s = signals(run(items, now=NOW))[0]
        self.assertEqual(s["agreements"], 2)
        self.assertGreater(s["score"], self.score())

    def test_agreement_is_scoped_to_source(self):
        items = [
            item("p", source="reddit"),
            item("r", "same", source="hn", parent_id="p"),
        ]
        self.assertEqual(signals(run(items, now=NOW))[0]["agreements"], 0)

    def test_similarity(self):
        a = "a tool for tracking freelance invoices"
        b = "an app that tracks freelance invoices and sends reminders"
        self.assertGreater(similarity(a, b), 0.4)
        self.assertEqual(similarity(a, a), 1)
        self.assertLess(similarity(a, "an app for watering indoor plants"), 0.2)
        self.assertEqual(similarity("", ""), 0)
        self.assertEqual(tokens("invoices"), tokens("invoice"))

    def test_clustering_and_disabling(self):
        items = [
            item("1", author="a"),
            item("2", "I wish there was an app that tracks freelance invoices.", author="b"),
            item("3", "Is there a tool for watering indoor plants?", author="c"),
        ]
        report = run(items, now=NOW)
        self.assertEqual([c["count"] for c in report["clusters"]], [2, 1])
        self.assertEqual(len(run(items, now=NOW, clustering=False)["clusters"]), 3)

    def test_same_author_does_not_boost_cluster(self):
        items = [item("1", author="a"), item("2", author="a")]
        c = run(items, now=NOW)["clusters"][0]
        self.assertEqual(c["count"], 2)
        self.assertEqual(c["score"], c["signals"][0]["score"])

    def test_deterministic_order(self):
        items = load(str(ROOT / "examples" / "discussions.jsonl"))
        a = run(items, now=NOW)
        b = run(list(reversed(items)), now=NOW)
        self.assertEqual(
            [(c["title"], c["score"], c["count"]) for c in a["clusters"]],
            [(c["title"], c["score"], c["count"]) for c in b["clusters"]],
        )

    def test_deduplicate(self):
        items = [
            item("1", score=2),
            item("1", score=8, comments=3, url="https://example.com"),
            item("1", source="hn"),
        ]
        result = deduplicate(items)
        self.assertEqual(len(result), 2)
        self.assertEqual(result[0].score, 8)
        self.assertEqual(result[0].comments, 3)
        self.assertEqual(items[0].score, 2)

    def test_filters(self):
        items = [
            item("1", score=50, subreddit="freelance"),
            item("2", "I wish there was an app for watering plants.", created=NOW - 10 * 86400),
            item("3", "I'd pay for an invoice tracker.", created=None, subreddit="freelance"),
        ]
        self.assertEqual([s["id"] for s in signals(run(items, now=NOW, min_score=40))], ["3", "1"])
        r = run(items, now=NOW, since=NOW - 86400)
        self.assertEqual([s["id"] for s in signals(r)], ["1"])
        self.assertEqual(r["stats"]["undated_excluded"], 1)
        self.assertEqual(run(items, now=NOW, queries=["plants"])["stats"]["signals"], 1)
        self.assertEqual(run(items, now=NOW, queries=["plants", "invoice"])["stats"]["signals"], 3)
        self.assertEqual(run(items, now=NOW, subreddits=["FREELANCE"])["stats"]["signals"], 2)
        self.assertEqual(run(items, now=NOW, categories=["willingness-to-pay"])["stats"]["signals"], 1)
        self.assertEqual(len(run(items, now=NOW, limit=1)["clusters"]), 1)

    def test_inherited_subreddit_and_cycles(self):
        items = [
            item("p", "Discussion", subreddit="freelance", parent_id="c"),
            item("c", parent_id="p"),
            item("x", parent_id="y"),
            item("y", parent_id="x"),
        ]
        r = run(items, now=NOW, subreddits=["freelance"])
        self.assertEqual([s["id"] for s in signals(r)], ["c"])

    def test_dates(self):
        self.assertEqual(parse_date("2026-12-31"), NOW)
        self.assertEqual(parse_date("2026-12-30T18:00:00-06:00"), NOW)
        self.assertAlmostEqual(parse_date("2026-12-31T00:00:00.5Z"), NOW + 0.5)
        self.assertEqual(parse_since("24h", NOW), NOW - 86400)
        self.assertEqual(parse_since("2w", NOW), NOW - 14 * 86400)
        for bad in ["", "tomorrow", "nan", "7m"]:
            with self.subTest(bad=bad), self.assertRaises(InputError):
                parse_since(bad, NOW)
        for bad in [True, float("inf"), "invalid"]:
            with self.subTest(bad=bad), self.assertRaises(InputError):
                parse_date(bad)

    def test_empty(self):
        r = run([], now=NOW)
        self.assertEqual(r["clusters"], [])
        json.dumps(r)
