"""Run: python tests/test_parse_search.py"""
import importlib.util
from pathlib import Path

spec = importlib.util.spec_from_file_location("reddit", Path(__file__).parents[1] / "skills" / "reddit" / "reddit.py")
reddit = importlib.util.module_from_spec(spec)
spec.loader.exec_module(reddit)

# Trimmed from old.reddit.com/r/<sub>/search; a subreddit result and the page footer must not become posts.
PAGE = """
<div class=" search-result search-result-subreddit"><a href="https://old.reddit.com/r/Proxmox/" class="search-title">r/Proxmox</a></div>
<div class=" search-result search-result-link has-linkflair " data-fullname="t3_aaa"><div><header class="search-result-header">
<a href="https://old.reddit.com/r/Proxmox/comments/aaa/fan_q_amp_a/" class="search-title may-blank" >Fan Q&amp;A</a></header>
<div class="search-result-meta"><span class="search-score">1 point</span>&#32;<a href="https://old.reddit.com/r/Proxmox/comments/aaa/fan_q_amp_a/" class="search-comments may-blank" >1,204 comments</a>&#32;
<span class="search-time">submitted&#32;<time title="x" datetime="2026-07-20T06:36:24+00:00">4 months ago</time></span>&#32;
<span>to&#32;<a href="https://old.reddit.com/r/Proxmox/" class="search-subreddit-link may-blank" >r/Proxmox</a></span></div>
<div class="search-expando collapsed"><div class="search-result-body"><div class="md"><p>It&#39;s   hot.</p>
<p><a href="https://preview.redd.it/x.png?width=1&amp;s=2">https://preview.redd.it/x.png?width=1&amp;s=2</a></p></div></div></div></div></div>
<div class=" search-result search-result-link " data-fullname="t3_bbb"><div><header class="search-result-header">
<a href="https://old.reddit.com/r/homelab/comments/bbb/rack/" class="search-title may-blank" >Rack</a>
<a href="https://example.com/a?b=1&amp;c=2" class="search-link may-blank" >example.com</a></header>
<div class="search-result-meta"><span class="search-score">-3 points</span>&#32;<a href="x" class="search-comments may-blank" >no comments</a>
<time datetime="2022-03-25T00:00:00+00:00">ago</time><a href="https://old.reddit.com/r/homelab/" class="search-subreddit-link may-blank" >r/homelab</a></div></div></div>
<footer><div class="md">footer text</div></footer>
"""

got = reddit.parse_search(PAGE)
assert got == [
    {"title": "Fan Q&A", "permalink": "https://old.reddit.com/r/Proxmox/comments/aaa/fan_q_amp_a/",
     "subreddit": "Proxmox", "score": "1", "comments": "1,204", "date": "2026-07-20",
     "snippet": "It's hot. [image]", "link": ""},
    {"title": "Rack", "permalink": "https://old.reddit.com/r/homelab/comments/bbb/rack/",
     "subreddit": "homelab", "score": "-3", "comments": "0", "date": "2022-03-25",
     "snippet": "", "link": "https://example.com/a?b=1&c=2"},
], got

# A thread's .json: the sticky bot comment, a deleted comment and a "more" stub are left out, and n caps the rest.
THREAD = [{}, {"data": {"children": [
    {"kind": "t1", "data": {"author": "AutoModerator", "score": 1, "stickied": True, "body": "Read the rules"}},
    {"kind": "t1", "data": {"author": "a", "score": 5, "body": "Do another side\nquest &amp; press F."}},
    {"kind": "t1", "data": {"author": "[deleted]", "score": 2, "body": "[removed]"}},
    {"kind": "t1", "data": {"author": "b", "score": -1, "body": "x" * 400}},
    {"kind": "t1", "data": {"author": "c", "score": 0, "body": "third"}},
    {"kind": "more", "data": {"count": 9}},
]}}]
got = reddit.top_comments(THREAD, 2)
assert got == [{"author": "a", "score": 5, "body": "Do another side quest & press F."},
               {"author": "b", "score": -1, "body": "x" * 300}], got
print("ok")
