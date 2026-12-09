"""Prompt-cache audit: find where a session stops reusing its prompt prefix.

Providers cache a prompt by its prefix: model, tools, system prompt, then the messages in
order. Each model call in an agent loop normally repeats the previous request and adds to
the end, so everything before the new part is read from cache at a fraction of the price.
When Hermes or a plugin edits something earlier (a tool schema, a line of the system prompt,
an old message), the cache is lost from that point and the rest is billed in full again.

Everything here is plain comparison of recorded requests: no model, no network.
"""

from __future__ import annotations

import json
from typing import Any

# Order the provider reads a request in, so the first difference is where the cache stops.
SECTIONS = ("model", "tools", "system", "messages")


def _plain(v: Any) -> Any:
    # Anthropic cache breakpoints (cache_control) move to the newest message every turn; where
    # they sit does not change the cached content.
    if isinstance(v, dict):
        return {k: _plain(x) for k, x in v.items() if k != "cache_control"}
    if isinstance(v, list):
        return [_plain(x) for x in v]
    return v


def _dump(v: Any) -> str:
    return json.dumps(_plain(v), sort_keys=True, ensure_ascii=False)


def _size(v: Any) -> int:
    return len(_dump(v))


def _first_diff(a: list[Any], b: list[Any]) -> int | None:
    """Index of the first item of a that b does not repeat, or None when b starts with all of a."""
    for i, x in enumerate(a):
        if i >= len(b) or _dump(x) != _dump(b[i]):
            return i
    return None


def _describe(section: str, i: int, prev: Any, cur: Any) -> str:
    if section == "model":
        return f"model changed from {prev} to {cur}"
    if section == "tools":
        pn, cn = list(prev), list(cur)
        added, removed = [n for n in cn if n not in pn], [n for n in pn if n not in cn]
        if added or removed:
            parts = ([f"added {', '.join(added)}"] if added else []) + ([f"removed {', '.join(removed)}"] if removed else [])
            return "tools " + "; ".join(parts)
        if pn != cn:
            return "tool order changed"
        name = pn[i] if i < len(pn) else "?"
        return f"tool schema for {name} changed"
    if section == "system":
        return f"system prompt part {i + 1} changed"
    m = prev[i] if i < len(prev) else {}
    role = m.get("role", "?") if isinstance(m, dict) else "?"
    return f"earlier message #{i + 1} ({role}) was edited or removed"


def audit_pair(prev: dict[str, Any], cur: dict[str, Any]) -> dict[str, Any] | None:
    """Where cur stops repeating prev, or None when prev is a clean prefix of cur."""
    reused = 0
    for section in SECTIONS:
        a, b = prev.get(section), cur.get(section)
        if section == "model":
            if a != b:
                return {"section": "model", "detail": _describe("model", 0, a, b), "reused_chars": 0}
            continue
        if section == "tools":
            a, b = a or {}, b or {}
            if list(a) != list(b) or _dump(a) != _dump(b):
                keys = list(a)
                i = next((k for k, n in enumerate(keys) if k >= len(b) or n != list(b)[k] or _dump(a[n]) != _dump(b[n])), len(keys))
                reused += sum(_size(a[n]) for n in keys[:i])
                return {"section": "tools", "detail": _describe("tools", i, a, b), "reused_chars": reused}
            reused += _size(a)
            continue
        a, b = list(a or []), list(b or [])
        i = _first_diff(a, b)
        if i is not None:
            reused += sum(_size(x) for x in a[:i])
            return {"section": section, "detail": _describe(section, i, a, b), "reused_chars": reused,
                    "index": i}
        reused += sum(_size(x) for x in a)
    return None


def audit(events: list[dict[str, Any]]) -> dict[str, Any]:
    """Check every model call against the previous one in the same agent.

    A compaction between two calls rewrites the history on purpose; that pair is skipped.
    """
    breaks: list[dict[str, Any]] = []
    last: dict[str, tuple[int, dict[str, Any]]] = {}
    compacted: set[str] = set()
    n = 0
    checked = 0
    for e in events:
        kind = e.get("kind")
        if kind == "compaction":
            compacted.update(last)
            continue
        if kind != "llm":
            continue
        n += 1
        agent = str(e.get("task_id") or e.get("agent") or "main")
        req = e.get("request") or {}
        if agent in last and agent not in compacted:
            pn, prev = last[agent]
            checked += 1
            hit = audit_pair(prev, req)
            if hit:
                total = _size({k: req.get(k) for k in SECTIONS})
                hit.update({"call": n, "after_call": pn, "agent": agent, "seq": e.get("seq"), "prompt_chars": total,
                            "lost_chars": max(total - hit["reused_chars"], 0)})
                breaks.append(hit)
        compacted.discard(agent)
        last[agent] = (n, req)
    return {"model_calls": n, "checked": checked, "breaks": breaks}


def render(result: dict[str, Any], title: str = "") -> str:
    head = f"Prompt cache{f' · {title}' if title else ''}: "
    if not result["checked"]:
        return head + "nothing to check (fewer than two model calls in one agent)"
    if not result["breaks"]:
        return head + f"stable across {result['checked']} follow-up model calls"
    lines = [head + f"{len(result['breaks'])} break(s) in {result['checked']} follow-up model calls"]
    for b in result["breaks"]:
        share = b["lost_chars"] / b["prompt_chars"] if b["prompt_chars"] else 0
        who = "" if b["agent"] in ("main",) or not b["agent"].startswith("sa-") else f" (subagent {b['agent']})"
        lines.append(f"  ✗ model call #{b['call']}{who}: {b['detail']}; "
                     f"{share:.0%} of the prompt is sent again uncached")
    return "\n".join(lines)
