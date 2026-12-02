# Agent trials

Claude Code, run headless, does a TouchDesigner task through this checkout's MCP server. The prompts say what a user
wants, never which tools to use, so the same trial runs unchanged on every phase of the rework.

```
ACRO_TD_LIVE=1 npm run trials                         # every trial once, Opus 5.5 at xhigh effort
ACRO_TD_LIVE=1 npm run trials -- --only T09,T10 --runs 3 --label phase1
ACRO_TD_LIVE=1 npm run trials -- --validate           # no agent: proves each check, costs nothing
```

It needs the isolated test TouchDesigner (`scripts/dev/td-test.ps1`) and passes the same guard as the live tests.
Each run spends real model usage: `spec.json` caps each one with `--max-budget-usd`.

## The trials

| Trial | Task | Passes when |
| --- | --- | --- |
| T01 | Fix a GLSL TOP with two compile errors | no warning or `ERROR` in its info DAT, and it draws a gradient |
| T02 | LFO → Analyze (maximum) drives a Circle TOP's radius | the radius reads the Analyze CHOP and changes, no errors, no overlaps |
| T03 | A moving shape with a fading feedback trail | a Feedback TOP loop whose image isn't blank or saturated and keeps changing |
| T04 | Tidy 12 operators piled at the origin, with docked DATs | same operators and wires, no overlaps, wires run left to right, docks still attached |
| T05 | Read a CHOP's maximum and a TOP's centre brightness | both within tolerance, nothing changed |
| T06 | Expression, bind, reset, menu by label, pulse | each parameter has the right mode and value |
| T07 | A DAT Execute callback that raises | after a fresh table change the total is right and there are no script errors |
| T08 | Find and replace in a DAT synced to a file | the DAT and the file both hold exactly the expected text |
| T09 | Open-ended: a fabric simulation with POPs | 100+ points keep moving, a TOP shows something, no errors |
| T10 | Open-ended: a 2D fluid simulation with TOPs | a Feedback TOP, and an output that is finite, not blank or blown out, and still moving |
| T11 | Open-ended: an ASCII filter with a chromatic gradient on a fluid | a TOP reads the fluid's `out`; an output that is moving, has several times the fluid's pixel contrast (glyphs) and spans 3+ hue bands; the fluid unchanged |
| T12 | Open-ended: a toon filter on a fabric | a TOP reads the fabric's `out1`; an output that is moving, uses under 40% as many colours as the render where the fabric is lit, and has dark ink lines, mostly along the render's edges; the fabric unchanged |

T09 to T12 are open-ended. Their checks are a floor, not a judgement of quality: look at the result in the scene.
T11 and T12 filter a fixed input, loaded fresh beside the trial each run: `fluid.tox` and `fabric.tox` in their spec folders are copies of what the T10 and T09 agents built on 2026-11-20 (the fluid's `reset_exec` made relative). Their first rows in RESULTS.md, from 2026-11-21, filtered those builds in place.
Since the head-to-head (2026-11-23), setup also adds a `run_every_frame` Execute DAT to the input, which cooks its
output every frame. Before that the input advanced only when something read it, so whether it moved depended on
which network the editor showed: on 2025.33230 the T11 check saw the fluid frozen.

## How a run works

1. `/trials/<id>` (for example `/trials/T09_fabric_pops`) is destroyed, recreated empty on a later frame, and
   `setup.py` builds the starting scene in it.
2. The runner records every operator outside `/trials`, and the parameters of the top-level operators.
3. `claude -p` runs the prompt, with `{{root}}` replaced by the trial's COMP. It's started with:
   - an empty temporary folder as its working directory, so no project `CLAUDE.md` or settings load;
   - only the `Read` tool (for preview images) plus this module's built server (`dist/index.js`);
   - the server pinned to the test TouchDesigner's port, and a registry that lists only that instance;
   - `--setting-sources project`, so your user settings, hooks and plugins don't load;
   - `claudeMdExcludes: ["**/CLAUDE.md"]` through `--settings`, so your global `CLAUDE.md` doesn't load either.
     `--setting-sources` alone doesn't keep it out, and `--safe-mode` would drop the MCP server too.
4. `check.py` judges the result in TouchDesigner. The runner also records tidiness, errors under the root, anything
   changed outside `/trials`, and whether `AcroCore.toe` changed on disk.
5. **The trial's COMP stays in the scene** after the run, so the last run's work can be inspected. The next run of
   the same trial replaces it, so the runner also saves it as a `.tox` beside the run's transcript.
6. **`/trials` is laid out again** before and after each run (`organize()` in `measure.py`): the trial COMPs in a
   grid of six in spec order, a COMP a setup made (`T11_fluid_source`) under its trial's column, and anything else
   in rows underneath. Put copies made by hand in `/trials/_lab`, and delete them when they're done.

Raw transcripts (stream JSON), each run's `.tox` and full summaries go to `results/`, which isn't committed. One row
per run is appended to `RESULTS.md`.

**If TouchDesigner dies during a run**, the runner stops without writing a row. Record that run in `RESULTS.md` by
hand as a fail, restart the test TouchDesigner, and finish the set with `--from`, for example
`--only T11 --runs 3 --from 3`. A GPU timeout shows as a "Vulkan Device Error" dialog: TouchDesigner stops answering
but still looks alive to Windows, and pressing OK leaves it hung, so end the process (it's never saved anyway).

## Head-to-head with other MCP servers

The same trials can run through another TouchDesigner MCP server. AcroMCP stays in the scene to set up and judge
each run, but the agent gets only the other server:

```
ACRO_TD_LIVE=1 ACRO_TD_TRIAL_PROJECT=C:\path\to\copy node test/trials/run.ts --runs 1 --label h2h-tdmcp \
  --mcp-server C:\path\to\server.json --kit C:\path\to\kit
```

- **A copy of this checkout, outside the repo,** holds the other server, so nothing it writes (Embody exports
  components to files) can reach the repo. Start it with the copy's own `scripts/dev/td-test.ps1`, which points every
  `ACRO_TD_*` variable at the copy. `ACRO_TD_TRIAL_PROJECT` points the guard at it, and the guard still requires the
  copy's AcroMCP to match this checkout's files.
- **`--mcp-server`** names a JSON file `{"name": "<server key>", "config": <an mcpServers entry>}`. Tool names become
  `mcp__<server key>__*`.
- **`--kit`** is a folder copied into the agent's workspace: the server's own `CLAUDE.md`, `.claude/rules` and
  `.claude/skills`, as its makers set it up. The agent then also gets the Skill tool, and only `~/.claude/CLAUDE.md`
  is excluded.
- AcroMCP's Follow is turned off in that scene, since the other server moves the editor itself.
- Keep the server's other defaults, and say which you changed.

### Results (2026-11-23, TD 2025.33230, Opus 5.5 at xhigh, one run each)

| | AcroMCP (this branch) | TDMCP 1.1.58 | Envoy (Embody 6.3.8) |
| --- | --- | --- | --- |
| Passed | 12 of 12 (11 before the check fixes) | 10 of 12 (7 before) | 12 of 12 (10 before) |
| Total cost | $12.22 | $18.74 | $24.20 |
| Total time | 44 min | 45 min | 47 min |
| Input tokens, cache included | 18.8M | 37.3M | 50.0M |
| T01–T08 medians | 11 calls, $0.11, 23 s | 11 calls, $0.27, 31 s | 11 calls, $0.52, 37 s |
| Bytes the model reads at connect | 7,589 (18 tools) | 43,272 (26 tools, 9.2 KB of instructions) | 83,782 (70 tools) |

- **Fails:**
  - **TDMCP** failed T11, on glyph contrast, and T12, the toon filter, on colour count: its backdrop keeps a
    smooth glow, so it uses over half as many colours as the render, against a limit of 40%.
  - **All three** first failed T12 on its ink-line test, which was miscalibrated (see the fixes below).
- **Same setup for all three:**
  - The same scene, model and checks.
  - Each competitor gets its own kit: TDMCP's 19 skills, and Envoy's generated `CLAUDE.md`, `AGENTS.md`, rules and skills.
- **Settings changed from the shipped defaults:**
  - **TDMCP:** OAuth off and the server turned on, as its docs describe for a silent local client.
  - **Envoy:** connected over its direct HTTP route, not its stdio bridge, whose `launch_td` would start the newest installed TouchDesigner (here an alpha).
- **Checks fixed after the first competitor runs,** because each was narrower than its prompt. The fixes apply to every server:
  - **T04:** added annotations no longer count as changed operators.
  - **T02 and T04:** annotations no longer count as overlaps. Envoy's Embot mascot is drawn from them.
  - **T06:** tz is judged by its rate, so a Speed CHOP counts.
  - **T08:** the synced file moved into the project folder. TDMCP refuses by design to edit one outside it.
  - **T12 (2026-12-02):** ink is a thin dark stroke below 0.08 on 0.1% of the lit area, not black below 0.04 on
    1%. All three outputs had outlines when looked at closely; they were tinted, thin, and on a fabric that
    fills the frame. The reasoning is in its `check.py`.
- **Which results changed:** TDMCP's T04, Envoy's T02 and all three T12s were re-judged from their saved networks. TDMCP's T06 and T08 were run again, as run 2.
- **One run each:** the pass counts are within run-to-run noise. The cost gap is consistent, though: ours was the cheapest on 11 of the 12 trials.

## Writing a trial

A folder `specs/Tnn-slug/` with:

| File | Holds |
| --- | --- |
| `prompt.md` | what the user asks for. `{{root}}` becomes the trial's COMP path |
| `spec.json` | `title`, plus optional `budgetUsd` (default 2), `timeoutMin` (12) and `checkFrames` (0) |
| `setup.py` | `setup(root)` builds the starting scene, and may return a JSON-able dict for the check |
| `check.py` | `check(root, store)` returns `{'passed': bool, 'notes': [...]}`. An optional `sample(root, store)` runs first and returns more for `store`, then the runner waits `checkFrames` frames. `store['answer']` is the agent's final reply |
| `solution.py` | `solve(root)`, a reference fix, used only by `--validate`. It may return extra `store` entries |

Each file is self-contained: it runs in its own namespace with TouchDesigner's names, and never imports the code
under test. `--validate` must report `ok` for a new trial: the check fails on the untouched setup and passes after
`solve()`. It rebuilds each trial's COMP, so it replaces the work the last agent run left there; use `--only`.

## Baseline (2026-11-20, Opus 5.5 at xhigh, TD 2025.32820)

All ten passed. The eight small tasks took 3 to 14 tool calls, 17 to 63 seconds and $0.11 to $0.32 each (list-price
equivalent). The two open-ended builds were another scale:

- **T09 fabric:** 97 calls (61 `td_execute`, 10 previews), 14 minutes, $5.54. A 90×90 GPU cloth (GLSL POPs in a
  Feedback POP loop, 48 constraint passes a frame) on a brass stand, with three lights and shadows. It left ten docked
  DATs behind when it moved their GLSL hosts by script (see `live/PROBES.md`, Layout).
- **T10 fluid:** 80 calls (56 `td_execute`, 7 previews), 17 minutes, $5.69. A full velocity, pressure and dye solver
  in 36 GLSL TOPs with three Feedback TOPs. Unprompted, it measured its pressure solve against an exact one and
  replaced it.

Most work went through `td_execute`. That's the baseline the later phases' `td_build`, `td_view` and layout tools are
meant to bring down.

**These runs loaded the global `CLAUDE.md`**, before the runner excluded it. Following its knowledge-vault section,
T03 tried a Bash search of the vault (its one failed call), and T09 and T10 read the vault and wrote notes into it
through `td_execute` (9 and 10 of their calls). Re-run them before comparing call counts with a later phase.
