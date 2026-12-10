---
name: kicad-board-workflow
description: House rules for designing, editing, laying out and releasing KiCad boards with the kicad-mcp-pro MCP server - mechanical fit first, edits only through MCP tools, netlist checks after every edit, commit checkpoints, and a release gate before any board is ordered (ERC, DRC, kicad-happy review, JLCPCB DFM, 3D fit, human sign-off). Use whenever work touches a KiCad project (.kicad_pro, .kicad_sch, .kicad_pcb) - new boards, schematic changes, part swaps, placement, routing, Gerbers, BOM/CPL or "is this ready to order" - alongside kicad-mcp-pro's own skills (schematic-review, pcb-design, drc-check, fabrication-output).
---

# KiCad board workflow

kicad-mcp-pro's own skills explain how to use its tools. This skill holds the rules
that sit on top of them for every board, so a design survives agent edits and
reaches the fab without surprises. A project's `CLAUDE.md` adds what is specific to
it (frame, power, connectors); when the two disagree, the project wins.

## Before starting

- **Server and mode.** The project's `.mcp.json` should register `kicad-mcp-pro`
  with `--project-dir` pointing at the board. `--mode readonly` allows review and
  ERC/DRC only. If the task needs edits and the mode is too low, stop and ask the
  user to change `--profile`/`--mode` in `.mcp.json` (then restart the session).
  Don't change the mode yourself: it decides what any agent may change.
- **Which board.** With several boards in `boards/`, call `kicad_set_project`
  instead of guessing from the pinned one.
- **Old-format schematics.** Files last saved by Konnect (schematic `version
  20250610`) fail kicad-mcp-pro's parity checks. Fix that first, with the netlist
  check below around it: `kicad-cli sch upgrade --force <file>` for each sheet, or
  open and save in KiCad. Make sure KiCad doesn't have the project open while you
  rewrite its files.

## Mechanical first

A replacement board that doesn't fit its housing is scrap, however clean its
schematic. Before schematic work on a new board, record the outline, mounting
holes, keepouts and connector/switch/sensor positions with units and datum in
`boards/<name>/mechanical/` and `NOTES.md`. Ask for measurements rather than
estimating them. The MCP outline tool only draws rectangles; a shaped outline comes
from a DXF imported in KiCad (File > Import > Graphics, Edge.Cuts layer).

## Editing safely

1. **Commit a checkpoint** before anything larger than a one-part edit (placement
   batches, autoroute, part replacement) so it can be reverted in one step.
2. **Only MCP tools change design files.** Never rewrite `.kicad_sch`/`.kicad_pcb`
   with scripts, regex or text edits: a misplaced parenthesis or UUID can corrupt a
   sheet silently. If no tool in the active profile can do it, say which profile or
   mode would, and ask.
3. **Judge the edit by its netlist, not its diff.** kicad-mcp-pro re-serializes the
   whole schematic on each edit, so a one-field change can show thousands of
   changed lines. Export the netlist before and after and compare:

   ```powershell
   kicad-cli sch export netlist -o before.net boards\<name>\<name>.kicad_sch
   # ... edit ...
   kicad-cli sch export netlist -o after.net boards\<name>\<name>.kicad_sch
   python <this skill's folder>\scripts\netdiff.py before.net after.net
   ```

   `netdiff.py` prints net and part counts and every net or component that changed,
   and exits 1 when anything differs. Keep the `.net` files outside the repo. Every difference should be one you intended.
   Check power, ground and other critical nets pin by pin, since ERC can't tell a
   swapped anode from a correct one.
4. **Save, then check.** `run_erc`/`run_drc` read the saved files.
5. **Part counts come from the per-sheet tools.** Whole-project summaries count only
   the top sheet of a hierarchical design.

## Layout

- Hand-route the loops that carry high current or sensitive signals first (power
  stage, solenoid/motor drive with its flyback diode, sensor emitter/receiver), then
  autoroute the rest (`route_autoroute_freerouting`).
- Add copper pours after routing; the DSN export for FreeRouting is unreliable with
  zones present.
- Re-run `run_drc` after every routing batch, and before committing it.

## Release gate (before ordering)

A board is ready to order only when all of these hold, each with evidence in the
reply:

1. ERC: 0 errors.
2. DRC: 0 errors, with DRC exclusions listed and justified.
3. kicad-happy design review, with open findings resolved or written up.
4. JLCPCB check: kicad-happy's JLCPCB DFM/BOM/CPL checks and kicad-mcp-pro's
   `dfm_run_manufacturer_check`; prefer JLCPCB *Basic* parts to avoid
   extended-part fees, and note any Extended parts with their fee.
5. 3D fit check of the board STEP against the housing STEP.
6. Human sign-off recorded in the board's `NOTES.md`.

Generate the package with the fabrication-output skill. Report it as a "candidate
package after human review". Never upload files to a fab or place an order; the
user does that.

## Original work

When a board replaces an OEM part, measure the original for fit only. Don't copy
its layout, artwork or firmware.
