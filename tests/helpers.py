"""Test helpers: a sandbox (never the real state dir or vault) and a local web server
serving fixture pages, so fetch/verify are tested without the internet."""

import atexit
import os
import shutil
import sys
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))


def sandbox():
    """Point KH_STATE / KH_PACKS at a temp dir and prove the real ones aren't used."""
    tmp = Path(tempfile.mkdtemp(prefix="kh-test-"))
    atexit.register(shutil.rmtree, tmp, True)
    os.environ["KH_STATE"] = str(tmp / "state")
    os.environ["KH_PACKS"] = str(tmp / "packs")
    from khub import paths
    assert str(paths.jobs_dir()).startswith(str(tmp)), paths.jobs_dir()
    assert str(paths.packs_dir()).startswith(str(tmp)), paths.packs_dir()
    assert "Obsidian" not in str(paths.packs_dir())
    return tmp


ARTICLE = """<!doctype html><html><head><title>Money creation in the modern economy</title>
<meta property="article:published_time" content="2014-03-14T09:00:00Z"></head>
<body><nav>Home | About | Contact</nav><main>
<h1>Money creation in the modern economy</h1>
<p>This article explains how the majority of money in the modern economy is created by commercial banks
making loans. Money creation in practice differs from some popular misconceptions. Banks do not act
simply as intermediaries, lending out deposits that savers place with them, and nor do they multiply
up central bank money to create new loans and deposits.</p>
<p>Whenever a bank makes a loan, it simultaneously creates a matching deposit in the borrower's bank
account, thereby creating new money. The amount of money created in the economy ultimately depends on
the monetary policy of the central bank. In normal times, this is carried out by setting interest rates.</p>
<p>The central bank can also affect the amount of money directly through purchasing assets or
quantitative easing. Commercial banks are limited by the need to remain profitable in a competitive
banking system. Households and companies who receive the money created by new lending may take actions
that affect the stock of money.</p>
""" + "<p>Filler paragraph about the history of banking and payment systems in many countries.</p>" * 6 + \
    "</main><footer>Copyright</footer></body></html>"

SOFT404 = """<html><head><title>Page not found</title></head><body><h1>Oops! Page not found</h1>
<p>The page you were looking for doesn't exist. Try the search.</p></body></html>"""

PAYWALL = """<html><head><title>Endogenous money: a review | Journal</title></head><body><main>
<h1>Endogenous money: a review</h1><p>Abstract. We review the literature on endogenous money.</p>
<p>Purchase this article to read the full text. Access through your institution.</p>
""" + "<p>Related articles and recommended reading lists for subscribers.</p>" * 12 + "</main></body></html>"

JSONLY = """<html><head><title>App</title><script>window.__APP__={}</script></head>
<body><div id="root"></div><script src="/app.js"></script></body></html>"""

PDF_TEXT = ["The quantity theory of money relates the money supply to the price level.",
            "Reserve requirements were reduced to zero percent in March 2020.",
            "Central banks set a policy rate to steer short-term interest rates.",
            "Open market operations change the quantity of reserves held by banks.",
            "Broad money includes deposits held by households and companies at banks.",
            "Narrow money includes currency and reserves held at the central bank.",
            "Inflation targeting became common among central banks in the 1990s.",
            "A standing facility puts a floor under overnight market interest rates."]


def make_pdf(lines):
    """A minimal valid one-page PDF with the given lines (Helvetica), xref computed."""
    content = "BT /F1 11 Tf 50 750 Td 14 TL " + " ".join(
        f"({ln.replace('(', '').replace(')', '')}) Tj T*" for ln in lines) + " ET"
    objs = [
        "<< /Type /Catalog /Pages 2 0 R >>",
        "<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R "
        "/Resources << /Font << /F1 5 0 R >> >> >>",
        f"<< /Length {len(content)} >>\nstream\n{content}\nendstream",
        "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
        "<< /Title (Policy notes) /CreationDate (D:20200315120000Z) >>",
    ]
    out, offsets = "%PDF-1.4\n", []
    for i, o in enumerate(objs, 1):
        offsets.append(len(out.encode("latin-1")))
        out += f"{i} 0 obj\n{o}\nendobj\n"
    xref = len(out.encode("latin-1"))
    out += f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n" + "".join(f"{o:010d} 00000 n \n" for o in offsets)
    out += f"trailer\n<< /Size {len(objs) + 1} /Root 1 0 R /Info 6 0 R >>\nstartxref\n{xref}\n%%EOF\n"
    return out.encode("latin-1")


ROUTES = {
    "/article": (200, "text/html", ARTICLE.encode()),
    "/soft404": (200, "text/html", SOFT404.encode()),
    "/paywall": (200, "text/html", PAYWALL.encode()),
    "/app": (200, "text/html", JSONLY.encode()),
    "/notes.pdf": (200, "application/pdf", make_pdf(PDF_TEXT)),
    "/gone": (404, "text/html", b"<html><body>Not Found</body></html>"),
    "/forbidden": (403, "text/html", b"<html><body>Access denied</body></html>"),
    "/": (200, "text/html", b"<html><head><title>Home</title></head><body>Welcome home</body></html>"),
}


class _Handler(BaseHTTPRequestHandler):
    hits = {}

    def do_GET(self):
        _Handler.hits[self.path] = _Handler.hits.get(self.path, 0) + 1
        if self.path == "/moved":
            self.send_response(302)
            self.send_header("Location", "/")
            self.end_headers()
            return
        status, ctype, body = ROUTES.get(self.path, (404, "text/html", b"nope"))
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *a):
        pass


class Server:
    def __enter__(self):
        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
        self.base = f"http://127.0.0.1:{self.httpd.server_port}"
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()
        _Handler.hits.clear()
        return self

    @property
    def hits(self):
        return _Handler.hits

    def __exit__(self, *exc):
        self.httpd.shutdown()
        self.httpd.server_close()
