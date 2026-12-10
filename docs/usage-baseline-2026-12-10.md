# Usage baseline, 2026-12-10

Taken from the last ~30 days of Claude Code transcripts (31 main sessions, 65 subagent runs, 2026-11-04 to 2026-12-09) with `scripts/usage_report.py`. "Weighted" tokens price everything in uncached-input units (cache read 0.1x, 5-minute cache write 1.25x, 1-hour cache write 2x, output 5x). They rank cost; they are not dollars.

Re-run to compare: `uv run --no-project python -I scripts/usage_report.py --since 2026-12-11`

## Headline numbers

| Measure | Value |
|---|---|
| Total weighted tokens | 412M |
| Main conversation vs subagents | 98% vs 2% |
| Opus / Sonnet / Haiku / Fable | 88% / 9% / 2% / 1% |
| Cost split | cache reads 67%, 1-hour cache writes 19%, output 13% |
| Starting context, desktop app | ~100k tokens before the first message (77k until 2026-11-09, ~100k since 2026-11-10) |
| Starting context, same project | SDK 38k, CLI 70k, desktop 109k (edgewrath, 2026-11-28) |
| Average context per call | 190k to 460k; the longest sessions run 2,000+ calls and reach 800k to 960k |
| Biggest content sources | images (Read of screenshots, browser screenshots, android snapshots), then Bash and WebFetch output |

By project: the-leftovers 41%, browser-paintball 21%, edgewrath 14%, mech-mechanic 9%, pbli-data 8%, the rest under 3% each.

## What drives the cost

1. **Long sessions on the main model.** Each call re-reads the whole conversation from cache, so cost grows with session length times context size. Two-thirds of all cost is these re-reads. Halving the average context roughly halves that share.
2. **Opus does everything, in the main context.** Subagents carry 2% of the load. Visual checks (screenshots), test and build logs, web reads and file searches all land in the expensive main context and stay there for the rest of the session.
3. **~100k fixed overhead per session in the desktop app.** Part of it is the app's own tools and prompt. Part is under your control:
   - Datadog connector: 538 tools, listed by name in every session (deferred, but the names still count).
   - Cloudflare skills listed three times: user-level links to `~/.agents/skills`, plus two copies of the Cloudflare plugin's skills.
   - Other connectors loaded in every project: Google Drive, Google Sheets, Search Console (gsc), android-mcp, Blender.
4. **Long project instructions.** pbli-data's CLAUDE.md is 470 lines (32 KB) and skelly-hunt's 344 lines (36 KB). The docs suggest about 200 lines, with workflow detail moved into skills that load only when used.

## Changes made on 2026-12-10

- Shared agents in `agents/` (linked to `~/.claude/agents/`): `Explore` on Haiku (replaces the built-in, which ran on the main model), `reviewer` (Sonnet, read-only), `verifier` (Haiku, runs checks, returns failures only), `visual-check` (Sonnet, browser screenshots stay in its context).
- skelly-hunt's 10 agents now set a model: 7 Sonnet, `github-project-manager` Haiku, `firmware-mcu-specialist` and `security-reviewer` Opus. Before, all ran on the main model.

## Not done yet (needs Kyle)

- Headless benchmark runs: `claude -p` login has expired (`claude auth login`).
- Turning off unused connectors per project (the + menu in the desktop app).
- Removing the duplicate Cloudflare skill links.
- Trimming pbli-data and skelly-hunt instructions.
