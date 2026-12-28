### 🔎 [REVIEW] F39: Cancel threshold auto-compaction from the run-pi extension

> - **Note:** Threshold auto-compaction canceled; verified against real pi

Problem: pi compacts the context automatically when the fill passes its threshold, but the operator tracks the context limit and wants no automatic compaction. pi has no flag for it, and the zrun wrapper builds its own pi command, so launcher flags or a settings directory would not reach it.

Required: in `src/ext/run_tool.js`, which both launch paths already load, handle `session_before_compact` and cancel it when `reason` is `threshold`; leave `manual` and `overflow` untouched. Describe the behavior in `README.md`.

Acceptance criteria:
- `tests/test_ext.py` covers cancel for `threshold` and no cancel for `manual` and `overflow`.
- Manual check with a real pi: after the threshold cancel the session continues without a compaction retry loop; the result is noted in the task.
- `python3 build.py --check` and the test suite pass.

Progress: extension handler, harness/tests and README section committed; the manual check with a real pi (threshold cancel, no compaction retry loop) is still pending and needs an operator-run pi session.

- Real-pi check (pi 1.11.0, offline localhost stub provider, contextWindow
  4000, reserveTokens 500, usage inflated to 3800 prompt tokens, 3 tool
  rounds): without the extension pi ran 3 threshold compactions with 3
  summarization requests; with `src/ext/run_tool.js` all 4 threshold
  compactions ended `aborted: true, willRetry: false`, the stub received no
  summarization request (4 requests: 3 tool calls + final), and the session
  completed normally (`agent_settled`, exit 0).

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

### 🎯 [NEXT] F32: Status line shows launch settings after session menu changes

> - **Depends on:** `F34`
> - **Note:** Bump: PATCH

Problem: the approval settings text in the status line (`auto-start`, `auto-end`, `auto-reopen`, `auto-max`) is built once at launch in `status_format` (`src/tmuxctl.py`), so after a per-session change from the menu it no longer matches the live state until restart.

Required: the live approval state text is printed by the `status` command of `src/ctl.py` from the hold directory state (the single source of truth, `switch_state`), which the status line already runs every second; `status_format` keeps only the key hints. The text format stays the one produced by `state_text`, built from the live values instead of the launch values.

Acceptance criteria:
- After toggling `auto-start`, `auto-end` or `auto-reopen` from the menu or `ctl set`, the status line shows the new value within one refresh without a restart.
- No second copy of the state is stored (no tmux user option).
- Tests in `tests/test_ctl.py` and `tests/test_tmuxctl.py` cover the live text and the launch-time status-right format; `README.md` and `--help` rows stay consistent.

---

### 🎯 [NEXT] F38: Dracula palette for the status line and the script preview

> - **Note:** Bump: PATCH

Problem: the prefix label has a dull olive background, the highlighted keys are black on a white block, and the script preview uses the default highlighting style.

Required: take the colors from the Dracula palette. In `src/tmuxctl.py` keep the palette as named constants and build every status style from them: bar `#282a36` (`#343746` while the prefix is held), inactive tab `#44475a`, text `#f8f8f2`, active tab `#bd93f9` with bold dark text, prefix label `#50fa7b` with bold dark text, next-key hints bold `#8be9fd` with underline and no background. In `src/scriptview.py` run `pygmentize` with `-O style=dracula` (format stays `terminal256`), retry without the style option when that fails, and keep the dim border lines.

Acceptance criteria:
- Status styles in `src/tmuxctl.py` reference the palette constants only; no raw color literals elsewhere.
- Tests cover the new styles and the highlight retry without the style option.
- `README.md` describes the new look; `python3 build.py --check` and the test suite pass.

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
