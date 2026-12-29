"""Sums a question needs are worked out by Iris, not in the model's head (jarvis_core/sums.py)."""
import unittest

from jarvis_core import sums

FOOD = "User: 62 guests are coming now\nUser: the caterer agreed on 450 per person"


class Value(unittest.TestCase):
    def test_written_sums(self):
        for text, want in (("62 * 450", 27900), ("62 × ₹450", 27900), ("62 x 450", 27900), ("(350 - 260) * 12", 1080), ("1,200 * 15 / 100", 180),
                           ("Rs. 1,00,000 / 4", 25000), ("10 − 4", 6), ("-3 + 5", 2), ("7 / 2", 3.5), ("12 ÷ 4", 3)):
            with self.subTest(text):
                self.assertAlmostEqual(sums.value(text), want)

    def test_anything_else_is_refused(self):
        for text in ("", "2 ** 99", "2 // 1", "__import__('os')", "a * 2", "1 / 0", "5%", "3 guests * 4", "(" * 90 + "1" + ")" * 90, "9 *", "1.2.3 + 1",
                     "1" * 200, "1e9 * 2", "0x10 + 1"):
            with self.subTest(text[:20]):
                self.assertIsNone(sums.value(text))

    def test_shown_without_noise(self):
        self.assertEqual([sums.shown(n) for n in (27900.0, 3.5, 0.1 + 0.2, 10 / 3)], ["27900", "3.5", "0.3", "3.33"])


class Needed(unittest.TestCase):
    def test_asked_only_for_a_question_about_an_amount_with_numbers_around(self):
        self.assertTrue(sums.needed("What will the food cost us altogether?", FOOD))
        self.assertTrue(sums.needed("mothama evlo aagum?", FOOD))
        self.assertTrue(sums.needed("மொத்தம் எவ்வளவு?", FOOD))
        self.assertFalse(sums.needed("What will the food cost?", "User: we are having a party"))
        self.assertFalse(sums.needed("Who is coming to the party?", FOOD))


class Note(unittest.TestCase):
    def ask(self, reply):
        self.sent = []

        def model(messages):
            self.sent.append(messages)
            if isinstance(reply, Exception):
                raise reply
            return reply
        return model

    def test_the_models_own_result_is_never_taken(self):
        text = sums.note(self.ask("1. food = 62 * 450 = 24300"), "What will the food cost altogether?", FOOD)
        self.assertIn("- food: 62 * 450 = 27900", text)
        self.assertNotIn("24300", text)
        self.assertIn("450 per person", self.sent[0][-1]["content"])

    def test_a_sum_without_a_name_counts_too(self):
        for line, want in (("(215 - 165) * 12", 600), ("62 * 450 = 24300", 27900), ("- 2860 / 11", 260), ("2) 4700 + 7300 + 2700", 14700), ("-5 + 8", 3)):
            with self.subTest(line):
                self.assertEqual([row[2] for row in sums.read(line)], [want])
        self.assertEqual(len(sums.read("a = 3 * 120\na = 3 * 120")), 1)

    def test_a_sum_with_an_invented_number_is_not_used(self):
        self.assertEqual(sums.note(self.ask("62 * 480"), "What will the food cost altogether?", FOOD), "")
        self.assertIn("= 62\n", sums.note(self.ask("62 * 1\n450 * 12"), "What will the food cost altogether in a year?", FOOD))
        for written, text, want in (("40500 * 85 / 100", "40500, 15% off", True), ("40500 * 80 / 100", "40500, 15% off", False), ("3 * 450", "three at 450", True),
                                    ("3 * 450", "some at 450", False), ("1200 / 4", "1,200 for 4", True), ("(58 + 61 + 52) / 3", "58, 61, 52", True), ("(58 + 61 + 52) / 4", "58, 61, 52", False)):
            with self.subTest(written + text):
                self.assertEqual(sums.grounded(written, text), want)

    def test_tamil_in_english_letters_comes_with_its_meaning(self):
        said = sums.note(self.ask("62 * 450"), "mothama evlo aagum?", FOOD)
        self.assertIn('the answer to "mothama evlo aagum?" is 27900', said)
        self.assertIn("evlo = how much", self.sent[0][-1]["content"])
        self.assertIn("Thalaiku", self.sent[0][0]["content"])
        sums.note(self.ask("62 * 450"), "What is the total?", FOOD)
        self.assertNotIn("Thalaiku", self.sent[0][0]["content"])       # an English question is asked as before

    def test_the_days_the_user_gave_are_used_not_a_whole_month(self):
        talk = "User: Auto ku daily 160 rubaa selavu aagudhu.\nUser: Maasam 24 naal office poren."
        replies = iter(["160 * 30", "160 * 24"])
        sent = []
        text = sums.note(lambda m: (sent.append(m), next(replies))[1], "Oru maasathuku auto selavu evlo?", talk)
        self.assertIn("160 * 24 = 3840", text)
        self.assertIn("24 days", sent[1][-1]["content"])
        again = iter(["160 * 30", "160 * 31"])                       # still a whole month: no wrong exact answer
        self.assertEqual(sums.note(lambda m: next(again), "Oru maasathuku auto selavu evlo?", talk), "")
        self.assertIn("= 4800", sums.note(self.ask("160 * 30"), "How much is that a month?", "User: 160 a day"))
        self.assertTrue(sums.grounded("160 * 30", "it runs 30 days at 160"))

    def test_a_number_nobody_said_needs_a_reason_in_the_conversation(self):
        for written, talk, want in (("600 * 12", "Oru naal sambalam 600 rubaa. Maasa sambalam evlo?", False), ("600 * 12", "600 a month, how much a year?", True),
                                    ("5 * 14 / 100", "Naanga 5 per, train 14 minutes late", False), ("500 * 14 / 100", "14 percent of 500", True),
                                    ("45 * 365", "paal 45 rubaa, vaarathuku evlo", False), ("45 * 7", "paal 45 rubaa, vaarathuku evlo", True),
                                    ("40 * 24", "40 litres an hour, a whole day", True), ("3 * 12", "3 dozen eggs", True), ("500 * 1.5 / 1000", "500 for a kg, 1.5", True),
                                    ("90 * 60", "90 rupees each", False), ("80 * 30", "ஒரு நாளுக்கு 80, ஒரு மாதத்துக்கு?", True)):
            with self.subTest(written + " | " + talk):
                self.assertEqual(sums.grounded(written, talk), want)

    def test_people_in_tamil_with_english_letters(self):
        from jarvis_core.agent import tanglish

        self.assertIn("6 people", tanglish.gloss("Bill 2430 rubaa vandhuchu. Naanga 6 per."))
        self.assertIn("micham = left over", tanglish.gloss("Ippo evlo micham irukku?"))
        self.assertNotIn("people", tanglish.gloss("selavu 5 per cent evlo"))
        self.assertEqual(tanglish.gloss("It costs 450 per person, 5 per day."), "")

    def test_no_sum_or_a_broken_reply_changes_nothing(self):
        for reply in ("NONE", "", "I think it is 24300", "guests = 62", "62", "2026-12-28 is a Monday", "food = guests * price", RuntimeError("down")):
            with self.subTest(str(reply)):
                self.assertEqual(sums.note(self.ask(reply), "What will the food cost altogether?", FOOD), "")

    def test_the_model_is_not_asked_when_no_amount_is_wanted(self):
        self.assertEqual(sums.note(self.ask("a = 1 + 1"), "Who is coming?", FOOD), "")
        self.assertEqual(self.sent, [])

    def test_only_a_few_lines_are_kept(self):
        self.assertEqual(len(sums.read("\n".join(f"s{i} = {i} + 1" for i in range(9)))), sums.MAX_SUMS)


if __name__ == "__main__":
    unittest.main()
