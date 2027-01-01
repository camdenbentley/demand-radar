import csv
import io
import json
import os
import tempfile
from pathlib import Path
from unittest.mock import patch

from helpers import NOW, OfflineTest

from demand_radar.analysis import run
from demand_radar.compare import compare_reports, load_report
from demand_radar.models import InputError, Item
from demand_radar.report import render


def item(id, text="Is there a tool for tracking freelance invoices?", source="local", **kw):
    return Item(id=id, text=text, source=source, author="user-" + id, **kw)


def report(*items, limit=20):
    return run(list(items), now=NOW, limit=limit)


PETS = "I wish there was an app to share pet medication schedules with dog sitters."
SHIFTS = "Does anyone know an app for planning restaurant staff shifts?"


class CompareTests(OfflineTest):
    def setUp(self):
        super().setUp()
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)

    def write(self, name, data, jsonl=False):
        p = self.dir / name
        if jsonl:
            p.write_text("".join(json.dumps(x) + "\n" for x in data), encoding="utf-8")
        else:
            p.write_text(json.dumps(data), encoding="utf-8")
        return str(p)

    def posts(self, name, *items):
        return self.write(name, [
            {"id": i.id, "text": i.text, "source": i.source, "author": i.author}
            for i in items
        ], jsonl=True)

    def test_unchanged_and_score_decay(self):
        old = report(item("1", created=NOW))
        new = run([item("1", created=NOW)], now=NOW + 30 * 86400)
        c = compare_reports(old, new)["comparison"]["opportunities"][0]
        self.assertEqual(c["status"], "unchanged")
        self.assertLess(c["score_delta"], 0)

    def test_growth_new_and_missing(self):
        old = report(item("1"), item("3", SHIFTS))
        new = report(
            item("1"),
            item("2", "Is there a tool for tracking freelance invoices?", score=100),
            item("4", PETS),
        )
        result = compare_reports(old, new)
        comp = result["comparison"]
        self.assertEqual(comp["summary"], {
            "new": 1, "growing": 1, "changed": 0, "unchanged": 0, "not_seen": 1,
        })
        growing = next(e for e in comp["opportunities"] if e["status"] == "growing")
        self.assertEqual([s["id"] for s in growing["new_signals"]], ["2"])
        self.assertEqual(growing["matched_by"], "shared-posts")
        self.assertNotIn("comparison", new)

    def test_similarity_matches_different_posts(self):
        result = compare_reports(report(item("1")), report(item("2")))
        e = result["comparison"]["opportunities"][0]
        self.assertEqual(e["matched_by"], "similarity")
        self.assertEqual(e["status"], "growing")

    def test_source_is_part_of_post_identity(self):
        result = compare_reports(
            report(item("1", source="hn")),
            report(item("1", PETS, source="reddit")),
        )
        self.assertEqual(result["comparison"]["summary"]["new"], 1)
        self.assertEqual(result["comparison"]["summary"]["not_seen"], 1)

    def test_removed_posts_and_agreements(self):
        old = report(item("1"), item("2"), Item(id="r", text="same", parent_id="1", author="other"))
        new = report(item("1"))
        e = compare_reports(old, new)["comparison"]["opportunities"][0]
        self.assertEqual(e["status"], "changed")
        self.assertEqual([s["id"] for s in e["removed_signals"]], ["2"])
        self.assertEqual(e["agreement_delta"], -1)

        old = report(item("1"))
        new = report(item("1"), Item(id="r", text="same", parent_id="1", author="other"))
        self.assertEqual(compare_reports(old, new)["clusters"][0]["change"]["status"], "growing")

    def test_matching_is_one_to_one(self):
        old = report(item("1"))
        new = run([item("2"), item("3")], now=NOW, clustering=False)
        comp = compare_reports(old, new)["comparison"]
        self.assertEqual(sum(e["previous_cluster_id"] is not None for e in comp["opportunities"]), 1)
        self.assertEqual(comp["summary"]["new"], 1)

    def test_empty_reports_and_truncation(self):
        empty = report()
        self.assertEqual(compare_reports(empty, empty)["comparison"]["opportunities"], [])
        for fmt in ("table", "markdown", "csv", "json"):
            self.assertTrue(render(compare_reports(empty, empty), fmt))
        truncated = report(item("1"), item("2", PETS), limit=1)
        result = compare_reports(truncated, truncated)
        self.assertEqual(len(result["comparison"]["warnings"]), 2)

    def test_invalid_previous_reports(self):
        good = report(item("1"))
        bad_values = [[], {}, {"clusters": [], "generated_at": ""}, {"clusters": [{}], "generated_at": good["generated_at"]}]
        for field, value in (("score", True), ("score", float("nan")), ("score", 10 ** 400), ("signals", []), ("title", 3)):
            bad = json.loads(json.dumps(good))
            bad["clusters"][0][field] = value
            bad_values.append(bad)
        bad = json.loads(json.dumps(good))
        del bad["clusters"][0]["signals"][0]["id"]
        bad_values.append(bad)
        for value in bad_values:
            with self.subTest(value=str(value)[:100]):
                p = self.write("bad.json", value)
                with self.assertRaises(InputError):
                    load_report(p)
        p = self.dir / "bad.json"
        p.write_text("# Markdown report", encoding="utf-8")
        code, _, err = self.cli("--source", "hn", "--compare", str(p))
        self.assertEqual(code, 2)
        self.assertIn("cannot compare previous report", err)
        code, _, err = self.cli("--source", "hn", "--compare", str(self.dir / "missing.json"))
        self.assertEqual(code, 2)

    def test_cli_formats_and_rolling_snapshot(self):
        a = self.posts("a.jsonl", item("1"))
        b = self.posts("b.jsonl", item("1"), item("4", PETS))
        prev = str(self.dir / "previous.json")
        self.assertEqual(self.cli(a, "--save-report", prev)[0], 0)

        code, out, err = self.cli(a, "--compare", prev, "--only-changes")
        self.assertEqual((code, err), (0, ""))
        self.assertIn("No changed opportunities to show.", out)
        self.assertNotIn("#  Score", out)

        code, out, err = self.cli(b, "--compare", prev, "-f", "markdown")
        self.assertEqual(code, 0, err)
        self.assertIn("## Changes since previous report", out)
        self.assertIn("| New |", out)

        code, out, err = self.cli(b, "--compare", prev, "-f", "csv", "--only-changes")
        self.assertEqual(code, 0, err)
        rows = list(csv.DictReader(io.StringIO(out)))
        self.assertEqual([r["change"] for r in rows], ["new"])

        code, out, err = self.cli(b, "--compare", prev, "-f", "csv", "--only-changes", "--save-report", prev)
        self.assertEqual(code, 0, err)
        saved = load_report(prev)
        self.assertEqual(len(saved["clusters"]), 2)
        self.assertNotIn("comparison", saved)

        code, out, err = self.cli(a, "--compare", prev, "-f", "json")
        self.assertEqual(code, 0, err)
        data = json.loads(out)
        self.assertEqual(data["comparison"]["summary"]["not_seen"], 1)
        code, out, err = self.cli(a, "--compare", prev, "-f", "csv")
        rows = list(csv.DictReader(io.StringIO(out)))
        self.assertEqual(sum(r["change"] == "not_seen" for r in rows), 1)

        code, out, _ = self.cli(a, "-f", "csv")
        self.assertNotIn("score_delta", out.splitlines()[0])

    def test_cli_option_and_overwrite_errors(self):
        a = self.posts("a.jsonl", item("1"))
        prev = self.write("prev.json", report(item("1")))
        original = Path(prev).read_text()
        hard = self.dir / "hard.json"
        os.link(prev, hard)
        cases = [
            (a, "--only-changes"),
            (a, "--compare", prev, "--only-changes", "-f", "json"),
            (a, "--compare", prev, "-o", prev),
            (a, "--compare", prev, "--save-items", str(hard)),
            (a, "--save-report", a),
            (a, "--save-report", prev, "-o", prev),
            (a, "--save-report", "-"),
        ]
        for args in cases:
            with self.subTest(args=args):
                code, _, err = self.cli(*args)
                self.assertEqual(code, 2, err)
        self.assertEqual(Path(prev).read_text(), original)

    def test_failed_collection_preserves_snapshot(self):
        from demand_radar.fetch import FetchError
        prev = self.write("prev.json", report(item("1")))
        original = Path(prev).read_text()
        with patch("demand_radar.fetch.Client.get", side_effect=FetchError("unavailable")):
            code, _, err = self.cli("--source", "hn", "--no-cache", "--compare", prev, "--save-report", prev)
        self.assertEqual(code, 2)
        self.assertIn("was not written", err)
        self.assertEqual(Path(prev).read_text(), original)

    def test_atomic_failure_preserves_snapshot(self):
        a = self.posts("a.jsonl", item("1"))
        prev = self.write("prev.json", report(item("2")))
        original = Path(prev).read_text()
        with patch("demand_radar.cli.os.replace", side_effect=OSError("disk error")):
            code, _, err = self.cli(a, "--save-report", prev)
        self.assertEqual(code, 2)
        self.assertIn("disk error", err)
        self.assertEqual(Path(prev).read_text(), original)
        self.assertEqual(sorted(p.name for p in self.dir.iterdir()), ["a.jsonl", "prev.json"])
