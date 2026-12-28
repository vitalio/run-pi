### 🔎 [REVIEW] B16: Reopen of a completed session still asks with auto_reopen on

> - **Note:** Export auto_reopen as on/off, the values run documents; 1/0 were ignored by run so reopen always asked

Problem: with `auto_reopen = on` (the default since F51, `run-pi config` shows `auto_reopen default on`) the operator still gets the reopen question when the agent continues a completed or archived session. Likely cause (not verified): `build_env` in `src/runcli.py` exports `RUN_BLOCK_AUTO_CONFIRM_REOPEN` as `1`/`0`, while `run -h` (run 0.78.2) documents `RUN_BLOCK_AUTO_CONFIRM_REOPEN=off|on`.

Required first: confirm the cause against `run` (for example a reopen of a completed scratch session with each value); if the cause differs, record the finding in this task before fixing.

Acceptance criteria:
- With `auto_reopen = on` the broker reopen (`_reopen` in `src/broker.py`, `RunCli.reopen` in `src/runcli.py`) proceeds without the question; with `off` the question stays.
- The exported value matches the documented `run` contract; `tests/test_runcli.py` asserts the exact values for both settings.
- The ADR statement on the `auto_reopen` mapping in `docs/adr/0001-architecture.md` matches the code.
- `python3 build.py --check` and the test suite pass.

Finding (confirmed): `run --config` (run 0.78.2) reports `auto_confirm_reopen off (default)` for `RUN_BLOCK_AUTO_CONFIRM_REOPEN=1` and `=0`, and `on (env)` / `off (env)` for `on` / `off`; the exported `1` was ignored, so `run --reopen` always asked.

---

### 🎯 [NEXT] F55: Enable the host shell tab by default

> - **Note:** Bump: MINOR

Wish: the host shell tab is on by default, like `auto_reopen` since F51; today `shell` defaults to `off` (`src/config.py`, `run-pi config` shows `shell default off`), so the tab stays hidden unless a flag or config line enables it.

Affected: the `shell` default in `src/config.py`; the `--shell` help row in `src/cli.py` and README together; the `shell` row of the README config table; statements on the shell default in `docs/adr/0001-architecture.md`; `tests/test_config.py` and any test that expects the default off.

Acceptance criteria:
- A fresh launch without `shell` set resolves to `on` (`run-pi config` shows `shell default on`): `tabs` gets the third window `[2] shell`, `split` the collapsed shell tab.
- `--shell off` and `shell = off` in the config turn it off.
- `--help`, README and the ADR state the new default; the README help parity tests pass.
- `python3 build.py --check` and the test suite pass.

---

### 🎯 [NEXT] F54: Three tab states shared by both layouts and a more visible prefix bar

> - **Note:** Bump: MINOR

Problem: in `split` a collapsed tab (`COLLAPSED_TAB_STYLE`, `#6272a4` on `#44475a`) is hard to read, and both expanded tabs use the active style (`PANE_TAB_STYLE`), so the tab bar does not show which pane is active and does not match the pane titles (`PANE_TITLE_STYLE`). The prefix bar background (`PREFIX_BAR_BG`, `#343746` against `#282a36`) is barely visible.

Agreed:
- Three tab states, the same meaning in `split` and `tabs`, with two styles and a state glyph:
  - expanded and active: `CURRENT_TAB_STYLE` (purple), the same as the active pane title;
  - expanded and inactive: `TAB_STYLE`, the same as the inactive pane title;
  - collapsed: the same `TAB_STYLE` as expanded and inactive, told apart only by a glyph before the label (like minimized windows of a desktop OS). Every tab carries the glyph of its state; main candidate pair `▾` expanded / `▸` collapsed, fallback an ASCII pair (for example `-` / `+`) when the glyphs render wider than one cell. `COLLAPSED_TAB_STYLE` goes away.
- `split`: the style of an expanded tab follows whether its pane is the active pane. `tabs`: the current window is active, every other window is collapsed.
- While the prefix is held the bar background becomes `#6272a4`, and the keys that can be pressed next become bold underlined yellow `#f1fa8c` (new `DRACULA_YELLOW` constant); fallback: the current cyan. The prefix name label stays unchanged.
- The glyph pair and the key color are chosen by a live check in a real tmux; the task records the chosen ones.

Affected: style constants, `_TAB_LABEL`, `TAB_FORMAT`, `PANE_TAB_STYLE`, `SPLIT_TAB_FORMAT`, `look_commands` in `src/tmuxctl.py`; the status-line look and the split tab section in `README.md`; the help popup in `src/ctl.py` and the help text in `src/cli.py` where they mention the look; `docs/adr/0001-architecture.md` where it describes the tab look; `tests/test_tmuxctl.py`.

Acceptance criteria:
- In both layouts the tab bar shows the three states as agreed: active purple, inactive and collapsed in one style, collapsed told apart by its glyph; in `split` an expanded tab matches its pane title style for the active and the inactive pane.
- The glyphs keep the tab bar aligned (one cell each) in the live check.
- The prefix bar and key styles are the agreed ones; tabs keep their styles while the prefix is held.
- All styles come from the palette constants; tests with a stub tmux cover the emitted formats for every state in both layouts.
- README, `--help` and the help popup agree; `python3 build.py --check` and the test suite pass.

---

### 🎯 [NEXT] F53: Start a rule-only session when run-pi runs on a TTY without a bundle

> - **Note:** Bump: MINOR

Wish: run-pi can be started on its own like `run`: without `-s` and without a bundle on stdin it starts a rule-only session, so the agent gets the rules for working with the tool. Today `main` in `src/cli.py` fails with "bind a session with -s SESSION or pipe a bundle on stdin".

Affected: `main` in `src/cli.py`, `RunCli.start` in `src/runcli.py` (`run --start --confirm --json-out` without a bundle on the TTY), the `-s` help row in `src/cli.py` and README together, the launch statement in `docs/adr/0001-architecture.md`, tests in `tests/test_cli.py` and `tests/test_runcli.py`.

Acceptance criteria:
- Without `-s` and with stdin on a TTY, run-pi starts a rule-only session through `run --start` and launches the agent bound to it; cancelling the START SESSION card still exits with 130.
- A piped bundle still starts a session from it; an empty piped bundle still fails with the existing error.
- `--help`, README and the ADR describe the three start modes consistently; the README help parity tests pass.
- `python3 build.py --check` and the test suite pass.

---

### 🎯 [NEXT] D6: Design: tmux key that interrupts a running step

Wish: a tmux key after the prefix (like the hold key) interrupts a step that hangs in the run pane; the run pane, the broker and the session stay alive and the agent can continue. Observed: Ctrl+C in the run pane closes the whole run pane (likely the SIGINT also reaches the broker that runs the step as a child; not verified).

Agreed: the trigger is a host-side tmux binding through `run-pi ctl` like hold (`src/tmuxctl.py`, `src/ctl.py`); the container socket protocol gets no new action.

Open questions to settle:
- Which process gets which signal so only the step stops (the `run` child started by `RunCli.execute` in `src/runcli.py`, or the step process group), and how ctl learns its pid (for example a file in the hold dir written by `src/broker.py`).
- What `run` does on that signal during a step (recorded as failed or interrupted, END STEP shown or not); changes needed there go to the run-block backlog.
- What the model gets back from the interrupted call.
- Behavior when no step runs or a card waits for confirmation.
- Key name, default letter, chord and menu entry without clashing with existing keys (`src/config.py`).

Outcome: an ADR in `docs/adr/` with the agreed design and follow-up implementation tasks.

---

### 🎯 [NEXT] L1: Review AGENTS.md: remove implementation details

> - **Depends on:** `L2`
> - **Note:** Authoring rules released; review under them

Problem: AGENTS.md of this repository contains implementation details (source files, modules, functions, step-by-step behavior) that go stale on refactors and duplicate code, README and help text.

Outcome: AGENTS.md holds only what belongs in project agent guidance under the current authoring rules for such files: philosophy, invariants, negative constraints, boundaries and verification. Rationale that is removed stays available elsewhere in the repository in the form the project planner chooses, and no invariant is lost.

Acceptance criteria:
- AGENTS.md has no implementation inventories or walk-throughs.
- Nothing needed to work correctly on the project is lost.
- The repository verification commands and todo --check pass.

---

### 🎯 [NEXT] D4: Design: sticky pause when the context fill passes a threshold

Wish: when the agent context passes a threshold (for example 90% of a 300k token limit), run-pi sets a pause (hold) that lasts for the whole rest of the session, not for one step, so the operator can decide what to do before the context overflows.

Open questions to settle:
- What the `pi` extension API (`src/ext/run_tool.js`) actually exposes: current context size and model limit; not verified so far. If it exposes none, whether the limit comes from config instead.
- Config keys and flags: threshold in percent, an explicit token limit override; defaults and off state.
- How the extension reports the fill to the broker (a new field on the existing requests or a separate action) and the protocol and `ALLOWED_KEYS` consequences (`src/protocol.py`).
- Pause behavior: reuse the sticky hold of `src/ctl.py`, how it is shown in the status line, how the operator lifts it, and whether it triggers once per session.

Outcome: an ADR in `docs/adr/` with the agreed design and follow-up implementation tasks.

---

### 🎯 [NEXT] D3: Design: report the run card phase (confirm vs running) to run-pi

Problem: the run tab shows `[confirm]` for the whole time a step executes, and `[running]` flashes only before the card appears. In `src/broker.py` `_interactive` sets `confirm` before `cli.execute(...)` and `running` only after it returns, because the broker cannot tell when the operator confirmed the card. Parsing `run` output in run-pi is rejected as fragile: card rendering belongs to run-block (`AGENTS.md`).

Open questions to settle:
- How run-block signals the phase (state file, hook command, event on a descriptor) and which phases it reports: waiting for confirmation of START STEP, executing, waiting for confirmation of END STEP.
- Which of these changes belong to run-block and which to run-pi, and how run-pi behaves with a run-block that lacks the signal (fall back to the current behavior).
- How the phases map to tab states (`confirm`, `running`) and to the bell and goto keys.

Outcome: an ADR in `docs/adr/` with the agreed protocol, and follow-up tasks for run-pi and for the run-block backlog.

Follow-up wiring (agreed): run-pi follow-up tasks depend on `F41`, since both change the confirm path in `src/broker.py`; the design itself has no prerequisite.

---

### 🎯 [NEXT] F27: Pane zoom in the split layout with the host shell tab

> - **Depends on:** `F50`
> - **Note:** Bump: MINOR

Wish: in the split layout any pane, including the host shell pane, can be zoomed to the full screen and back. Closing stage of the host shell initiative: `F49` adds the shell tab, `F50` expands and collapses it in `split`.

Notes:
- Zoom is native tmux (resize-pane -Z, default prefix + z) once panes share one window; add it to the key help and optionally a configurable key (`src/config.py`, help popup in `src/tmuxctl.py`).

Acceptance criteria:
- Zoom and un-zoom work in the split layout for agent, run and an expanded shell pane, and are listed in the key help.
- Tests with a stub tmux cover the emitted commands; README, `--help` rows and the help popup change together.

---

### ⚪ [NEW] F47: Make the active pane title more noticeable in the split layout

> - **Depends on:** `F27`, `F54`

Wish: in `split` it is not clear enough which pane is active; only the title style (`PANE_TITLE_STYLE` in `src/tmuxctl.py`) marks it.

Tried and rejected:
- Background change (dim the inactive pane or tint the active one): a fixed color can conflict with the terminal palette (light themes, other dark themes).
- Accent border lines: tmux colors border cells next to the active pane, so the shared junction at the top lights up a part of the other pane's line.
- A marker before the name of the active pane (checked live): not liked.

Candidate (to check live first): the accent title bar of the active pane spans the full width of its top border line (`PANE_BORDER_FORMAT` in `src/tmuxctl.py`), the inactive title stays as it is; pane backgrounds and border lines stay unchanged. If it does not work in tmux or is not liked, cancel this task and keep the current title.

Live check of the candidate: `fill=` in the active title style (`#[... fill=<accent>]` in `pane-border-format`) works on tmux 3.4 but does not cover the full width of the line; a width-dependent pad (`#{p#{pane_width}:...}`) is not expanded by tmux 3.4. Deferred: the need for the change is not decided.

---

### ⚪ [NEW] B15: Check the dracula script highlighting on light terminal themes

Problem (not verified): README says the script view is highlighted by `pygmentize` with the `dracula` style (`src/scriptview.py`). If that style colors plain text near white (`#f8f8f2`) without a background, the text may be hard to read on a light terminal theme.

Required first: check the output on a light theme; if confirmed, agree on a fix (for example a configurable style or no highlighting) before scoping.

---

### ⚪ [NEW] F52: Restore the split places when an expanded shell exits

Problem: in the split layout with shell = on, when the operator ends the expanded shell (exit), its pane closes while the hidden pane (run or agent) stays in the holding window, so the split window shows a single pane and the shell tab disappears; a click on the hidden tab still swaps it into the left place, but agent left and run right cannot come back. Context: shell expand and collapse in src/tmuxctl.py use swap-pane with a holding window. Impact: the session stays usable but the two-pane view is lost until restart.
