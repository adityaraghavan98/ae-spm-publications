#!/usr/bin/env python3
"""Build RSS feeds of Sergei V. Kalinin's publications from OpenAlex.

Runs daily in GitHub Actions. Uses only the Python standard library.

Output (in feeds/):
  recent.xml   newest RECENT_COUNT papers
  YYYY.xml     one feed per publication year
  all.xml      every paper
  papers.json  the same data as JSON
"""
import datetime as dt
import email.utils
import html
import json
import os
import re
import sys
import time
import urllib.parse
import urllib.request
from xml.sax.saxutils import escape

ORCID = os.environ.get("ORCID", "0000-0001-5354-6152")
TYPES = "article|review|preprint|book-chapter"
RECENT_COUNT = int(os.environ.get("RECENT_COUNT", "50"))
MAX_AUTHORS = 12
OUT_DIR = os.environ.get("OUT_DIR", "feeds")
SITE_LINK = os.environ.get("SITE_LINK", "https://ae-spm.labs.utk.edu/publications/")
API = "https://api.openalex.org/works"
SELECT = ",".join([
    "id", "doi", "display_name", "publication_date", "publication_year",
    "type", "primary_location", "authorships", "biblio",
])


def fetch_all():
    """Download every matching work, following OpenAlex cursor paging."""
    params = {
        "filter": f"author.orcid:{ORCID},type:{TYPES}",
        "select": SELECT,
        "per-page": "200",
        "sort": "publication_date:desc",
        "cursor": "*",
    }
    if os.environ.get("OPENALEX_EMAIL"):
        params["mailto"] = os.environ["OPENALEX_EMAIL"]
    if os.environ.get("OPENALEX_API_KEY"):
        params["api_key"] = os.environ["OPENALEX_API_KEY"]
    works = []
    while True:
        url = API + "?" + urllib.parse.urlencode(params)
        data = get_json(url)
        works.extend(data["results"])
        cursor = data["meta"].get("next_cursor")
        if not cursor or not data["results"]:
            break
        params["cursor"] = cursor
    return works


def get_json(url, tries=5):
    for attempt in range(tries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "ae-spm-publications-feed"})
            with urllib.request.urlopen(req, timeout=60) as r:
                return json.load(r)
        except urllib.error.HTTPError as e:
            if e.code in (401, 403):
                sys.exit("OpenAlex refused the request (HTTP %d). Add a free OpenAlex API key "
                         "as the repository secret OPENALEX_API_KEY "
                         "(get one at https://openalex.org/settings/api)." % e.code)
            if attempt == tries - 1:
                raise
            print(f"retrying after error: {e}", file=sys.stderr)
            time.sleep(5 * (attempt + 1))
        except Exception as e:  # network hiccup or rate limit
            if attempt == tries - 1:
                raise
            print(f"retrying after error: {e}", file=sys.stderr)
            time.sleep(5 * (attempt + 1))


def clean_title(t):
    t = re.sub(r"<[^>]+>", "", t or "")
    return html.unescape(re.sub(r"\s+", " ", t)).strip()


def title_key(t):
    return re.sub(r"[^a-z0-9]", "", clean_title(t).lower())


def to_paper(w):
    loc = w.get("primary_location") or {}
    src = loc.get("source") or {}
    authors = [a["author"]["display_name"] for a in w.get("authorships") or []
               if a.get("author") and a["author"].get("display_name")]
    b = w.get("biblio") or {}
    return {
        "id": w["id"],
        "title": clean_title(w.get("display_name")),
        "type": w.get("type"),
        "date": w.get("publication_date"),
        "year": w.get("publication_year"),
        "venue": src.get("display_name") or "",
        "venue_type": src.get("type") or "",
        "volume": b.get("volume"),
        "issue": b.get("issue"),
        "pages": "-".join(p for p in [b.get("first_page"), b.get("last_page")] if p) or None,
        "authors": authors,
        "doi": w.get("doi"),
        "url": w.get("doi") or loc.get("landing_page_url") or w["id"],
    }


def dedupe(papers):
    """Keep one entry per title; a published version beats a preprint."""
    best = {}
    for p in papers:
        k = title_key(p["title"])
        if not k or p["title"].lower().startswith(("author response", "correction to", "erratum")):
            continue
        cur = best.get(k)
        if cur is None:
            best[k] = p
            continue
        p_pub, cur_pub = p["type"] != "preprint", cur["type"] != "preprint"
        if p_pub and not cur_pub:
            best[k] = p
        elif p_pub == cur_pub and (p["date"] or "") < (cur["date"] or ""):
            best[k] = p  # earliest of the same kind
    out = list(best.values())
    out.sort(key=lambda p: (p["date"] or "", p["title"]), reverse=True)
    return out


def summary(p):
    names = p["authors"][:MAX_AUTHORS]
    authors = ", ".join(names) + (" et al." if len(p["authors"]) > MAX_AUTHORS else "")
    venue = p["venue"] or ("Preprint" if p["type"] == "preprint" else "")
    if p["type"] == "preprint" and venue and "preprint" not in venue.lower():
        venue = f"Preprint, {venue}"
    detail = ""
    if p["volume"]:
        detail += f" {p['volume']}"
        if p["issue"]:
            detail += f"({p['issue']})"
    if p["pages"]:
        detail += f", {p['pages']}"
    parts = [x for x in [authors, f"{venue}{detail}".strip(), str(p["year"] or "")] if x]
    return ". ".join(parts) + "."


def rfc822(date_str):
    try:
        d = dt.datetime.strptime(date_str, "%Y-%m-%d").replace(hour=12, tzinfo=dt.timezone.utc)
    except (TypeError, ValueError):
        d = dt.datetime.now(dt.timezone.utc)
    return email.utils.format_datetime(d)


def rss(title, papers):
    now = email.utils.format_datetime(dt.datetime.now(dt.timezone.utc))
    items = []
    for p in papers:
        items.append(
            "<item>"
            f"<title>{escape(p['title'])}</title>"
            f"<link>{escape(p['url'])}</link>"
            f"<guid isPermaLink=\"false\">{escape(p['id'])}</guid>"
            f"<pubDate>{rfc822(p['date'])}</pubDate>"
            f"<dc:creator>{escape(', '.join(p['authors'][:3]) + (' et al.' if len(p['authors']) > 3 else ''))}</dc:creator>"
            f"<description>{escape(summary(p))}</description>"
            "</item>"
        )
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<rss version="2.0" xmlns:dc="http://purl.org/dc/elements/1.1/">\n<channel>\n'
        f"<title>{escape(title)}</title>\n<link>{escape(SITE_LINK)}</link>\n"
        "<description>Publications of the AE-SPM group (Sergei V. Kalinin), "
        "built daily from OpenAlex.</description>\n"
        f"<lastBuildDate>{now}</lastBuildDate>\n"
        + "\n".join(items)
        + "\n</channel>\n</rss>\n"
    )


def write(path, text):
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)


def main():
    if len(sys.argv) > 1:  # test mode: read works from a local JSON file
        with open(sys.argv[1], encoding="utf-8") as f:
            works = json.load(f)["results"]
    else:
        works = fetch_all()
    min_year = int(os.environ.get("MIN_YEAR", "1995"))
    excluded = set()
    if os.path.exists("exclude.txt"):
        with open("exclude.txt", encoding="utf-8") as f:
            for line in f:
                line = line.split("#", 1)[0].strip()
                if line:
                    excluded.add(line.rstrip("/").split("/")[-1])
    papers = [to_paper(w) for w in works]
    papers = [p for p in papers
              if (p["year"] or 0) >= min_year and p["id"].split("/")[-1] not in excluded]
    papers = dedupe(papers)
    print(f"{len(works)} works from OpenAlex, {len(papers)} after removing duplicates")

    # Safety check: never replace a good list with a broken, much shorter one.
    old_path = os.path.join(OUT_DIR, "papers.json")
    if os.path.exists(old_path) and len(sys.argv) == 1:
        with open(old_path, encoding="utf-8") as f:
            old = len(json.load(f))
        if len(papers) < 0.8 * old:
            sys.exit(f"Only {len(papers)} papers now vs {old} before; not overwriting.")

    os.makedirs(OUT_DIR, exist_ok=True)
    years = {p["year"] for p in papers if p["year"]}
    for name in os.listdir(OUT_DIR):  # remove feeds for years that no longer have papers
        if re.fullmatch(r"\d{4}\.xml", name) and int(name[:4]) not in years:
            os.remove(os.path.join(OUT_DIR, name))
    write(os.path.join(OUT_DIR, "recent.xml"), rss("AE-SPM recent publications", papers[:RECENT_COUNT]))
    write(os.path.join(OUT_DIR, "all.xml"), rss("AE-SPM publications", papers))
    for year in sorted({p["year"] for p in papers if p["year"]}):
        write(os.path.join(OUT_DIR, f"{year}.xml"),
              rss(f"AE-SPM publications {year}", [p for p in papers if p["year"] == year]))
    write(old_path, json.dumps(papers, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
