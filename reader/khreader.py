#!/usr/bin/env python3
"""Knowledge Hub reader: read verified study packs.

    left 240 px   packs → overview, chapters, cards
    centre        serif reading pane, ~70 characters wide, source badges
    right 320 px  drawer: Sources & Verification · Glossary · Provenance  (F9)

Reads only pack folders (manifest.json, *.md, sources.json); never imports the
runner. Packs: $KH_PACKS, else ~/Obsidian/ObsidianMain/knowledge-hub/packs.
"""

import os
import sys

# Long-running GTK4 window: software rendering keeps the NVIDIA driver out of
# the process (house rule; ~57 MiB PSS instead of ~196).
os.environ.setdefault("GSK_RENDERER", "cairo")
os.environ.setdefault("GDK_DISABLE", "gl,vulkan")  # nothing here needs GL: skip loading it at all

import json  # noqa: E402
from pathlib import Path  # noqa: E402

import gi  # noqa: E402

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
from gi.repository import Gdk, Gio, GLib, GObject, Gtk, Pango  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mdview  # noqa: E402
import quiz as quizmod  # noqa: E402

APP_ID = os.environ.get("KH_READER_APP_ID", "dev.knowledgehub.Reader")
READ_CHARS = 70
QUIZ = "::quiz"  # sidebar target for a pack's quiz
SIDEBAR_W, DRAWER_W = 240, 320
STATUS_MARK = {"verified": "✓", "corrected": "✎", "disputed": "⇄", "unverified": "?", "rejected": "✗"}


def packs_dir():
    return Path(os.environ.get("KH_PACKS") or Path.home() / "Obsidian/ObsidianMain/knowledge-hub/packs")


def packs_signature():
    """What changed on disk: every pack's manifest and quiz, with their mtimes."""
    sig = []
    for f in sorted(packs_dir().glob("*/manifest.json")) + sorted(packs_dir().glob("*/quiz.json")):
        try:
            sig.append((str(f), f.stat().st_mtime_ns))
        except OSError:
            pass
    return tuple(sig)


def load_packs():
    packs = []
    for man in sorted(packs_dir().glob("*/manifest.json")):
        try:
            data = json.loads(man.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        data["dir"] = man.parent
        packs.append(data)
    return packs


def theme_colours():
    """fg/bg/accent from the desktop's theme engine if present, else a dark default."""
    try:
        sys.path.append(str(Path.home() / ".config/controlpanel"))
        import design
        rgb = lambda c: "#%02x%02x%02x" % tuple(int(round(v * 255)) for v in c[:3])  # noqa: E731
        return rgb(design.fg()), rgb(design.bg()), design.accent_hex("#6aa7ff")
    except Exception:
        return "#e4e6eb", "#1b1d22", "#6aa7ff"


# ---- the reading view: a TextView that clamps its own line length ----------------
class ReadingView(Gtk.TextView):
    __gtype_name__ = "KhReadingView"

    def __init__(self, chars=READ_CHARS, min_margin=28):
        super().__init__(editable=False, cursor_visible=False, wrap_mode=Gtk.WrapMode.WORD_CHAR,
                         top_margin=28, bottom_margin=48)
        self.chars, self.min_margin, self._width = chars, min_margin, -1

    def measure_width(self):
        metrics = self.get_pango_context().get_metrics(None, None)
        return int(metrics.get_approximate_char_width() / Pango.SCALE * self.chars)

    def do_size_allocate(self, width, height, baseline):
        if width != self._width:
            self._width = width
            margin = max(self.min_margin, (width - self.measure_width()) // 2)
            self.set_left_margin(margin)
            self.set_right_margin(margin)
        Gtk.TextView.do_size_allocate(self, width, height, baseline)


class Reader(Gtk.ApplicationWindow):
    def __init__(self, app):
        super().__init__(application=app, title="Knowledge Hub", default_width=1320, default_height=860,
                         css_classes=["kh-window"])
        self.packs = load_packs()
        self.packs_sig = packs_signature()
        self.pack = None
        self.current = None       # (pack, relative file)
        self.sources = {}         # S12 → source dict of the open pack

        header = Gtk.HeaderBar()
        self.title_label = Gtk.Label(label="Knowledge Hub", css_classes=["title"])
        header.set_title_widget(self.title_label)
        self.drawer_btn = Gtk.ToggleButton(icon_name="sidebar-show-right-symbolic",
                                           tooltip_text="Sources, glossary, provenance (F9)")
        self.drawer_btn.connect("toggled", lambda b: self.drawer.set_reveal_child(b.get_active()))
        header.pack_end(self.drawer_btn)
        reload_btn = Gtk.Button(icon_name="view-refresh-symbolic", tooltip_text="Reload packs (F5)")
        reload_btn.connect("clicked", lambda *_: self.reload())
        header.pack_start(reload_btn)
        self.set_titlebar(header)

        root = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL)
        self.set_child(root)

        # left: packs and chapters
        side_scroll = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER, css_classes=["kh-side"])
        side_scroll.set_size_request(SIDEBAR_W, -1)
        side_scroll.set_overlay_scrolling(False)
        self.side = Gtk.ListBox(selection_mode=Gtk.SelectionMode.SINGLE, css_classes=["kh-nav"])
        self.side.connect("row-activated", self.on_row)
        side_scroll.set_child(self.side)
        root.append(side_scroll)

        # centre: reading pane
        self.view = ReadingView()
        self.view.add_css_class("kh-reading")
        click = Gtk.GestureClick()
        click.connect("released", self.on_click)
        self.view.add_controller(click)
        motion = Gtk.EventControllerMotion()
        motion.connect("motion", self.on_motion)
        self.view.add_controller(motion)
        self.scroll = Gtk.ScrolledWindow(hexpand=True, vexpand=True, child=self.view)
        # centre: reading, or the quiz
        self.quiz = quizmod.QuizView()
        self.quiz.on_record = self._quiz_score_changed
        quiz_scroll = Gtk.ScrolledWindow(hexpand=True, vexpand=True, child=self.quiz,
                                         css_classes=["kh-quiz-scroll"])
        self.centre = Gtk.Stack(hexpand=True, vexpand=True)
        self.centre.add_named(self.scroll, "read")
        self.centre.add_named(quiz_scroll, "quiz")
        root.append(self.centre)

        # right: drawer
        self.drawer = Gtk.Revealer(transition_type=Gtk.RevealerTransitionType.SLIDE_LEFT,
                                   reveal_child=False)
        drawer_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, css_classes=["kh-drawer"])
        drawer_box.set_size_request(DRAWER_W, -1)
        self.stack = Gtk.Stack(vexpand=True, transition_type=Gtk.StackTransitionType.CROSSFADE)
        # Not a Gtk.StackSwitcher: it makes every tab as wide as the widest label
        # ("Provenance"), 400 px for three, which forces the drawer past 320.
        switcher = Gtk.Box(css_classes=["linked"], halign=Gtk.Align.CENTER, margin_top=8, margin_bottom=8)
        drawer_box.append(switcher)
        drawer_box.append(self.stack)
        self.tabs = {}
        self.panes = {}
        for name, title in (("sources", "Sources"), ("glossary", "Glossary"), ("provenance", "Provenance")):
            tv = Gtk.TextView(editable=False, cursor_visible=False, wrap_mode=Gtk.WrapMode.WORD_CHAR,
                              left_margin=14, right_margin=14, top_margin=10, bottom_margin=24,
                              css_classes=["kh-pane"])
            c = Gtk.GestureClick()
            c.connect("released", self.on_click)
            tv.add_controller(c)
            sw = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER, child=tv)
            sw.set_overlay_scrolling(False)
            self.stack.add_titled(sw, name, title)
            self.panes[name] = tv
            tab = Gtk.ToggleButton(label=title, group=next(iter(self.tabs.values()), None))
            tab.connect("toggled", lambda b, n=name: b.get_active() and self.stack.set_visible_child_name(n))
            switcher.append(tab)
            self.tabs[name] = tab
        self.tabs["sources"].set_active(True)
        self.stack.connect("notify::visible-child-name",
                           lambda st, _p: self.tabs[st.get_visible_child_name()].set_active(True))
        self.drawer.set_child(drawer_box)
        root.append(self.drawer)

        keys = Gtk.EventControllerKey()
        keys.connect("key-pressed", self.on_key)
        self.add_controller(keys)

        self.fill_sidebar()
        if self.packs:
            self.open_pack(self.packs[0], self.packs[0]["files"].get("pack", "pack.md"))
        else:
            self.show_text(f"# No packs yet\n\nPacks appear here once `kh` publishes one into\n"
                           f"`{packs_dir()}`.\n")

    # ---- sidebar
    def fill_sidebar(self):
        while (row := self.side.get_row_at_index(0)) is not None:
            self.side.remove(row)
        for pack in self.packs:
            st = pack.get("stats", {})
            total = st.get("total") or 0
            good = st.get("verified", 0) + st.get("corrected", 0)
            head = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
            head.append(Gtk.Label(label=pack["title"], xalign=0, wrap=True, css_classes=["kh-pack-title"]))
            head.append(Gtk.Label(label=f"{good}/{total} claims verified" if total else "",
                                  xalign=0, css_classes=["kh-pack-sub"]))
            self.side.append(self._row(head, pack, pack["files"].get("pack", "pack.md"), "kh-pack"))
            for ch in pack["chapters"]:
                lbl = Gtk.Label(label=f"{int(ch['n'])}.  {ch['title']}", xalign=0, wrap=True,
                                wrap_mode=Pango.WrapMode.WORD_CHAR)
                self.side.append(self._row(lbl, pack, ch["file"], "kh-chapter"))
            self.side.append(self._row(Gtk.Label(label="All sources", xalign=0), pack, "sources.md", "kh-chapter"))
            if quizmod.load(pack["dir"]):
                sc = quizmod.scores(pack["dir"])
                right, asked = sum(r for r, _ in sc.values()), sum(a for _, a in sc.values())
                label = "Quiz" + (f"  ·  {right}/{asked}" if asked else "")
                self.side.append(self._row(Gtk.Label(label=label, xalign=0), pack, QUIZ, "kh-chapter"))

    def _row(self, child, pack, rel, css):
        row = Gtk.ListBoxRow(child=child, css_classes=[css])
        row.kh_target = (pack, rel)
        return row

    def on_row(self, _lb, row):
        pack, rel = row.kh_target
        if rel == QUIZ:
            self.open_quiz(pack)
        else:
            self.open_pack(pack, rel)

    def open_quiz(self, pack):
        if pack is not self.pack:
            self.open_pack(pack, pack["files"].get("pack", "pack.md"))
        self.current = (pack, QUIZ)
        self.quiz.start(pack["dir"])
        self.centre.set_visible_child_name("quiz")
        self._select(pack, QUIZ)

    def _quiz_score_changed(self):
        """After an answer: the sidebar's "Quiz · right/asked" for the open pack."""
        if not self.pack:
            return
        sc = quizmod.scores(self.pack["dir"])
        right, asked = sum(r for r, _ in sc.values()), sum(a for _, a in sc.values())
        for i in range(10_000):
            row = self.side.get_row_at_index(i)
            if row is None:
                break
            if row.kh_target[0] is self.pack and row.kh_target[1] == QUIZ:
                row.get_child().set_label("Quiz" + (f"  ·  {right}/{asked}" if asked else ""))

    def open_path(self, pack_dir, rel=None, quiz=False):
        """Open a pack by folder (UYANIXUS: `khreader --open DIR [--file REL] [--quiz]`)."""
        pack_dir = Path(pack_dir).expanduser().resolve()
        pack = next((p for p in self.packs if Path(p["dir"]).resolve() == pack_dir), None)
        if pack is None:  # published after the window opened, or outside the packs folder
            self.packs = load_packs()
            pack = next((p for p in self.packs if Path(p["dir"]).resolve() == pack_dir), None)
            if pack is None and (pack_dir / "manifest.json").exists():
                data = json.loads((pack_dir / "manifest.json").read_text(encoding="utf-8"))
                data["dir"] = pack_dir
                self.packs.append(data)
                pack = data
            self.fill_sidebar()
        if pack is None:
            self.show_text(f"# Pack not found\n\n`{pack_dir}` has no manifest.json.\n")
            return
        if quiz:
            self.open_quiz(pack)
        else:
            self.open_pack(pack, rel or pack["files"].get("pack", "pack.md"))

    # ---- opening files
    def open_pack(self, pack, rel):
        if pack is not self.pack:
            self.pack = pack
            self.sources = {}
            try:
                self.sources = {s["id"]: s for s in json.loads((pack["dir"] / "sources.json").read_text())}
            except (OSError, ValueError):
                pass
            self.title_label.set_label(pack["title"])
            self.render_pane("glossary", self.read(pack["dir"] / "glossary.md"))
            self.render_pane("provenance", self.read(pack["dir"] / "provenance.md"))
        self.open_file(rel)

    def read(self, path):
        try:
            return Path(path).read_text(encoding="utf-8")
        except OSError as e:
            return f"*Can't read {Path(path).name}: {e.strerror}*"

    def open_file(self, rel):
        rel = os.path.normpath(rel)
        self.current = (self.pack, rel)
        self.centre.set_visible_child_name("read")
        self.show_text(self.read(self.pack["dir"] / rel))
        self.show_chapter_sources()
        self._select(self.pack, rel)

    def _select(self, pack, rel):
        for i in range(10_000):
            row = self.side.get_row_at_index(i)
            if row is None:
                break
            if row.kh_target[0] is pack and os.path.normpath(row.kh_target[1]) == os.path.normpath(rel):
                self.side.select_row(row)
                break

    def show_text(self, text):
        buf = Gtk.TextBuffer()
        mdview.Renderer(buf, self.sources).render(text)
        self.view.set_buffer(buf)
        self.scroll.get_vadjustment().set_value(0)

    def render_pane(self, name, text):
        buf = Gtk.TextBuffer()
        mdview.Renderer(buf, self.sources, ids=True).render(text)
        self.panes[name].set_buffer(buf)

    # ---- the Sources & Verification pane
    def source_md(self, sid):
        s = self.sources.get(sid)
        if not s:
            return f"**{sid}**: not in this pack's sources\n"
        out = [f"### [{sid}] {s.get('title') or s['url']}",
               f"[open the page]({s['url']})" + (f" · dated {s['page_date']}" if s.get("page_date") else ""),
               ""]
        for c in s.get("claims", []):
            mark = STATUS_MARK.get(c["status"], "")
            other = " *(other position)*" if c.get("role") == "counter" else ""
            out.append(f"- **{mark} {c['status']}** · {c['card']}.{c['claim']} {c['field']}: {c['text']}{other}")
            out.append(f"  *{c['reason']}*")
            if c.get("passage"):
                out.append(f"\n  > {c['passage']}\n")
        return "\n".join(out) + "\n"

    def show_chapter_sources(self, focus=None):
        pack, rel = self.current
        text = self.read(pack["dir"] / rel) if rel != "sources.md" else ""
        cited = list(dict.fromkeys(mdview.SOURCE.findall(text)))
        if focus:
            md = self.source_md(focus) + "\n---\n\n"
            md += "**Also cited in this page:** " + " ".join(f"[{s}]" for s in cited if s != focus) + "\n"
        elif cited:
            md = "".join(self.source_md(s) + "\n" for s in cited)
        else:
            md = "*Click a source badge in the text to see its claims and passages here.*\n"
        st = pack.get("stats", {})
        if st:
            md = (f"**{st.get('verified', 0)} verified · {st.get('corrected', 0)} corrected · "
                  f"{st.get('disputed', 0)} disputed · {st.get('unverified', 0)} unverified · "
                  f"{st.get('rejected', 0)} rejected**\n\n") + md
        self.render_pane("sources", md)

    # ---- clicks
    def on_click(self, gesture, _n, x, y):
        view = gesture.get_widget()
        for name in mdview.targets_at(view, x, y):
            kind, _, value = name.partition(":")
            if kind == "src":
                self.show_source(value)
            elif kind == "link":
                self.follow(value)
            return

    def show_source(self, sid):
        self.show_chapter_sources(focus=sid)
        self.stack.set_visible_child_name("sources")
        self.drawer_btn.set_active(True)

    def follow(self, href):
        if href.startswith(("http://", "https://")):
            Gtk.UriLauncher.new(href).launch(self, None, None, None)
            return
        path, _, _anchor = href.partition("#")
        if not path:
            return
        base = os.path.dirname(self.current[1])
        self.open_file(os.path.normpath(os.path.join(base, path)))

    def on_motion(self, ctl, x, y):
        view = ctl.get_widget()
        view.set_cursor_from_name("pointer" if mdview.targets_at(view, x, y) else None)

    def on_key(self, _ctl, keyval, _code, state):
        if keyval == Gdk.KEY_F9:
            self.drawer_btn.set_active(not self.drawer_btn.get_active())
            return True
        if keyval == Gdk.KEY_F5:
            self.reload()
            return True
        if keyval in (Gdk.KEY_q, Gdk.KEY_w) and state & Gdk.ModifierType.CONTROL_MASK:
            self.close()
            return True
        return False

    def refresh_if_changed(self):
        """Brought forward (SUPER+K, the launcher): reload only if a pack changed on disk, so
        the reading position and a quiz in progress survive."""
        if packs_signature() != self.packs_sig:
            self.reload()

    def reload(self):
        current = self.current
        keep = self.scroll.get_vadjustment().get_value() if current and current[1] != QUIZ else 0
        in_quiz = bool(current and current[1] == QUIZ and self.quiz.order and not self.quiz.answered
                       and self.quiz.i < len(self.quiz.order))
        self.packs = load_packs()
        self.packs_sig = packs_signature()
        self.pack = None
        self.fill_sidebar()
        match = next((p for p in self.packs if current and p["dir"] == current[0]["dir"]), None)
        if match and current[1] == QUIZ:
            if in_quiz:                                  # mid-quiz: keep the question on screen
                self.pack, self.current = match, (match, QUIZ)
                self._select(match, QUIZ)
            else:
                self.open_quiz(match)
        elif match:
            self.open_pack(match, current[1])
            if keep:                                     # back where you were reading
                GLib.idle_add(lambda: self.scroll.get_vadjustment().set_value(keep) or False)
        elif self.packs:
            self.open_pack(self.packs[0], "pack.md")


CSS = """
window.kh-window, window.kh-window .kh-reading, window.kh-window .kh-reading text {
    background-color: @kh_bg; color: @kh_fg; }
window.kh-window headerbar { background: shade(@kh_bg, 1.15); color: @kh_fg; box-shadow: none;
    border-bottom: 1px solid alpha(@kh_fg, 0.08); }
window.kh-window headerbar button { color: @kh_fg; background: alpha(@kh_fg, 0.08); box-shadow: none; }
window.kh-window .linked button { color: @kh_fg; background: alpha(@kh_fg, 0.06); }
window.kh-window .linked button:checked { background: alpha(@kh_accent, 0.35); }
.kh-nav row:selected { background-color: alpha(@kh_accent, 0.30); color: @kh_fg; }
.kh-nav row label { color: @kh_fg; }
.kh-side { background-color: alpha(@kh_fg, 0.04); border-right: 1px solid alpha(@kh_fg, 0.08); }
.kh-nav { background: transparent; }
.kh-nav row { padding: 6px 12px; border-radius: 6px; margin: 1px 6px; }
.kh-nav row.kh-pack { margin-top: 10px; }
.kh-pack-title { font-weight: bold; }
.kh-pack-sub { font-size: 0.85em; opacity: 0.65; }
.kh-nav row.kh-chapter label { font-size: 0.95em; }
.kh-reading, .kh-reading text { background-color: @kh_bg; color: @kh_fg; }
.kh-reading { font-family: "Noto Serif", "DejaVu Serif", serif; font-size: 12.5pt; }
.kh-drawer { background-color: alpha(@kh_fg, 0.04); border-left: 1px solid alpha(@kh_fg, 0.08); }
.kh-quiz-scroll { background-color: @kh_bg; }
.kh-quiz { color: @kh_fg; }
.kh-quiz-head { font-size: 0.9em; opacity: 0.7; }
.kh-quiz-question { font-family: "Noto Serif", serif; font-size: 16pt; font-weight: bold; }
.kh-quiz-option { padding: 10px 14px; background: alpha(@kh_fg, 0.06); color: @kh_fg; }
.kh-quiz-option:hover { background: alpha(@kh_fg, 0.12); }
.kh-quiz-option.kh-right { background: alpha(#3fa66a, 0.45); }
.kh-quiz-option.kh-wrong { background: alpha(#d0524c, 0.45); }
.kh-right-text { color: #3fa66a; } .kh-wrong-text { color: #d0524c; }
.kh-quiz-verdict { font-weight: bold; font-size: 13pt; }
.kh-quiz-meta { font-size: 0.85em; opacity: 0.7; }
.kh-quiz-claim { font-weight: bold; }
.kh-quiz-passage { font-family: "Noto Serif", serif; font-style: italic; opacity: 0.8; }
.kh-pane, .kh-pane text { background-color: transparent; color: @kh_fg; font-size: 10pt; }
"""


class App(Gtk.Application):
    """Single instance: a second launch hands its arguments to this one.
    `--toggle` (SUPER+K) closes the window when it's the focused one, else shows it."""

    def __init__(self):
        super().__init__(application_id=APP_ID, flags=Gio.ApplicationFlags.HANDLES_COMMAND_LINE)

    def do_command_line(self, cmdline):
        self.handle(cmdline.get_arguments()[1:])
        return 0

    def handle(self, args):
        win = self.get_active_window()
        if win is not None and "--toggle" in args and win.is_active():
            win.close()
            return
        if win is None:
            fg, bg, accent = theme_colours()
            css = Gtk.CssProvider()
            css.load_from_string(f"@define-color kh_fg {fg};\n@define-color kh_bg {bg};\n"
                                 f"@define-color kh_accent {accent};\n" + CSS)
            Gtk.StyleContext.add_provider_for_display(Gdk.Display.get_default(), css,
                                                      Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
            win = Reader(self)
        else:
            win.refresh_if_changed()  # packs published since it opened show up
        if "--open" in args and args.index("--open") + 1 < len(args):
            rel = args[args.index("--file") + 1] if "--file" in args and args.index("--file") + 1 < len(args) else None
            win.open_path(args[args.index("--open") + 1], rel, quiz="--quiz" in args)
        win.present()

    def do_activate(self):
        self.handle([])


def main():
    GLib.set_prgname(APP_ID)
    return App().run(sys.argv)


if __name__ == "__main__":
    sys.exit(main())
