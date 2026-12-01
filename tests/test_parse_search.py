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

# Trimmed from www.reddit.com/r/<sub>/search/?type=comments: thread date and votes come before and after the
# comment's own, and an author whose profile link is href="#" is named only by the hover card.
COMMENTS = """
<div class="flex" data-testid="search-sdui-comment-unit">
<search-telemetry-tracker data-faceplate-tracking-context="{&quot;comment&quot;:{&quot;id&quot;:&quot;t1_ccc&quot;},&quot;post&quot;:{&quot;id&quot;:&quot;t3_aaa&quot;,&quot;title&quot;:&quot;Altar &amp;amp; potion bug&quot;},&quot;subreddit&quot;:{&quot;name&quot;:&quot;Aion2&quot;}}">
<a href="/r/Aion2/comments/aaa/altar_bug/">x</a></search-telemetry-tracker>
<faceplate-timeago ts="2026-10-10T08:00:00.000000+0000" short></faceplate-timeago>
<div data-testid="search-comment-content" class="p-md">
<faceplate-hovercard data-id="user-hover-card" label="Some_User details" mouse-only><a href="#">Some_User</a></faceplate-hovercard>
<faceplate-timeago ts="2026-10-12T09:00:00.000000+0000" short></faceplate-timeago>
<a href="/r/Aion2/comments/aaa/altar_bug/ccc/"></a>
<div id="search-comment-t1_ccc-post-rtjson-content" class="i18n"><p>Do another side
quest and the &quot;F&quot; prompt shows.</p></div>
<span><faceplate-number number="-2" pretty></faceplate-number> votes</span>
</div>
<a href="/r/Aion2/comments/aaa/altar_bug/">Go To Thread</a>
<div data-testid="search-counter-row"><span><faceplate-number number="3" pretty></faceplate-number> votes</span>
<span><faceplate-number number="6" pretty></faceplate-number> comments</span></div>
</div>
"""
got = reddit.parse_comment_search(COMMENTS)
assert got == [
    {"thread": "Altar & potion bug", "subreddit": "Aion2", "thread_comments": "6", "author": "Some_User",
     "score": "-2", "date": "2026-10-12", "permalink": "https://old.reddit.com/r/Aion2/comments/aaa/altar_bug/ccc/",
     "body": 'Do another side quest and the "F" prompt shows.'},
], got
print("ok")
