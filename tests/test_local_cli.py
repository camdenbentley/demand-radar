import csv
import io
import json
import tempfile
from pathlib import Path

from helpers import ROOT, OfflineTest, listing, hn_hit, reddit_post
from demand_radar.local import load, parse_content
from demand_radar.models import InputError


class LocalTests(OfflineTest):
    def test_jsonl(self):
        items = parse_content('\n{"text":"Hello","likes":4,"date":"2026-12-30"}\n"Another post"\n', "jsonl")
        self.assertEqual(len(items), 2)
        self.assertEqual(items[0].score, 4)
        self.assertEqual(items[1].text, "Another post")

    def test_nested_replies(self):
        data = {"id": "a", "text": "Is there a tool for invoices?", "created_at": "2026-12-30",
                "replies": ["same", {"id": "b", "text": "me too", "replies": ["+1"]}]}
        items = parse_content(json.dumps(data), "json")
        self.assertEqual(len(items), 4)
        self.assertEqual([i.parent_id for i in items], ["", "a", "a", "b"])
        self.assertEqual(items[1].created, items[0].created)

    def test_csv_multiline_bom(self):
        content = '\ufeffBody,Likes,Replies\r\n"First line\nSecond line",7,"[""same""]"\r\n'
        items = parse_content(content, "csv")
        self.assertEqual(len(items), 2)
        self.assertEqual(items[0].text, "First line\nSecond line")
        self.assertEqual(items[0].score, 7)

    def test_plain_text(self):
        self.assertEqual(len(parse_content("one\ntwo\n", "txt")), 2)
        paragraphs = parse_content("one\ncontinued\n\ntwo\n", "txt")
        self.assertEqual([i.text for i in paragraphs], ["one\ncontinued", "two"])

    def test_raw_exports(self):
        self.assertEqual(parse_content(json.dumps([listing([reddit_post()]), listing([])]), "json")[0].source, "reddit")
        self.assertEqual(parse_content(json.dumps({"hits": [hn_hit()]}), "json")[0].source, "hn")
        self.assertEqual(parse_content('{"items":[{"text":"hello"}]}', "json")[0].text, "hello")

    def test_auto_detection(self):
        cases = [
            ('[{"text":"hello"}]', "hello"),
            ('{"text":"one"}\n{"text":"two"}', "one"),
            ("text,score\nhello,4\n", "hello"),
            ("plain text", "plain text"),
        ]
        for content, expected in cases:
            with self.subTest(content=content):
                self.assertEqual(parse_content(content, "auto")[0].text, expected)

    def test_invalid_inputs(self):
        cases = [
            ("{broken", "jsonl"),
            ("[1,2]", "json"),
            ("{", "json"),
            ('{"unknown":"x"}', "json"),
            ('{"text":42}', "json"),
            ('{"text":"x","score":"many"}', "json"),
            ('{"text":"x","date":"never"}', "json"),
            ('{"text":"x","replies":42}', "json"),
            ('{"text":"x","replies":[42]}', "json"),
            ("name,age\nbob,3\n", "csv"),
            ("text,score\nhello,1,extra\n", "csv"),
            ("hello", "xml"),
        ]
        for content, fmt in cases:
            with self.subTest(content=content, fmt=fmt), self.assertRaises(InputError):
                parse_content(content, fmt, "fixture")

    def test_error_location(self):
        with self.assertRaisesRegex(InputError, r"fixture:2:"):
            parse_content('"ok"\n{bad', "jsonl", "fixture")

    def test_empty_files(self):
        for fmt in ["jsonl", "csv", "txt", "auto"]:
            self.assertEqual(parse_content("", fmt), [])


class CLITests(OfflineTest):
    def setUp(self):
        super().setUp()
        self.example = str(ROOT / "examples" / "discussions.jsonl")

    def test_all_formats(self):
        for fmt in ["table", "markdown", "md", "json", "csv"]:
            with self.subTest(fmt=fmt):
                code, out, err = self.cli(self.example, "--format", fmt, "--as-of", "2026-12-31")
                self.assertEqual(code, 0, err)
                self.assertIn("freelance invoices", out)
        code, out, _ = self.cli(self.example, "-f", "json", "--as-of", "2026-12-31")
        data = json.loads(out)
        self.assertEqual(data["stats"]["signals"], 8)
        self.assertEqual(len(data["clusters"]), 5)
        self.assertEqual(data["stats"]["filtered_advertisements"], 1)

    def test_cli_filters(self):
        code, out, err = self.cli(self.example, "-f", "json", "--subreddit", "r/freelance",
                                  "--query", "invoices", "--since", "7d", "--as-of", "2026-12-31",
                                  "--min-score", "40", "--limit", "1")
        self.assertEqual(code, 0, err)
        data = json.loads(out)
        self.assertEqual(data["stats"]["signals"], 1)
        self.assertEqual(data["clusters"][0]["signals"][0]["id"], "p1")

    def test_stdin_and_undated_warning(self):
        code, out, err = self.cli("-", "-f", "json", stdin="Is there a tool for tracking expenses?")
        self.assertEqual(code, 0, err)
        self.assertEqual(json.loads(out)["stats"]["signals"], 1)
        code, out, err = self.cli("-", "--since", "7d", stdin="Is there a tool for tracking expenses?")
        self.assertEqual(code, 0)
        self.assertIn("undated", err)
        self.assertIn("No demand signals", out)

    def test_output_and_save_roundtrip(self):
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp) / "report.csv"
            saved = Path(tmp) / "saved.jsonl"
            code, out, err = self.cli(self.example, "-f", "csv", "-o", str(output),
                                      "--save-items", str(saved), "--as-of", "2026-12-31")
            self.assertEqual(code, 0, err)
            self.assertEqual(out, "")
            with output.open(newline="", encoding="utf-8") as f:
                self.assertEqual(len(list(csv.DictReader(f))), 8)
            self.assertEqual(len(load(str(saved))), len(load(self.example)))
            _, a, _ = self.cli(self.example, "-f", "json", "--as-of", "2026-12-31")
            _, b, _ = self.cli(str(saved), "-f", "json", "--as-of", "2026-12-31")
            self.assertEqual(json.loads(a), json.loads(b))

    def test_prevent_overwriting_input(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "input.txt"
            p.write_text("original", encoding="utf-8")
            for option in ["--output", "--save-items"]:
                code, _, err = self.cli(str(p), option, str(p))
                self.assertEqual(code, 2)
                self.assertIn("overwrite", err)
            self.assertEqual(p.read_text(), "original")

    def test_bad_arguments(self):
        cases = [
            ["--limit", "0"], ["--min-score", "nan"], ["--similarity", "0"],
            ["--since", "bad"], ["--half-life", "0"], ["--timeout", "0"],
            ["--subreddit", "../bad"], ["--offline", "--no-cache"],
            ["--source", "hn", "--subreddit", "python"], ["--query", " "],
            ["/nonexistent/demand-radar-input.txt"],
        ]
        for args in cases:
            with self.subTest(args=args):
                code, _, err = self.cli(self.example, *args)
                self.assertEqual(code, 2)
                self.assertTrue(err)

    def test_list_patterns_and_version(self):
        code, out, _ = self.cli("--list-patterns")
        self.assertEqual(code, 0)
        self.assertIn("willingness-to-pay", out)
        code, out, _ = self.cli("--version")
        self.assertEqual(code, 0)
        self.assertIn("0.1.0", out)

    def test_csv_formula_and_terminal_escape(self):
        record = {"id": "=1+1", "text": "Is there a tool for tracking invoices?", "url": "https://example.com"}
        code, out, _ = self.cli("-", "--input-format", "json", "-f", "csv", stdin=json.dumps(record))
        self.assertEqual(code, 0)
        row = list(csv.DictReader(io.StringIO(out)))[0]
        self.assertEqual(row["item_id"], "'=1+1")
        record["url"] = "https://example.com/\u009b31m"
        code, out, _ = self.cli("-", stdin=json.dumps(record))
        self.assertNotIn("\u009b", out)
