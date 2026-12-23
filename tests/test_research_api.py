"""The parts UYANIXUS drives: brief, replan, plan-edit, --json, extend rounds, quiz."""

import contextlib
import io
import json
import os
from pathlib import Path

import helpers
import test_pipeline

BRIEF = """TOPIC | test money
TITLE | Test Money
LEVEL | beginner
GOAL | Where does new money come from?
GOAL | What does a central bank control?
CHAPTERS | 2
CARDS | 3
EMPHASIS | mechanism, institution
PREFER | central banks
AVOID | blogs
EXCLUDE | crypto
"""

REPLAN = test_pipeline.PLAN.replace("CARD | I01 | INSTITUTION | Central bank | 02 | powers\n",
                                    "CARD | I01 | INSTITUTION | Central bank | 02 | powers\n"
                                    "CARD | E01 | EVENT | The 2008 crisis | 02 | what changed\n")


def kh(*args):
    """Run the CLI in-process; returns (exit code, parsed JSON lines)."""
    from khub import cli
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(io.StringIO()):
        code = cli.main([*args, "--json"])
    return code, [json.loads(line) for line in buf.getvalue().splitlines() if line.strip()]


class ResearchAPI(test_pipeline.Pipeline):
    def new_from_brief(self):
        brief = self.tmp / "brief.md"
        brief.write_text(BRIEF)
        from khub.job import Job
        # the fakes are keyed by job path, so install them before the job's first model call
        self.files["01-plan/plan-2.reply.md"] = REPLAN
        os.makedirs(self.fake, exist_ok=True)
        for rel, text in self.files.items():
            p = self.fake / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(text)
        code, lines = kh("new", "--brief", str(brief), "--origin", "conv-123")
        self.assertEqual(code, 0, lines)
        job = Job.find(lines[0]["job"])
        return job, lines

    def test_brief_plan_replan_edit_json(self):
        job, lines = self.new_from_brief()
        events = [l["event"] for l in lines]
        self.assertEqual(events[:2], ["created", "step"])
        self.assertIn("plan-ready", events)
        summary = lines[-1]
        self.assertEqual((summary["state"], summary["origin"]), ("plan-ready", "conv-123"))
        self.assertEqual(job.data["options"]["chapters"], 2)  # from the brief
        prompt = (job.dir / "01-plan" / "plan.prompt.md").read_text()
        for want in ("Where does new money come from?", "beginner", "MECHANISM, INSTITUTION", "crypto"):
            self.assertIn(want, prompt)
        self.assertTrue((job.dir / "00-brief.md").exists())

        code, lines = kh("replan", job.name, "add a card on the 2008 crisis")
        self.assertEqual(code, 0, lines)
        self.assertIn("2008 crisis", (job.dir / "01-plan" / "plan-2.prompt.md").read_text())
        self.assertIn("E01", (job.dir / "01-plan" / "plan.md").read_text())

        code, lines = kh("plan", job.name)
        self.assertEqual(code, 0)
        self.assertIn("E01", [c["id"] for c in lines[0]["plan"]["cards"]])
        self.assertEqual((lines[0]["approved"], lines[0]["problems"], lines[0]["round"]), (False, [], None))
        code, lines = kh("plan-edit", job.name, "--drop", "E01")
        self.assertEqual(code, 0, lines)
        text = (job.dir / "01-plan" / "plan.md").read_text()
        self.assertNotIn("E01", text)
        code, lines = kh("plan-edit", job.name, "--drop", "Z09")
        self.assertEqual((code, lines[0]["event"]), (1, "error"))

        code, lines = kh("approve", job.name)
        self.assertEqual((code, lines[0]["state"]), (0, "approved"))
        code, lines = kh("run", job.name)
        self.assertEqual(code, 0, lines)
        steps = [(l["step"], l["state"]) for l in lines if l["event"] == "step"]
        self.assertIn(("verify", "done"), steps)
        self.assertTrue(any(l["event"] == "progress" and "Gemini filled" in l["text"] for l in lines))
        self.assertEqual(lines[-1]["state"], "done")
        self.assertTrue(lines[-1]["pack"])
        # the write prompt carries the level and the goals
        wp = (job.dir / "08-write" / "ch01.prompt.md").read_text()
        self.assertIn("beginner", wp)
        self.assertIn("What does a central bank control?", wp)
        code, lines = kh("replan", job.name, "too late")
        self.assertEqual(code, 1)
        code, lines = kh("list")
        self.assertEqual(lines[0]["jobs"][0]["job"], job.name)

    def finished_job(self):
        from khub import pipeline
        from khub.job import Job
        from khub.steps import plan as plan_step
        job = Job.create("test money", chapters=2)
        self.install_fakes(job)
        pipeline.run(job, echo=self.out.append)
        plan_step.approve(job)
        pipeline.run(job, echo=self.out.append)
        return Job(job.dir)

    def test_extend_chapter_and_retry(self):
        from khub import paths
        job = self.finished_job()
        base = self.srv.base
        pack_dir = Path(job.data["published"])
        merged1 = paths.read_json(job.dir / "07-merge" / "merged.json")
        ids1 = {s["url"]: s["id"] for s in merged1["sources"]}
        ch1_before = (job.dir / "08-write" / "ch01.md").read_text()

        # --- round 2: a new chapter
        fakes = {
            "01-plan/round-2.reply.md": "CHAPTER | 03 | Central bank tools | what it uses\n"
                                        "CARD | C02 | CONCEPT | Policy rate | 03 | how it steers\n"
                                        "LINK | C02 | depends_on | I01\n",
            "03-fill/round-2/batch-01.reply.md":
                f"```\nCARD C02 | CONCEPT | Policy rate\nC01 | definition | Central banks steer rates. | "
                f"{base}/notes.pdf | Central banks set a policy rate to steer short-term interest rates | 2020-03\n```",
            "05-review/round-2/batch-01.reply.md": "```\nEND REVIEWED C02\n```",
            "08-write/ch03.reply.md": "## Tools\n\nRates are steered [S01].\n",
        }
        for rel, text in fakes.items():
            p = self.fake / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(text)
        code, lines = kh("extend", job.name, "--chapter", "Central bank tools | what it uses")
        self.assertEqual(code, 0, lines)
        self.assertEqual(lines[-1]["pending_round"]["cards"], ["C02"])
        code, lines = kh("run", job.name)
        self.assertEqual(code, 1)  # not approved yet
        code, lines = kh("approve", job.name)
        self.assertEqual(code, 0, lines)
        code, lines = kh("run", job.name)
        self.assertEqual(code, 0, lines)
        self.assertEqual(lines[-1]["state"], "done")
        from khub.job import Job
        job = Job(job.dir)
        self.assertEqual(job.data["rounds"][0]["chapters"], ["03"])
        man = paths.read_json(pack_dir / "manifest.json")
        self.assertEqual([c["n"] for c in man["chapters"]], ["01", "02", "03"])
        self.assertEqual((job.dir / "08-write" / "ch01.md").read_text(), ch1_before)  # untouched
        merged2 = paths.read_json(job.dir / "07-merge" / "merged.json")
        for s in merged2["sources"]:
            if s["url"] in ids1:
                self.assertEqual(s["id"], ids1[s["url"]])  # stable ids
        self.assertIn("C02", merged2["cards"])

        # --- round 3: retry the unverified claims (M01.C03 dead link, M01.C04 paywall)
        retry = (f"```\nCARD M01 | MECHANISM | Bank lending\n"
                 f"C03 | outputs | Lending creates a matching deposit. | {base}/article | "
                 f"creates a matching deposit in the borrower's bank account | 2014-03\n```")
        for rel, text in {"03-fill/round-3/retry-01.reply.md": retry,
                          "05-review/round-3/batch-01.reply.md": "```\nEND REVIEWED M01\n```"}.items():
            p = self.fake / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(text)
        code, lines = kh("extend", job.name, "--retry-unverified")
        self.assertEqual(code, 0, lines)
        code, lines = kh("run", job.name)
        self.assertEqual(code, 0, lines)
        merged3 = paths.read_json(job.dir / "07-merge" / "merged.json")
        m01 = {c["id"]: c for c in merged3["cards"]["M01"]["claims"]}
        self.assertEqual(m01["C03"]["status"], "verified")      # new source checked + reviewed
        self.assertEqual(m01["C04"]["status"], "unverified")    # Gemini gave nothing for it
        self.assertEqual(m01["C04"]["check"], "paywall")

    def test_quiz(self):
        from khub import paths
        job = self.finished_job()
        reply = ("Q | 01 | C01.C01 | What do central banks steer? | Short rates | Gold | Wages | Rent | A | It sets a policy rate.\n"
                 "Q | 02 | I01.C02 | Rejected claim? | a | b | c | d | B | x\n"          # rejected claim: dropped
                 "Q | 02 | M09.C01 | Unknown ref | a | b | c | d | A | x\n"            # unknown: dropped
                 "Q | 02 | M01.C01 | Who creates most money? | Banks | Mints | Treasury | Nobody | E | x\n")  # bad letter
        p = self.fake / "09-quiz" / "quiz-1.reply.md"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(reply)
        code, lines = kh("quiz", job.name)
        self.assertEqual(code, 0, lines)
        self.assertEqual((lines[0]["questions"], lines[0]["dropped"]), (1, 3))
        q = paths.read_json(Path(job.data["published"]) / "quiz.json")["questions"][0]
        self.assertEqual((q["answer"], q["status"], q["source"]), (0, "verified", "S01"))
        self.assertTrue(q["passage"])

    def test_failed_round_is_failed_then_retried(self):
        from khub.job import Job
        job = self.finished_job()
        p = self.fake / "01-plan" / "round-2.reply.md"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text("CARD | C02 | CONCEPT | Policy rate | 02 | how it steers\n")
        self.assertEqual(kh("extend", job.name, "--question=How are rates set?")[0], 0)
        self.assertEqual(kh("approve", job.name)[0], 0)
        code, lines = kh("run", job.name)                       # no fake fill reply: Gemini "fails"
        self.assertEqual(code, 1)
        code, lines = kh("status", job.name)
        self.assertEqual((lines[0]["state"], lines[0]["failed"]), ("failed", "round"))
        self.assertIn("fake model reply missing", lines[0]["error"])
        base = self.srv.base
        for rel, text in {"03-fill/round-2/batch-01.reply.md":
                          f"```\nCARD C02 | CONCEPT | Policy rate\nC01 | definition | Rates are set. | "
                          f"{base}/notes.pdf | Central banks set a policy rate | 2020-03\n```",
                          "05-review/round-2/batch-01.reply.md": "```\nEND REVIEWED C02\n```"}.items():
            q = self.fake / rel
            q.parent.mkdir(parents=True, exist_ok=True)
            q.write_text(text)
        code, lines = kh("run", job.name)                       # retried: picks up where it failed
        self.assertEqual((code, lines[-1]["state"]), (0, "done"))
        self.assertNotIn("failed", Job(job.dir).data["rounds"][0])

    def test_stop_reads_stopped(self):
        from khub import models, pipeline
        from khub.job import Job
        from khub.steps import plan as plan_step
        job = Job.create("test money", chapters=2)
        self.install_fakes(job)
        pipeline.run(job, echo=self.out.append)
        plan_step.approve(job)
        real = models.bridge

        def interrupted(*a, **k):
            raise KeyboardInterrupt
        models.bridge = interrupted
        try:
            with self.assertRaises(KeyboardInterrupt):
                pipeline.run(job, echo=self.out.append)
        finally:
            models.bridge = real
        s = pipeline.summary(Job(job.dir))
        self.assertEqual((s["state"], s["running"], s["pid"]), ("stopped", False, None))
        pipeline.run(Job(job.dir), echo=self.out.append)          # Resume: carries on to the end
        self.assertEqual(pipeline.summary(Job(job.dir))["state"], "done")

