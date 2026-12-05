import httpx

HIRED = {
    "version": "https://jsonfeed.org/version/1.1",
    "items": [
        {"id": "c1", "url": "https://news.ycombinator.com/item?id=1", "author": {"name": "ana"},
         "content_html": "<p>Location: Newark, NJ<p>Remote: yes<p>Recent grad (class of 2026), looking for my first full-time role in data."
                         "<p>Email: ana.k [at] gmail [dot] com"},
        {"id": "c2", "url": "https://news.ycombinator.com/item?id=2", "author": {"name": "bo"},
         "content_html": "<p>Location: Berlin, Germany<p>Junior developer<p>Email: bo@web.de"},
        {"id": "c3", "url": "https://news.ycombinator.com/item?id=3", "author": {"name": "cy"},
         "content_html": "<p>Location: Austin, TX<p>Senior engineer, 12 years<p>Email: cy@x.io"},
        {"id": "c4", "url": "https://news.ycombinator.com/item?id=4", "author": {"name": "di"},
         "content_html": "<p>Location: Seattle, WA<p>Entry-level, bootcamp grad<p>Email: in profile"},
        {"id": "c5", "url": "https://news.ycombinator.com/item?id=5", "author": {"name": "ed"},
         "content_html": "<p>Location: Chicago, IL<p>New grad SWE<p>Email: ed@known.com"},
    ],
}
RSS = """<?xml version="1.0"?><rss version="2.0"><channel><title>t</title>
<item><title>No callbacks after 300 applications as a new grad</title><link>https://reddit.com/r/x/1</link>
<description>&lt;p&gt;Entry-level, class of 2026, ghosted everywhere. What am I doing wrong?&lt;/p&gt;</description>
<guid>r1</guid><author>u1</author></item>
<item><title>Best mechanical keyboard?</title><link>https://reddit.com/r/x/2</link><description>switches</description><guid>r2</guid></item>
</channel></rss>"""


def http(routes: dict[str, str]) -> httpx.Client:
    def handler(request: httpx.Request) -> httpx.Response:
        for prefix, body in routes.items():
            if str(request.url).startswith(prefix):
                return httpx.Response(200, text=body)
        return httpx.Response(404)
    return httpx.Client(transport=httpx.MockTransport(handler))
