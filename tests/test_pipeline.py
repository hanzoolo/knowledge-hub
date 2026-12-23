"""The whole pipeline offline: fake model replies (KH_FAKE_MODELS) + local web server.

Covers: plan gate, a card missing from a fill reply (asked again), a review reply
without END REVIEWED (asked again), every merge outcome, citation checks,
publishing, and resuming without calling any model twice.
"""

import os
import shutil
import unittest
from pathlib import Path

import helpers

PLAN = """TITLE | Test Money
CHAPTER | 01 | What money is | basics
CHAPTER | 02 | How money is made | banks
TERM | money | an asset accepted as payment
CARD | C01 | CONCEPT | Policy tools | 01 | what central banks use
CARD | M01 | MECHANISM | Bank lending | 02 | loans create deposits
CARD | I01 | INSTITUTION | Central bank | 02 | powers
LINK | M01 | depends_on | C01
CONTESTED | Do banks lend out deposits? | Loans create deposits (BoE 2014) | Multiplier view (textbooks) | M01
"""


def fill_replies(base):
    first = f"""```text
CARD C01 | CONCEPT | Policy tools
C01 | definition | Central banks steer short rates with a policy rate. | {base}/notes.pdf | set a policy rate to steer short-term interest rates | 2020-03
C02 | example | Reserve requirements were cut to zero in 2020. | {base}/notes.pdf | Reserve requirements were reduced to zero percent | 2020-03
CARD M01 | MECHANISM | Bank lending
C01 | actors | Commercial banks create most money. | {base}/article | the majority of money in the modern economy is created by commercial banks | 2014-03
C02 | steps | A new loan creates a matching deposit. | {base}/article | a loan creates a matching deposit in the borrowers account | 2014-03
C03 | outputs | The page for this one is gone. | {base}/gone | anything at all | 2014
C04 | failure conditions | Heterodox view: banks are constrained by reserves. | {base}/paywall | full text of the regression results | 2018
```"""
    again = f"""```
CARD I01 | INSTITUTION | Central bank
C01 | powers | Central banks print all deposits. | {base}/notes.pdf | Central banks set a policy rate | 2020
C02 | mandate | Central banks fix the gold price. | {base}/article | the monetary policy of the central bank | 2014-03
```"""
    return first, again


def review_replies(base):
    cut = "```\nC01.C02 | missing | minor | Reserve requirements in the US were cut to zero in March 2020. | -\n```"
    full = f"""```
C01.C02 | missing | minor | Reserve requirements in the US were cut to zero in March 2020. | -
M01.C02 | disputed | minor | Some argue reserves still constrain lending. | {base}/article
I01.C01 | wrong | major | Whenever a bank makes a loan it creates a matching deposit. | {base}/article
I01.C02 | wrong | major | Central banks don't fix the gold price today. | {base}/gone
M01.C01 | missing | minor | Banks also keep gold bars in their vaults for lending. | -
END REVIEWED C01 I01 M01
```"""
    return cut, full


CH01 = "## Tools\n\nCentral banks steer rates [S01].\n\n## Key takeaways\n\n- Policy rates matter [S01].\n"
CH02 = ("## Lending\n\nBanks create money [S02]. A link is gone [S03] (unverified). Made up [S99].\n\n"
        "## Key takeaways\n\n- Loans create deposits [S02].\n")


class Pipeline(unittest.TestCase):
    def setUp(self):
        self.tmp = helpers.sandbox()
        self.srv = helpers.Server().__enter__()
        self.fake = self.tmp / "fake"
        base = self.srv.base
        files = {"01-plan/plan.reply.md": PLAN,
                 "03-fill/batch-01.reply.md": fill_replies(base)[0],
                 "03-fill/batch-01-again.reply.md": fill_replies(base)[1],
                 "05-review/batch-01.reply.md": review_replies(base)[0],
                 "05-review/batch-01-again.reply.md": review_replies(base)[1],
                 "08-write/ch01.reply.md": CH01, "08-write/ch02.reply.md": CH02}
        os.environ["KH_FAKE_MODELS"] = str(self.fake)
        self.files = files
        self.out = []

    def tearDown(self):
        self.srv.__exit__(None, None, None)
        os.environ.pop("KH_FAKE_MODELS", None)

    def install_fakes(self, job):
        for rel, text in self.files.items():
            p = self.fake / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(text)

    def test_end_to_end(self):
        from khub import paths, pipeline
        from khub.job import Job
        from khub.steps import plan as plan_step
        job = Job.create("test money", chapters=2)
        self.install_fakes(job)
        self.assertFalse(pipeline.run(job, echo=self.out.append))   # stops at the plan gate
        self.assertIn("kh approve", self.out[-1])
        self.assertEqual(job.step_state("plan"), "review")
        plan_step.approve(job)
        self.assertTrue(pipeline.run(job, echo=self.out.append))

        merged = paths.read_json(job.dir / "07-merge" / "merged.json")
        st = {f"{cid}.{cl['id']}": cl["status"] for cid, c in merged["cards"].items() for cl in c["claims"]}
        self.assertEqual(st, {"C01.C01": "verified", "C01.C02": "corrected",
                              "I01.C01": "corrected", "I01.C02": "rejected",
                              "M01.C01": "verified", "M01.C02": "disputed",
                              "M01.C03": "unverified", "M01.C04": "unverified"})
        m01 = {cl["id"]: cl for cl in merged["cards"]["M01"]["claims"]}
        self.assertEqual(m01["C01"]["text"], "Commercial banks create most money.")  # unbacked fix: not applied
        self.assertEqual(m01["C01"]["note"], "Banks also keep gold bars in their vaults for lending.")
        self.assertIn("unchecked", m01["C01"]["reason"])
        self.assertTrue(m01["C04"]["heterodox"])
        self.assertEqual(m01["C04"]["text"], "banks are constrained by reserves.")
        self.assertEqual(m01["C04"]["check"], "paywall")
        self.assertEqual(m01["C02"]["counter"]["source"], "S02")
        i01 = {cl["id"]: cl for cl in merged["cards"]["I01"]["claims"]}
        self.assertEqual(i01["C01"]["source"], "S02")  # moved to the reviewer's backed source
        self.assertEqual(merged["stats"]["total"], 8)

        report = paths.read_json(job.dir / "08-write" / "report.json")
        self.assertEqual(report["02"]["unknown_sources"], ["S99"])
        self.assertEqual(report["02"]["unverified_used"], ["S03"])

        # the pack
        dest = Path(job.data["published"])
        self.assertTrue(str(dest).startswith(str(self.tmp)))
        man = paths.read_json(dest / "manifest.json")
        self.assertEqual([c["n"] for c in man["chapters"]], ["01", "02"])
        for f in ["pack.md", "sources.md", "sources.json", "glossary.md", "provenance.md"] + \
                [c["file"] for c in man["chapters"]] + [c["file"] for c in man["cards"]]:
            self.assertTrue((dest / f).exists(), f)
        ch2 = (dest / man["chapters"][1]["file"]).read_text()
        self.assertIn("## Sources", ch2)
        self.assertIn("[← What money is]", ch2)
        self.assertIn("4 of 8 claims verified (50%)", (dest / "pack.md").read_text())
        self.assertIn("I01 · Central bank", (dest / "pack.md").read_text())

    def test_resume_never_asks_twice_and_redo(self):
        from khub import cli, paths, pipeline
        from khub.job import Job
        from khub.steps import plan as plan_step
        job = Job.create("test money", chapters=2)
        self.install_fakes(job)
        pipeline.run(job, echo=self.out.append)
        plan_step.approve(job)
        pipeline.run(job, until="verify", echo=self.out.append)
        self.assertEqual(job.step_state("review"), "todo")
        # From here, a model call would fail: replies must come from the job's own files.
        for rel in ["03-fill", "01-plan"]:
            shutil.rmtree(self.fake / rel)
        pipeline.run(Job(job.dir), echo=self.out.append)
        job = Job(job.dir)
        self.assertTrue(job.data["published"])
        hits = dict(self.srv.hits)
        # redo review: verify's page cache survives, so no page is fetched again
        shutil.rmtree(self.fake)
        self.fake.mkdir()
        self.install_fakes(job)
        cli.main(["redo", job.name, "review"])
        job = Job(job.dir)
        self.assertEqual(job.step_state("review"), "todo")
        self.assertTrue(any((job.dir / "trash").iterdir()))
        pipeline.run(job, echo=self.out.append)
        self.assertEqual(dict(self.srv.hits), hits)
        self.assertEqual(paths.read_json(job.dir / "07-merge" / "merged.json")["stats"]["total"], 8)


AUDIT_GPT = "```\nmoney | an asset generally accepted as payment for goods and debts | https://ex.org/m\n```"
AUDIT_GEM = "```\nmoney | a social ledger of credit and debt between people | https://ex.org/g\n```"
RESOLVE = "TERM | money | an asset generally accepted as final payment | ChatGPT stresses the asset, Gemini the credit relation\n"
GROK = "```\nM01.C02 | both-credible | The BoE 2014 paper and Moore 1988 support the claim; multiplier views persist in textbooks. | https://ex.org/grok\n```"


class Optional(Pipeline):
    def run_job(self, **opts):
        from khub import pipeline
        from khub.job import Job
        from khub.steps import plan as plan_step
        job = Job.create("test money", chapters=2)
        job.data["options"].update(opts)
        job.save()
        self.files.update({"02-audit/chatgpt.reply.md": AUDIT_GPT, "02-audit/gemini.reply.md": AUDIT_GEM,
                           "02-audit/resolve.reply.md": RESOLVE, "06-grok/disputed.reply.md": GROK})
        self.install_fakes(job)
        pipeline.run(job, echo=self.out.append)
        plan_step.approve(job)
        self.assertTrue(pipeline.run(job, echo=self.out.append))
        return Job(job.dir)

    def test_audit_and_grok(self):
        from khub import paths
        job = self.run_job(audit=True, grok=True)
        terms = paths.read_json(job.dir / "02-audit" / "terms.json")
        self.assertTrue(terms[0]["diverged"])
        self.assertEqual(terms[0]["definition"], "an asset generally accepted as final payment")
        self.assertEqual(job.plan()["terms"], terms)  # later steps see the settled terms
        merged = paths.read_json(job.dir / "07-merge" / "merged.json")
        c02 = next(c for c in merged["cards"]["M01"]["claims"] if c["id"] == "C02")
        self.assertEqual(c02["grok"]["verdict"], "both-credible")
        dest = Path(job.data["published"])
        self.assertIn("Definitions differ", (dest / "glossary.md").read_text())
        self.assertIn("Grok's view (both-credible)", (dest / "cards" / "M01-bank-lending.md").read_text())
        self.assertIn("audit", [line.split(":")[0] for line in self.out])

    def test_grok_limit_is_skipped_not_fatal(self):
        from khub import models
        from khub.models import ModelUnavailable
        real = models.bridge

        def bridge(job, step, provider, *a, **k):
            if provider == "grok":
                raise ModelUnavailable("grok is out of free messages: Free tier limit reached")
            return real(job, step, provider, *a, **k)
        models.bridge = bridge
        try:
            job = self.run_job(grok=True)
        finally:
            models.bridge = real
        self.assertEqual(job.data["steps"]["grok"]["skipped"], "grok limit reached")
        self.assertTrue(job.data["published"])


if __name__ == "__main__":
    unittest.main()
