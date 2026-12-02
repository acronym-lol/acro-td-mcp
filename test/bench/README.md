# Benchmark

What the MCP server costs the model (bytes it reads) and TouchDesigner (time). It runs against the isolated test
TouchDesigner only, behind the same guard as the live tests (`test/live/lib/guard.ts`).

```
ACRO_TD_LIVE=1 npm run bench -- --label phase1        # writes results/phase1.json, prints the gate
ACRO_TD_LIVE=1 npm run bench -- --save-baseline       # rewrites baseline.json
```

Run it on an otherwise idle test TouchDesigner. Trial scenes left running in `/trials` skew the frame times, so
delete that COMP first.

## What it measures

| Measure | How |
| --- | --- |
| Bundle size | `dist/index.js` on disk |
| Model bytes | what the model reads at connect: the server's instructions plus each tool's name, description and input schema (`test/unit/helpers/model-bytes.ts`). The raw `tools/list`, which adds titles, annotations and SDK fields the model never sees, is shown too |
| Startup | spawn the bundle to the first `tools/list`, median of 5 |
| Per-tool latency and reply size | 30 calls per tool on fixed fixtures in `/mcp_test`: median, 95th percentile, reply bytes |
| Frame time | a Perform CHOP recorded by a Trail CHOP over 600 idle frames, then during 100 back-to-back calls |
| Idle cooks | which `/AcroMCP` operators cook over 300 idle frames, and the Web Server DAT's cook time |

The idle windows are waited out by the clock, with nothing sent to TouchDesigner until they end. Waiting with
`td.waitFrames()` polls every 20 ms, so about half the "idle" frames answered a request, and the median flipped
between idle cost and request cost depending on timing.

## The gate

A phase passes when, against `baseline.json`:

- the bytes the model reads are no higher;
- each tool's reply is no more than 5% larger (replies carry live numbers, so they drift a little);
- each read-only tool's median latency is at most one frame above the baseline;
- no `/AcroMCP` operator cooks while idle that didn't before, and the Web Server DAT's idle cook time hasn't risen
  (within 50% or 0.01 ms, whichever is larger);
- the worst frame's CPU time during the 100-call burst is at most 1.2 times the baseline's. CPU time, not wall time:
  a TouchDesigner that runs vsynced reports every frame's wall time as about 16.7 ms.

The frame lines depend on the machine as much as the code, so when they fail, run the old and new extension
against the same TouchDesigner, minutes apart (see the 2026-11-23 results below) before blaming the code.

## Baseline (phase 0, 2026-11-20, TD 2025.32820 at 60 fps)

Phase 0 changed no behaviour, so its numbers stand for the pre-rework server.

- **Every call takes exactly one frame** (16.7 ms median). The Web Server DAT answers once per frame, so latency
  is set by the frame rate, not by the work. 100 back-to-back calls took 101 frames.
- **Each request costs TouchDesigner about 1.5 ms of frame time**: the median frame went from 3.7 ms idle to 5.3 ms
  while answering one trivial `td_execute` per frame.
- **Idle**: only the Web Server DAT cooks, at about 0.007 ms a frame.
- `tools/list` plus instructions: 10,003 bytes. `td_guide` replies are the largest by far (17 KB for `operators`).

## After phases 1 to 4 (2026-11-23, TD 2025.32820, a freshly started test instance)

- **The model reads 7,589 bytes, against 7,909,** including the new 700-byte instructions. The raw `tools/list` grew
  from 10,003 to 10,575 bytes, all of it titles and annotations the model doesn't read.
- **Replies are smaller** for every tool but two:
  - `td_execute` 58 against 157 bytes, `td_children` 171 against 359, `td_layout` 223 against 521.
  - `td_health` grew to 346 bytes on purpose: the saved-with build, frame rate, playing, perform mode and Follow.
  - `td_guide operators` grew to 18.7 KB: the guide now lists all 686 operator types, each checked.
- **Latency is unchanged**: one frame per call.
- **Idle:** the Web Server DAT is still the only `/AcroMCP` operator that cooks, at 0.004 ms a frame.
- **Frame CPU matches the old code on the same machine.** On this day the machine was noisier than for the
  baseline (idle p95 around 8–10 ms against 4.9), so the burst's worst frame failed the 1.2× line against the
  baseline's numbers. Phase 0's extension, swapped in and measured against the same TouchDesigner minutes apart,
  gave the same picture or slightly worse:

  | Frame CPU (ms) | Phase 0 code | Current code |
  | --- | --- | --- |
  | idle median / p95 / max | 4.9 / 9.8–10.1 / 15–17.5 | 4.3–4.5 / 7.9–9.2 / 12–14.5 |
  | 100-call burst median / p95 / max | 5.5–6.1 / 7.9–12.4 / 9.9–17.4 | 4.8 / 7.1–9.9 / 10.6–14.2 |

- **A regression found and fixed on the way:** the new-operator scan added in this rework made two passes over
  every operator on every `td_execute` (2.2 ms on 5,870 operators). It now runs only for code that names a method
  that makes operators (`create`, `copy`, `copyOPs`, `loadTox`, `paste`); a read is back to 0.025 ms inside TD.

## Release check (2026-12-02, TD 2025.32820, a freshly started test instance)

- **The model reads 7,880 bytes, against 7,909 before the rework.** The layout work (annotations, rows, Selects)
  had taken it to 8,024. 144 bytes came back from parameter descriptions that only repeated the parameter's name
  (`path` as "Operator path", `clicks` as "Default 1"). The unit test's budget is now 7,880.
- **Replies and latency are as on 2026-11-23:** one frame per call, 101 frames for 100 calls. `td_health` (364
  bytes) and `td_guide` (18.7 KB) are over the baseline for the reasons given above.
- **Idle:** the Web Server DAT is still the only `/AcroMCP` operator that cooks, at 0.004 ms a frame.
- **Frame CPU per request is unchanged.** The machine was noisier than for the baseline (idle median 7.4 ms against
  3.7), so the burst's worst frame failed the 1.2× line again (14.3 against 6.3 ms). But a request still adds about
  1.6 ms of frame CPU (burst median 9.1 against idle 7.4; the baseline's was 1.5), and the burst's worst frame is
  barely above the idle worst (13.6 ms).
- **Wait for a new test TouchDesigner to settle.** This scene takes over three minutes to load, and a run started
  while its shaders were still compiling measured a 25 ms idle median.
