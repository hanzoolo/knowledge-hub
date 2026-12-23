"""Fetch → classify → match against a local server: the runner's own checks."""

import unittest

import helpers
from khub import fetch, match, tiers
from khub.steps import verify


def claim(url, key, date="2014-03"):
    return {"id": "C01", "field": "x", "text": "t", "url": url, "key": key, "date": date, "date_raw": ""}


class Match(unittest.TestCase):
    TEXT = ("Banks do not act simply as intermediaries. Whenever a bank makes a loan, it simultaneously "
            "creates a matching deposit in the borrower's bank account. This creates new money.")

    def test_levels(self):
        self.assertEqual(match.find_passage(self.TEXT, "simultaneously creates a matching deposit")["method"], "exact")
        self.assertEqual(match.find_passage(self.TEXT, "Simultaneously creates — a matching deposit!")["method"],
                         "normalised")
        fz = match.find_passage(self.TEXT, "a loan creates a matching deposit in the account of the borrower")
        self.assertEqual(fz["method"], "fuzzy")
        self.assertGreaterEqual(fz["score"], verify.WEAK)
        self.assertLess(match.find_passage(self.TEXT, "inflation targeting regime of 2 percent")["score"],
                        verify.WEAK)

    def test_passage_has_context_and_cap(self):
        p = match.find_passage(self.TEXT, "creates a matching deposit")["passage"]
        self.assertIn("intermediaries", p)
        long = ". ".join(f"Sentence number {i} is here" for i in range(400)) + "."
        self.assertLessEqual(len(match.find_passage(long, "Sentence number 200 is here")["passage"]),
                             match.PASSAGE_CAP + 4)


class Verify(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = helpers.sandbox()
        cls.srv = helpers.Server().__enter__()

    @classmethod
    def tearDownClass(cls):
        cls.srv.__exit__(None, None, None)

    def check(self, path, key, date="2014-03"):
        page = fetch.fetch(self.srv.base + path, self.tmp / "cache")
        return verify.check_claim(claim(self.srv.base + path, key, date), page)

    def test_found_with_date(self):
        r = self.check("/article", "creates a matching deposit in the borrower's bank account")
        self.assertEqual((r["status"], r["page_date"], r["flags"]), ("found", "2014-03", []))
        self.assertNotIn("Home | About", r["passage"])  # nav stripped

    def test_date_mismatch_flag(self):
        r = self.check("/article", "creates a matching deposit", date="2019")
        self.assertTrue(any(f.startswith("date:") for f in r["flags"]))

    def test_not_found(self):
        self.assertEqual(self.check("/article", "gold standard was abandoned in 1971")["status"], "not-found")

    def test_pdf(self):
        r = self.check("/notes.pdf", "reduced to zero percent in March 2020", date="2020-03")
        self.assertEqual((r["kind"], r["status"], r["page_date"]), ("pdf", "found", "2020-03"))

    def test_problem_pages(self):
        self.assertEqual(self.check("/soft404", "x y z")["status"], "dead")
        self.assertEqual(self.check("/gone", "x")["status"], "dead")
        self.assertEqual(self.check("/forbidden", "x")["status"], "blocked")
        self.assertEqual(self.check("/app", "x")["status"], "no-text")
        moved = self.check("/moved", "x")
        self.assertEqual(moved["status"], "dead")
        self.assertIn("home page", moved["reason"])
        self.assertEqual(self.check("/paywall", "full results of the regression")["status"], "paywall")
        self.assertEqual(fetch.fetch("http://127.0.0.1:9/none", self.tmp / "cache")["kind"], "error")

    def test_cache(self):
        before = self.srv.hits.get("/article", 0)
        fetch.fetch(self.srv.base + "/article", self.tmp / "cache2")
        fetch.fetch(self.srv.base + "/article", self.tmp / "cache2")
        self.assertEqual(self.srv.hits["/article"], before + 1)


class Tiers(unittest.TestCase):
    def test_badges(self):
        cases = {"https://www.bankofengland.co.uk/q": "CB", "https://www.federalreserve.gov/x": "CB",
                 "https://www.bis.org/a": "CB", "https://www.imf.org/x": "GOV",
                 "https://www.ons.gov.uk/x": "GOV", "https://fred.stlouisfed.org/x": "CB",
                 "https://doi.org/10.1/x": "PAPER", "https://papers.ssrn.com/x": "PAPER",
                 "https://economics.mit.edu/x": "PAPER", "https://www.youtube.com/watch": "TALK",
                 "https://en.wikipedia.org/wiki/Money": "WEB", "https://www.bsp.gov.ph/x": "CB"}
        for url, want in cases.items():
            self.assertEqual(tiers.badge(url), want, url)


if __name__ == "__main__":
    unittest.main()
