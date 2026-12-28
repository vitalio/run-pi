### 🔎 [REVIEW] F42: Show a single accented auto marker in the status line instead of the full approval settings

> - **Note:** auto is an indicator label: bold dark text on an orange background in the status line; launch hint keeps details

Problem: the status line always shows the full approval settings (`auto-start: … | auto-end: … | auto-reopen: …`, plus `auto-max: N steps`), which takes too much space.

Required:
- The `ctl status` output (`live_status_text` in `src/ctl.py`) shows the word `auto` only when auto-start is not `off` or `auto_end_bytes` is above 0; auto-reopen does not count. With auto off, no auto marker is shown.
- `auto` is rendered bold in Dracula orange `#ffb86c`, defined as a new constant next to the other `DRACULA_*` colors in `src/tmuxctl.py`.
- `HOLD`, `HOLD all`, `HOLD all (auto limit reached)` and `auto N left` stay as they are.
- The launch hint (`hint_line` / `state_text` in `src/tmuxctl.py`) keeps the detailed settings.
- Details are read from the menu; showing `auto_max_steps` and `auto_allow` is out of scope here (covered by F25).

Acceptance criteria:
- Tests cover auto off, auto on via auto-start, auto on via auto-end, auto-reopen alone not showing `auto`, and the marker combined with HOLD and the remaining-steps counter.
- The status description in `README.md` and the tests in `tests/test_ctl.py` and `tests/test_tmuxctl.py` are updated together.
- `python3 build.py`, `python3 build.py --check`, the test suite and `todo --check` pass.

Clarification: `auto` is an indicator label — bold dark text (`DRACULA_BACKGROUND`) on an orange `#ffb86c` background, padded like the highlighted prefix name.

---

### 🎯 [NEXT] F40: Replay the run window log when a session is bound again

> - **Note:** Bump: MINOR

Problem: when a session is bound again with `-s`, the run window starts empty, so the earlier steps are not visible.

Required: at start of a bound session the run window prints the log of the finished steps in step order, each as the script and its captured output taken from the existing `run --show` calls (`RunCli.show` in `src/runcli.py`), as plain text without re-rendered cards; the replay is printed before the broker waits for the next step. No change in `run-block` is required. Full re-rendered cards would need a new `run-block` feature and are out of scope here; they belong to the `run-block` backlog if wanted.

Acceptance criteria:
- A resumed session shows every finished step (script and output) in order before the first new card; a new session shows nothing extra.
- A step without output or with a missing artifact does not abort the replay.
- Tests with a stub `run` cover the replay order and the empty-session case; `README.md` is updated.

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

---

### 🎯 [NEXT] F25: Show effective settings and their sources

> - **Depends on:** `F26`
> - **Note:** Bump: MINOR

Problem: the operator cannot see where run-pi settings come from (flag, config file, built-in default) or which config file is in use.

Required: a menu entry and a host command (for example "run-pi config") print every effective setting with its source and the config file path; secrets never appear.

Acceptance criteria:
- Output lists all keys of the config table with value and source.
- Tests cover flag, config and default sources.

---

### 🎯 [NEXT] F23: Optional side-by-side layout: agent pane left, run pane right

> - **Depends on:** `F28`, `F38`
> - **Note:** Bump: MINOR

Today the session has two windows (`0:agent`, `1:run`) and only one is visible, so the run card is hidden unless the user switches tabs. Add a config key `layout` (`tabs` default, `split`, `auto`): with `split`, one window holds the agent pane on the left and the run pane on the right (vertical divider, `split-window -h`), the agent pane focused at start. With `auto`, `split` is used when the terminal is at least `split_min_cols` columns wide at launch, otherwise `tabs`; the width is checked once at start (no re-layout on resize; a dynamic switch via a `client-resized` hook is a separate later task).

Decisions:
- `split_ratio`: config key, percent of the width taken by the agent pane, default 50, range 10-90; applied once at launch (`split-window -h -l <N>%` for the run pane).
- `split_min_cols`: config key, terminal columns at launch, default 160.
- Focus: at launch the tmux pane ids (`%N`, from `split-window -P -F "#{pane_id}"`) of the agent and run panes are recorded; in `tabs` the focus calls (HOLD, broker) keep `select-window`, in `split` they use `select-pane -t <id>`. Ids follow the pane content, which the later shell-window task relies on.
- Look in `split`: `pane-border-status top` with pane titles `agent` and `run`, carrying the same state labels (`[running]`, `[confirm]`) as the tab labels do in `tabs`; border colors come from the shared palette constants.
- Not verified yet: where the pane ids are stored for the broker and how the tab labels are updated today; settle both during implementation.

Acceptance criteria:
- `layout=tabs` behaves exactly as now.
- `layout=split` starts both panes in one window, agent left and focused at `split_ratio`; HOLD and the broker focus calls work with pane ids; pane titles show the state labels.
- `layout=auto` picks `split` or `tabs` by the launch width against `split_min_cols`; tests cover both sides of the threshold.
- `--dry-run`, README config table, `--help` rows and tests updated together.

---

### 🎯 [NEXT] F41: Re-issue a pending step confirmation when a session is bound again

> - **Depends on:** `F40`
> - **Note:** Bump: MINOR

Problem: if the session stopped on a card that waited for confirmation, the step stays in `run-block` with `outcome` `proposed` in its `meta.json`, but a resumed session never offers it again.

Required: on binding with `-s`, after the log replay, find a step in the `proposed` state and run it through the normal broker path so the same card is shown and the operator confirms or rejects it at that point.

Acceptance criteria:
- First check with a real pi and record the result in this task: what `pi --continue` does with a tool call that never got a result, and whether the agent receives the result of the re-issued step. Adjust the implementation to that behavior.
- Verify whether `run --show --json` exposes the step `outcome`; otherwise read `meta.json` through the supported interface only and note it.
- A pending `proposed` step is shown again with its card and its result reaches the agent; with no pending step nothing changes.
- Tests with a stub `run` cover pending and no-pending cases; `README.md` is updated.

---

### ⚪ [NEW] F27: Host shell window in the session workdir, pane zoom, and window-to-pane placement

> - **Depends on:** `F23`
> - **Note:** Bump: MINOR

Wish: besides the agent and run windows, a third window with a plain host terminal started in the session workdir, so the operator can run commands without leaving the session; and in the split layout, any pane can be zoomed to the full screen and back.

Notes for scoping:
- Zoom is native tmux (resize-pane -Z, default prefix + z) once two panes share one window; add it to the key help and optionally a configurable key.
- The shell window is a normal tmux window (new-window with the workdir as start directory) running the operator login shell on the host; it never goes through the broker and never receives tokens or socket paths in its environment.
- Placement: in the tabs layout it is a third tab. In the split layout the window cannot be shown in two places at once, so choosing which pane displays it means swapping it with the content of the chosen pane (swap-pane or join-pane) and swapping back; settle the UX (menu entries "Shell in left pane" / "Shell in right pane" / "Back") and make the focus calls of the broker follow the moved panes.
- Config: key shell (on/off, default off), key for the shell window, and a menu entry name for the session menu list.

Acceptance criteria:
- With shell on, a third window starts in the workdir; with it off the session is unchanged.
- Zoom and un-zoom work in the split layout and are listed in the key help.
- Tests with a stub tmux cover the emitted commands, the swap and swap-back, and the broker focus calls after a swap; README, --help rows and the help popup change together.

Independence: the shell window is not part of the session steps or the broker; commands typed there never become steps and its state is not shown by the activity indication.
