"""Fake OpenAI-compatible server for the real genvm LLM module. Behaviour per request from /tmp/gmcfg/llm_mode.txt."""
import json, re, sys
from aiohttp import web

import os
MODE_FILE = os.path.join(os.environ.get("GVM_CFG", "/tmp/gmcfg"), "llm_mode.txt")
def mode():
    try: return open(MODE_FILE).read().strip() or "pass"
    except Exception: return "pass"

def block(prompt, start, end):
    i = prompt.index(start) + len(start); j = prompt.index(end, i)
    return prompt[i:j].strip()

def findings(prompt, m):
    crit = json.loads(block(prompt, "CRITERIA (trusted, fixed):\n", "\nSEGMENTS"))
    out = []
    for n, c in enumerate(crit):
        els = [e["id"] for e in c["elements"]]
        ev = ["S002"] if m == "pass_alt" else ["S001"]
        f = {"criterion_id": c["id"], "status": "PASS", "reason": "SATISFIED", "detected": els, "missing": [], "evidence": ev}
        if m == "fail_first" and n == 0:
            f.update(status="FAIL", reason="NOT_SATISFIED", evidence=[])
            f["detected"], f["missing"] = [], els
        out.append(f)
    return {"findings": out}

async def chat(request):
    body = await request.json()
    def text_of(msg):
        c = msg.get("content")
        if isinstance(c, list):
            return "".join(part.get("text", "") for part in c if isinstance(part, dict))
        return str(c)
    text = "\n".join(text_of(m) for m in body.get("messages", []))
    m = mode()
    sys.stderr.write(f"[fake-llm] mode={m} prompt={text[:40]!r}\n"); sys.stderr.flush()
    if m == "error500":
        return web.Response(status=500, text="boom")
    if m == "rate429":
        return web.Response(status=429, text="slow down")
    if m == "slow":
        import asyncio; await asyncio.sleep(40)
    if "PROOFMARKET-EVALUATION" in text:
        content = "" if m == "empty" else "this is not json at all" if m == "malformed" else "```json\n" + json.dumps(findings(text, m)) + "\n```"
    elif "PROOFMARKET-CITATION-CHECK" in text:
        claims = json.loads(block(text, "CLAIMS (structured, controlled vocabulary):\n", "\nCITED SEGMENTS"))
        checks = [{"criterion_id": c["criterion_id"], "segment_id": c["segment_id"], "supports": not (m == "cite_false" and k == 0)} for k, c in enumerate(claims)]
        content = json.dumps({"checks": checks})
    else:
        content = "ok"
    return web.json_response({"id": "x", "object": "chat.completion", "created": 0, "model": "gpt-4o",
        "choices": [{"index": 0, "message": {"role": "assistant", "content": content}, "finish_reason": "stop"}],
        "usage": {"prompt_tokens": 10, "completion_tokens": 10, "total_tokens": 20}})

app = web.Application()
app.router.add_post("/{tail:.*}", chat)
web.run_app(app, host="127.0.0.1", port=8099, print=None)
