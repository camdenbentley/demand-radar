from helpers import OfflineTest
from demand_radar.detect import PATTERNS, analyze, detect, is_agreement, split_sentences
from demand_radar.models import clean


class DetectionTests(OfflineTest):
    def test_request_phrases(self):
        phrases = [
            "Is there a tool that tracks freelance invoices?",
            "Are there any good apps for tracking freelance invoices?",
            "Does anyone know an app for splitting bills?",
            "Anyone know of a free tool to compare leases?",
            "I wish there was an app for meal planning.",
            "I wish there were tools for counting inventory.",
            "Why is there no app to share pet medication schedules?",
            "Why doesn't anyone build a tool for sharing pet records?",
            "Someone should build a calendar for shift workers.",
            "There should be an app for tracking plant watering.",
            "I'm surprised there isn't an app for this workflow.",
            "I'm looking for a tool to organize research papers.",
            "Can anyone recommend a tool for managing subscriptions?",
            "I can't find an app that syncs handwritten notes.",
            "What tool can I use to convert scanned receipts?",
            "Any tools for automating customer followups?",
        ]
        for phrase in phrases:
            with self.subTest(phrase=phrase):
                d = detect(phrase)
                self.assertIsNotNone(d)
                self.assertIn("request", d.categories)

    def test_willingness_to_pay(self):
        for phrase in [
            "I'd pay for an invoice reminder app.",
            "I would happily pay for automatic invoice reminders.",
            "I'd pay $10/month for an app that tracks invoices.",
            "I'm willing to pay for a better scheduling tool.",
            "We would pay for software that reconciles expenses.",
            "I'd buy an app that tracks freelance invoices.",
            "Take my money for this feature.",
        ]:
            with self.subTest(phrase=phrase):
                d = detect(phrase)
                self.assertIsNotNone(d)
                self.assertEqual(d.categories[0], "willingness-to-pay")

    def test_complaints_and_workarounds(self):
        cases = {
            "Updating inventory is so tedious.": "complaint",
            "It's a pain to export these reports.": "complaint",
            "I'm tired of copying data between spreadsheets.": "complaint",
            "I hate having to reset passwords for clients.": "complaint",
            "This whole process is a waste of time.": "complaint",
            "I copy orders manually every day.": "workaround",
            "I have to manually update shipping records.": "workaround",
            "Every week I reconcile accounts by hand.": "workaround",
            "I spend three hours tracking customer payments.": "workaround",
            "My current workaround is copying rows into another sheet.": "workaround",
        }
        for phrase, category in cases.items():
            with self.subTest(phrase=phrase):
                d = detect(phrase)
                self.assertIsNotNone(d)
                self.assertIn(category, d.categories)

    def test_extraction(self):
        d = detect("Is there a tool that tracks freelance invoices? Thanks!")
        self.assertEqual(d.wants, ["a tool that tracks freelance invoices"])
        self.assertEqual(detect("I'd pay $10/month for an invoice tracker.").wants, ["an invoice tracker"])
        self.assertEqual(
            detect("Why is there no app to share pet schedules?").wants,
            ["an app to share pet schedules"],
        )

    def test_ads_and_resolved(self):
        cases = [
            "Sponsored: is there a tool for invoices?",
            "Check out my app. I wish there was a better calendar.",
            "I built a tool for invoices. Is there a tool like it?",
            "Use my code SAVE10. I'd pay for an app like this.",
            "Is there a tool for invoices? Edit: solved.",
            "Is there a tool for invoices? Never mind, I found one.",
        ]
        for text in cases:
            with self.subTest(text=text):
                self.assertIsNone(detect(text))
        self.assertIsNone(detect("Is there a tool for invoices?", "Show HN: Invoice app"))

    def test_negation_and_history(self):
        cases = [
            "There was a tool but it disappeared.",
            "I don't need a tool for tracking invoices.",
            "Updating spreadsheets is not very tedious.",
            "Exporting reports isn't a pain to do.",
            "I don't have to manually copy orders every day.",
            "I no longer spend hours tracking invoices.",
            "I wish there were more time.",
            "Why is there no milk in the fridge?",
            "Yesterday we went for a walk.",
        ]
        for text in cases:
            with self.subTest(text=text):
                self.assertIsNone(detect(text))

    def test_other_sentence_survives_filter(self):
        d = detect("There was a tool for exporting files. I wish there was an app for invoice reminders.")
        self.assertIsNotNone(d)
        self.assertEqual(len(d.quotes), 1)
        self.assertIn("invoice reminders", d.wants[0])

    def test_quotes_and_code_ignored(self):
        fence = chr(96) * 3
        text = "> Is there a tool for invoices?\n" + fence + "\nI wish there was an app for notes.\n" + fence
        self.assertIsNone(detect(clean(text)))
        self.assertIsNone(detect(clean("<blockquote>Is there a tool for invoices?</blockquote><p>Hello.</p>")))

    def test_html_and_apostrophes(self):
        text = clean("Hello<p>I&#x27;d pay for an invoice tracker.<p>Other text")
        self.assertIn("willingness-to-pay", detect(text).categories)
        self.assertIsNotNone(detect(clean("I’d pay for an invoice tracker.")))

    def test_multiple_categories(self):
        d = detect("Copying invoices is so tedious. I'd pay for an app that copies invoices.")
        self.assertEqual(d.categories, ["willingness-to-pay", "complaint"])
        self.assertEqual(d.wants[0], "an app that copies invoices")

    def test_title_detection(self):
        d = detect("", "Is there a tool for tracking expenses?")
        self.assertEqual(d.categories, ["request"])

    def test_filter_reason(self):
        self.assertEqual(analyze("Sponsored post. Is there a tool?")[1], "advertisement or self-promotion")

    def test_agreement(self):
        for text in ["same", "Same here!", "+1", "me too", "Ditto.", "I'd use this", "I need this too",
                     "I have the same problem", "same, I need this too", "This!"]:
            with self.subTest(text=text):
                self.assertTrue(is_agreement(text))

    def test_non_agreement(self):
        for text in ["", "not the same", "same as always", "This is a bad idea", "Yes, but it already exists",
                     "I don't agree", "Try using a spreadsheet", "me too, but I don't need it",
                     "similar problem happened yesterday to my neighbor"]:
            with self.subTest(text=text):
                self.assertFalse(is_agreement(text))

    def test_decimal_and_ellipsis(self):
        self.assertEqual(split_sentences("It costs 2.5 dollars. Next sentence."), ["It costs 2.5 dollars.", "Next sentence."])
        d = detect("Is there a tool that converts images to a ... rootfs partition?")
        self.assertIn("rootfs", d.wants[0])

    def test_pattern_ids_unique(self):
        self.assertEqual(len({p.id for p in PATTERNS}), len(PATTERNS))
