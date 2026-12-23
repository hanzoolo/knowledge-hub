"""Markdown → Gtk.TextBuffer, natively (no WebKit): markdown_it tokens become text + tags.

Handles what packs use: headings, paragraphs, emphasis, inline code, links,
bullet/ordered lists, blockquotes (Obsidian callouts too), code blocks, simple
tables, rules, ~~strike~~. Source markers [S12] become clickable badges.

Click targets are tags named "link:<href>" and "src:<S12>"; the view looks them
up under the pointer. Tags are created once per buffer, by name.
"""

import re

from gi.repository import Gtk, Pango
from markdown_it import MarkdownIt

SOURCE = re.compile(r"\[(S\d{2,3})\]")
STATUS_WORD = re.compile(r"^[✓✎⇄?✗] (verified|corrected|disputed|unverified|rejected)$")
CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f]")  # e.g. PDF bullet bytes
CALLOUT = re.compile(r"^\[!(\w+)\]\s*")
_md = MarkdownIt("commonmark").enable(["table", "strikethrough"])

# kind → (background, foreground); readable on dark and light themes alike
BADGES = {"CB": ("#1f6f6b", "#e8fffb"), "GOV": ("#2a5698", "#eef4ff"), "PAPER": ("#6a3f9a", "#f7efff"),
          "BOOK": ("#7a5a2e", "#fff6e8"), "TALK": ("#93406c", "#fff0f7"), "WEB": ("#5c6068", "#f2f3f5"),
          "DISSENT": ("#b0561c", "#fff3ea"), "?": ("#5c6068", "#f2f3f5")}
STATUS = {"verified": "#3fa66a", "corrected": "#3d82c4", "disputed": "#d39a2c",
          "unverified": "#8a8f98", "rejected": "#d0524c"}


def setup_tags(buf, accent="#6aa7ff", muted="#8a8f98", code_bg="rgba(127,127,127,0.14)"):
    t = buf.get_tag_table()

    def tag(name, **props):
        if t.lookup(name) is None:
            buf.create_tag(name, **props)

    tag("h1", weight=Pango.Weight.BOLD, scale=1.75, pixels_above_lines=6, pixels_below_lines=10)
    tag("h2", weight=Pango.Weight.BOLD, scale=1.35, pixels_above_lines=18, pixels_below_lines=6)
    tag("h3", weight=Pango.Weight.BOLD, scale=1.12, pixels_above_lines=12, pixels_below_lines=4)
    tag("h4", weight=Pango.Weight.BOLD, pixels_above_lines=8)
    tag("p", pixels_below_lines=10)
    tag("bold", weight=Pango.Weight.BOLD)
    tag("italic", style=Pango.Style.ITALIC)
    tag("strike", strikethrough=True, foreground=muted)
    tag("code", family="monospace", scale=0.92, background=code_bg)
    tag("pre", family="monospace", scale=0.9, paragraph_background=code_bg, left_margin=18,
        pixels_below_lines=10, wrap_mode=Gtk.WrapMode.NONE)
    tag("quote", left_margin=28, foreground=muted, style=Pango.Style.ITALIC)
    tag("callout", left_margin=28, foreground="#d39a2c")
    tag("link", foreground=accent, underline=Pango.Underline.SINGLE)
    tag("rule", foreground=muted, justification=Gtk.Justification.CENTER, pixels_below_lines=10)
    tag("muted", foreground=muted)
    tag("small", scale=0.85)
    for kind, (bg, fg) in BADGES.items():
        tag(f"badge-{kind}", background=bg, foreground=fg, scale=0.72, weight=Pango.Weight.BOLD,
            rise=2 * Pango.SCALE, family="sans")
    for name, colour in STATUS.items():
        tag(f"status-{name}", foreground=colour, weight=Pango.Weight.BOLD)
    for level in range(1, 6):
        tag(f"li{level}", left_margin=14 + 22 * level, indent=-16, pixels_below_lines=4)


def _target_tag(buf, name, base):
    t = buf.get_tag_table().lookup(name)
    if t is None:
        t = buf.create_tag(name)
        t.set_priority(0)  # under the styling tags
    return [base, name]


class Renderer:
    """Renders into a buffer at its end. `sources` maps S12 → {badge, status...}
    (the badge text shows the source kind; a '?' is added when no claim of it is
    verified)."""

    def __init__(self, buf, sources=None, ids=False):
        self.buf = buf
        self.sources = sources or {}
        self.ids = ids  # badges show "S12 CB" (side panes) instead of just "CB" (reading)
        setup_tags(buf)

    # ---- low level
    def insert(self, text, tags=()):
        end = self.buf.get_end_iter()
        self.buf.insert_with_tags_by_name(end, text, *[t for t in tags if t])

    def insert_badges(self, text, tags):
        pos = 0
        for m in SOURCE.finditer(text):
            if m.start() > pos:
                self.insert(text[pos:m.start()], tags)
            sid = m.group(1)
            src = self.sources.get(sid, {})
            kind = src.get("badge", "?")
            label = (f"\u2009{sid} {kind}\u2009" if self.ids else f"\u2009{kind}\u2009") if kind != "?" else f"\u2009{sid}\u2009"
            weak = src and not any(c["status"] in ("verified", "corrected") for c in src.get("claims", []))
            if weak:
                label = label.rstrip() + "? "
            self.insert(" " if pos < m.start() and not text[m.start() - 1].isspace() else "", tags)
            self.insert(label, [f"badge-{kind if kind in BADGES else '?'}"]
                        + _target_tag(self.buf, f"src:{sid}", None)[1:])
            pos = m.end()
        if pos < len(text):
            self.insert(text[pos:], tags)

    # ---- markdown
    def render(self, text):
        tokens = _md.parse(CONTROL.sub("", text))
        block = []        # stack of block-level tags
        lists = []        # stack of [ordered, counter]
        i = 0
        while i < len(tokens):
            tok = tokens[i]
            ty = tok.type
            if ty == "heading_open":
                block.append(tok.tag if tok.tag in ("h1", "h2", "h3") else "h4")
            elif ty == "heading_close":
                self.insert("\n", block[-1:])
                block.pop()
            elif ty == "paragraph_open":
                if not tok.hidden and not lists:
                    block.append("p")
                else:
                    block.append(None)
            elif ty == "paragraph_close":
                tag = block.pop()
                self.insert("\n", [tag] + self._ctx(block))
            elif ty in ("bullet_list_open", "ordered_list_open"):
                lists.append([ty == "ordered_list_open", int(tok.attrs.get("start", 1) or 1)])
            elif ty in ("bullet_list_close", "ordered_list_close"):
                lists.pop()
                if not lists:
                    self.insert("\n")
            elif ty == "list_item_open":
                ordered, n = lists[-1]
                bullet = f"{n}. " if ordered else "• "
                if ordered:
                    lists[-1][1] += 1
                self.insert(bullet, [f"li{min(len(lists), 5)}"] + self._ctx(block))
                block.append(f"li{min(len(lists), 5)}")
            elif ty == "list_item_close":
                block.pop()
            elif ty == "blockquote_open":
                block.append("quote")
            elif ty == "blockquote_close":
                block.pop()
            elif ty == "inline":
                self.inline(tok.children or [], [b for b in block if b])
            elif ty in ("fence", "code_block"):
                self.insert(tok.content.rstrip("\n") + "\n", ["pre"])
                self.insert("\n")
            elif ty == "hr":
                self.insert("· · ·\n", ["rule"])
            elif ty == "table_open":
                i = self.table(tokens, i)
                continue
            i += 1

    def _ctx(self, block):
        return [b for b in block if b in ("quote", "callout") or (b or "").startswith("li")]

    def inline(self, children, base):
        style, link = [], None
        first = True
        for ch in children:
            t = ch.type
            if t == "text":
                text = ch.content
                if first and "quote" in base:
                    m = CALLOUT.match(text)
                    if m:  # Obsidian callout: "[!warning] …" → a coloured line with a marker
                        base = [b for b in base if b != "quote"] + ["callout"]
                        text = "⚠ " + text[m.end():] if m.group(1).lower() in ("warning", "caution") \
                            else text[m.end():]
                tags = base + style + (_target_tag(self.buf, f"link:{link}", "link") if link else [])
                sw = STATUS_WORD.match(text.strip())
                if sw and "bold" in style:
                    tags.append(f"status-{sw.group(1)}")
                self.insert_badges(text, tags)
            elif t == "code_inline":
                self.insert(ch.content, base + ["code"])
            elif t in ("strong_open", "em_open", "s_open"):
                style.append({"strong_open": "bold", "em_open": "italic", "s_open": "strike"}[t])
            elif t in ("strong_close", "em_close", "s_close"):
                if style:
                    style.pop()
            elif t == "link_open":
                link = ch.attrs.get("href", "")
            elif t == "link_close":
                link = None
            elif t == "softbreak":
                self.insert(" ", base)
            elif t == "hardbreak":
                self.insert("\n", base)
            first = False

    def table(self, tokens, i):
        rows, row, cell = [], [], None
        while tokens[i].type != "table_close":
            t = tokens[i]
            if t.type == "tr_open":
                row = []
            elif t.type in ("th_open", "td_open"):
                cell = ""
            elif t.type == "inline" and cell is not None:
                cell = "".join(c.content for c in (t.children or []) if c.type in ("text", "code_inline"))
            elif t.type in ("th_close", "td_close"):
                row.append(cell or "")
                cell = None
            elif t.type == "tr_close":
                rows.append(row)
            i += 1
        widths = [min(40, max(len(r[c]) for r in rows if c < len(r))) for c in range(max(map(len, rows)))]
        for n, r in enumerate(rows):
            line = "  ".join(r[c][:40].ljust(widths[c]) for c in range(len(r)))
            self.insert(line.rstrip() + "\n", ["pre"] + (["bold"] if n == 0 else []))
        self.insert("\n")
        return i + 1


def targets_at(view, x, y):
    """Click targets ("link:…", "src:…") under a point in widget coordinates."""
    bx, by = view.window_to_buffer_coords(Gtk.TextWindowType.WIDGET, int(x), int(y))
    ok, it = view.get_iter_at_location(bx, by)
    if not ok:
        return []
    return [t.props.name for t in it.get_tags() if t.props.name and t.props.name.split(":")[0] in ("link", "src")]
