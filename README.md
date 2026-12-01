# SketchBrief

**Live app:** https://g51zz-3001.aiccloud.online/
**Repo:** https://github.com/GamemakerY/sketchbrief
**Source mirror:** https://g51zz-3001.aiccloud.online/source (served by the running app)

Paste a messy brief (WhatsApp plan, email thread, half-baked idea). Get back a structured JSON brief a team can act on.

## What it does

`POST /api/extract` with `{"text": "..."}` returns:

```json
{"ok": true,
 "data": {"title": "...", "event_type": "workshop", "owner": "Riya",
          "deadline_iso": null, "budget_inr": 12000,
          "deliverables": ["..."], "risks": ["..."],
          "next_action": "...", "confidence": 0.9},
 "meta": {"model": "deepseek/deepseek-chat-v3.1", "attempts": 1,
          "latency_ms": 5948, "tokens": 480}}
```

Structured output is enforced with `response_format: {"type": "json_object"}` plus a schema in the system prompt. The model is told never to invent a deadline, owner or budget that is not in the text, so unknown fields come back `null` rather than plausible guesses.

## Failing politely

Every failure returns a JSON error with a code the UI turns into a human sentence, and the user's text is never lost:

| situation | code | status | what the user sees |
|---|---|---|---|
| model slower than 18 s (2 attempts) | `model_timeout` | 504 | "The model dozed off. Nothing is lost, hit Sketch it again." |
| provider 5xx / network dead | `upstream_unavailable` | 503 | "Not us, them. Retry in a few seconds." |
| model returns non-JSON | `bad_model_output` | 502 | "Rough sketch, unreadable. A retry usually fixes it." |
| input under 25 chars | `too_short` | 400 | "Give me a few sentences to work with." |

Retries are 2 attempts with 0.8 s/1.6 s backoff. Socket timeouts are mapped explicitly, because `urllib` wraps them in `URLError` and they would otherwise be reported as a generic upstream outage.

How it was tested, not just claimed:

```bash
SB_TIMEOUT=0.001 uvicorn app:app --port 3002   # force every model call to time out
curl -X POST localhost:3002/api/extract -H 'Content-Type: application/json' \
  -d '{"text":"a brief long enough to pass the length check"}'
# {"ok":false,"error":{"code":"model_timeout","message":"The model took too long ..."}}  # 504
```

## Three lines: what the AI wrote, what I fixed

- **AI wrote:** the first pass of the FastAPI handler, the OpenRouter call, and the cartoon UI (ink outlines, hard offset shadows, wobbly radii, squiggle underlines).
- **I fixed:** timeout classification. `urllib` raises socket timeouts as `URLError`, so a slow model was reported as "provider down"; mapping `e.reason` to `TimeoutError` gave the right code and the right sentence.
- **I fixed:** the retry loop and the error contract (`{ok, data, meta}` / `{ok, error}`) plus the UI states for all four failures, and the JSON highlighter that runs in one regex pass instead of per-token DOM nodes.

## Run it

```bash
python3 -m venv .venv && .venv/bin/pip install fastapi uvicorn
echo 'OPENROUTER_API_KEY=...' > .env
set -a && . ./.env && set +a
.venv/bin/python -m uvicorn app:app --host 0.0.0.0 --port 3001
```

Env: `OPENROUTER_API_KEY` (required), `SB_MODEL` (default `deepseek/deepseek-chat-v3.1`), `SB_TIMEOUT` (default 18 s).

## Layout

```
app.py             FastAPI, schema, retry + error mapping
static/index.html  cartoon UI, syntax highlighting, polite error cards
```

Built by Yusuf Amin.