# Hazard catalog

Patterns that remove the ceiling on a bill, grouped by service type. For each: what it looks like in code, why it costs, and the usual fix.

## Contents
1. LLM APIs
2. Public entry points
3. SMS, email and voice
4. Serverless, queues and schedulers
5. Data, storage and egress
6. Logging and observability
7. Third-party APIs billed per call

---

## 1. LLM APIs

| Pattern | Why it costs | Fix |
|---|---|---|
| `while True` around a call, retrying until the output parses | Each attempt is a successful, billed call; a prompt that never parses never stops | Max 1-3 retries, then a fallback value; use structured output / tool schemas so parsing rarely fails |
| Retrying on every exception | Retrying 400s, auth errors or content refusals repeats calls that will never succeed | Retry only timeouts, 429 and 5xx, with exponential backoff and a max attempt count |
| Agent loop with no step limit (`while not done`) | A stuck model keeps calling tools and the context grows every step, so each step costs more than the last | `max_steps`, a per-run token or dollar budget, hand off to a human when hit |
| One call per item of a user-supplied list | Request size sets the number of calls | Cap items per request; batch several items into one call |
| `asyncio.gather` / `Promise.all` over an unbounded list | Parallel fan-out multiplies cost and hits rate limits | Cap the list and use a semaphore |
| No `max_tokens`, or `max_tokens` at the model maximum | Output tokens are the expensive ones; a rambling answer costs the full maximum | Size it to the real output (labels: ~20, chat: ~1k) |
| Client sends the whole conversation | Input grows with every turn; a long or malicious history costs the full context window per call | Trim to the last N turns or a token budget server-side; summarise older turns |
| User text not truncated | A pasted 200-page document is billed as input | Truncate or reject above a size; count tokens first if needed |
| Large system prompt resent uncached | Paying full input price for identical tokens every call | Prompt caching (e.g. Anthropic `cache_control`, OpenAI automatic caching); keep the cached prefix stable |
| Top-tier model for simple tasks | Classification, extraction and routing rarely need the largest model, which can cost many times more | Use the smallest model that passes your evals; route by task |
| Embedding the same text repeatedly | Re-embedding unchanged documents on every run | Cache embeddings by content hash |
| Web search / code-execution tools on by default | Tool use is billed on top of tokens | Enable per request only when needed; cap tool calls |
| Streaming with no cancel on client disconnect | Generation continues after the user left | Cancel the stream when the client disconnects |

## 2. Public entry points

| Pattern | Why it costs | Fix |
|---|---|---|
| Endpoint reaches a paid API with no auth | Anyone, including bots, can call it in a loop | Require auth; if it must be public, CAPTCHA + IP rate limit + small quotas |
| Auth but no per-user rate limit | One account (or a leaked key) can call it thousands of times a minute | Per-user/per-key rate limits and daily quotas |
| Free tier with unlimited signups | Each new account gets a fresh quota | Verify email/phone, limit trials per device/IP, global daily budget |
| API key in frontend code | Anyone can copy it and bill your account directly | Keep keys server-side; proxy calls through your backend |
| Webhook endpoint with no signature check | Forged events can trigger paid work | Verify signatures; dedupe by event id |

## 3. SMS, email and voice

| Pattern | Why it costs | Fix |
|---|---|---|
| OTP / "send code" with no cooldown | SMS pumping fraud: bots request codes to premium-rate numbers and share the revenue | Cooldown per number, daily cap per number and globally, country allowlist, CAPTCHA before sending |
| Sending in a loop without dedupe | A retried job sends every message again | Idempotency keys; record what was sent |
| Notification on every event | A burst of events becomes a burst of paid messages | Batch into digests; per-recipient rate limits |
| Long SMS bodies | Each 160-char (or 70-char Unicode) segment is billed separately | Keep messages short; avoid emoji in SMS |

## 4. Serverless, queues and schedulers

| Pattern | Why it costs | Fix |
|---|---|---|
| Function triggered by writes to a bucket/table it also writes to | Infinite recursion: each run triggers the next | Write to a different bucket/prefix; check for a marker; provider recursion detection |
| Queue consumer that re-enqueues failures forever | A poison message is retried indefinitely | Max receive count + dead-letter queue |
| Cron every minute doing paid work | 43,200 runs a month, mostly doing nothing | Run less often, or only when there is work |
| Autoscaling with no maximum | A traffic spike or attack scales cost linearly | Set max instances/concurrency |
| Long timeouts on functions waiting on slow APIs | Billed for wall-clock time while waiting | Shorter timeouts; async jobs |

## 5. Data, storage and egress

| Pattern | Why it costs | Fix |
|---|---|---|
| `SELECT *` on a pay-per-scan warehouse | Billed by bytes scanned, not rows returned | Select columns; partition and filter on the partition key; set a max-bytes-billed limit |
| Serving large files straight from object storage | Egress fees per GB, multiplied by hotlinking | CDN in front; signed URLs with expiry |
| Pagination loop with no page limit | A changed API or a bug fetches forever | Max pages; stop when a page repeats |
| No lifecycle rules on buckets / snapshots | Storage grows forever | Lifecycle expiry; delete old snapshots |

## 6. Logging and observability

| Pattern | Why it costs | Fix |
|---|---|---|
| Debug logging in a hot loop shipped to a paid log service | Billed per GB ingested | Log level by environment; sample high-volume logs |
| Logging full LLM prompts/responses | Large payloads on every call, and may contain user data | Log ids, sizes and token counts; sample full payloads |
| High-cardinality custom metrics (user id as a label) | Billed per unique time series | Keep labels low-cardinality |

## 7. Third-party APIs billed per call

Maps/geocoding, payments lookups, enrichment, search, translation, speech, image generation. The same rules apply: who can trigger it, how many calls per trigger, what caches repeat lookups, and what stops it.

---

## Questions to ask about every paid path
1. What is the most this path can cost in one day, according to the code (not to expectations)?
2. If the answer is "unlimited", which single change adds a ceiling?
3. Is there a global daily budget in code, and a provider-side spend limit or alert as backup?
