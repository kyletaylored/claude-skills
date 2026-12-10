"""Token usage report from Claude Code session transcripts.

Reads ~/.claude/projects/**/*.jsonl (main sessions and their subagents) and
prints where tokens went: by project, by model, by subagent type, and which
tools put the most text back into context. Standard library only, read-only.

usage: python usage_report.py [--since YYYY-MM-DD] [--project SUBSTRING] [--json OUT]

"Weighted" tokens price everything in uncached-input units with Anthropic's
standard ratios (cache read 0.1x, 5-minute cache write 1.25x, 1-hour cache
write 2x, output 5x). It ranks cost within one model; it is not dollars.
"""
import argparse
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path.home() / ".claude" / "projects"


def weighted(u):
    cc = u.get("cache_creation") or {}
    w1h = cc.get("ephemeral_1h_input_tokens", 0) or 0
    w5m = cc.get("ephemeral_5m_input_tokens")
    if w5m is None:
        w5m = (u.get("cache_creation_input_tokens", 0) or 0) - w1h
    return ((u.get("input_tokens", 0) or 0)
            + 1.25 * w5m + 2 * w1h
            + 0.1 * (u.get("cache_read_input_tokens", 0) or 0)
            + 5 * (u.get("output_tokens", 0) or 0))


def project_name(path):
    rel = path.relative_to(ROOT).parts[0]
    name = rel.replace("C--Users-Kyle-Documents-server-github-", "")
    return name.split("--claude-worktrees-")[0].split("--worktrees-")[0]


def scan(path, since, stats, tool_out, tool_calls):
    seen = set()
    pending = {}  # tool_use_id -> tool name
    for line in path.open(encoding="utf-8", errors="replace"):
        try:
            r = json.loads(line)
        except json.JSONDecodeError:
            continue
        ts = r.get("timestamp", "")
        if since and ts and ts[:10] < since:
            continue
        msg = r.get("message") or {}
        if r.get("type") == "assistant":
            for c in msg.get("content") or []:
                if isinstance(c, dict) and c.get("type") == "tool_use":
                    pending[c.get("id")] = c.get("name", "?")
                    tool_calls[c.get("name", "?")] += 1
            u = msg.get("usage")
            key = r.get("requestId") or msg.get("id")
            if u and key not in seen:
                seen.add(key)
                stats["calls"] += 1
                stats["model:" + (msg.get("model") or "?")] += weighted(u)
                stats["weighted"] += weighted(u)
                stats["output"] += u.get("output_tokens", 0) or 0
                stats["cache_read"] += u.get("cache_read_input_tokens", 0) or 0
                stats["cache_write"] += u.get("cache_creation_input_tokens", 0) or 0
        elif r.get("type") == "user":
            for c in msg.get("content") or [] if isinstance(msg.get("content"), list) else []:
                if isinstance(c, dict) and c.get("type") == "tool_result":
                    body = c.get("content")
                    size = len(body) if isinstance(body, str) else len(json.dumps(body))
                    tool_out[pending.get(c.get("tool_use_id"), "?")] += size


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--since")
    ap.add_argument("--project")
    ap.add_argument("--json")
    a = ap.parse_args()

    by_project = defaultdict(Counter)
    by_model = Counter()
    by_agent = defaultdict(Counter)
    tool_out, tool_calls = Counter(), Counter()
    sessions = Counter()

    for f in ROOT.rglob("*.jsonl"):
        proj = project_name(f)
        if a.project and a.project not in proj:
            continue
        st = Counter()
        scan(f, a.since, st, tool_out, tool_calls)
        if not st["calls"]:
            continue
        is_sub = f.parent.name == "subagents"
        by_project[proj]["weighted"] += st["weighted"]
        by_project[proj]["sub" if is_sub else "main"] += st["weighted"]
        if not is_sub:
            sessions[proj] += 1
        for k, v in st.items():
            if k.startswith("model:"):
                by_model[k[6:]] += v
        if is_sub:
            meta = f.parent / (f.stem + ".meta.json")
            info = json.loads(meta.read_text(encoding="utf-8")) if meta.exists() else {}
            t = f"{info.get('agentType', '?')} ({(info.get('model') or '?').replace('claude-', '')})"
            by_agent[t]["weighted"] += st["weighted"]
            by_agent[t]["runs"] += 1

    total = sum(p["weighted"] for p in by_project.values()) or 1
    M = lambda n: f"{n / 1e6:7.2f}M"
    print(f"Weighted tokens (uncached-input units), total {M(total)}\n")
    print("By project                         total    share  main    subagents  sessions")
    for p, c in sorted(by_project.items(), key=lambda kv: -kv[1]["weighted"]):
        print(f"  {p[:32]:32} {M(c['weighted'])} {100 * c['weighted'] / total:5.1f}% {M(c['main'])} {M(c['sub'])}  {sessions[p]}")
    print("\nBy model")
    for m, v in by_model.most_common():
        print(f"  {m:32} {M(v)} {100 * v / total:5.1f}%")
    print("\nSubagents by type (model)          total    runs")
    for t, c in sorted(by_agent.items(), key=lambda kv: -kv[1]["weighted"]):
        print(f"  {t[:34]:34} {M(c['weighted'])} {c['runs']:5}")
    out_total = sum(tool_out.values()) or 1
    print("\nTool output put back into context (chars)   calls")
    for t, v in tool_out.most_common(15):
        print(f"  {t[:40]:40} {v / 1e6:6.2f}M {100 * v / out_total:5.1f}%  {tool_calls[t]}")

    if a.json:
        Path(a.json).write_text(json.dumps({
            "projects": by_project, "models": by_model, "agents": by_agent,
            "tool_output_chars": tool_out, "tool_calls": tool_calls}, indent=1, default=dict))


if __name__ == "__main__":
    sys.exit(main())
