"""Source badges by domain: [CB] [GOV] [PAPER] [BOOK] [TALK] [WEB].

[DISSENT] is not a domain property: it comes from the plan's contested-claim
pairs (the heterodox side), and is added by the merge step.
"""

import re
from urllib.parse import urlsplit

CB = {
    "federalreserve.gov", "newyorkfed.org", "stlouisfed.org", "frbsf.org", "chicagofed.org",
    "bostonfed.org", "philadelphiafed.org", "clevelandfed.org", "richmondfed.org",
    "atlantafed.org", "kansascityfed.org", "dallasfed.org", "minneapolisfed.org",
    "bankofengland.co.uk", "ecb.europa.eu", "bis.org", "bundesbank.de", "banque-france.fr",
    "bancaditalia.it", "bde.es", "dnb.nl", "riksbank.se", "norges-bank.no", "nationalbanken.dk",
    "snb.ch", "boj.or.jp", "rba.gov.au", "rbnz.govt.nz", "bankofcanada.ca", "rbi.org.in",
    "pbc.gov.cn", "bsp.gov.ph", "bcb.gov.br", "banxico.org.mx", "sarb.co.za", "mas.gov.sg",
    "hkma.gov.hk", "bok.or.kr", "centralbank.ie", "oenb.at", "nbb.be", "suomenpankki.fi",
}
GOV = {"imf.org", "oecd.org", "worldbank.org", "un.org", "europa.eu", "gov.uk", "ons.gov.uk",
       "treasury.gov", "bls.gov", "bea.gov", "census.gov", "congress.gov", "cbo.gov", "gao.gov",
       "fdic.gov", "sec.gov", "cftc.gov", "ustreas.gov", "fiscaldata.treasury.gov"}
PAPER = {"doi.org", "arxiv.org", "ssrn.com", "nber.org", "jstor.org", "sciencedirect.com",
         "springer.com", "wiley.com", "tandfonline.com", "oup.com", "cambridge.org",
         "repec.org", "econstor.eu", "researchgate.net", "semanticscholar.org",
         "ncbi.nlm.nih.gov", "aeaweb.org", "journals.uchicago.edu", "jstor.org", "sagepub.com",
         "elgaronline.com", "levyinstitute.org", "cepr.org", "voxeu.org", "brookings.edu",
         "piie.com", "scholar.archive.org"}
BOOK = {"books.google.com", "archive.org", "gutenberg.org", "openlibrary.org", "press.princeton.edu",
        "mitpress.mit.edu", "yalebooks.yale.edu", "hup.harvard.edu", "penguinrandomhouse.com"}
TALK = {"youtube.com", "youtu.be", "ted.com", "vimeo.com", "podcasts.apple.com", "spotify.com"}

LABELS = {"CB": "central bank", "GOV": "government / international body",
          "PAPER": "academic paper or research", "BOOK": "book", "TALK": "talk or video",
          "WEB": "other web page", "DISSENT": "heterodox position"}


def host(url):
    h = urlsplit(url).netloc.lower().split(":")[0]
    return h[4:] if h.startswith("www.") else h


def _in(h, domains):
    return any(h == d or h.endswith("." + d) for d in domains)


def badge(url):
    h = host(url)
    if not h:
        return "WEB"
    if _in(h, CB) or re.search(r"(^|\.)(centralbank|central-bank)\.", h):
        return "CB"
    if _in(h, PAPER):
        return "PAPER"
    if _in(h, GOV) or re.search(r"\.(gov|gouv|gob|govt|mil)(\.[a-z]{2})?$", h) or h.endswith(".gov"):
        return "GOV"
    if _in(h, BOOK):
        return "BOOK"
    if _in(h, TALK):
        return "TALK"
    if re.search(r"\.edu(\.[a-z]{2})?$|\.ac\.[a-z]{2}$", h) or h.startswith("journals."):
        return "PAPER"
    return "WEB"
