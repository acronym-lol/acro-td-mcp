# Changelog

All notable changes to this project will be documented in this file.

## [2.0.1] - 2026-12-15
- `td_help` reads pages it used to garble. 33 of them, Audio Binaural CHOP and Ncam TOP among them, came out as one long parameter with no sections
- `td_help` formats POP parameters like the other families, and code samples no longer have HTML tags in them
- Updated node-html-parser to 9.0.22 for the css-what security alerts. The license list includes the packages it bundles

## [2.0.0] - 2026-12-02
- **Breaking, for anything that names tools or their inputs** (an agent reads the new list when it connects, but allow-lists, scripts and prompts that name tools need updating):
  - `td_top_preview` and `td_panel_preview` are replaced by `td_view`.
  - `td_get_par` is now part of `td_op` (`pars`, `type`).
  - `td_pane` and `td_selection` are now `td_editor`.
  - `td_bounds` and `td_find_empty` are now part of `td_layout` (`space`).
  - `td_set_par` takes a map, `pars`, instead of `name` and `value`.
  - `td_panel_click` takes `clicks` and `button` instead of `clickCount` and three button flags.
  - A failure is now a failed call, not a normal result that holds the error.
- **`td_set_par` takes a map** (`pars`), set in one undo step.
  - A value is a constant (a menu takes an item's name or label), `{expr}`, `{bind}`, `{reset: true}`, `{pulse: true}` or `{unbind: true}`.
  - A sequence's name takes a list of blocks, e.g. `vec: [{name: "uTime", valuex: {expr: "absTime.seconds"}}]`, and sets the block count.
  - A wrong name gets the closest real ones, and a bad menu item the closest items.
  - If some fail, the call fails and says which were set.
- **`td_get_par` is now part of `td_op`:**
  - `pars` (a name pattern such as `resolution*` or `tx ty`) gives the matching parameters in full: value, default, label, style, page, menu items with their labels, limits, and any expression, bind or export.
  - `type` instead of a path gives an operator type's parameters before one exists. It reads them from a probe operator that's made once in a component that doesn't cook, and removed two frames later. A parameter whose value can't be worked out there (a Select DAT's row range) gives its error instead.
- **New `td_dat` reads and edits DATs:**
  - It reads text by lines or a table by rows.
  - It replaces everything or a range of lines, or finds and replaces every match. Finding nothing is a failed call.
  - A DAT synced to a file keeps the file's line endings; TouchDesigner otherwise rewrites the file with CRLF.
  - Each edit is one undo step. TouchDesigner doesn't record DAT text by itself, so the step carries its own undo.
- **New `td_perf`:** the frame rate and frame time, how many operators under a path cooked lately, and the slowest of them, with CPU and GPU time.
- **`td_help` is easier on context:**
  - `section` returns one part of a page, such as Parameters.
  - Long pages are cut at 12,000 characters with a list of their sections.
  - `live` lists a class's Python members, with the first line of each one's documentation, from the running TouchDesigner.
- **New `td_build` makes a group of operators in one call and one undo step:** create, set parameters (values, expressions or binds, with menus by item name or label), and wire.
  - Everything is checked before anything changes: names, types (with the closest names for a typo), and inputs. Wires stay within one network.
  - An operator that already exists with the same name and type is updated rather than duplicated, so running a build again is safe.
  - New operators are laid out tidily, just right of whatever feeds them or in clear space, with docked DATs under their host.
  - If a setting fails, the rest is still built, and the failed call lists what to fix.
- **New `td_arrange` tidies a network,** or just named operators in it:
  - wired operators in columns left to right, each source just left of what it feeds;
  - wires kept off operators: a wire that skips columns keeps a lane clear, long wires run straight, and each docked row runs to whichever side of its host keeps wires off it. On the trial networks, wires crossing docked DATs fell from 47 to 5 and wires crossing other operators from 114 to 0;
  - docked DATs back under their host, in TouchDesigner's order;
  - unwired operators in rows underneath;
  - for a whole network, each annotation's operators together inside it, and the annotation resized around them;
  - annotations in rows like text, in the order data flows between them, no wider than about twice the height.
    Frames in a row line up at the top and match heights;
  - to let the rows wrap, a Select of the source stands in for each wire that would run back, in the group it
    feeds. Only when that comes out tidier, and in one undo step. On the trial networks, our fluid simulation went
    from 6.4:1 wide to 1.1:1 with 3 Selects, with no wire over an operator or a title. `selects: false` keeps the
    wires, so a long chain of groups stays one row, and the reply then says what Selects would do.
- **`td_build` frames groups with annotations** (`annotate`: a title, an optional body and colour, and the operators):
  - each group is laid out together inside its annotation, which is sized for its title and body;
  - colours are muted named ones (`blue`, `green`, `amber`, ...), one per kind of work; a new annotation without
    one takes the next colour not used in the network;
  - a re-run with the same title updates it, and `ops` can be left out to frame operators that already exist;
  - operators that are spread out when they're framed (a network arranged first and annotated last) get the
    whole network laid out again in rows, as `td_arrange` does;
  - the annotation remembers what it frames, so `td_arrange` keeps exactly those operators inside it;
  - the build stays one undo step, though making an annotation ends TouchDesigner's undo block.
- **New `Annotate` toggle** on the MCP page, on by default. Off, `td_build` skips annotations and says so; `td_health` reports it.
- **The instructions ask agents to put notes in annotations,** one per functional group, rather than in text DATs.
- **Every write reports a check:** `td_execute`, `td_set_par`, `td_build` and `td_arrange` say when what they made or changed overlaps something, was left at 0,0, has a docked DAT far from its host, or has an error. New operators are cooked first, so their errors show at once.
- **`td_children` filters** by type (`TOP`, `noiseTOP` or part of a name such as `glsl`) and by name pattern. With `wires` it lists each operator's inputs, in signal order.
- **`td_layout` absorbs `td_bounds` and `td_find_empty`:** its list now includes each docked operator's host, and `space` finds a clear spot of a given size.
- **`td_pane` and `td_selection` are now `td_editor`,** which also says which operator is current.
- **New `td_view` shows any operator, replacing `td_top_preview` and `td_panel_preview`** (a breaking change).
  - The image comes back in the reply for the model to see, so no second call is needed to open a file.
  - A TOP is captured in the same request, through a new `view_select` TOP in the component, at 256, 512 or 1024 pixels on its long side, as a JPEG of about 15 KB at 512.
  - Anything else (a CHOP, SOP, DAT or panel) is captured through its viewer as a PNG a few frames later.
  - A note says when the image is all black, one flat colour, or transparent.
  - `delay_frames` waits first, `pulse` presses parameters such as a reset first, and `save` returns a file path instead.
  - Waits run on the UI clock, so they work while the timeline is paused.
- **New `td_values` gives numbers instead of pictures:**
  - a TOP's mean, range and a grid of cell colours;
  - each CHOP channel's minimum, maximum, mean and last value;
  - point and primitive counts for SOPs and POPs;
  - a DAT's first rows;
  - a component's children by family.
  `compare_to` gives the difference from another operator of the same family.
- **`td_panel_click` takes `clicks` and a `button` name** in place of three button flags.
- **Follow, on by default:** the network editor follows the agent's work. After a write, the first network editor pane glides to the operators it made or changed, moving into their network if needed. It waits two frames on the UI clock, so it works while the timeline is paused, and it stops gliding when you pan or zoom. `Follow` and `Follow Time` on the new MCP page turn it off or change the glide's length, which holds at any frame rate.
- **One undo step per call:** every call that changes TouchDesigner is now one undo step named after its tool (`AcroMCP: td_execute`, `AcroMCP: td_set_par`, `AcroMCP: td_panel_click`), so Ctrl+Z takes back a whole call. Before, nothing AcroMCP changed could be undone. Reads add no steps.
- **`td_execute` runs code like a notebook cell:** the code shares one namespace, so its functions and comprehensions see its own names (before, they failed with NameError). The last line's value comes back when it's an expression. `me`, relative `op()` paths and `parent()` work from `from_op`. A failure comes back as a failed call with a traceback that starts at the code's own lines, plus anything printed before it, instead of a normal result holding AcroMCP's frames.
- **Every failure is a failed call:** any error from TouchDesigner, and any request it takes over 60 seconds to answer, is now marked as an error, so agents stop treating it as success. `ACRO_TD_MCP_TIMEOUT_MS` changes the limit.
- **Missing names get suggestions:**
  - A missing operator says where its path stops matching and lists the closest names there.
  - A wrong parameter name lists the closest real ones.
- **`td_op` is short:** it returns wires, flags, size, problems, the component's custom parameters, and only the parameters changed from their defaults, with expressions, binds and exports shown alongside their values. `all: true` lists every parameter. It replaces the full TDJSON dump.
- **`td_errors` finds the problems that were invisible before:**
  - It adds Python script errors, such as a failing DAT Execute callback.
  - For a failed GLSL shader, it adds the compile log.
  - It compiles GLSL operators that nothing has displayed yet, so their errors can't hide.
  - When run from the root, it leaves TouchDesigner's own networks out.
- **`td_health` says more:** it adds the build the project was saved with, the frame rate, whether the timeline is playing, perform mode, whether Follow is on, and the Samples folder.
- **The MCP server introduces itself:** it now sends a short set of instructions naming the traps that cost agents the most calls, and labels each tool as reading or changing TouchDesigner. Tool descriptions are shorter and replies are compact JSON, so the tool list is smaller than before even with the instructions.
- **Fixes:**
  - The server talks to `127.0.0.1` instead of `localhost`, which could resolve to an IPv6 address TouchDesigner doesn't listen on.
  - On builds from 2025.33060 on, the Web Server DAT listens on `127.0.0.1` only.
  - A session started in a subfolder of a git worktree now picks the worktree's TouchDesigner, not the main checkout's.
  - `td_help` reads the offline help of the TouchDesigner that's running, wherever it's installed.
  - `td_panel_preview` works while the timeline is paused.
  - The server reports AcroMCP's version.

## [1.2.1] - 2026-11-03
- Updated the MCP server's dependencies (MCP SDK 1.32, zod 4, esbuild 0.28), so npm audit is clean. The server now builds from the module's own lockfile, and the bundle ships with dist/THIRD_PARTY_LICENSES.txt, the licenses of the packages built into it.

## [1.2.0] - 2026-11-02
- Multiple TD instances work on Windows: a new instance no longer drops a running one's registry entry and takes its port (an entry counts as stale only once its process has exited, and ports something is already listening on are skipped). The MCP server stays with the TD it picked, tracked by PID: it follows it to a new port, picks the same project up again after a restart, and never talks to a different TD that takes the old port.

## [1.1.0] - 2026-10-29
- Requests need the per-session token from the instance registry and must come from this machine with no Origin; POST bodies must be JSON. Port choice skips OS-reserved ports, and a reload keeps the port and token.

## [1.0.5] - 2026-06-09
- Updated changelog and version paths 

## [1.0.3] - 2026-03-25
- Add on exit to clean up old instances in temp file
