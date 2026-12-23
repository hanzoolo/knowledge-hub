"""The Quiz view: one multiple-choice question at a time, from <pack>/quiz.json.

After an answer it shows right or wrong, why, and the checked claim with its
source passage and badge. Each answer is appended to <pack>/quiz-results.jsonl
(the only file the reader writes). Keys: 1–4 or A–D pick, Enter = next.
"""

import datetime as dt
import json
import random
from pathlib import Path

from gi.repository import Gdk, Gtk, Pango

STATUS_MARK = {"verified": "✓", "corrected": "✎"}


def load(pack_dir):
    try:
        return json.loads((Path(pack_dir) / "quiz.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def scores(pack_dir):
    """{chapter: (right, asked)} from quiz-results.jsonl, last answer per question wins."""
    p = Path(pack_dir) / "quiz-results.jsonl"
    last = {}
    if p.exists():
        for line in p.read_text(encoding="utf-8").splitlines():
            try:
                r = json.loads(line)
                last[r["qid"]] = r
            except (ValueError, KeyError):
                continue
    out = {}
    for r in last.values():
        right, asked = out.get(r.get("chapter", "?"), (0, 0))
        out[r.get("chapter", "?")] = (right + (1 if r.get("right") else 0), asked + 1)
    return out


def _label(text, css=(), wrap=True, xalign=0.0, selectable=False):
    lbl = Gtk.Label(label=text, wrap=wrap, xalign=xalign, css_classes=list(css), selectable=selectable)
    lbl.set_wrap_mode(Pango.WrapMode.WORD_CHAR)
    return lbl


class QuizView(Gtk.Box):
    __gtype_name__ = "KhQuizView"

    def __init__(self):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=14, margin_top=32, margin_bottom=32,
                         margin_start=32, margin_end=32, halign=Gtk.Align.CENTER, css_classes=["kh-quiz"])
        self.set_size_request(620, -1)
        self.pack_dir, self.questions, self.order, self.i = None, [], [], 0
        self.answered, self.missed, self.right = False, [], 0
        self.on_record = None            # called after each answer (the reader updates its score)
        keys = Gtk.EventControllerKey()
        keys.connect("key-pressed", self._on_key)
        self.add_controller(keys)

    # ---- lifecycle
    def start(self, pack_dir, only=None):
        quiz = load(pack_dir)
        self.pack_dir = Path(pack_dir)
        self.questions = (quiz or {}).get("questions", [])
        self.order = [q for q in self.questions if only is None or q["id"] in only]
        random.shuffle(self.order)
        self.i, self.right, self.missed = 0, 0, []
        if not self.order:
            self._clear()
            self.append(_label("No quiz for this pack yet.", ["title-2"]))
            self.append(_label("Make one from UYANIXUS (Knowledge › Quiz), or in a terminal:\n"
                               f"kh quiz {self.pack_dir.name}", ["dim-label"]))
            return
        self._show()

    def _clear(self):
        while (c := self.get_first_child()) is not None:
            self.remove(c)

    def _show(self):
        self._clear()
        q = self.order[self.i]
        self.answered = False
        head = f"Question {self.i + 1} of {len(self.order)} · chapter {int(q['chapter'])} · {q['card_name']}"
        self.append(_label(head, ["kh-quiz-head"]))
        self.append(_label(q["question"], ["kh-quiz-question"]))
        self.buttons = []
        for n, opt in enumerate(q["options"]):
            b = Gtk.Button(css_classes=["kh-quiz-option"])
            b.set_child(_label(f"{'ABCD'[n]}.  {opt}"))
            b.connect("clicked", lambda _b, n=n: self.choose(n))
            self.append(b)
            self.buttons.append(b)
        self.feedback = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        self.append(self.feedback)
        self.buttons[0].grab_focus()

    def choose(self, n):
        if self.answered:
            return
        self.answered = True
        q = self.order[self.i]
        right = n == q["answer"]
        self.right += right
        if not right:
            self.missed.append(q["id"])
        for k, b in enumerate(self.buttons):
            b.set_sensitive(False)
            if k == q["answer"]:
                b.add_css_class("kh-right")
            elif k == n:
                b.add_css_class("kh-wrong")
        self._record(q, n, right)
        fb = self.feedback
        fb.append(_label("✓ Right" if right else f"✗ The answer is {'ABCD'[q['answer']]}",
                         ["kh-quiz-verdict", "kh-right-text" if right else "kh-wrong-text"]))
        if q.get("why"):
            fb.append(_label(q["why"]))
        fb.append(_label(f"{STATUS_MARK.get(q['status'], '')} {q['status']} claim {q['ref']} · "
                         f"[{q['badge']}] {q['source']}", ["kh-quiz-meta"]))
        fb.append(_label(q["claim"], ["kh-quiz-claim"]))
        if q.get("passage"):
            fb.append(_label(f"“{q['passage']}”", ["kh-quiz-passage"], selectable=True))
        nxt = Gtk.Button(label="Next  ⏎" if self.i + 1 < len(self.order) else "See your score  ⏎",
                         css_classes=["suggested-action"], halign=Gtk.Align.END)
        nxt.connect("clicked", lambda _b: self.next())
        fb.append(nxt)
        nxt.grab_focus()

    def next(self):
        if not self.answered:
            return
        self.i += 1
        if self.i < len(self.order):
            self._show()
        else:
            self._summary()

    def _summary(self):
        self._clear()
        self.append(_label(f"{self.right} of {len(self.order)} right", ["kh-quiz-question"]))
        sc = scores(self.pack_dir)
        if sc:
            self.append(_label("By chapter (your latest answer to each question):", ["kh-quiz-head"]))
            for ch in sorted(sc):
                r, a = sc[ch]
                self.append(_label(f"Chapter {int(ch) if ch.isdigit() else ch}: {r} of {a}"))
        row = Gtk.Box(spacing=8, halign=Gtk.Align.END)
        if self.missed:
            again = Gtk.Button(label=f"Practise the {len(self.missed)} I missed", css_classes=["suggested-action"])
            missed = list(self.missed)
            again.connect("clicked", lambda _b: self.start(self.pack_dir, only=set(missed)))
            row.append(again)
        whole = Gtk.Button(label="Start over")
        whole.connect("clicked", lambda _b: self.start(self.pack_dir))
        row.append(whole)
        self.append(row)

    def _record(self, q, chosen, right):
        rec = {"at": dt.datetime.now().astimezone().isoformat(timespec="seconds"), "qid": q["id"],
               "ref": q["ref"], "chapter": q["chapter"], "chosen": "ABCD"[chosen], "right": right}
        try:
            with open(self.pack_dir / "quiz-results.jsonl", "a", encoding="utf-8") as f:
                f.write(json.dumps(rec) + "\n")
        except OSError:
            pass
        if self.on_record:
            self.on_record()

    def _on_key(self, _ctl, keyval, _code, _state):
        name = (Gdk.keyval_name(keyval) or "").upper()
        if not self.answered and self.order and self.i < len(self.order):
            pick = {"1": 0, "2": 1, "3": 2, "4": 3, "A": 0, "B": 1, "C": 2, "D": 3}.get(name)
            if pick is not None:
                self.choose(pick)
                return True
        if self.answered and name in ("RETURN", "KP_ENTER"):
            self.next()
            return True
        return False
