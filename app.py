import html, json, os, subprocess, time, urllib.error, urllib.parse, urllib.request, webbrowser
from concurrent.futures import ThreadPoolExecutor, wait
from datetime import datetime, timedelta, timezone
import xml.etree.ElementTree as ET
from email.utils import parsedate_to_datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from groq import Groq

UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/131.0 Safari/537.36"


def download(url):
    try:
        req = urllib.request.Request(url, headers={"User-Agent": UA})
        return urllib.request.urlopen(req, timeout=4).read()
    except Exception as e:
        print("Python se connection toota, Windows curl se try:", e)
        return subprocess.run(["curl", "-sSLf", "--max-time", "4", "-A", UA, url],
                              capture_output=True, check=True).stdout


# ---------- TOOL: kai free sources se news, aur har direct link ki jaanch ----------
BING = "https://www.bing.com/news/search?format=rss&setmkt={}&q={}"
GDELT = ("https://api.gdeltproject.org/api/v2/doc/doc?mode=artlist&format=json&maxrecords=75"
         "&sort=datedesc&timespan=1month&query={}")


def item(title, link, date, source=""):
    return {"title": title, "link": link, "date": date,
            "source": source or urllib.parse.urlparse(link).netloc.replace("www.", "")}


def rss(url):
    news = []
    for x in ET.fromstring(download(url)).findall(".//item"):
        link = x.findtext("link") or ""
        link = urllib.parse.parse_qs(urllib.parse.urlparse(link).query).get("url", [link])[0]
        date, title = x.findtext("pubDate"), x.findtext("title")
        if link.startswith("http") and date and title:
            news.append(item(title, link, parsedate_to_datetime(date), x.findtext("source")))
    return news


def gdelt(query):
    words = f'"{query}"' if " " in query else query
    data = json.loads(download(GDELT.format(urllib.parse.quote(words + " sourcelang:english"))))
    return [item(a["title"], a["url"], datetime.strptime(a["seendate"], "%Y%m%dT%H%M%SZ").replace(tzinfo=timezone.utc))
            for a in data.get("articles", []) if a.get("title") and a.get("url", "").startswith("http")]


def safe(job):
    try:
        return job[0](job[1])
    except Exception as e:
        print("Source nahi chala:", job[1][:40], e)
        return []


def opens(news):
    # sirf wo link dikhana jo waqai jawab de
    try:
        req = urllib.request.Request(news["link"], headers={"User-Agent": UA})
        urllib.request.urlopen(req, timeout=3).close()
        return True
    except urllib.error.HTTPError as e:
        return e.code not in (404, 410) and e.code < 500
    except Exception:
        return False


CACHE = {}   # wohi topic dobara: foran


def search_news(query):
    saved = CACHE.get(query.lower())
    if saved and time.time() - saved[0] < 300:
        return saved[1]
    q = urllib.parse.quote(query)
    jobs = [(rss, BING.format(m, q)) for m in ("en-US", "en-GB", "en-IN", "en-AU", "en-CA", "en-SG")]
    jobs += [(rss, BING.format("en-US", q + "%20latest")), (gdelt, query)]
    pool = ThreadPoolExecutor(60)
    futures = [pool.submit(safe, job) for job in jobs]
    done, _ = wait(futures, timeout=5)   # slow source ka intezar nahi
    found = {}
    for job, future in zip(jobs, futures):
        if future in done:
            for n in future.result():
                found.setdefault(n["title"].lower(), n)
    pool.shutdown(wait=False)
    now = datetime.now(timezone.utc)
    news = sorted((n for n in found.values() if now - n["date"] <= timedelta(days=31)),
                  key=lambda n: n["date"], reverse=True)
    recent = [n for n in news if now - n["date"] <= timedelta(days=3)][:60]
    news = recent + [n for n in news if now - n["date"] > timedelta(days=3)][:100 - len(recent)]
    checker = ThreadPoolExecutor(40)
    checks = [checker.submit(opens, n) for n in news]
    ok, _ = wait(checks, timeout=5)
    news = [n for n, c in zip(news, checks) if c in ok and c.result()]
    checker.shutdown(wait=False, cancel_futures=True)
    if news:
        CACHE[query.lower()] = (time.time(), news)
    return news


# ---------- NEWS AGENT: topic samajhta hai -> tool chalata hai -> nateeja na mile to dobara ----------
TOOLS = [{"type": "function", "function": {"name": "search_news", "description": "Search latest news",
          "parameters": {"type": "object", "properties": {"query": {"type": "string"}}, "required": ["query"]}}}]


def news_agent(topic):
    messages = [{"role": "system", "content": "You are a news agent. Call search_news with a short English query "
                 "for the user's topic. Translate Urdu or Roman Urdu and fix spelling. If there are no results, "
                 "try a simpler query."},
                {"role": "user", "content": topic}]
    try:
        client = Groq()
        for step in range(2):
            msg = client.chat.completions.create(model="openai/gpt-oss-120b", messages=messages,
                                                 tools=TOOLS, tool_choice="required").choices[0].message
            call = msg.tool_calls[0]
            news = search_news(json.loads(call.function.arguments)["query"])
            if news:
                return news
            messages.append({"role": "assistant", "tool_calls": [call.model_dump()]})
            messages.append({"role": "tool", "tool_call_id": call.id, "content": "No results"})
    except Exception as e:
        print("AI abhi available nahi, seedha search:", e)
    return search_news(topic)


PAGE = """<!doctype html><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>My News Agent</title>
<link href="https://fonts.googleapis.com/css2?family=Baloo+2:wght@500;800&display=swap" rel="stylesheet">
<style>
body{margin:0;min-height:100vh;font-family:'Baloo 2',Segoe UI,sans-serif;color:#1d1645;
 background:linear-gradient(-45deg,#3a1c9e,#b5179e,#ff6b6b,#0096c7);background-size:400% 400%;animation:sky 14s ease infinite}
@keyframes sky{0%,100%{background-position:0 50%}50%{background-position:100% 50%}}
.float{position:fixed;bottom:-80px;font-size:44px;opacity:.55;animation:up 16s linear infinite;pointer-events:none}
@keyframes up{to{transform:translateY(-120vh) rotate(360deg)}}
main{position:relative;max-width:720px;margin:auto;padding:40px 16px}
h1{text-align:center;font-size:clamp(38px,8vw,64px);color:#fff;margin:0 0 24px;text-shadow:0 5px 0 #0004}
h1 span{display:inline-block;animation:hop 2.4s ease-in-out infinite;animation-delay:calc(var(--i)*.09s)}
h1 span:hover{color:#ffe45e;transform:scale(1.3)}
@keyframes hop{0%,60%,100%{translate:0 0}30%{translate:0 -12px}}
form{display:flex;gap:8px;background:#fff;padding:8px;border-radius:50px;box-shadow:0 12px 30px #0004}
input{flex:1;min-width:0;border:0;outline:0;font:500 19px 'Baloo 2',sans-serif;padding:8px 18px;background:none}
button{border:0;border-radius:40px;padding:10px 28px;font:800 19px 'Baloo 2',sans-serif;color:#1d1645;background:#ffe45e;cursor:pointer}
button:hover,button:focus-visible{scale:1.06}
.card{display:block;background:#fffffff2;margin-top:16px;padding:18px 22px;border-radius:18px;border-left:10px solid #ff6b6b;
 text-decoration:none;color:inherit;transition:.2s}
.card:nth-of-type(3n+2){border-color:#0096c7}.card:nth-of-type(3n){border-color:#b5179e}
.card:hover,.card:focus-visible{translate:0 -4px;box-shadow:0 14px 28px #0005}
.card h3{margin:0 0 6px;font-size:21px;line-height:1.3}.card small{color:#6b6585;font-size:15px}
#load{display:none;justify-content:center;gap:12px;margin-top:30px}
#load i{width:18px;height:18px;border-radius:50%;background:#fff;animation:hop .9s infinite}
#load i:nth-child(2){animation-delay:.15s}#load i:nth-child(3){animation-delay:.3s}
input:-webkit-autofill{-webkit-box-shadow:0 0 0 50px #fff inset}
.chips{display:flex;flex-wrap:wrap;gap:8px;justify-content:center;margin-top:14px}
.chips a{color:#fff;border:2px solid #fff9;border-radius:30px;padding:4px 16px;text-decoration:none}
.chips a:hover{background:#fff;color:#1d1645}
.card a.t{color:inherit;text-decoration:none}.card a.t:hover{text-decoration:underline}
.ver{text-align:center;color:#fff;margin-top:24px}
@media (prefers-reduced-motion:reduce){*{animation:none!important}}
</style>
<div aria-hidden="true">
<span class="float" style="left:5%">📰</span><span class="float" style="left:18%;animation-delay:-9s">💡</span>
<span class="float" style="left:82%;animation-delay:-4s">🌍</span><span class="float" style="left:93%;animation-delay:-12s">🚀</span>
</div>
<main><h1 aria-label="My News Agent">__TITLE__</h1>
<form onsubmit="load.style.display='flex';results.style.display='none'">
<input name="topic" dir="auto" autocomplete="off" spellcheck="false" aria-label="Topic" placeholder="Topic likhein, jaise AI" value="__TOPIC__" required><button>Search</button></form>
<div class="chips">__CHIPS__</div>
<div id="load"><i></i><i></i><i></i></div>
<div id="results">__RESULTS__</div></main>
<script>
// Back button dabane par loading dots na atkein
onpageshow = () => { load.style.display = 'none'; results.style.display = ''; };
</script>"""

CHIPS = "".join(f'<a href="/?topic={urllib.parse.quote(t)}">{t}</a>'
                for t in ["AI", "Pakistan", "Technology", "Cricket", "Business"])

TITLE = "".join(f'<span style="--i:{i}">{"&nbsp;" if c == " " else c}</span>'
                for i, c in enumerate("My News Agent"))


class Handler(BaseHTTPRequestHandler):
    def do_HEAD(self):
        self.send_response(200)
        self.end_headers()

    def do_GET(self):
        url = urllib.parse.urlparse(self.path)
        if url.path != "/":
            return self.send_error(404)
        topic = urllib.parse.parse_qs(url.query).get("topic", [""])[0].strip()[:100]
        results = ""
        if topic:
            e = html.escape
            for n in news_agent(topic):
                results += (f'<div class="card"><small>{e(n["source"])}</small><h3 dir="auto"><a class="t" href="{e(n["link"])}" target="_blank">{e(n["title"])}</a></h3>'
                            f'<small>{n["date"]:%d %b %Y}</small></div>')
            results = results or '<div class="card">Abhi news nahi mil saki. Internet check karke dobara Search dabayein.</div>'
        body = (PAGE.replace("__TITLE__", TITLE).replace("__TOPIC__", html.escape(topic))
                .replace("__RESULTS__", results).replace("__CHIPS__", CHIPS)).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.end_headers()
        self.wfile.write(body)


if __name__ == "__main__":
    online = os.environ.get("PORT")   # hosting yeh number deti hai
    if not os.environ.get("GROQ_API_KEY"):
        print("GROQ_API_KEY set karein (README dekhein)")
    server = ThreadingHTTPServer(("0.0.0.0" if online else "127.0.0.1", int(online or 0)), Handler)
    print("News Agent chal raha hai, port", server.server_port, flush=True)
    if not online:
        webbrowser.open(f"http://127.0.0.1:{server.server_port}")
    server.serve_forever()
