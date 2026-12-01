"""SketchBrief - turn a messy brief into structured JSON, with a polite failure path.

POST /api/extract  {"text": "..."}  -> 200 {"ok": true, "data": {...}, "meta": {...}}
                                   -> 4xx/5xx {"ok": false, "error": {"code": ..., "message": ...}}
"""
import json
import os
import time
import urllib.error
import urllib.request

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles

MODEL = os.environ.get("SB_MODEL", "deepseek/deepseek-chat-v3.1")
TIMEOUT_S = float(os.environ.get("SB_TIMEOUT", "18"))
MAX_RETRIES = 2
MAX_CHARS = 6000
ROOT = os.path.dirname(os.path.abspath(__file__))

SCHEMA = {
    "title": "string  - one line, what this brief is about",
    "event_type": "one of: workshop | hackathon | meetup | campaign | internship | other",
    "owner": "string or null - the named person who owns delivery",
    "deadline_iso": "YYYY-MM-DD or null",
    "budget_inr": "number or null",
    "deliverables": ["short strings, 1-6 items"],
    "risks": ["short strings, at most 3"],
    "next_action": "one sentence, the smallest thing to do today",
    "confidence": "0.0-1.0, how sure you are given the text",
}

SYSTEM = """You extract structured briefs from messy text.
Return ONLY a JSON object matching this schema (all keys required, null where unknown):
""" + json.dumps(SCHEMA, indent=2) + """
Rules: never invent a deadline, owner, or budget that is not stated or clearly implied.
If a field is unknown use null (or an empty list). Keep strings short and plain. No prose outside the JSON."""

app = FastAPI(title="SketchBrief")
app.mount("/static", StaticFiles(directory=os.path.join(ROOT, "static")), name="static")


def polite(code: str, message: str, status: int, detail: str | None = None):
    body = {"ok": False, "error": {"code": code, "message": message}}
    if detail:
        body["error"]["detail"] = detail
    return JSONResponse(body, status_code=status)


def call_model(text: str) -> tuple[dict, dict]:
    """Call OpenRouter with retries on timeouts / 5xx. Raises the last urllib error."""
    started = time.time()
    last_err = None
    for attempt in range(1, MAX_RETRIES + 1):
        payload = {
            "model": MODEL,
            "temperature": 0.1,
            "response_format": {"type": "json_object"},
            "messages": [
                {"role": "system", "content": SYSTEM},
                {"role": "user", "content": text[:MAX_CHARS]},
            ],
        }
        req = urllib.request.Request(
            "https://openrouter.ai/api/v1/chat/completions",
            data=json.dumps(payload).encode(),
            headers={
                "Authorization": "Bearer " + os.environ["OPENROUTER_API_KEY"],
                "Content-Type": "application/json",
                "HTTP-Referer": "https://github.com/GamemakerY/sketchbrief",
                "X-Title": "SketchBrief",
            },
        )
        try:
            with urllib.request.urlopen(req, timeout=TIMEOUT_S) as r:
                raw = json.load(r)
            content = raw["choices"][0]["message"]["content"]
            data = json.loads(content)
            usage = raw.get("usage", {})
            return data, {
                "model": raw.get("model", MODEL),
                "attempts": attempt,
                "latency_ms": int((time.time() - started) * 1000),
                "tokens": usage.get("total_tokens"),
            }
        except (urllib.error.URLError, TimeoutError, OSError) as e:
            last_err = e
            reason = getattr(e, "reason", None)
            if isinstance(e, TimeoutError) or isinstance(reason, TimeoutError) or "timed out" in str(e):
                last_err = TimeoutError("model took too long")
            time.sleep(0.8 * attempt)
        except (json.JSONDecodeError, KeyError):
            raise ValueError("model returned something that was not valid JSON")
    raise last_err


@app.post("/api/extract")
async def extract(request: Request):
    try:
        body = await request.json()
    except Exception:
        return polite("bad_request", "I need a JSON body like {\"text\": \"...\"}.", 400)

    text = (body.get("text") or "").strip()
    if len(text) < 25:
        return polite("too_short", "Give me a few sentences to work with, then I can sketch it out.", 400)

    try:
        data, meta = call_model(text)
    except TimeoutError:
        return polite("model_timeout",
                      "The model took too long to answer. Nothing is lost, your text is still here. Try again, or shorten the brief a little.",
                      504)
    except ValueError as e:
        return polite("bad_model_output",
                      "The model sent back something I could not read as JSON. Usually a retry fixes it.",
                      502, str(e))
    except Exception as e:  # network, rate limit, provider down
        name = type(e).__name__
        msg = "The model service did not answer. This is on their end, not on yours, retry in a few seconds."
        return polite("upstream_unavailable", msg, 503, name)

    return {"ok": True, "data": data, "meta": meta}


@app.get("/healthz")
async def healthz():
    return {"ok": True, "model": MODEL, "timeout_s": TIMEOUT_S}


@app.get("/")
async def index():
    return FileResponse(os.path.join(ROOT, "static", "index.html"))


# Readable source, so the code is viewable even before the GitHub repo is public.
SOURCE_FILES = ["README.md", "app.py", "static/index.html", "requirements.txt"]


@app.get("/source", response_class=HTMLResponse)
async def source_index():
    links = "".join(
        f'<li><a href="/source/{name}">{name}</a></li>' for name in SOURCE_FILES
    )
    return f"""<!doctype html><html><head><meta charset="utf-8"><title>SketchBrief source</title>
<style>body{{font-family:ui-monospace,Menlo,monospace;background:#FAF6EF;color:#14110B;padding:32px;line-height:1.7}}
a{{color:#14110B}}h1{{font-family:ui-rounded,system-ui,sans-serif}}li{{margin:4px 0}}</style></head>
<body><h1>SketchBrief source</h1>
<p>Same files as the repo, served straight off the running app.</p>
<ul>{links}</ul></body></html>"""


@app.get("/source/{name:path}", response_class=PlainTextResponse)
async def source_file(name: str):
    if name not in SOURCE_FILES:
        raise HTTPException(status_code=404, detail="not a published source file")
    return PlainTextResponse(open(os.path.join(ROOT, name), encoding="utf-8").read())