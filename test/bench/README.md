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
| `tools/list` bytes | the tool list plus the server's instructions, as the model receives them at connect |
| Startup | spawn the bundle to the first `tools/list`, median of 5 |
| Per-tool latency and reply size | 30 calls per tool on fixed fixtures in `/mcp_test`: median, 95th percentile, reply bytes |
| Frame time | a Perform CHOP recorded by a Trail CHOP over 600 idle frames, then during 100 back-to-back calls |
| Idle cooks | which `/AcroMCP` operators cook over 300 idle frames, and the Web Server DAT's cook time |

## The gate

A phase passes when, against `baseline.json`:

- the `tools/list` bytes are no higher;
- each tool's reply is no more than 5% larger (replies carry live numbers, so they drift a little);
- each read-only tool's median latency is at most one frame above the baseline;
- no `/AcroMCP` operator cooks while idle that didn't before, and the Web Server DAT's idle cook time hasn't risen
  (within 50% or 0.01 ms, whichever is larger);
- the worst frame during the 100-call burst is at most 1.2 times the baseline's.

## Baseline (phase 0, 2026-11-20, TD 2025.32820 at 60 fps)

Phase 0 changed no behaviour, so its numbers stand for the pre-rework server.

- **Every call takes exactly one frame** (16.7 ms median). The Web Server DAT answers once per frame, so latency
  is set by the frame rate, not by the work. 100 back-to-back calls took 101 frames.
- **Each request costs TouchDesigner about 1.5 ms of frame time**: the median frame went from 3.7 ms idle to 5.3 ms
  while answering one trivial `td_execute` per frame.
- **Idle**: only the Web Server DAT cooks, at about 0.007 ms a frame.
- `tools/list` plus instructions: 10,003 bytes. `td_guide` replies are the largest by far (17 KB for `operators`).
