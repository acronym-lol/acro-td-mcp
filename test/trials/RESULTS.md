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
| 2026-11-23 | rework | a527e45 | claude-opus-5-5 (xhigh) | 2025.32820 | T01 | pass | 7 | 0 | 8 | $0.108 | 13s | yes | 0 | output mean 0.50, std 0.29 |
| 2026-11-23 | rework | a527e45 | claude-opus-5-5 (xhigh) | 2025.32820 | T01 | pass | 7 | 0 | 8 | $0.053 | 11s | yes | 0 | output mean 0.50, std 0.29 |
| 2026-11-23 | rework | a527e45 | claude-opus-5-5 (xhigh) | 2025.32820 | T01 | pass | 7 | 0 | 8 | $0.050 | 11s | yes | 0 | output mean 0.50, std 0.29 |
| 2026-11-23 | rework | a527e45 | claude-opus-5-5 (xhigh) | 2025.32820 | T02 | pass | 13 | 0 | 14 | $0.126 | 29s | yes | 0 | radius driven by analyze1 |
| 2026-11-23 | rework | a527e45 | claude-opus-5-5 (xhigh) | 2025.32820 | T02 | pass | 12 | 0 | 13 | $0.101 | 29s | yes | 0 | radius driven by analyze1 |
| 2026-11-23 | rework | a527e45 | claude-opus-5-5 (xhigh) | 2025.32820 | T02 | pass | 13 | 0 | 14 | $0.123 | 35s | yes | 0 | radius driven by analyze1 |
| 2026-11-23 | rework | a527e45 | claude-opus-5-5 (xhigh) | 2025.32820 | T03 | pass | 16 | 0 | 17 | $0.241 | 49s | yes | 0 | feedback1 -> comp1: peak 1.00, mean 0.01, change 0.0146 |
| 2026-11-23 | rework | a527e45 | claude-opus-5-5 (xhigh) | 2025.32820 | T03 | pass | 18 | 0 | 19 | $0.266 | 57s | yes | 0 | feedback1 -> trail_comp: peak 1.00, mean 0.02, change 0.0196 |
| 2026-11-23 | rework | a527e45 | claude-opus-5-5 (xhigh) | 2025.32820 | T03 | pass | 15 | 0 | 16 | $0.225 | 50s | yes | 0 | feedback1 -> comp1: peak 1.00, mean 0.02, change 0.0127 |
| 2026-11-23 | rework | a527e45 | claude-opus-5-5 (xhigh) | 2025.32820 | T04 | pass | 9 | 0 | 10 | $0.138 | 34s | yes | 0 | tidy, same wiring, docks attached |
| 2026-11-23 | rework | a527e45 | claude-opus-5-5 (xhigh) | 2025.32820 | T04 | pass | 11 | 0 | 12 | $0.184 | 48s | yes | 0 | tidy, same wiring, docks attached |
| 2026-11-23 | rework | a527e45 | claude-opus-5-5 (xhigh) | 2025.32820 | T04 | pass | 8 | 0 | 9 | $0.086 | 19s | yes | 0 | tidy, same wiring, docks attached |
| 2026-11-23 | rework | a527e45 | claude-opus-5-5 (xhigh) | 2025.32820 | T05 | pass | 4 | 0 | 5 | $0.048 | 14s | yes | 0 | max 0.5274 (truth 0.5274); brightness 0.3686 (truth 0.3686) |
| 2026-11-23 | rework | a527e45 | claude-opus-5-5 (xhigh) | 2025.32820 | T05 | pass | 3 | 0 | 4 | $0.042 | 12s | yes | 0 | max 0.5274 (truth 0.5274); brightness 0.3686 (truth 0.3686) |
| 2026-11-23 | rework | a527e45 | claude-opus-5-5 (xhigh) | 2025.32820 | T05 | pass | 3 | 0 | 4 | $0.043 | 12s | yes | 0 | max 0.5274 (truth 0.5274); brightness 0.3686 (truth 0.3686) |
| 2026-11-23 | rework | a527e45 | claude-opus-5-5 (xhigh) | 2025.32820 | T06 | pass | 15 | 0 | 16 | $0.131 | 24s | yes | 0 | 1 tz follows time: ok; 2 opacity bound to Fade: ok; 3 brightness reset: ok; 4 noise type: ok; 5 timer started: ok |
| 2026-11-23 | rework | a527e45 | claude-opus-5-5 (xhigh) | 2025.32820 | T06 | pass | 12 | 0 | 13 | $0.088 | 20s | yes | 0 | 1 tz follows time: ok; 2 opacity bound to Fade: ok; 3 brightness reset: ok; 4 noise type: ok; 5 timer started: ok |
| 2026-11-23 | rework | a527e45 | claude-opus-5-5 (xhigh) | 2025.32820 | T06 | pass | 15 | 0 | 16 | $0.121 | 23s | yes | 0 | 1 tz follows time: ok; 2 opacity bound to Fade: ok; 3 brightness reset: ok; 4 noise type: ok; 5 timer started: ok |
| 2026-11-23 | rework | a527e45 | claude-opus-5-5 (xhigh) | 2025.32820 | T07 | pass | 15 | 0 | 16 | $0.128 | 33s | yes | 0 | total '65', expected '65' |
| 2026-11-23 | rework | a527e45 | claude-opus-5-5 (xhigh) | 2025.32820 | T07 | pass | 16 | 0 | 17 | $0.102 | 26s | yes | 0 | total '65', expected '65' |
| 2026-11-23 | rework | a527e45 | claude-opus-5-5 (xhigh) | 2025.32820 | T07 | pass | 13 | 0 | 14 | $0.094 | 25s | yes | 0 | total '65', expected '65' |
| 2026-11-23 | rework | a527e45 | claude-opus-5-5 (xhigh) | 2025.32820 | T08 | pass | 7 | 0 | 8 | $0.050 | 14s | yes | 0 | DAT correct; file correct |
| 2026-11-23 | rework | a527e45 | claude-opus-5-5 (xhigh) | 2025.32820 | T08 | pass | 6 | 0 | 7 | $0.044 | 11s | yes | 0 | DAT correct; file correct |
| 2026-11-23 | rework | a527e45 | claude-opus-5-5 (xhigh) | 2025.32820 | T08 | pass | 6 | 0 | 7 | $0.046 | 13s | yes | 0 | DAT correct; file correct |
| 2026-11-23 | rework | a527e45 | claude-opus-5-5 (xhigh) | 2025.32820 | T09 | pass | 117 | 2 | 118 | $3.685 | 568s | yes | 0 | 82 POPs; normal1: 6643 points, moving (max 0.749), 16 of 1108 sampled points still; renders: out1 1920x1080 (change 0.0193) + 3 unchanging TOPs |
| 2026-11-23 | rework | a527e45 | claude-opus-5-5 (xhigh) | 2025.32820 | T09 | pass | 106 | 5 | 107 | $3.502 | 649s | yes | 0 | 83 POPs; normal1: 6120 points, moving (max 0.937), 15 of 1020 sampled points still; renders: out1 1920x1080 (change 0.0165) + 3 unchanging TOPs |
| 2026-11-23 | rework | a527e45 | claude-opus-5-5 (xhigh) | 2025.32820 | T09 | pass | 108 | 5 | 109 | $3.149 | 562s | yes | 0 | 58 POPs; sim_out: 9900 points, moving (max 0.314), 10 of 1100 sampled points still; renders: out1 1920x1080 (change 0.0066) + 3 unchanging TOPs |
| 2026-11-23 | rework | a527e45 | claude-opus-5-5 (xhigh) | 2025.32820 | T10 | pass | 53 | 0 | 54 | $1.363 | 346s | yes | 0 | 3 Feedback TOPs, 8 GLSL TOPs; renders: out1 1280x720: peak 1.00, std 0.126, 0% white, change 0.0405 |
| 2026-11-23 | rework | a527e45 | claude-opus-5-5 (xhigh) | 2025.32820 | T10 | pass | 86 | 0 | 87 | $2.660 | 638s | yes | 0 | 3 Feedback TOPs, 9 GLSL TOPs; renders: out1 1920x1080: peak 1.44, std 0.235, 0% white, change 0.1491 |
| 2026-11-23 | rework | a527e45 | claude-opus-5-5 (xhigh) | 2025.32820 | T10 | pass | 101 | 0 | 102 | $3.064 | 715s | yes | 0 | 2 Feedback TOPs, 7 GLSL TOPs; renders: out1 1920x1080: peak 1.00, std 0.217, 0% white, change 0.0866 |
| 2026-11-23 | rework | a527e45 | claude-opus-5-5 (xhigh) | 2025.32820 | T11 | pass | 83 | 0 | 84 | $2.867 | 577s | yes | 0 | reads the fluid: fluid_in.top; not counted: glyph_metrics 32x32: peak 1.00, 2% white, change 0.0000, contrast 0.78 (fluid 0.10), 0 hue bands (0% coloured); renders: out1 1920x1080: peak 2.65, 0% white, change 0.0246, contrast 0.34 (fluid 0.10), 12 hue bands (11% coloured) |
| 2026-11-23 | rework | a527e45 | claude-opus-5-5 (xhigh) | 2025.32820 | T11 | **fail** | 45 | 2 | ? | ? | 371s | ? | ? | TouchDesigner crashed: the GPU timed out (Windows TDR, nvlddmkm 153) on call 45, just after the agent wired its two-buffer GLSL TOP into its full-resolution shader. TD showed "Vulkan Device Error ... Exiting." and hung; run stopped by hand, cost not recorded |
| 2026-11-23 | rework | a527e45 | claude-opus-5-5 (xhigh) | 2025.32820 | T11 | pass | 91 | 1 | 92 | $2.423 | 511s | yes | 0 | reads the fluid: src.top; renders: out 1920x1080: peak 2.20, 0% white, change 0.0222, contrast 0.41 (fluid 0.10), 9 hue bands (12% coloured) |
| 2026-11-23 | rework | a527e45 | claude-opus-5-5 (xhigh) | 2025.32820 | T12 | **fail** | 132 | 4 | 133 | $4.245 | 766s | yes | 0 | reads the fabric: src.top; not counted: out1 1920x1080: peak 1.04, 0% white, change 0.0109, 21 colours cover 80% of the lit fabric (render 103), ink on 0% of it, 0% of the ink along edges; not counted: gbuf_stand_depth 1920x1080: peak 12.25, 0% white, change 0.0000, 59 colours cover 80% of the lit fabric (render 103), ink on 98% of it, 10% of the ink along edges; no output looks like moving, cel-shaded colour with ink lines |
| 2026-11-23 | rework | a527e45 | claude-opus-5-5 (xhigh) | 2025.32820 | T12 | pass | 57 | 1 | 58 | $2.172 | 484s | yes | 0 | reads the fabric: src.top; renders: out1 1920x1080: peak 0.92, 0% white, change 0.0022, 28 colours cover 80% of the lit fabric (render 94), ink on 1% of it, 100% of the ink along edges |
| 2026-11-23 | rework | a527e45 | claude-opus-5-5 (xhigh) | 2025.32820 | T12 | **fail** | 35 | 9 | 36 | $0.950 | 763s | ? | ? | TouchDesigner crashed: the GPU timed out (Windows TDR, nvlddmkm 153) on call 26 of 35, td_set_par giving the agent's new bilateral GLSL TOP (radius 4, 3 passes, 1920x1080) its uniforms. TD showed "NVIDIA Driver Error ... will likely be frozen" and froze; the other 9 calls and errors are the agent waiting on it |
