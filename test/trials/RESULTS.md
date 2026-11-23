# Trial results

One row per agent run, appended by `run.ts`. Raw transcripts and full summaries stay in `results/` (not committed).
Compare rows with the same model and TD build. A phase gate is 3 runs per trial.

**Tool calls** counts every call; **errors** counts the calls that came back as errors. **Tidy** means no
overlapping nodes and no docked operator left far from its host. **Leaks** counts operators created or destroyed
outside the trial's COMP, plus top-level operators whose parameters changed.

| Date | Label | Commit | Model | TD | Trial | Result | Tool calls | Errors | Turns | Cost | Time | Tidy | Leaks | Notes |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 2026-11-20 | baseline | 7b23d91 | claude-opus-5-5 (xhigh) | 2025.32820 | T01 | pass | 7 | 0 | 8 | $0.168 | 17s | yes | 0 | output mean 0.50, std 0.29 |
| 2026-11-20 | baseline | 7b23d91 | claude-opus-5-5 (xhigh) | 2025.32820 | T02 | pass | 9 | 0 | 10 | $0.156 | 27s | yes | 0 | radius driven by analyze1 |
| 2026-11-20 | baseline | 7b23d91 | claude-opus-5-5 (xhigh) | 2025.32820 | T03 | pass | 14 | 1 | 15 | $0.308 | 60s | yes | 0 | feedback1 -> comp1: peak 1.00, mean 0.03, change 0.0236 |
| 2026-11-20 | baseline | 7b23d91 | claude-opus-5-5 (xhigh) | 2025.32820 | T04 | pass | 7 | 0 | 8 | $0.317 | 63s | yes | 0 | tidy, same wiring, docks attached |
| 2026-11-20 | baseline | 7b23d91 | claude-opus-5-5 (xhigh) | 2025.32820 | T05 | pass | 3 | 0 | 4 | $0.113 | 17s | yes | 0 | max 0.5274 (truth 0.5274); brightness 0.3686 (truth 0.3686) |
| 2026-11-20 | baseline | 7b23d91 | claude-opus-5-5 (xhigh) | 2025.32820 | T06 | pass | 7 | 0 | 8 | $0.224 | 42s | yes | 0 | 1 tz follows time: ok; 2 opacity bound to Fade: ok; 3 brightness reset: ok; 4 noise type: ok; 5 timer started: ok |
| 2026-11-20 | baseline | 7b23d91 | claude-opus-5-5 (xhigh) | 2025.32820 | T07 | pass | 9 | 0 | 10 | $0.159 | 34s | yes | 0 | total '65', expected '65' |
| 2026-11-20 | baseline | 7b23d91 | claude-opus-5-5 (xhigh) | 2025.32820 | T08 | pass | 7 | 0 | 8 | $0.155 | 32s | yes | 0 | DAT correct; file correct |
| 2026-11-20 | baseline | 7b23d91 | claude-opus-5-5 (xhigh) | 2025.32820 | T09 | pass | 97 | 0 | 99 | $5.535 | 850s | no (0 overlaps) | 0 | 84 POPs; solve: 8100 points, moving (max 0.020), 11 of 1013 sampled points still; renders: out1 1920x1080 (change 0.0043) + 4 unchanging TOPs. Untidy: 10 docked DATs left behind when their GLSL hosts were moved by script |
| 2026-11-20 | baseline | 7b23d91 | claude-opus-5-5 (xhigh) | 2025.32820 | T10 | pass | 80 | 0 | 81 | $5.691 | 1004s | yes | 0 | 3 Feedback TOPs, 36 GLSL TOPs; renders: out 1920x1080: peak 1.20, std 0.070, 0% white, change 0.0377; velocity 512x288: peak 232.57, std 35.788, 0% white, change 8.4626 |
| 2026-11-21 | follow | c0e15ec+dirty | claude-opus-5-5 (xhigh) | 2025.32820 | T11 | pass | 39 | 0 | 40 | $2.094 | 444s | yes | 0 | reads the fluid: fluid_in.top; renders: out 1920x1080: peak 2.03, 0% white, change 0.0187, contrast 0.43 (fluid 0.11), 9 hue bands (8% coloured) |
| 2026-11-21 | follow-glide | c0e15ec+dirty | claude-opus-5-5 (xhigh) | 2025.32820 | T12 | pass | 76 | 1 | 77 | $3.385 | 711s | yes | 0 | reads the fabric: in_fabric.top; renders: out1 1920x1080: peak 1.00, 0% white, change 0.0228, 17 colours cover 80% of the lit fabric (render 105), ink on 2% of it, 100% of the ink along edges |
