#!/usr/bin/env python3
"""Find code paths that could run up a surprise bill.

This is a fast first pass, not a verdict: it points at places worth reading.
It knows the common paid SDK calls (LLM APIs, SMS) and flags the patterns
that remove the ceiling on how often they run or how much each call costs:

  - paid calls inside `while True` or loops sized by request input
  - web endpoints that reach a paid call with no visible auth / rate limit
  - LLM calls with no max_tokens or a very large one
  - top-tier models (worth asking whether the task needs them)
  - large system prompts sent with no prompt caching

Python files are analysed with the ast module (including calls through your
own helper functions). JavaScript/TypeScript files get a lighter regex pass.

Usage:
  python scan.py <path> [<path> ...] [--json out.json]
Only the Python standard library is used.
"""

from __future__ import annotations

import argparse
import ast
import json
import re
import sys
from dataclasses import asdict, dataclass
from pathlib import Path

SKIP_DIRS = {".git", "node_modules", "venv", ".venv", "env", "dist", "build", "__pycache__", ".next", "site-packages"}

# Attribute-chain suffixes of paid SDK calls.
PAID_SUFFIXES = [
    (("messages", "create"), "Anthropic messages.create"),
    (("messages", "stream"), "Anthropic messages.stream"),
    (("chat", "completions", "create"), "OpenAI chat.completions.create"),
    (("responses", "create"), "OpenAI responses.create"),
    (("embeddings", "create"), "embeddings.create"),
    (("images", "generate"), "images.generate"),
    (("generate_content",), "Gemini generate_content"),
    (("invoke_model",), "Bedrock invoke_model"),
    (("invoke_model_with_response_stream",), "Bedrock invoke_model stream"),
    (("converse",), "Bedrock converse"),
]
LLM_KINDS = ("Anthropic", "OpenAI", "Gemini", "Bedrock")
TOP_TIER = re.compile(r"opus|fable|gpt-5(?!-mini|-nano)|o1-pro|o3-pro|ultra", re.I)
ROUTE_METHODS = {"get", "post", "put", "patch", "delete", "route", "api_route", "websocket"}
AUTH_HINTS = re.compile(r"auth|login_required|permission|rate_?limit|throttle|api_key|token|current_user|verify", re.I)
LARGE_MAX_TOKENS = 4096

JS_PAID = re.compile(
    r"\.(messages\.create|messages\.stream|chat\.completions\.create|responses\.create|"
    r"embeddings\.create|images\.generate|generateContent|invokeModel|converse)\s*\("
)
JS_LOOP = re.compile(r"\bwhile\s*\(\s*true\s*\)|\bfor\s*\(|\bfor\s+await\b|\.map\(|\.forEach\(|Promise\.all\(")
JS_TOPLEVEL = re.compile(r"^(export\s+)?(default\s+)?(async\s+)?(function|class|const|let|var)\b|^(app|router)\.\w+\(")
JS_MAXTOK = re.compile(r"max_tokens|maxTokens|max_output_tokens|maxOutputTokens|max_completion_tokens")


@dataclass
class Finding:
    severity: str  # HIGH, MEDIUM, INFO
    file: str
    line: int
    where: str
    message: str


def attr_chain(node: ast.AST) -> list[str]:
    parts = []
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    if isinstance(node, ast.Name):
        parts.append(node.id)
    return list(reversed(parts))


def paid_kind(call: ast.Call) -> str | None:
    chain = attr_chain(call.func)
    for suffix, label in PAID_SUFFIXES:
        if len(chain) > len(suffix) and tuple(chain[-len(suffix):]) == suffix:
            kw = {k.arg for k in call.keywords}
            if suffix == ("messages", "create") and ({"to", "body", "from_"} & kw):
                return "SMS send (Twilio)"
            if suffix == ("messages", "create"):
                return "Anthropic messages.create"
            return label
    return None


def called_name(call: ast.Call) -> str | None:
    if isinstance(call.func, ast.Name):
        return call.func.id
    if isinstance(call.func, ast.Attribute) and isinstance(call.func.value, ast.Name) and call.func.value.id in ("self", "cls"):
        return call.func.attr
    return None


def is_const_true(node: ast.AST) -> bool:
    return isinstance(node, ast.Constant) and bool(node.value) is True


class PyFile:
    def __init__(self, path: Path, rel: str):
        self.path, self.rel = path, rel
        self.src = path.read_text(encoding="utf-8", errors="replace")
        self.tree = ast.parse(self.src)
        self.parent: dict[ast.AST, ast.AST] = {}
        for node in ast.walk(self.tree):
            for child in ast.iter_child_nodes(node):
                self.parent[child] = node
        self.funcs = {n.name: n for n in ast.walk(self.tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))}
        self.findings: list[Finding] = []

    def enclosing_func(self, node):
        while node in self.parent:
            node = self.parent[node]
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                return node
        return None

    def loops_around(self, node):
        """Loops between node and its enclosing function, innermost first."""
        out = []
        while node in self.parent:
            node = self.parent[node]
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
                break
            if isinstance(node, (ast.For, ast.AsyncFor, ast.While, ast.ListComp, ast.SetComp, ast.DictComp, ast.GeneratorExp)):
                out.append(node)
        return out

    @staticmethod
    def is_route(func) -> bool:
        """Decorated like @app.post(...), @router.get(...), @app.route(...)."""
        for dec in func.decorator_list:
            chain = attr_chain(dec.func if isinstance(dec, ast.Call) else dec)
            if len(chain) > 1 and chain[-1] in ROUTE_METHODS:
                return True
        return False

    def add(self, sev, node, msg):
        func = self.enclosing_func(node)
        self.findings.append(Finding(sev, self.rel, getattr(node, "lineno", 0), func.name if func else "<module>", msg))

    def analyse(self):
        # 1. Direct paid calls and per-call checks.
        paid_funcs: dict[str, str] = {}
        paid_sites: list[tuple[ast.Call, str]] = []
        for node in ast.walk(self.tree):
            if isinstance(node, ast.Call):
                kind = paid_kind(node)
                if kind:
                    paid_sites.append((node, kind))
                    func = self.enclosing_func(node)
                    if func:
                        paid_funcs.setdefault(func.name, kind)
                    self.check_call_args(node, kind)

        # 2. Helpers that call paid functions are paid too (transitively, within this file).
        changed = True
        while changed:
            changed = False
            for node in ast.walk(self.tree):
                if isinstance(node, ast.Call) and called_name(node) in paid_funcs:
                    func = self.enclosing_func(node)
                    if func and func.name not in paid_funcs:
                        paid_funcs[func.name] = f"via {called_name(node)}()"
                        changed = True
        helper_sites = [
            (n, f"{called_name(n)}() makes a paid call")
            for n in ast.walk(self.tree)
            if isinstance(n, ast.Call) and called_name(n) in paid_funcs
        ]

        # 3. Loops around paid sites.
        for call, label in paid_sites + helper_sites:
            func = self.enclosing_func(call)
            params = {a.arg for a in func.args.args + func.args.kwonlyargs} if func else set()
            # A parameter whose length the function checks (`if len(tickets) > MAX`) counts as capped.
            capped = {
                n.left.args[0].id
                for n in ast.walk(func) if func
                if isinstance(n, ast.Compare) and isinstance(n.left, ast.Call)
                and isinstance(n.left.func, ast.Name) and n.left.func.id == "len"
                and n.left.args and isinstance(n.left.args[0], ast.Name)
            } if func else set()
            params -= capped
            # A caller-controlled value passed straight in as the prompt: input tokens are unbounded.
            if func is not None and self.is_route(func) and not label.startswith("SMS"):
                for arg in list(call.args) + [k.value for k in call.keywords if k.arg in ("messages", "input", "contents", "prompt")]:
                    if isinstance(arg, ast.Name) and arg.id in params:
                        self.add("MEDIUM", call, f"`{arg.id}` comes from the caller and is sent as-is: its size sets the input tokens. Trim or cap it")
            for loop in self.loops_around(call):
                if isinstance(loop, ast.While) and is_const_true(loop.test):
                    self.add("HIGH", call, f"{label} inside `while True` (line {loop.lineno}): nothing caps how many times it runs")
                elif isinstance(loop, ast.While):
                    self.add("MEDIUM", call, f"{label} inside a while loop (line {loop.lineno}): check the exit condition is guaranteed")
                else:
                    it = loop.iter if isinstance(loop, (ast.For, ast.AsyncFor)) else loop.generators[0].iter
                    names = {n.id for n in ast.walk(it) if isinstance(n, ast.Name)}
                    if isinstance(it, ast.Call) and isinstance(it.func, ast.Name) and it.func.id == "range" \
                            and not any(isinstance(n, ast.Call) for a in it.args for n in ast.walk(a)) \
                            and not (names & params):
                        continue  # range(CONSTANT) or range(1 + MAX_X): bounded
                    if names & capped:
                        continue  # iterating a size-checked input
                    if names & params:
                        self.add("HIGH", call, f"{label} once per item of `{', '.join(sorted(names & params))}`, which comes from the caller: cap its size")
                    else:
                        self.add("MEDIUM", call, f"{label} inside a loop (line {loop.lineno}): how many iterations at most?")

        # 4. Web endpoints that reach a paid call.
        for name, func in self.funcs.items():
            if name not in paid_funcs:
                continue
            if not self.is_route(func):
                continue
            guarded = any(AUTH_HINTS.search(ast.unparse(d)) for d in func.decorator_list)
            defaults = func.args.defaults + [d for d in func.args.kw_defaults if d is not None]
            guarded = guarded or any("Depends" in ast.unparse(d) or "Security" in ast.unparse(d) for d in defaults)
            # Limits enforced inside the handler (e.g. an OTP cooldown that raises 429).
            body = ast.unparse(func)
            guarded = guarded or "429" in body or bool(re.search(r"cooldown|quota|throttle|rate_?limit", body, re.I))
            if not guarded:
                self.add("HIGH", func, f"public endpoint `{name}` reaches a paid call ({paid_funcs[name]}) with no visible auth or rate limit")

        # 5. Top-tier model names and uncached system prompts.
        for node in ast.walk(self.tree):
            if isinstance(node, ast.Constant) and isinstance(node.value, str) and node.value.startswith(("claude-", "gpt-", "gemini-", "o1", "o3")) \
                    and TOP_TIER.search(node.value):
                self.add("INFO", node, f"top-tier model `{node.value}`: does every task here need it? Smaller models can cost many times less")
        if "cache_control" not in self.src:
            for call, kind in paid_sites:
                if kind.startswith("Anthropic") and any(k.arg == "system" for k in call.keywords):
                    self.add("INFO", call, "system prompt is resent on every call without prompt caching (cache_control)")

    def check_call_args(self, call: ast.Call, kind: str):
        if not kind.startswith(LLM_KINDS) or "embeddings" in kind:
            return
        kws = {k.arg: k.value for k in call.keywords if k.arg}
        mt = kws.get("max_tokens") or kws.get("max_output_tokens") or kws.get("max_completion_tokens")
        if mt is None and "generate_content" not in kind:
            self.add("MEDIUM", call, f"{kind} with no max_tokens: output length (and cost) per call is unbounded")
        elif isinstance(mt, ast.Constant) and isinstance(mt.value, int) and mt.value > LARGE_MAX_TOKENS:
            self.add("MEDIUM", call, f"max_tokens={mt.value}: is that much output ever needed here?")


def scan_js(path: Path, rel: str) -> list[Finding]:
    lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    out = []
    for i, line in enumerate(lines):
        m = JS_PAID.search(line)
        if not m:
            continue
        # Look back only to the start of the enclosing top-level declaration.
        start = i
        while start > 0 and not JS_TOPLEVEL.match(lines[start]):
            start -= 1
        window_before = "\n".join(lines[start: i + 1])
        # Look ahead only to the end of this call's statement.
        end = i
        while end < min(len(lines) - 1, i + 20) and not re.search(r"\)\s*;?\s*$", lines[end]):
            end += 1
        window_after = "\n".join(lines[i: end + 1])
        loop = JS_LOOP.search(window_before)
        if loop and "while" in loop.group(0):
            out.append(Finding("HIGH", rel, i + 1, "", f"{m.group(1)} inside `while (true)`: nothing caps how many times it runs"))
        elif loop:
            out.append(Finding("MEDIUM", rel, i + 1, "", f"{m.group(1)} inside a loop/map/Promise.all: how many iterations at most?"))
        if "embeddings" not in m.group(1) and not JS_MAXTOK.search(window_after):
            out.append(Finding("MEDIUM", rel, i + 1, "", f"{m.group(1)} with no visible max_tokens"))
        model = re.search(r"['\"`]((?:claude|gpt|gemini)-[\w.-]+)['\"`]", window_after)
        if model and TOP_TIER.search(model.group(1)):
            out.append(Finding("INFO", rel, i + 1, "", f"top-tier model `{model.group(1)}`: does every task here need it?"))
    return out


def iter_files(paths):
    for p in paths:
        p = Path(p)
        if p.is_file():
            yield p, p.name
            continue
        for f in sorted(p.rglob("*")):
            if f.is_file() and not (set(f.relative_to(p).parts) & SKIP_DIRS):
                yield f, str(f.relative_to(p))


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("paths", nargs="+")
    ap.add_argument("--json", dest="json_out")
    args = ap.parse_args()

    findings: list[Finding] = []
    for f, rel in iter_files(args.paths):
        rel = rel.replace("\\", "/")
        if f.suffix == ".py":
            try:
                pf = PyFile(f, rel)
            except SyntaxError as e:
                print(f"skip {rel}: {e}", file=sys.stderr)
                continue
            pf.analyse()
            findings += pf.findings
        elif f.suffix in (".js", ".mjs", ".cjs", ".ts", ".tsx", ".jsx"):
            findings += scan_js(f, rel)

    # De-duplicate (same line, same message) and sort by severity.
    order = {"HIGH": 0, "MEDIUM": 1, "INFO": 2}
    seen, unique = set(), []
    for fd in findings:
        key = (fd.file, fd.line, fd.message)
        if key not in seen:
            seen.add(key)
            unique.append(fd)
    unique.sort(key=lambda x: (order[x.severity], x.file, x.line))

    for fd in unique:
        where = f" {fd.where}()" if fd.where and fd.where != "<module>" else ""
        print(f"{fd.severity:<7}{fd.file}:{fd.line}{where}  {fd.message}")
    counts = {s: sum(1 for x in unique if x.severity == s) for s in order}
    print(f"\n{counts['HIGH']} high, {counts['MEDIUM']} medium, {counts['INFO']} info. "
          "These are leads: trace each one to a worst-case number before calling it a problem.")
    if args.json_out:
        Path(args.json_out).write_text(json.dumps([asdict(x) for x in unique], indent=2), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
