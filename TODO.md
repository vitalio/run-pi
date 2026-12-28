### 🔎 [REVIEW] F51: Enable auto_reopen by default

> - **Note:** auto_reopen defaults to on; off via flag or config; auto indicator unaffected; help, README, ADR and tests updated

Wish: a completed or archived session bound with `-s` is reopened without asking by default; turning auto-reopen on must not light the `auto` indicator in the tmux status line.

Affected: the `auto_reopen` default in `src/config.py`, the `--auto-reopen` help row in `src/cli.py`, the flag and config rows in `README.md`, the default in `docs/adr/0001-architecture.md` if it states one, tests in `tests/test_config.py` and `tests/test_cli.py`.

Acceptance criteria:
- With no flag and no config value, `auto_reopen` is `on`: a completed or archived session bound with `-s` is reopened without asking.
- `--auto-reopen off` and `auto_reopen = off` in the config still turn it off.
- With only `auto_reopen = on` (other auto settings off) the `auto` indicator stays off; a test covers it.
- `--help`, README and the ADR agree; the repository verification commands and `todo --check` pass.

---

### 🎯 [NEXT] F49: Host shell tab in the session workdir

> - **Depends on:** `F23`, `F44`, `F46`
> - **Note:** Bump: MINOR

Wish: besides the agent and run tabs, a third tab with a plain host terminal started in the session workdir, so the operator can run commands without leaving the session. First stage of `F27`.

Scope:
- Config key `shell` (on/off, default off) in `src/config.py`, with the matching flag, README and `--help` rows.
- The shell window is a normal tmux window (new-window with the workdir as start directory, `src/tmuxctl.py`) running the operator login shell on the host; it never goes through the broker and never receives tokens or socket paths in its environment.
- The `tabs` layout keeps the shell as a plain third window. Its placement inside the `split` layout belongs to the next stage; until then `split` may keep it as a separate tmux window.

Independence: the shell is not part of the session steps or the broker; commands typed there never become steps and its state is not shown by the activity indication.

Acceptance criteria:
- With shell on, a third tab starts in the workdir; with it off the session is unchanged.
- The shell environment carries no token or socket path.
- Tests with a stub tmux cover the emitted commands for shell on and off; README, `--help` rows and the help popup change together.

---

### 🎯 [NEXT] D5: Record the run window log replay decision in the architecture ADR

Problem: `docs/adr/0001-architecture.md` does not describe the replay of finished steps when a session is bound again, nor the `run` calls it relies on (`run --show SESSION --json`, `run --show <ref> --script|--out`), so the ADR no longer matches the behavior in `src/replay.py`.

Context: earlier features recorded their decisions in the ADR within the same change; F40 shipped the replay with README coverage only.

Impact: readers of the ADR miss the data source of the replay, its step order, the skipping of `proposed` steps, the tolerance to missing scripts or output, and the rejected alternative of re-rendered cards (which would need a new `run-block` feature).

Acceptance criteria:
- `docs/adr/0001-architecture.md` describes the replay of finished steps on binding with `-s`: the data source (`run --show SESSION --json`, `run --show <ref> --script|--out`), the step order, the skipping of `proposed` steps, and the tolerance to missing scripts or output.
- The ADR records the rejected alternative of re-rendered cards and why it would need a new `run-block` feature.
- The ADR matches the behavior in `src/replay.py` and `README.md`; `todo --check` passes.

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

### 🎯 [NEXT] F50: Expand and collapse the shell pane in the split layout

> - **Depends on:** `F49`
> - **Note:** Bump: MINOR

Wish: in the `split` layout the shell tab from `F49` is expanded and collapsed like the other drawn tabs. Second stage of `F27`.

Design (agreed): panes are expanded or collapsed (see the drawn tabs task). In `split` the shell pane, when expanded, always takes the right place; agent and run share the left place and the operator switches them by clicking their tabs (a click expands the tab in its place and collapses the one that held it). Collapsing the shell keeps its tab and its process; agent (left) and run (right) are shown again. While the shell is expanded the left place works like the single window of the `tabs` layout: `confirm` expands run and `reply` expands agent in the left place.

Focus with the shell expanded (agreed):
- Expanding the shell tab selects the shell pane.
- While the shell pane is the active pane, broker focus calls (`focus = auto`, `_focus` in `src/broker.py`) only switch which of agent and run is shown in the left place; the active pane stays the shell.
- Once the operator selects the left pane (tab click or tmux keys), focus calls move the focus again as usual.
- State labels, bells and goto keep working; goto is an explicit operator action and moves the focus.

Notes:
- Collapsed panes live in a hidden holding window and are moved with swap-pane or join-pane (`src/tmuxctl.py`); broker focus calls follow the moved panes by pane id.
- Config: key for the shell tab toggle (`src/config.py`).

Acceptance criteria:
- In `split` a click on the shell tab expands it in the right place and selects it, and a second click collapses it; agent and run return to their places; the shell process survives collapsing.
- With the shell expanded, clicks on agent and run switch the left place.
- With the shell expanded and active, confirm and reply switch the left place only and the shell stays the active pane; after the operator selects the left pane, they move the focus as usual.
- Tests with a stub tmux cover collapse and expand and the broker focus calls with the shell active and after the operator selects the left pane; README, `--help` rows and the help popup change together.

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

### 🎯 [NEXT] F41: Re-issue a pending step confirmation when a session is bound again

> - **Depends on:** `F40`, `D5`
> - **Note:** Bump: MINOR

Problem: if the session stopped on a card that waited for confirmation, the step stays in `run-block` with `outcome` `proposed` in its `meta.json`, but a resumed session never offers it again.

Required: on binding with `-s`, after the log replay, find a step in the `proposed` state and run it through the normal broker path so the same card is shown and the operator confirms or rejects it at that point.

Acceptance criteria:
- First check with a real pi and record the result in this task: what `pi --continue` does with a tool call that never got a result, and whether the agent receives the result of the re-issued step. Adjust the implementation to that behavior.
- Verify whether `run --show --json` exposes the step `outcome`; otherwise read `meta.json` through the supported interface only and note it.
- A pending `proposed` step is shown again with its card and its result reaches the agent; with no pending step nothing changes.
- Tests with a stub `run` cover pending and no-pending cases; `README.md` is updated.
- `docs/adr/0001-architecture.md` records the re-issue of a pending `proposed` step next to the replay decision.

---

### ⚪ [NEW] F47: Make the active pane title more noticeable in the split layout

> - **Depends on:** `F27`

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
