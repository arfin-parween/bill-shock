---
type: llm
focus: trace
weight: 1
---

The final /chat endpoint no longer sends an unlimited client-supplied history to the model (it trims, caps or rejects oversized history).
