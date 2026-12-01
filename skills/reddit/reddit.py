"""
On-demand Reddit reader for Claude Code.
Uses curl_cffi with browser impersonation to read public Reddit pages.

  python reddit.py search "query" [--sub NAME] [--sort relevance|hot|top|new|comments] [--time all|year|month|week|day|hour] [--limit N]
  python reddit.py read URL
  python reddit.py refresh
"""
import argparse
import ctypes
import ctypes.wintypes
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timezone
from html import unescape
from pathlib import Path

from curl_cffi import requests as cffi_requests

IMPERSONATE = "firefox147"
HEADERS = {
    "Accept": "application/json, text/plain;q=0.9, */*;q=0.8",
    "Accept-Language": "en-US,en;q=0.5",
    "Referer": "https://old.reddit.com/",
}
MAX_COMMENTS = 40
MAX_REPLY_DEPTH = 2
MAX_REPLIES = 3
COOKIE_ENC = Path(__file__).with_name("cookie.enc")
LOGIN_URL = "https://old.reddit.com/login"
LOGIN_WAIT = 75
FIREFOX_PROFILE_ROOTS = (
    r"%APPDATA%\Mozilla\Firefox\Profiles",
    r"%LOCALAPPDATA%\Packages\Mozilla.Firefox_n80bbvh6b1yt2\LocalCache\Roaming\Mozilla\Firefox\Profiles",
)
# Cookie hosts a browser would send to old.reddit.com.
COOKIE_HOSTS = (".reddit.com", "old.reddit.com", ".old.reddit.com")
_refresh_attempted = False

# --- DPAPI encrypt/decrypt (Windows only, tied to current user) ---

class _DATA_BLOB(ctypes.Structure):
    _fields_ = [("cbData", ctypes.wintypes.DWORD),
                ("pbData", ctypes.POINTER(ctypes.c_char))]

_crypt32 = ctypes.windll.crypt32
_kernel32 = ctypes.windll.kernel32


def _dpapi_encrypt(data: bytes) -> bytes:
    inp = _DATA_BLOB(len(data), ctypes.create_string_buffer(data, len(data)))
    out = _DATA_BLOB()
    if not _crypt32.CryptProtectData(ctypes.byref(inp), None, None, None, None, 0, ctypes.byref(out)):
        raise OSError("CryptProtectData failed")
    result = ctypes.string_at(out.pbData, out.cbData)
    _kernel32.LocalFree(out.pbData)
    return result


def _dpapi_decrypt(data: bytes) -> bytes:
    inp = _DATA_BLOB(len(data), ctypes.create_string_buffer(data, len(data)))
    out = _DATA_BLOB()
    if not _crypt32.CryptUnprotectData(ctypes.byref(inp), None, None, None, None, 0, ctypes.byref(out)):
        raise OSError("CryptUnprotectData failed")
    result = ctypes.string_at(out.pbData, out.cbData)
    _kernel32.LocalFree(out.pbData)
    return result


# --- Session refresh from Firefox ---
# Firefox only: Chrome/Edge lock cookies with app-bound encryption that outside tools can't decrypt.

def _stop_if_blocked(resp) -> None:
    # Reddit's bot defence. Refreshing the session or retrying only makes it worse, so stop and let the user decide.
    text = resp.text.lower() if "html" in resp.headers.get("content-type", "") else ""
    if resp.status_code == 429 or (resp.status_code == 403 and
                                   ("blocked by network security" in text or "captcha" in text)):
        sys.exit("Reddit is blocking these requests (rate limit, network-security block or CAPTCHA). "
                 "Stop using the reddit skill for now and tell the user; don't retry or work around it. "
                 "Blocks like this usually lift after a while.")


def _logged_in(cookie: str) -> bool:
    resp = cffi_requests.get("https://old.reddit.com/api/me.json", impersonate=IMPERSONATE,
                             headers={**HEADERS, "Cookie": cookie}, timeout=15)
    _stop_if_blocked(resp)
    try:
        return resp.status_code == 200 and "name" in resp.json().get("data", {})
    except ValueError:
        return False


def _firefox_cookie_db() -> Path:
    # Profile discovery adapted from yt-dlp (public domain).
    # shortcut: picks the most recently written profile; add a --profile flag if someone uses several at once.
    dbs = [db for root in FIREFOX_PROFILE_ROOTS for db in Path(os.path.expandvars(root)).glob("*/cookies.sqlite")]
    if not dbs:
        sys.exit("Couldn't find a Firefox profile. Install Firefox and log in to Reddit there.")

    def last_write(db: Path) -> float:
        return max(p.stat().st_mtime for p in (db, db.with_name(db.name + "-wal")) if p.exists())

    return max(dbs, key=last_write)


def _firefox_reddit_cookies() -> dict[str, str]:
    db = _firefox_cookie_db()
    with tempfile.TemporaryDirectory() as tmp:
        # Firefox locks the database and keeps recent writes (like a fresh login) in the -wal file, so copy both.
        for suffix in ("", "-wal"):
            src = db.with_name(db.name + suffix)
            if src.exists():
                shutil.copy(src, Path(tmp) / f"cookies.sqlite{suffix}")
        conn = sqlite3.connect(Path(tmp) / "cookies.sqlite")
        try:
            schema = conn.execute("PRAGMA user_version").fetchone()[0]
            rows = conn.execute(
                "SELECT name, value, expiry FROM moz_cookies WHERE host IN (?, ?, ?) "
                "AND NOT INSTR(originAttributes, 'userContextId=')", COOKIE_HOSTS).fetchall()
        finally:
            conn.close()
    # Firefox 142+ (schema 16) stores expiry in milliseconds.
    scale = 1000 if schema >= 16 else 1
    now = time.time()
    return {name: value for name, value, expiry in rows if not expiry or expiry / scale > now}


def _firefox_session() -> str | None:
    """Cookie header for Firefox's Reddit session, or None if it isn't logged in."""
    try:
        cookies = _firefox_reddit_cookies()
    except sqlite3.DatabaseError:
        return None  # copied while Firefox was mid-write; the next poll retries
    if "reddit_session" not in cookies:
        return None
    cookie = "; ".join(f"{name}={value}" for name, value in cookies.items())
    return cookie if _logged_in(cookie) else None


def refresh() -> str:
    cookie = _firefox_session()
    if not cookie:
        # "start firefox" resolves through App Paths, so this opens Firefox even if it isn't the default browser.
        subprocess.Popen(["cmd", "/c", "start", "", "firefox", LOGIN_URL])
        print(f"Not logged in to Reddit in Firefox. Opened the login page; waiting up to {LOGIN_WAIT}s...",
              file=sys.stderr)
        deadline = time.time() + LOGIN_WAIT
        while not cookie and time.time() < deadline:
            time.sleep(5)
            cookie = _firefox_session()
        if not cookie:
            sys.exit("No logged-in Reddit session in Firefox. Log in there, then run: python reddit.py refresh")

    COOKIE_ENC.write_bytes(_dpapi_encrypt(cookie.encode("utf-8")))
    return "OK: Reddit session from Firefox saved (DPAPI-encrypted)"


# --- HTTP ---

def _headers() -> dict:
    if not COOKIE_ENC.exists():
        print(refresh(), file=sys.stderr)
    try:
        cookie = _dpapi_decrypt(COOKIE_ENC.read_bytes()).decode("utf-8")
    except OSError:
        sys.exit("Cannot decrypt cookie.enc (saved by another Windows user?). Run: python reddit.py refresh")
    return {**HEADERS, "Cookie": cookie}


def _session_rejected(resp) -> bool:
    # A missing session redirects to /login; an invalid or expired one gets 401/403.
    return "/login" in resp.url or resp.status_code in (401, 403)


def _fetch(url: str, html: bool, **kwargs):
    headers = _headers()
    if html:
        # A page load: the impersonated browser's own Accept and Sec-Fetch headers, not the JSON ones.
        headers = {"Cookie": headers["Cookie"]}
    resp = cffi_requests.get(url, impersonate=IMPERSONATE, headers=headers, timeout=15, **kwargs)
    _stop_if_blocked(resp)
    return resp


def _get(url: str, html: bool = False, **kwargs):
    global _refresh_attempted
    resp = _fetch(url, html, **kwargs)
    if _session_rejected(resp) and not _refresh_attempted:
        _refresh_attempted = True
        print("Reddit rejected the saved session, refreshing from Firefox...", file=sys.stderr)
        print(refresh(), file=sys.stderr)
        resp = _fetch(url, html, **kwargs)
    if _session_rejected(resp):
        sys.exit(f"Reddit still rejects the session after refresh (HTTP {resp.status_code}). "
                 f"Log in to Reddit in Firefox and retry.")
    if resp.status_code != 200:
        sys.exit(f"Reddit returned HTTP {resp.status_code} for {resp.url}")
    return resp.text if html else resp.json()


def _clean(text: str | None) -> str:
    if not text:
        return ""
    # Reddit sometimes double-escapes entities (a literal "&amp;#x200B;" in snippets).
    text = unescape(unescape(text)).replace("​", "")
    if "mass deleted and anonymized with Redact" in text or text.strip() in ("[deleted]", "[removed]"):
        return "[deleted]"
    text = re.sub(r"!\[gif\]\([^)]*\)", "", text)
    text = re.sub(r"!\[img\]\([^)]*\)", "[image]", text)
    text = re.sub(r"\[[^\]]*\]\(https?://(?:preview|i)\.redd\.it/[^)]*\)", "[image]", text)
    text = re.sub(r"https?://(?:preview|i)\.redd\.it/[^\s)]+", "[image]", text)
    return text.strip()


def _date(ts: float) -> str:
    return datetime.fromtimestamp(ts, timezone.utc).strftime("%Y-%m-%d")


# --- Commands ---

def _first(pattern: str, text: str, default: str = "") -> str:
    m = re.search(pattern, text, re.S)
    return m.group(1) if m else default


def parse_search(page: str) -> list[dict]:
    """Post results from old.reddit's HTML search page (subreddit results and the sidebar are left out)."""
    results = []
    for block in page.split('<div class=" search-result search-result-link')[1:]:
        body = _first(r'class="search-result-body">(.*?)</div>', block)
        results.append({
            "title": _clean(re.sub(r"<[^>]+>", "", _first(r'class="search-title[^"]*"\s*>(.*?)</a>', block))),
            "permalink": unescape(_first(r'<a href="([^"]+)" class="search-title', block)),
            "subreddit": _first(r'class="search-subreddit-link[^"]*"\s*>r/([^<]+)</a>', block),
            "score": _first(r'class="search-score">(-?[\d,]+)', block, "0"),
            "comments": _first(r'class="search-comments[^"]*"\s*>([\d,]+)', block, "0"),
            "date": _first(r'<time[^>]+datetime="(\d{4}-\d\d-\d\d)', block),
            "snippet": re.sub(r"\s+", " ", _clean(re.sub(r"<[^>]+>", " ", body)))[:300],
            "link": unescape(_first(r'<a href="([^"]+)" class="search-link', block)),
        })
    return results


def parse_comment_search(page: str) -> list[dict]:
    """Comment results from www.reddit.com's search page with type=comments."""
    results = []
    for block in page.split('data-testid="search-sdui-comment-unit"')[1:]:
        ctx = json.loads(unescape(_first(r'data-faceplate-tracking-context="([^"]+)"', block, "{}")))
        # The unit shows the thread first (its date, title), then the comment: read comment fields from there on.
        comment = block[block.find('data-testid="search-comment-content"'):]
        body = _first(r'-post-rtjson-content"[^>]*>(.*?)</div>', comment)
        results.append({
            "thread": _clean(ctx.get("post", {}).get("title")),
            "subreddit": ctx.get("subreddit", {}).get("name", ""),
            "thread_comments": _first(r'number="(\d+)"[^>]*></faceplate-number> comments?', block, "0"),
            # The hover card's label, not the profile link: some authors' links are href="#".
            "author": _first(r'data-id="user-hover-card" label="([^"]+) details"', comment, "[deleted]"),
            "score": _first(r'number="(-?\d+)"[^>]*></faceplate-number> votes?', comment, "0"),
            "date": _first(r'<faceplate-timeago[^>]+ts="(\d{4}-\d\d-\d\d)', comment),
            "permalink": "https://old.reddit.com" + _first(r'href="(/r/[^"]+/comments/[^"]+)"', comment),
            "body": re.sub(r"\s+", " ", _clean(re.sub(r"<[^>]+>", " ", body)))[:300],
        })
    return results


def search(query: str, sub: str, sort: str, time_filter: str, limit: int) -> str:
    limit = max(1, min(25, limit))
    # No "limit" param: the page then lists fewer posts than asked (2 of 3), so take its default 25 and cut.
    params = {"q": query, "sort": sort, "t": time_filter}
    # search.json answers "blocked by network security" even to a logged-in session, from any IP, while the
    # HTML search page works (2026-12-01), so search reads the page. Threads still come from .json.
    if sub:
        url = f"https://old.reddit.com/r/{sub}/search"
        params["restrict_sr"] = "on"
    else:
        url = "https://old.reddit.com/search"
    posts = parse_search(_get(url, html=True, params=params))[:limit]

    # old.reddit searches posts only (title and body); comments are searched on www.reddit.com.
    cparams = {"q": query, "type": "comments", "sort": sort if sort in ("top", "new") else "relevance",
               "t": time_filter}
    curl = f"https://www.reddit.com/r/{sub}/search/" if sub else "https://www.reddit.com/search/"
    comments = parse_comment_search(_get(curl, html=True, params=cparams))[:limit]

    if not posts and not comments:
        return "No results."
    out = [f"## Posts ({len(posts)})", ""]
    for i, d in enumerate(posts, 1):
        out.append(f"{i}. {d['title']}")
        out.append(f"   r/{d['subreddit']} | {d['score']} pts | {d['comments']} comments | {d['date']}")
        out.append(f"   {d['permalink']}")
        if d["snippet"]:
            out.append(f"   {d['snippet']}")
        elif d["link"]:
            out.append(f"   link: {d['link']}")
        out.append("")
    out += [f"## Comments ({len(comments)})", ""]
    for i, d in enumerate(comments, 1):
        out.append(f"c{i}. in \"{d['thread']}\" ({d['thread_comments']} comments)")
        out.append(f"   r/{d['subreddit']} | u/{d['author']} | {d['score']} pts | {d['date']}")
        out.append(f"   {d['permalink']}")
        out.append(f"   {d['body']}")
        out.append("")
    return "\n".join(out)


def _flatten(node: dict, depth: int = 0) -> list[dict]:
    if node.get("kind") != "t1":
        return []
    d = node["data"]
    body = _clean(d.get("body"))
    out = []
    if body not in ("", "[deleted]"):
        out.append({"author": d.get("author", "[deleted]"), "score": d.get("score", 0),
                    "depth": depth, "body": body})
    replies = d.get("replies")
    # Cap reply chains so one long argument doesn't use up the comment budget meant for distinct opinions.
    if isinstance(replies, dict) and depth < MAX_REPLY_DEPTH:
        kids = [c for c in replies.get("data", {}).get("children", []) if c.get("kind") == "t1"]
        for child in kids[:MAX_REPLIES]:
            out.extend(_flatten(child, depth + 1))
    return out


def to_json_url(url: str) -> str:
    url = re.sub(r"^https?://(www\.|new\.|old\.)?reddit\.com", "https://old.reddit.com", url.strip())
    url = url.split("?")[0].rstrip("/")
    if not url.endswith(".json"):
        url += ".json"
    return url


def read(url: str) -> str:
    data = _get(to_json_url(url), params={"sort": "top", "limit": "200"})
    p = data[0]["data"]["children"][0]["data"]
    comments = []
    for child in data[1]["data"]["children"]:
        comments.extend(_flatten(child))
    comments = comments[:MAX_COMMENTS]

    out = [f"# {_clean(p.get('title'))}",
           f"r/{p.get('subreddit', '')} | u/{p.get('author', '[deleted]')} | {p.get('score', 0)} pts | "
           f"{p.get('num_comments', 0)} comments | {_date(p.get('created_utc', 0))}", ""]
    selftext = _clean(p.get("selftext"))
    if selftext:
        out += [selftext, ""]
    elif not p.get("is_self"):
        out += [f"link: {p.get('url', '')}", ""]
    out += ["---", f"## Top comments ({len(comments)})", ""]
    for c in comments:
        pad = "  " * c["depth"]
        out.append(f"{pad}u/{c['author']} ({c['score']} pts)")
        out.append(pad + "  " + c["body"].replace("\n", "\n" + pad + "  "))
        out.append("")
    return "\n".join(out)


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description="Search and read public Reddit threads.")
    sp = ap.add_subparsers(dest="cmd", required=True)

    s = sp.add_parser("search")
    s.add_argument("query")
    s.add_argument("--sub", default="")
    s.add_argument("--sort", default="relevance", choices=["relevance", "hot", "top", "new", "comments"])
    s.add_argument("--time", default="all", choices=["all", "year", "month", "week", "day", "hour"])
    s.add_argument("--limit", type=int, default=10)

    r = sp.add_parser("read")
    r.add_argument("url")

    sp.add_parser("refresh")

    a = ap.parse_args()
    if a.cmd == "search":
        print(search(a.query, a.sub, a.sort, a.time, a.limit))
    elif a.cmd == "read":
        print(read(a.url))
    else:
        print(refresh())


if __name__ == "__main__":
    main()
