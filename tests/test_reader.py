"""The reader under Xvfb (never on the live desktop):

    env -u WAYLAND_DISPLAY GDK_BACKEND=x11 xvfb-run -a -s "-screen 0 1920x1080x24" \\
        python3 -m unittest tests/test_reader.py

Uses a copy of a pack (KH_READER_PACK=<pack dir>, else one built from the
offline pipeline fakes), an overridden app id, and saves a screenshot to
$KH_SHOT (default: the test's temp dir).
"""

import os
import shutil
import sys
import unittest
from pathlib import Path

import helpers

if not os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY"):
    raise unittest.SkipTest("run under xvfb-run with GDK_BACKEND=x11 (see the docstring)")

os.environ["KH_READER_APP_ID"] = "dev.knowledgehub.ReaderTest"
sys.path.insert(0, str(helpers.ROOT / "reader"))


def build_pack(tmp):
    src = os.environ.get("KH_READER_PACK")
    dest = tmp / "packs"
    if src:
        shutil.copytree(src, dest / Path(src).name)
        return dest
    # Build one offline with the pipeline test's fakes, in a separate process:
    # the runner's modules (httpx, bs4, lxml) must not count in the reader's PSS.
    import subprocess
    script = ("import shutil, sys, test_pipeline\n"
              "from khub import paths\n"
              "t = test_pipeline.Pipeline('test_end_to_end'); t.setUp()\n"
              "try:\n    t.test_end_to_end()\n"
              "    shutil.copytree(paths.packs_dir(), sys.argv[1], dirs_exist_ok=True)\n"
              "finally:\n    t.tearDown()\n")
    subprocess.run([sys.executable, "-c", script, str(dest)], cwd=Path(__file__).parent, check=True,
                   env={k: v for k, v in os.environ.items() if k not in ("DISPLAY",)})
    return dest


def mem_mib():
    """PSS, private (USS) and RSS of this process, in MiB. PSS shares library pages among
    every process mapping them, so it rises when fewer GTK apps happen to be running;
    private memory is what this process alone costs."""
    out = {}
    for line in Path("/proc/self/smaps_rollup").read_text().splitlines():
        k, _, v = line.partition(":")
        if k in ("Pss", "Rss", "Private_Clean", "Private_Dirty"):
            out[k] = int(v.split()[0]) / 1024
    return {"pss": out.get("Pss", 0), "rss": out.get("Rss", 0),
            "private": out.get("Private_Clean", 0) + out.get("Private_Dirty", 0)}


def pss_mib():
    return mem_mib()["pss"]


class Reader(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = helpers.sandbox()
        os.environ["KH_PACKS"] = str(build_pack(cls.tmp))
        # khreader first: it sets GSK_RENDERER/GDK_DISABLE, and PyGObject initialises
        # GTK when Gtk is imported. Gtk imported first = GL loaded = ~230 MiB, not ~50.
        import khreader
        from gi.repository import GLib, Gtk
        cls.Gtk, cls.GLib, cls.kr = Gtk, GLib, khreader
        cls.app = khreader.App()
        cls.app.register(None)
        cls.app.activate()
        cls.win = cls.app.get_active_window()
        cls.pump(1.0)

    @classmethod
    def pump(cls, secs=0.3):
        import time
        end = time.monotonic() + secs
        ctx = cls.GLib.MainContext.default()
        while time.monotonic() < end:
            while ctx.pending():
                ctx.iteration(False)
            time.sleep(0.01)

    def width(self, widget):
        ok, rect = widget.compute_bounds(self.win)
        return round(rect.get_width()) if ok else -1

    def buffer_text(self, view):
        b = view.get_buffer()
        return b.get_text(b.get_start_iter(), b.get_end_iter(), False)

    def test_1_layout_and_overview(self):
        self.assertEqual(self.win.GSK if hasattr(self.win, "GSK") else os.environ["GSK_RENDERER"], "cairo")
        self.assertTrue(self.win.packs, "no pack found")
        side = self.win.side.get_parent().get_parent()  # ListBox → Viewport → ScrolledWindow
        self.assertEqual(self.width(side), self.kr.SIDEBAR_W)
        self.assertIn("claims verified", self.buffer_text(self.win.view))

    def open_first_chapter(self):
        pack = self.win.packs[0]
        self.win.open_pack(pack, pack["chapters"][0]["file"])
        self.pump()

    def test_2_chapter_badges_and_clamp(self):
        self.open_first_chapter()
        view = self.win.view
        tags = []
        view.get_buffer().get_tag_table().foreach(lambda t: tags.append(t.props.name))
        srcs = sorted(t for t in tags if t and t.startswith("src:"))
        self.assertTrue(srcs, "no source badges in the chapter")
        # the line length is clamped: text area ≈ 70 characters, centred
        inner = self.width(view) - view.get_left_margin() - view.get_right_margin()
        self.assertAlmostEqual(inner, view.measure_width(), delta=4)
        self.assertGreater(view.get_left_margin(), 28)
        self.__class__.first_src = srcs[0].split(":")[1]

    def test_3_badge_click_opens_drawer(self):
        self.open_first_chapter()
        view, buf = self.win.view, self.win.view.get_buffer()
        tag = buf.get_tag_table().lookup(f"src:{self.first_src}")
        it = buf.get_start_iter()
        self.assertTrue(it.forward_to_tag_toggle(tag))
        rect = view.get_iter_location(it)
        x, y = view.buffer_to_window_coords(self.Gtk.TextWindowType.WIDGET, rect.x + 2, rect.y + rect.height // 2)
        self.assertIn(f"src:{self.first_src}", self.kr.mdview.targets_at(view, x, y))
        # drive the same path a click takes
        gesture = [c for c in list(view.observe_controllers()) if isinstance(c, self.Gtk.GestureClick)][0]
        self.win.on_click(gesture, 1, x, y)
        self.pump(0.6)
        self.assertTrue(self.win.drawer.get_reveal_child())
        self.assertEqual(self.win.stack.get_visible_child_name(), "sources")
        pane = self.buffer_text(self.win.panes["sources"])
        self.assertIn(f"{self.first_src} ", pane)  # pane badges carry the id
        self.assertNotIn("\x81", pane)
        self.assertTrue(any(s in pane for s in ("verified", "corrected", "disputed", "unverified")))
        self.assertEqual(self.width(self.win.drawer), self.kr.DRAWER_W)

    def test_4_links_and_glossary(self):
        self.win.open_pack(self.win.packs[0], "pack.md")
        self.pump()
        tags = []
        self.win.view.get_buffer().get_tag_table().foreach(lambda t: tags.append(t.props.name))
        chapter_links = [t for t in tags if t and t.startswith("link:chapters/")]
        self.assertTrue(chapter_links)
        self.win.follow(chapter_links[0].split(":", 1)[1])
        self.pump()
        self.assertTrue(self.win.current[1].startswith("chapters/"))
        self.assertIn("Glossary", self.buffer_text(self.win.panes["glossary"]))

    def test_5_screenshot_and_memory(self):
        self.open_first_chapter()
        self.win.drawer_btn.set_active(True)
        self.pump(0.8)
        Gtk = self.Gtk
        w, h = self.win.get_width(), self.win.get_height()
        paintable = Gtk.WidgetPaintable.new(self.win)
        snap = Gtk.Snapshot()
        paintable.snapshot(snap, w, h)
        node = snap.to_node()
        tex = self.win.get_native().get_renderer().render_texture(node, None)
        shot = Path(os.environ.get("KH_SHOT") or self.tmp / "reader.png")
        tex.save_to_png(str(shot))
        m = mem_mib()
        print(f"\nscreenshot: {shot}  ({w}x{h})  PSS {m['pss']:.0f} · private {m['private']:.0f} · "
              f"RSS {m['rss']:.0f} MiB", file=sys.stderr)
        self.assertLess(m["pss"], 100)
        self.assertLess(m["private"], 80)

    def test_6_open_path_and_quiz(self):
        import json
        pack = self.win.packs[0]
        pdir = Path(pack["dir"])
        q = {"title": "t", "questions": [
            {"id": "Q01", "chapter": "01", "ref": "C01.C01", "card_name": "Policy tools",
             "question": "What do central banks steer?", "options": ["Short rates", "Gold", "Wages", "Rent"],
             "answer": 0, "why": "They set a policy rate.", "claim": "Central banks steer short rates.",
             "status": "verified", "passage": "set a policy rate to steer", "source": "S01", "badge": "CB", "url": "x"},
            {"id": "Q02", "chapter": "02", "ref": "M01.C01", "card_name": "Bank lending",
             "question": "Who creates most money?", "options": ["Mints", "Banks", "Treasury", "Nobody"],
             "answer": 1, "why": "Lending creates deposits.", "claim": "Banks create most money.",
             "status": "verified", "passage": "", "source": "S02", "badge": "CB", "url": "y"}]}
        (pdir / "quiz.json").write_text(json.dumps(q))
        # --open with --file opens that chapter; --quiz opens the quiz (as UYANIXUS will call it)
        ch = pack["chapters"][0]["file"]
        self.app.handle(["--open", str(pdir), "--file", ch])
        self.pump()
        self.assertEqual(self.win.current[1], os.path.normpath(ch))
        self.assertEqual(self.win.centre.get_visible_child_name(), "read")
        self.app.handle(["--open", str(pdir), "--quiz"])
        self.pump()
        self.assertEqual(self.win.centre.get_visible_child_name(), "quiz")
        quiz = self.win.quiz
        self.assertEqual(len(quiz.order), 2)
        # answer both: the first wrong on purpose, the second right
        first = quiz.order[0]
        quiz.choose((first["answer"] + 1) % 4)
        self.pump()
        self.assertTrue(quiz.buttons[first["answer"]].has_css_class("kh-right"))
        quiz.next()
        quiz.choose(quiz.order[1]["answer"])
        quiz.next()
        self.pump()
        lines = (pdir / "quiz-results.jsonl").read_text().splitlines()
        self.assertEqual([json.loads(l)["right"] for l in lines], [False, True])
        self.assertEqual(quiz.missed, [first["id"]])
        live, i = [], 0
        while (row := self.win.side.get_row_at_index(i)) is not None:
            if row.kh_target[1] == self.kr.QUIZ:
                live.append(row.get_child().get_label())
            i += 1
        self.assertEqual(live, ["Quiz  ·  1/2"])                  # updated as you answer
        # "practise the ones I missed" restarts with just that one
        quiz.start(pdir, only={first["id"]})
        self.assertEqual([x["id"] for x in quiz.order], [first["id"]])
        # the sidebar shows the quiz with its score after a reload
        self.win.reload()
        self.pump()
        labels = []
        i = 0
        while (row := self.win.side.get_row_at_index(i)) is not None:
            if row.kh_target[1] == self.kr.QUIZ:
                labels.append(row.get_child().get_label())
            i += 1
        self.assertEqual(labels, ["Quiz  ·  1/2"])

    def test_7_brought_forward_keeps_place(self):
        """SUPER+K on an open reader: no reload (no jump to the top) unless a pack changed."""
        calls = []
        real = self.win.reload
        self.win.reload = lambda: calls.append(1) or real()
        try:
            self.app.handle([])
            self.assertEqual(calls, [])
            man = Path(self.win.packs[0]["dir"]) / "manifest.json"
            import time as _t
            _t.sleep(0.01)
            man.write_text(man.read_text())                    # a republish
            self.app.handle([])
            self.assertEqual(calls, [1])
        finally:
            self.win.reload = real


if __name__ == "__main__":
    unittest.main()
