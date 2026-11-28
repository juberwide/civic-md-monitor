#!/usr/bin/env python3
"""
civic.md monitor
----------------
Finds new posts on civic.md that may be calls for AI, consulting, training
or education services.

Runs on GitHub's computers (GitHub Actions), because Claude's servers are not
allowed to download civic.md directly.

What it writes:
  results/latest.json    what this run found (the Claude scheduled task reads this)
  results/latest.md      the same, readable by a person
  results/history.jsonl  one line per run: date, counts, status
  state/seen_ids.json    post numbers already checked, so nothing is reported twice
"""

import json
import re
import sys
import time
import unicodedata
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import requests
from bs4 import BeautifulSoup

# ----------------------------------------------------------------- settings ---

BASE = "https://civic.md"

# Which civic.md sections to read, and how many list pages (20 posts each) at most.
SECTIONS = {
    "achizitii": {"label": "Achiziții", "path": "/anunturi/achizitii.html", "max_pages": 3},
    "angajare": {"label": "Angajări", "path": "/anunturi/angajare.html", "max_pages": 2},
    "instruiri": {"label": "Instruiri", "path": "/anunturi/instruiri.html", "max_pages": 1},
}
PAGE_SIZE = 20

CHECK_FULL_TEXT = True        # also open each new post and look for AI words in its full text
FIRST_RUN_LOOKBACK_DAYS = 7   # on the very first run, report matches from the last 7 days
STALE_AFTER_DAYS = 10         # if a section's newest post is older than this, the page is probably an old copy
MAX_MATCHES_REPORTED = 40     # safety cap per run
DETAIL_TEXT_CHARS = 6000      # how much of each matching post to keep for Claude to read
PAUSE_BETWEEN_REQUESTS = 2    # seconds, to be polite to civic.md
EMPTY_PAGE_RETRY_WAIT = 60    # seconds to wait before re-trying a list page that held no posts
TIMEOUT = 30                  # seconds per download

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0 Safari/537.36"
)
HOME_TZ = ZoneInfo("Europe/Chisinau")

ROOT = Path(__file__).resolve().parent
RESULTS_DIR = ROOT / "results"
STATE_DIR = ROOT / "state"
SEEN_FILE = STATE_DIR / "seen_ids.json"
KEYWORDS_FILE = ROOT / "keywords.json"

# A link to a single post looks like /anunturi/achizitii/92273-some-title.html
POST_LINK = re.compile(r"/anunturi/([a-z\-]+)/(\d+)-[^\"'?#]+\.html")
DATE_DDMMYYYY = re.compile(r"\b(\d{2})/(\d{2})/(\d{4})\b")


# ------------------------------------------------------------------ helpers ---

def normalize(text: str) -> str:
    """Lowercase and remove accents, so 'Instruire' and 'instruíre' and 'ȘCOALĂ' match simply."""
    text = unicodedata.normalize("NFKD", text or "")
    text = "".join(ch for ch in text if not unicodedata.combining(ch))
    return re.sub(r"\s+", " ", text.lower()).strip()


def load_keywords() -> dict:
    raw = json.loads(KEYWORDS_FILE.read_text(encoding="utf-8"))
    groups = {}
    for group, words in raw.items():
        if group.startswith("_"):
            continue
        if group == "ai_exact_case":
            groups[group] = [(w, re.compile(r"(?<!\w)" + re.escape(w) + r"(?!\w)")) for w in words]
        else:
            groups[group] = [(w, re.compile(r"(?<!\w)" + re.escape(normalize(w)))) for w in words]
    return groups


def hits(groups: dict, group: str, text_norm: str, text_orig: str) -> list:
    source = text_orig if group == "ai_exact_case" else text_norm
    return [word for word, pattern in groups.get(group, []) if pattern.search(source)]


def parse_date(text: str):
    m = DATE_DDMMYYYY.search(text or "")
    if not m:
        return None
    day, month, year = (int(x) for x in m.groups())
    try:
        return date(year, month, day)
    except ValueError:
        return None


LAST_RESPONSE = {}  # facts about the most recent download, kept for diagnostics


def fetch(session: requests.Session, url: str) -> str:
    response = session.get(url, timeout=TIMEOUT)
    LAST_RESPONSE.clear()
    LAST_RESPONSE.update({"url": url, "final_url": response.url, "http_status": response.status_code,
                          "bytes": len(response.content),
                          "server": response.headers.get("server", ""),
                          "content_type": response.headers.get("content-type", "")})
    response.raise_for_status()
    time.sleep(PAUSE_BETWEEN_REQUESTS)
    return response.text


def describe_page(html: str) -> dict:
    """Short description of a page that held no posts, so the cause can be seen in the results."""
    soup = BeautifulSoup(html, "html.parser")
    for junk in soup.find_all(["script", "style", "noscript"]):
        junk.decompose()
    text = re.sub(r"\s+", " ", soup.get_text(" ", strip=True))
    return dict(LAST_RESPONSE, title=(soup.title.get_text(strip=True)[:120] if soup.title else ""),
                text_start=text[:300], article_blocks=len(soup.find_all("article")))


# ------------------------------------------------------------- list pages ---

def parse_list_page(html: str, section_key: str) -> list:
    """Return the posts on one list page: id, title, url, date, summary.

    Written to be robust: it looks for links to single posts, then for the date
    and summary inside the same block, instead of relying on exact page styling.
    """
    soup = BeautifulSoup(html, "html.parser")
    posts = {}
    for link in soup.find_all("a", href=True):
        m = POST_LINK.search(link["href"])
        if not m or m.group(1) != section_key:
            continue
        post_id = int(m.group(2))
        title = re.sub(r"^read article:\s*", "", link.get_text(" ", strip=True), flags=re.I)
        if post_id in posts:
            # keep the longest title we have seen for this post (image links often have none)
            if len(title) > len(posts[post_id]["title"]):
                posts[post_id]["title"] = title
            continue
        block = post_block(link)
        summary, tags, block_text = "", [], ""
        if block is not None:
            block_text = block.get_text(" ", strip=True)
            para = block.find("p")
            summary = para.get_text(" ", strip=True) if para else ""
            for tag_link in block.find_all("a", href=True):
                text = tag_link.get_text(" ", strip=True)
                if text and not POST_LINK.search(tag_link["href"]):
                    tags.append(text)
        posts[post_id] = {
            "id": post_id,
            "section": section_key,
            "title": title,
            "url": BASE + m.group(0),
            "date": parse_date(block_text),
            "summary": summary,
            "tags": sorted(set(tags)),
        }
    return sorted(posts.values(), key=lambda p: p["id"], reverse=True)


def post_block(link):
    """Find the part of the page that belongs to one post: its <article>, or the
    nearest parent that holds a date but no other post."""
    article = link.find_parent("article")
    if article is not None:
        return article
    node = link
    for _ in range(6):
        node = node.parent
        if node is None:
            return None
        ids = {mm.group(2) for a in node.find_all("a", href=True) if (mm := POST_LINK.search(a["href"]))}
        if len(ids) > 1:
            return None
        if DATE_DDMMYYYY.search(node.get_text(" ", strip=True)):
            return node
    return None


def read_section(session, section_key: str, cfg: dict, seen: set, first_run: bool) -> dict:
    """Read up to max_pages list pages of one section, stopping early once a page holds nothing new."""
    report = {"label": cfg["label"], "pages_read": 0, "posts_seen": 0,
              "newest_date": None, "stale": False, "error": None, "diagnostic": None, "posts": []}
    all_posts = []
    try:
        for page in range(cfg["max_pages"]):
            # civic.md's own "?start=" page links overlap and skip posts (checked 28 Nov 2026);
            # "?limitstart=" gives clean, gap-free pages.
            url = BASE + cfg["path"] + (f"?limitstart={page * PAGE_SIZE}" if page else "")
            html = fetch(session, url)
            posts = parse_list_page(html, section_key)
            if page == 0 and not posts:
                # civic.md sometimes returns a page with no posts for a short while
                # (seen once on 28 Nov 2026); wait and try once more before giving up.
                time.sleep(EMPTY_PAGE_RETRY_WAIT)
                html = fetch(session, url)
                posts = parse_list_page(html, section_key)
                if not posts:
                    report["diagnostic"] = describe_page(html)

            # Page 1 sanity check: if the newest post is very old, try the alternative address once.
            if page == 0:
                newest = max((p["date"] for p in posts if p["date"]), default=None)
                if newest is None or (date.today() - newest).days > STALE_AFTER_DAYS:
                    retry = parse_list_page(fetch(session, BASE + cfg["path"] + "?limitstart=0"), section_key)
                    retry_newest = max((p["date"] for p in retry if p["date"]), default=None)
                    if retry_newest and (newest is None or retry_newest > newest):
                        posts, newest = retry, retry_newest
                report["newest_date"] = newest.isoformat() if newest else None
                if newest is None or (date.today() - newest).days > STALE_AFTER_DAYS:
                    report["stale"] = True

            report["pages_read"] += 1
            all_posts.extend(posts)
            if not first_run and posts and all(p["id"] in seen for p in posts):
                break
    except Exception as exc:  # keep going with other sections, but say what failed
        report["error"] = f"{type(exc).__name__}: {exc}"
        report["diagnostic"] = report["diagnostic"] or dict(LAST_RESPONSE)
    # The same post can appear on two pages if a new post arrives while we read; keep each once.
    unique = {p["id"]: p for p in all_posts}
    report["posts"] = sorted(unique.values(), key=lambda p: p["id"], reverse=True)
    report["posts_seen"] = len(report["posts"])
    return report


# --------------------------------------------------------------- matching ---

def classify(post: dict, groups: dict, full_text: str = ""):
    """Keep a post only if its title, summary, tags (or full text, when given) mention one of
    the AI words in keywords.json. Returns ("AI", matched_words) or None.
    Claude then judges which kept posts really fit."""
    text_orig = " ".join([post["title"], post["summary"], " ".join(post["tags"]), full_text])
    text_norm = normalize(text_orig)
    ai_words = hits(groups, "ai", text_norm, text_orig) + hits(groups, "ai_exact_case", text_norm, text_orig)
    return ("AI", ai_words) if ai_words else None


DEADLINE_HINT = re.compile(
    r"\b(termen(ul)?( limita| final)?|data limita|deadline|pana la|pina la|valabil pana|"
    r"submission|closing date|срок|до)\b[^.\n]{0,140}"
)


def read_details(session, post: dict) -> dict:
    """Download one post and keep its own text plus any deadline-looking sentences.

    On civic.md (checked 25 Nov 2026) the post text sits in <div class="desc-article">.
    The <article> blocks on a post page are sidebar cards for OTHER posts, so they
    must never be used: they would mix in unrelated text and cause false AI matches.
    """
    try:
        soup = BeautifulSoup(fetch(session, post["url"]), "html.parser")
        main = soup.select_one(".desc-article") or soup.select_one(".item-page .top-article-info")
        if main is None:
            return {"text": "", "full_text": "", "deadline_hints": [],
                    "error": "post text block not found (civic.md layout may have changed)"}
        for junk in main.find_all(["script", "style", "nav", "footer", "form"]):
            junk.decompose()
        text = re.sub(r"\s+", " ", main.get_text(" ", strip=True))
        hints = sorted({m.group(0).strip() for m in DEADLINE_HINT.finditer(normalize(text))})[:6]
        return {"text": text[:DETAIL_TEXT_CHARS], "full_text": text, "deadline_hints": hints, "error": None}
    except Exception as exc:
        return {"text": "", "full_text": "", "deadline_hints": [], "error": f"{type(exc).__name__}: {exc}"}


# ----------------------------------------------------------------- output ---

def write_outputs(run: dict) -> None:
    RESULTS_DIR.mkdir(exist_ok=True)
    (RESULTS_DIR / "latest.json").write_text(json.dumps(run, ensure_ascii=False, indent=2), encoding="utf-8")

    lines = [f"# civic.md check — {run['run_at_local']}", "", f"**Status:** {run['status']}", ""]
    for key, sec in run["sections"].items():
        flag = (" ⚠️ no posts found on the page" if sec["posts_seen"] == 0
                else " ⚠️ looks like an old copy" if sec["stale"] else "")
        err = f" ⚠️ error: {sec['error']}" if sec["error"] else ""
        lines.append(f"- {sec['label']}: {sec['posts_seen']} posts read, {sec['new_posts']} new, "
                     f"newest {sec['newest_date']}{flag}{err}")
        if sec.get("diagnostic"):
            d = sec["diagnostic"]
            lines.append(f"  - page received: HTTP {d.get('http_status')}, {d.get('bytes')} bytes, "
                         f"title \"{d.get('title')}\", text: {d.get('text_start', '')[:200]}")
    lines += ["", f"## Matches ({len(run['matches'])})", ""]
    if not run["matches"]:
        lines.append("No new matching posts.")
    for m in run["matches"]:
        lines += [f"### [{m['title']}]({m['url']})",
                  f"{m['section_label']} · {m['date']} · match: {m['strength']} ({', '.join(m['matched_words'][:6])})",
                  "", m["summary"] or "(no summary)", ""]
        if m["deadline_hints"]:
            lines.append("Deadline hints: " + " | ".join(m["deadline_hints"]))
            lines.append("")
    (RESULTS_DIR / "latest.md").write_text("\n".join(lines), encoding="utf-8")

    with (RESULTS_DIR / "history.jsonl").open("a", encoding="utf-8") as fh:
        fh.write(json.dumps({"run_at": run["run_at"], "status": run["status"],
                             "new_posts": sum(s["new_posts"] for s in run["sections"].values()),
                             "matches": len(run["matches"])}) + "\n")


# ------------------------------------------------------------------- main ---

def main() -> int:
    groups = load_keywords()
    STATE_DIR.mkdir(exist_ok=True)
    first_run = not SEEN_FILE.exists()
    seen = set(json.loads(SEEN_FILE.read_text())) if not first_run else set()
    lookback = date.today() - timedelta(days=FIRST_RUN_LOOKBACK_DAYS)

    session = requests.Session()
    session.headers.update({"User-Agent": USER_AGENT, "Accept-Language": "ro,en;q=0.8"})

    now = datetime.now(timezone.utc)
    run = {"run_at": now.isoformat(timespec="seconds"),
           "run_at_local": now.astimezone(HOME_TZ).strftime("%Y-%m-%d %H:%M (Chișinău)"),
           "first_run": first_run, "status": "ok", "sections": {}, "matches": []}

    for key, cfg in SECTIONS.items():
        sec = read_section(session, key, cfg, seen, first_run)
        new_posts = [p for p in sec["posts"]
                     if (p["date"] and p["date"] >= lookback) or not p["date"]] if first_run \
            else [p for p in sec["posts"] if p["id"] not in seen]
        for post in new_posts:
            if len(run["matches"]) >= MAX_MATCHES_REPORTED:
                break
            result = classify(post, groups)
            details = None
            if not result and CHECK_FULL_TEXT:
                # The list shows only a one-line summary; AI may be mentioned only inside the post.
                details = read_details(session, post)
                result = classify(post, groups, details["full_text"])
                if result:
                    result = ("AI (in full text)", result[1])
            if result:
                strength, words = result
                details = details or read_details(session, post)
                run["matches"].append({
                    "id": post["id"], "section": key, "section_label": cfg["label"],
                    "title": post["title"], "url": post["url"],
                    "date": post["date"].isoformat() if post["date"] else None,
                    "summary": post["summary"], "tags": post["tags"],
                    "strength": strength, "matched_words": sorted(set(words)),
                    "deadline_hints": details["deadline_hints"],
                    "details_text": details["text"], "details_error": details["error"],
                })
        seen.update(p["id"] for p in sec["posts"])
        run["sections"][key] = {k: v for k, v in sec.items() if k != "posts"} | {"new_posts": len(new_posts)}

    problems = [s for s in run["sections"].values() if s["error"] or s["stale"]]
    if len(problems) == len(SECTIONS):
        run["status"] = "failed: no section could be read properly"
    elif problems:
        run["status"] = "partial: " + ", ".join(s["label"] for s in problems) + " not read properly"

    SEEN_FILE.write_text(json.dumps(sorted(seen)), encoding="utf-8")
    write_outputs(run)
    print(f"{run['status']} — {len(run['matches'])} matches")
    return 0  # always succeed, so the results (including any problem) are saved for Claude to read


if __name__ == "__main__":
    sys.exit(main())
