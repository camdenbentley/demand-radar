import json
import tempfile
import urllib.parse
from pathlib import Path
from unittest.mock import patch

from helpers import NOW, ROOT, OfflineTest, hn_hit

from demand_radar.detect import detect
from demand_radar.detector import Detector, load_detector
from demand_radar.models import InputError


class CustomDetectionTests(OfflineTest):
    def setUp(self):
        super().setUp()
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)

    def config(self, data):
        p = self.dir / "patterns.json"
        p.write_text(json.dumps(data), encoding="utf-8")
        return str(p)

    def test_languages(self):
        samples = {
            "es": [
                ("Pagaría por una herramienta para controlar facturas.", "willingness-to-pay"),
                ("¿Alguien conoce una aplicación para compartir recetas?", "request"),
                ("Tengo que copiar los pedidos manualmente.", "workaround"),
                ("Estoy cansado de actualizar hojas de cálculo.", "complaint"),
            ],
            "fr": [
                ("Je paierais pour un outil de suivi des factures.", "willingness-to-pay"),
                ("Existe-t-il une application pour partager des recettes ?", "request"),
                ("Je dois copier les commandes manuellement.", "workaround"),
                ("C’est très fastidieux de suivre les factures.", "complaint"),
            ],
            "de": [
                ("Ich würde für eine App zur Bestandsverwaltung bezahlen.", "willingness-to-pay"),
                ("Gibt es ein Tool für die Planung von Schichten?", "request"),
                ("Ich muss Rechnungen manuell übertragen.", "workaround"),
                ("Das Erfassen von Bestellungen ist sehr umständlich.", "complaint"),
            ],
            "pt": [
                ("Eu pagaria por uma ferramenta para controlar estoque.", "willingness-to-pay"),
                ("Procuro uma ferramenta para organizar pedidos.", "request"),
                ("Tenho que copiar os pedidos manualmente.", "workaround"),
                ("Estou cansado de atualizar planilhas.", "complaint"),
            ],
        }
        for lang, cases in samples.items():
            detector = Detector([lang])
            for text, category in cases:
                with self.subTest(lang=lang, text=text):
                    result = detector.detect(text)
                    self.assertIsNotNone(result)
                    self.assertIn(category, result.categories)
                    self.assertIsNone(detect(text))

    def test_multilingual_filtering_and_extraction(self):
        d = Detector(["all"])
        for text in (
            "No pagaría por una herramienta de facturas.",
            "Não pagaria por uma ferramenta de estoque.",
            "Ich würde nicht für eine App bezahlen.",
            "Je ne cherche pas un outil pour gérer les stocks.",
            "Código de descuento: necesito una herramienta para vender.",
            "Ojalá existiera una aplicación para recetas. [resuelto]",
            "> Je cherche un outil pour gérer les stocks.",
        ):
            with self.subTest(text=text):
                self.assertIsNone(d.detect(text))
        self.assertEqual(d.detect("Ich suche eine App zum Verwalten von Rechnungen.").wants,
                         ["eine App zum Verwalten von Rechnungen"])
        self.assertEqual(d.detect("Pagaría por una herramienta para controlar facturas.").wants,
                         ["una herramienta para controlar facturas"])
        self.assertIsNone(Detector(["es"]).detect("Is there a tool for tracking invoices?"))
        self.assertIsNotNone(Detector(["es,en"]).detect("Is there a tool for tracking invoices?"))

    def test_custom_rules(self):
        d = load_detector(["en"], str(ROOT / "examples/patterns.json"))
        found = d.detect("HOW CAN   I CONNECT my store to the warehouse?")
        self.assertEqual(found.patterns, ["shopify-integration"])
        self.assertEqual(found.wants, ["my store to the warehouse"])
        self.assertEqual(d.detect("My inventory is always out of sync.").categories, ["complaint"])
        self.assertIsNone(d.detect("Copying invoices is so tedious."))
        self.assertEqual(d.analyze("How can I connect stores?", "Hiring a developer"), (None, "custom exclusion"))

        literal = Detector(config={
            "replace_builtin": True,
            "patterns": [{"id": "literal", "category": "request", "phrase": "C++ helper"}],
        })
        self.assertIsNotNone(literal.detect("Any C++ helper around here?"))
        self.assertIsNone(literal.detect("Any CC helper around here?"))
        self.assertIsNone(literal.detect("Is there a tool for tracking invoices?"))

    def test_invalid_configurations(self):
        base = {"id": "custom", "category": "request", "phrase": "help me sync"}
        bad = [
            [],
            {"unknown": True},
            {"patterns": {}},
            {"replace_builtin": "yes"},
            {"replace_builtin": True},
            {"disabled": ["missing"]},
            {"exclude": [""]},
            {"patterns": [dict(base, id="would-pay")]},
            {"patterns": [dict(base, id="es-custom")]},
            {"patterns": [base, base]},
            {"patterns": [dict(base, category="other")]},
            {"patterns": [dict(base, regex="x")]},
            {"patterns": [dict(base, extract="before")]},
            {"patterns": [{"id": "x", "category": "request", "regex": "["}]},
            {"patterns": [{"id": "x", "category": "request", "regex": ".*"}]},
        ]
        for data in bad:
            with self.subTest(data=data):
                with self.assertRaises(InputError):
                    load_detector(path=self.config(data))
        with self.assertRaises(InputError):
            Detector(["it"])
        p = self.dir / "bad.json"
        p.write_text("{", encoding="utf-8")
        code, _, err = self.cli(str(ROOT / "examples/notes.txt"), "--patterns", str(p))
        self.assertEqual(code, 2)
        self.assertIn("invalid pattern configuration", err)

    def test_cli_examples_and_protection(self):
        source = str(ROOT / "examples/multilingual.jsonl")
        patterns = str(ROOT / "examples/patterns.json")
        code, out, err = self.cli(source, "-l", "all", "--patterns", patterns, "-f", "json")
        self.assertEqual(code, 0, err)
        self.assertEqual(json.loads(out)["stats"]["signals"], 6)
        code, out, err = self.cli("--language", "de", "--list-patterns")
        self.assertEqual(code, 0, err)
        self.assertIn("de-searching", out)
        self.assertNotIn("would-buy", out)
        own = self.config({"disabled": ["would-pay"]})
        code, _, err = self.cli(source, "--patterns", own, "-o", own)
        self.assertEqual(code, 2)
        self.assertIn("overwrite", err)
        code, _, err = self.cli(source, "--language", "xx")
        self.assertEqual(code, 2)
        self.assertIn("unknown language", err)

    def test_online_search_and_comments_use_detector(self):
        urls = []
        text = "Je cherche un outil pour gérer les stocks."

        def get(url):
            urls.append(urllib.parse.unquote_plus(url))
            if "/search_by_date" in url:
                return {"hits": [hn_hit("1", text, points=10, num_comments=1)], "nbPages": 1}
            return {
                "id": 1, "type": "story", "text": text, "author": "alice",
                "children": [{"id": 2, "type": "comment", "text": "same", "author": "bob", "children": []}],
            }

        with patch("demand_radar.fetch.Client.get", side_effect=get):
            code, out, err = self.cli("--source", "hn", "--no-cache", "--language", "fr", "-f", "json")
        self.assertEqual(code, 0, err)
        self.assertEqual(sum("/search_by_date" in u for u in urls), 3)
        self.assertTrue(any("je cherche un outil" in u for u in urls))
        self.assertTrue(any("/items/1" in u for u in urls))
        self.assertEqual(json.loads(out)["stats"]["signals"], 1)

        urls.clear()
        with patch("demand_radar.fetch.Client.get", side_effect=get):
            code, _, err = self.cli("--source", "hn", "--no-cache", "-l", "fr", "--phrase", "custom search", "--comments", "0")
        self.assertEqual(code, 0, err)
        self.assertEqual(len(urls), 1)
        self.assertIn("custom search", urls[0])

    def test_regex_only_requires_online_search_terms(self):
        p = self.config({
            "replace_builtin": True,
            "patterns": [{"id": "custom", "category": "request", "regex": "sync.*stores"}],
        })
        code, _, err = self.cli("--source", "hn", "--patterns", p)
        self.assertEqual(code, 2)
        self.assertIn("need a search phrase", err)
        code, _, err = self.cli("-", "--input-format", "txt", "--patterns", p)
        self.assertEqual(code, 0, err)
