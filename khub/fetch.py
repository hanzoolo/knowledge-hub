"""Fetch a source (HTML or PDF) and turn it into plain text, with a per-job cache.

No models here: this is what makes confidence come from checks, not from a
model's say-so. A page is fetched once per job; re-runs read the cache.
"""

import hashlib
import json
import re
import subprocess
import tempfile
from pathlib import Path
from urllib.parse import urlsplit

import httpx

from . import paths

# A plain browser UA: many publishers refuse obvious scripts. Nothing personal in it.
UA = ("Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) "
      "Chrome/131.0 Safari/537.36")
MAX_BYTES = 25 * 1024 * 1024
TIMEOUT = 20


def _key(url):
    return hashlib.sha1(url.encode()).hexdigest()[:16]


def fetch(url, cache_dir, client=None):
    """Returns a dict: url, final_url, status, kind (html|pdf|other|error), title,
    date, text, error, home_redirect. Cached as <cache>/<key>.json + .txt."""
    cache_dir = Path(cache_dir)
    meta_path, text_path = cache_dir / f"{_key(url)}.json", cache_dir / f"{_key(url)}.txt"
    meta = paths.read_json(meta_path)
    if meta is not None:
        meta["text"] = text_path.read_text(encoding="utf-8") if text_path.exists() else ""
        return meta

    page = {"url": url, "final_url": url, "status": 0, "kind": "error", "title": "", "date": "",
            "text": "", "error": "", "home_redirect": False, "content_type": ""}
    own = client is None
    client = client or httpx.Client(follow_redirects=True, timeout=TIMEOUT,
                                    headers={"User-Agent": UA, "Accept-Language": "en"})
    try:
        with client.stream("GET", url) as r:
            page["status"], page["final_url"] = r.status_code, str(r.url)
            page["content_type"] = r.headers.get("content-type", "").split(";")[0].strip().lower()
            body = b""
            for chunk in r.iter_bytes():
                body += chunk
                if len(body) > MAX_BYTES:
                    page["error"] = "too large (cut at 25 MB)"
                    break
    except (httpx.HTTPError, ValueError) as e:
        page["error"] = f"{type(e).__name__}: {e}"[:300]
        body = b""
    finally:
        if own:
            client.close()

    page["home_redirect"] = _home_redirect(url, page["final_url"])
    if body:
        is_pdf = page["content_type"] == "application/pdf" or body[:5] == b"%PDF-"
        if is_pdf:
            page["kind"] = "pdf"
            page.update(_pdf(body))
        elif "html" in page["content_type"] or body.lstrip()[:1] == b"<":
            page["kind"] = "html"
            page.update(_html(body))
        elif page["content_type"].startswith("text/"):
            page["kind"] = "other"
            page["text"] = body.decode("utf-8", "replace")
        else:
            page["kind"] = "other"

    text = page.pop("text")
    paths.write_atomic(text_path, text)
    paths.write_json(meta_path, page)
    page["text"] = text
    return page


def _home_redirect(url, final):
    a, b = urlsplit(url), urlsplit(final)
    return a.path.strip("/") != "" and b.path.strip("/") == "" and a.netloc.split(":")[0] != ""


# ---- HTML ---------------------------------------------------------------------------
_DROP = ["script", "style", "noscript", "nav", "header", "footer", "aside", "form", "svg",
         "button", "iframe", "template"]
_META_DATES = ["article:published_time", "citation_publication_date", "citation_date",
               "citation_online_date", "dc.date", "dc.date.issued", "dcterms.date", "date",
               "pubdate", "publish-date", "article:modified_time", "og:updated_time"]


def _html(body):
    from bs4 import BeautifulSoup
    soup = BeautifulSoup(body, "lxml")
    title = (soup.title.get_text(" ", strip=True) if soup.title else "")[:300]
    date = ""
    for name in _META_DATES:
        tag = soup.find("meta", attrs={"property": name}) or soup.find("meta", attrs={"name": name}) \
            or soup.find("meta", attrs={"name": name.upper()})
        if tag and tag.get("content"):
            date = _iso(tag["content"])
            if date:
                break
    if not date:
        m = re.search(rb'"datePublished"\s*:\s*"([^"]+)"', body)
        if m:
            date = _iso(m.group(1).decode("utf-8", "replace"))
    if not date:
        t = soup.find("time", attrs={"datetime": True})
        if t:
            date = _iso(t["datetime"])
    for tag in soup(_DROP):
        tag.decompose()
    root = soup.find("main") or soup.find("article") or soup.body or soup
    text = root.get_text("\n")
    if len(text.strip()) < 500 and root is not (soup.body or soup):  # main was a stub
        text = (soup.body or soup).get_text("\n")
    return {"title": title, "date": date, "text": _tidy(text)}


def _iso(value):
    """'2014-03-14T00:00:00Z' / '2014/03/14' / '14 March 2014' → '2014-03' (or '2014')."""
    value = value.strip()
    m = re.match(r"(\d{4})[-/](\d{1,2})", value)
    if m:
        return f"{m.group(1)}-{int(m.group(2)):02d}"
    m = re.search(r"\b(19|20)\d{2}\b", value)
    return m.group(0) if m else ""


def _tidy(text):
    text = re.sub(r"[\x00-\x08\x0b\x0e-\x1f\x7f-\x9f]", " ", text)  # control bytes (PDF bullets etc.)
    lines = [re.sub(r"[ \t ]+", " ", ln).strip() for ln in text.splitlines()]
    out, blank = [], False
    for ln in lines:
        if not ln:
            if not blank:
                out.append("")
            blank = True
        else:
            out.append(ln)
            blank = False
    return "\n".join(out).strip()


# ---- PDF ------------------------------------------------------------------------------
def _pdf(body):
    with tempfile.TemporaryDirectory(prefix="kh-pdf-") as tmp:
        f = Path(tmp) / "doc.pdf"
        f.write_bytes(body)
        try:
            text = subprocess.run(["pdftotext", "-q", "-enc", "UTF-8", str(f), "-"],
                                  capture_output=True, timeout=60).stdout.decode("utf-8", "replace")
            info = subprocess.run(["pdfinfo", str(f)], capture_output=True, timeout=30
                                  ).stdout.decode("utf-8", "replace")
        except (OSError, subprocess.TimeoutExpired) as e:
            return {"text": "", "error": f"pdftotext: {e}"}
    title = re.search(r"^Title:\s*(.+)$", info, re.M)
    created = re.search(r"^CreationDate:\s*(.+)$", info, re.M)
    date = ""
    if created:
        m = re.search(r"\b(19|20)\d{2}\b", created.group(1))
        months = {m_: i for i, m_ in enumerate(
            "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split(), 1)}
        mon = re.search(r"\b(" + "|".join(months) + r")\b", created.group(1))
        if m:
            date = f"{m.group(0)}-{months[mon.group(1)]:02d}" if mon else m.group(0)
    # pdftotext marks page breaks with \f; hyphenated line ends are joined back
    text = re.sub(r"-\n(?=[a-z])", "", text.replace("\f", "\n"))
    return {"title": title.group(1).strip()[:300] if title else "", "date": date, "text": _tidy(text)}


def cached_meta(cache_dir):
    """All cached pages of a job, without text (for reports)."""
    return [json.loads(p.read_text()) for p in sorted(Path(cache_dir).glob("*.json"))]
