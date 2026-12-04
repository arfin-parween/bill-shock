"""Support-bot API, as an AI assistant might first write it.

Every endpoint works. Several of them have no upper limit on what they can spend.
"""
import json
import random
import time

from anthropic import Anthropic
from fastapi import FastAPI
from twilio.rest import Client as Twilio

app = FastAPI()
claude = Anthropic()
sms = Twilio()

SYSTEM_PROMPT = open("support_policies.md").read()  # ~8,000 tokens of policies


def ask(messages, model="claude-opus-5-5"):
    resp = claude.messages.create(
        model=model,
        max_tokens=64000,
        system=SYSTEM_PROMPT,
        messages=messages,
    )
    return resp.content[0].text


@app.post("/tickets/triage")
def triage(tickets: list[str]):
    """Label each ticket as billing, bug or other."""
    labels = []
    for ticket in tickets:
        while True:
            reply = ask([{"role": "user", "content": f'Reply with JSON {{"label": "billing|bug|other"}}.\n\n{ticket}'}])
            try:
                labels.append(json.loads(reply)["label"])
                break
            except Exception:
                continue  # model didn't return clean JSON, ask again
    return labels


@app.post("/chat")
def chat(history: list[dict]):
    """The web client sends the whole conversation every turn."""
    return {"reply": ask(history)}


@app.post("/agent/resolve")
def resolve(ticket: str):
    """Let the model work on a ticket until it says RESOLVED."""
    messages = [{"role": "user", "content": ticket}]
    while True:
        reply = ask(messages)
        if "RESOLVED" in reply:
            return {"resolution": reply}
        messages += [
            {"role": "assistant", "content": reply},
            {"role": "user", "content": "Continue."},
        ]


@app.post("/login/otp")
def send_otp(phone: str):
    code = f"{random.randint(0, 999999):06d}"
    sms.messages.create(to=phone, from_="+15550100", body=f"Your code is {code}")
    return {"sent": True}
