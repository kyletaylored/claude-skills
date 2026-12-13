# Usage baseline, 2026-12-10

Taken from the last ~30 days of Claude Code transcripts (31 main sessions, 65 subagent runs, 2026-11-04 to 2026-12-09) with `scripts/usage_report.py`. "Weighted" tokens price everything in uncached-input units (cache read 0.1x, 5-minute cache write 1.25x, 1-hour cache write 2x, output 5x). They rank cost; they are not dollars.

Re-run to compare: `uv run --no-project python -I scripts/usage_report.py --since 2026-12-11`, and `scripts/benchmark.ps1` for the fixed tasks (about $4 of Opus usage for all six runs).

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

## Starting context, measured (headless, empty folder, 2026-12-10)

| Setup | Starting context |
|---|---|
| Default (claude.ai connectors + user MCP servers + skills) | 62.8k |
| Without claude.ai connectors (`ENABLE_CLAUDEAI_MCP_SERVERS=false`) | 44.4k |
| No MCP servers at all (`--strict-mcp-config`) | 42.2k |
| No MCP, no skills or commands | 37.0k |

The claude.ai connectors (Datadog, Wix, Google Drive, Google Sheets, Claude Docs) cost about 18k tokens per call. The user-level servers (gsc, android-mcp, tripo, Cloudflare plugin) cost about 2k, and skills about 5k.

## Benchmark, solo vs routed (2026-12-10)

`scripts/benchmark.ps1` runs three read-only tasks on Opus, twice each. "Solo" may not use subagents. "Routed" is told to send searches to `Explore` (Haiku) and checks or CLI runs to `verifier` (Haiku).

Correct answers, used for grading:
- **t1_search** (edgewrath): damage is computed in `applyHit`, `packages/sim/src/combat.ts:60`. Its 8 callers are all in `step.ts`, at lines 237, 579, 678, 710, 726, 806, 933 and 963. About 10 factors inside the function change the number: smite, dmgMul, d20 crit, anthem, avenger, sneak, target damage reduction, rage, block or guard break, and rounding.
- **t2_verify** (edgewrath): `pnpm verify` passes. Type check 0, lint 0 errors with 1 warning and 1 info, and 118/118 tests in 11 files.
- **t3_kicad** (decoy-board eblade-e2-r1): ERC 0. DRC has 1 `invalid_outline` error and 101 `missing_footprint` parity warnings.

| Task | Config | Cost | Time | Main-context re-reads | Correct |
|---|---|---|---|---|---|
| t1_search | solo | $0.71 | 54 s | 592k | yes, most thorough |
| t1_search | routed | $0.67 | 98 s | 403k (−32%) | yes |
| t2_verify | solo | $0.60 | 51 s | 119k | yes |
| t2_verify | routed | $0.62 | 50 s | 53k (−55%) | yes |
| t3_kicad | solo | $0.71 | 100 s | 379k | yes |
| t3_kicad | routed | $0.48 | 110 s | 212k (−44%) | yes |

Haiku subagent cost was $0.003 to $0.016 per run. Neither config changed any file.

What it shows:
- **Short tasks are mostly fixed cost.** $0.45 to $0.60 of each run is the first call writing a ~60k to 70k context to cache on Opus. Routing can't touch that. A smaller starting context (connectors off) can.
- **Routing cuts what the main model re-reads by 32 to 55%**, with no loss of accuracy here. In a short task that saves little. In a long session it adds up: every later turn re-reads the smaller context, and re-reads are two-thirds of all cost.
- **Routing can be slower.** The search task took 98 s routed vs 54 s solo, because Opus waited for the search agent and then re-checked its key lines itself. That re-check is the reason accuracy held, so keep it.

## Not done yet (needs Kyle)

- Turning off unused connectors per project (the + menu in the desktop app). Datadog and Wix are the big ones.
- Removing the duplicate Cloudflare skill links.
- Trimming pbli-data and skelly-hunt instructions.
