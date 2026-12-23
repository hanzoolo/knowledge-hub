"""Line-format parsers, fed the kind of Markdown the chat sites actually return."""

import unittest

import helpers  # noqa: F401  (sys.path)
from khub import formats

PLAN = """Here is the plan:
TITLE | How Money Works
CHAPTER | 1 | What money is | functions and forms
CHAPTER | 02 | How money is created | banks, central banks
TERM | money | an asset generally accepted as payment
CARD | C01 | CONCEPT | Functions of money | 01 | medium of exchange, unit of account, store of value
CARD | M01 | MECHANISM | Money creation by bank lending | 02 | loans create deposits
CARD | I01 | INSTITUTION | Central bank | 02 | what it controls
LINK | M01 | depends_on | C01
LINK | I01 | explains | M01
CONTESTED | Do banks lend out deposits? | Loans create deposits (McLeay et al. 2014) | Fractional reserve multiplier (textbook) | M01
"""


class Plan(unittest.TestCase):
    def test_parse_and_check(self):
        plan, rejects = formats.parse_plan(PLAN)
        self.assertEqual(rejects, [("Here is the plan:", "unknown or short line")])
        self.assertEqual(plan["title"], "How Money Works")
        self.assertEqual([c["n"] for c in plan["chapters"]], ["01", "02"])
        self.assertEqual([c["id"] for c in plan["cards"]], ["C01", "M01", "I01"])
        self.assertEqual(plan["contested"][0]["cards"], ["M01"])
        self.assertEqual(formats.check_plan(plan), [])

    def test_round_trip(self):
        plan, _ = formats.parse_plan(PLAN)
        again, rejects = formats.parse_plan(formats.render_plan(plan))
        self.assertEqual((again, rejects), (plan, []))

    def test_problems(self):
        plan, rejects = formats.parse_plan(PLAN + "CARD | X01 | MECHANISM | bad prefix | 01 | -\n"
                                           "CARD | M01 | MECHANISM | dup | 01 | -\n"
                                           "CARD | M09 | MECHANISM | nowhere | 07 | -\n"
                                           "LINK | M01 | causes | C01\n")
        self.assertEqual(len(rejects), 3)  # prose line, bad prefix, bad link kind
        problems = formats.check_plan(plan)
        self.assertIn("card M01 appears twice", problems)
        self.assertTrue(any("chapter 07" in p for p in problems))


FILL = """Sure! Here are the cards.

```text
CARD M01 | MECHANISM | Money creation by bank lending
C01 | actors | Commercial banks create most money by lending. | https://www.bankofengland.co.uk/x | the majority of money in the modern economy is created by commercial banks | 2014-03
- C02 | steps | A loan creates a matching deposit \\| at the same time. | [https://ex.org/a](https://ex.org/a) | creates a matching deposit | 2014
**C03** | outputs | New money appears. | <https://ex.org/b> | new money | sometime
C04 | limits | Missing fields | https://ex.org/c
SUGGEST | CONCEPT | Broad money | needed to explain M4
### CARD | I01 | INSTITUTION | Central bank
C01 | powers | It sets the policy rate. | https://ex.org/cb | sets the policy rate | 2023-09
```
"""


class Fill(unittest.TestCase):
    def test_messy_markdown(self):
        cards, sugg, rejects = formats.parse_fill(FILL)
        self.assertEqual(sorted(cards), ["I01", "M01"])
        m = cards["M01"]["claims"]
        self.assertEqual([c["id"] for c in m], ["C01", "C02", "C03"])
        self.assertEqual(m[1]["text"], "A loan creates a matching deposit | at the same time.")
        self.assertEqual(m[1]["url"], "https://ex.org/a")
        self.assertEqual(m[2]["url"], "https://ex.org/b")
        self.assertEqual((m[2]["date"], m[2]["date_raw"]), ("", "sometime"))
        self.assertEqual(sugg[0]["name"], "Broad money")
        self.assertEqual(len(rejects), 1)
        self.assertIn("6 fields", rejects[0][1])
        self.assertEqual(cards["I01"]["claims"][0]["date"], "2023-09")


class Review(unittest.TestCase):
    def test_patches_and_end_line(self):
        text = """```
M01.C02 | wrong | major | A loan creates a deposit; reserves are not lent out. | https://ex.org/fix
m01/c03 | disputed | minor | Post-Keynesians say supply is endogenous \\| demand-led | -
I01.C01 | sideways | major | x | -
END REVIEWED M01, I01
```"""
        patches, reviewed, rejects = formats.parse_review(text)
        self.assertEqual(reviewed, ["M01", "I01"])
        self.assertEqual([(p["card"], p["claim"], p["kind"]) for p in patches],
                         [("M01", "C02", "wrong"), ("M01", "C03", "disputed")])
        self.assertEqual(patches[0]["evidence"], "https://ex.org/fix")
        self.assertEqual(patches[1]["fix"], "Post-Keynesians say supply is endogenous | demand-led")
        self.assertEqual(patches[1]["evidence"], "")
        self.assertEqual(len(rejects), 1)

    def test_all_fine_vs_cut_off(self):
        self.assertEqual(formats.parse_review("```\nEND REVIEWED M01\n```")[:2], ([], ["M01"]))
        self.assertIsNone(formats.parse_review("M01.C01 | wrong | major | x | -")[1])


class Audit(unittest.TestCase):
    def test_terms(self):
        out, rej = formats.parse_audit("TERM | Money | asset accepted as payment | https://ex.org\n"
                                       "Reserves | deposits banks hold at the central bank | -\n")
        self.assertEqual(out["money"]["url"], "https://ex.org")
        self.assertEqual(out["reserves"]["definition"], "deposits banks hold at the central bank")


if __name__ == "__main__":
    unittest.main()
