### 🔎 [REVIEW] F56: Interrupt a running step from a host tmux key

> - **Note:** Interrupt key, ctl interrupt, step-pid tracking and SIGINT-safe broker implemented with tests and docs

Design: `docs/adr/0002-step-interrupt.md`.

- Bump: MINOR

Scope:
- `src/runcli.py`: `RunCli.execute` starts `run` with `subprocess.Popen` and reports the child pid before waiting; helpers to write, read and remove `step-pid` (pid and start time from `/proc/<pid>/stat`, atomic write) in the hold dir.
- `src/broker.py`: write `step-pid` before the step `run` call and remove it when the call returns, also on error.
- `src/launcher.py`: `serve_pane` ignores SIGINT; SIGHUP and SIGTERM still shut the broker down.
- `src/ctl.py`: new command `interrupt`: without `step-pid` print `no running step` via tmux `display-message` and exit 0; with a stale or mismatching start time send nothing; else send SIGINT to that pid only.
- `src/config.py`, `src/tmuxctl.py`: action `interrupt` in `BINDINGS`, keys `interrupt_key` (default `i`) and `interrupt_chord` (default none), duplicate checks, hint `i(nterrupt)`, `confirm-before` prompt `Interrupt the running step? (y/n)`, then `ctl interrupt`, `INTERRUPT` message and run window expand like hold; menu entry `interrupt` after `goto` in `MENU_ITEMS` with the shortcut from `interrupt_key` (fallback `i`) and the same confirmation.
- `ctl help`, `--help`, README tables and ADR 0001 key list updated together.

Acceptance criteria:
- Tests: `step-pid` exists exactly while the step `run` child runs and is gone after success, failure and exceptions.
- Tests: `ctl interrupt` sends SIGINT to the recorded pid, sends nothing without the file or on a start-time mismatch, and exits 0 in both no-op cases.
- Tests: SIGINT delivered to the serve-pane process does not stop the broker; SIGTERM does.
- Tests: binding, chord, menu entry and hint for `interrupt`; `interrupt_key` clashing with another key is rejected; `menu_items` accepts `interrupt`.
- The broker returns `outcome` and `output` from `--json-out` unchanged after an interrupt; without the document the existing `NOT RUN` path applies.
- `python3 build.py`, `python3 build.py --check`, `sh install.sh --yes >/dev/null` and the test suite pass; README tables match `--help`.

Requires `run` 0.79.0 or newer (SIGINT handling of a running step, see `docs/adr/0002-step-interrupt.md`); state this minimum in the README and the ADR 0001 consequences.
Manual check after the implementation, in a live session: a step `sleep 300`, then the interrupt key (or `run-pi ctl interrupt`) stops it, END STEP shows and the model gets `interrupted`; also Ctrl+Z in the run pane and then the key stops the stopped step; Ctrl+C in the run pane no longer closes the pane.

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

> - **Depends on:** `F50`, `F56`
> - **Note:** Bump: MINOR

Wish: in the split layout any pane, including the host shell pane, can be zoomed to the full screen and back. Closing stage of the host shell initiative: `F49` adds the shell tab, `F50` expands and collapses it in `split`.

Notes:
- Zoom is native tmux (resize-pane -Z, default prefix + z) once panes share one window; add it to the key help and optionally a configurable key (`src/config.py`, help popup in `src/tmuxctl.py`).

Acceptance criteria:
- Zoom and un-zoom work in the split layout for agent, run and an expanded shell pane, and are listed in the key help.
- Tests with a stub tmux cover the emitted commands; README, `--help` rows and the help popup change together.

---

### 🎯 [NEXT] F54: Three tab states shared by both layouts and a more visible prefix bar

> - **Depends on:** `F27`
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

> - **Depends on:** `F27`

Problem: in the split layout with shell = on, when the operator ends the expanded shell (exit), its pane closes while the hidden pane (run or agent) stays in the holding window, so the split window shows a single pane and the shell tab disappears; a click on the hidden tab still swaps it into the left place, but agent left and run right cannot come back. Context: shell expand and collapse in src/tmuxctl.py use swap-pane with a holding window. Impact: the session stays usable but the two-pane view is lost until restart.
