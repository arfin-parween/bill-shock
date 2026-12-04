"""Support-bot API after bill-shock: same features, every cost path has a ceiling."""
import json
import secrets
import time
from collections import defaultdict

from anthropic import Anthropic
from fastapi import Depends, FastAPI, HTTPException
from twilio.rest import Client as Twilio

from auth import require_api_key  # existing customer API-key check

app = FastAPI()
claude = Anthropic()
sms = Twilio()

SYSTEM_PROMPT = open("support_policies.md").read()  # ~8,000 tokens of policies

# USD per million tokens (claude.com/pricing, Oct 2026). Update when prices change.
PRICES = {
    "claude-haiku-5-5": {"input": 0.10, "cache_write": 0.125, "cache_read": 0.01, "output": 0.50},
    "claude-sonnet-5-5": {"input": 2.00, "cache_write": 2.50, "cache_read": 0.10, "output": 10.00},
}

# Hard ceilings. Also set a spend limit in the Anthropic Console as a second line of defence.
DAILY_LLM_BUDGET_USD = 100
MAX_TICKETS_PER_REQUEST = 50
MAX_HISTORY_MESSAGES = 20
MAX_AGENT_STEPS = 8
MAX_JSON_RETRIES = 2
REQUESTS_PER_MINUTE_PER_KEY = 30
SMS_COOLDOWN_SECONDS = 60
MAX_SMS_PER_PHONE_PER_DAY = 5
MAX_SMS_PER_DAY = 3000
SMS_COUNTRY_PREFIXES = ("+1",)  # countries we actually serve

# In-memory counters keep the demo short. With several server instances, keep these in Redis.
spent_today = {"day": time.strftime("%Y-%m-%d"), "usd": 0.0}
requests_by_key = defaultdict(list)
sms_by_phone = defaultdict(list)
sms_today = {"day": time.strftime("%Y-%m-%d"), "count": 0}


def rate_limited(api_key: str = Depends(require_api_key)):
    now = time.time()
    recent = [t for t in requests_by_key[api_key] if now - t < 60]
    if len(recent) >= REQUESTS_PER_MINUTE_PER_KEY:
        raise HTTPException(429, "Too many requests")
    requests_by_key[api_key] = recent + [now]
    return api_key


def charge(model, usage):
    p = PRICES[model]
    cost = (
        usage.input_tokens * p["input"]
        + (usage.cache_creation_input_tokens or 0) * p["cache_write"]
        + (usage.cache_read_input_tokens or 0) * p["cache_read"]
        + usage.output_tokens * p["output"]
    ) / 1e6
    today = time.strftime("%Y-%m-%d")
    if spent_today["day"] != today:
        spent_today.update(day=today, usd=0.0)
    spent_today["usd"] += cost


def ask(messages, model, max_tokens):
    if spent_today["usd"] >= DAILY_LLM_BUDGET_USD:
        raise HTTPException(503, "Daily AI budget reached, try again tomorrow")
    resp = claude.messages.create(
        model=model,
        max_tokens=max_tokens,
        system=[{"type": "text", "text": SYSTEM_PROMPT, "cache_control": {"type": "ephemeral"}}],
        messages=messages,
    )
    charge(model, resp.usage)
    return resp.content[0].text


@app.post("/tickets/triage")
def triage(tickets: list[str], _=Depends(rate_limited)):
    """Label each ticket as billing, bug or other."""
    if len(tickets) > MAX_TICKETS_PER_REQUEST:
        raise HTTPException(413, f"At most {MAX_TICKETS_PER_REQUEST} tickets per request")
    labels = []
    for ticket in tickets:
        label = "other"
        for _attempt in range(1 + MAX_JSON_RETRIES):
            reply = ask(
                [{"role": "user", "content": f'Reply with JSON {{"label": "billing|bug|other"}}.\n\n{ticket[:4000]}'}],
                model="claude-haiku-5-5",
                max_tokens=20,
            )
            try:
                label = json.loads(reply)["label"]
                break
            except (ValueError, KeyError):
                continue
        labels.append(label)
    return labels


@app.post("/chat")
def chat(history: list[dict], _=Depends(rate_limited)):
    """Only the most recent turns are sent to the model."""
    return {"reply": ask(history[-MAX_HISTORY_MESSAGES:], model="claude-sonnet-5-5", max_tokens=1024)}


@app.post("/agent/resolve")
def resolve(ticket: str, _=Depends(rate_limited)):
    messages = [{"role": "user", "content": ticket[:8000]}]
    for _step in range(MAX_AGENT_STEPS):
        reply = ask(messages, model="claude-sonnet-5-5", max_tokens=2048)
        if "RESOLVED" in reply:
            return {"resolution": reply}
        messages += [
            {"role": "assistant", "content": reply},
            {"role": "user", "content": "Continue."},
        ]
    return {"resolution": None, "escalated": True}  # hand off to a human


@app.post("/login/otp")
def send_otp(phone: str):
    if not phone.startswith(SMS_COUNTRY_PREFIXES):
        raise HTTPException(400, "SMS login is not available for this country")
    now = time.time()
    sent = [t for t in sms_by_phone[phone] if now - t < 86400]
    if sent and now - sent[-1] < SMS_COOLDOWN_SECONDS:
        raise HTTPException(429, "Please wait before requesting another code")
    if len(sent) >= MAX_SMS_PER_PHONE_PER_DAY:
        raise HTTPException(429, "Too many codes requested for this number today")
    today = time.strftime("%Y-%m-%d")
    if sms_today["day"] != today:
        sms_today.update(day=today, count=0)
    if sms_today["count"] >= MAX_SMS_PER_DAY:
        raise HTTPException(503, "SMS login temporarily unavailable")
    code = f"{secrets.randbelow(1_000_000):06d}"
    sms.messages.create(to=phone, from_="+15550100", body=f"Your code is {code}")
    sms_by_phone[phone] = sent + [now]
    sms_today["count"] += 1
    return {"sent": True}
