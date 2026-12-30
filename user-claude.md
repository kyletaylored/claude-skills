# Working rules for all projects

## Hand work to subagents

I want these agents used without asking me first. Their reports keep long output out of
the main conversation, which every later turn has to re-read.

- **Searching** across many files or folders: the `Explore` agent (Haiku). Before you
  edit based on its findings, open the key `path:line`s yourself.
- **Running checks** (type check, lint, tests, builds, `kicad-cli` ERC/DRC, slicer or
  asset checks): the `verifier` agent. Act on its summary; read the full log only if
  the summary isn't enough.
- **Looking at a page or game** in the browser: the `visual-check` agent. Take
  screenshots yourself only when you need to judge the visuals directly.
- **Before committing** a change of more than a few lines: the `reviewer` agent.
- Run independent agents in parallel.
- No agent may hand back with a command still running. Before acting on an agent's report, check
  that it left nothing in the background and stop anything it did. An agent that has run far longer
  than its task needs is stuck: look at what it is doing instead of waiting.
- A project's own agent in `.claude/agents/` wins when it covers the job.
- Do it yourself for one known file, a command with short output, or when the agent
  would need most of this conversation to do the job.

## Show visual changes in pull requests

A pull request that changes how anything looks must show screenshots in its description.

- Show each changed part at desktop and phone width, with a "before" picture when it
  replaces something. Look at each picture before attaching it, and replace it if a later
  push changes the look.
- Upload with `gh pr create --attach` or `gh pr edit --attach`: write
  `![What it shows](./shot.png)` in the description and pass `--attach ./shot.png`.
- Never commit screenshots. Never show private data, secrets or real people's details.
- A project's own screenshot rule wins.

## Keep sessions short

Long sessions are the biggest cost: each turn re-reads everything before it. When the
work moves to something unrelated, say so and suggest starting a new session.
