### 🔎 [REVIEW] F45: Live focus switch in the menu and a layout-dependent focus default

> - **Note:** Focus is a live per-session menu switch; unset focus defaults to manual in split and auto in tabs

Problem: the broker switches the visible window (tabs) or pane (split) on its own while `focus = auto`. In the split layout both panes are visible, and the automatic switching takes the keyboard away from the pane the operator works in. The setting `focus` exists but is read only at launch and is not in the session menu, unlike the auto-confirm switches.

Design (agreed): 
- The menu gets a `focus` entry with a check mark (automatic focus on), and `run-pi ctl set focus [on|off|toggle]` changes it for the current session only, in both layouts. It is a live host-side option stored like the other menu switches, so the container socket protocol still carries no settings action.
- The broker reads the live value on every focus call instead of the launch value.
- When `focus` is not set by flag or config, the default depends on the resolved layout: `manual` in `split`, `auto` in `tabs`. An explicit flag or config value always wins. Document the layout-dependent default in the README and `--help`.

Affected: `src/config.py` (`focus` default and validator, `MENU_ITEMS`), `src/ctl.py` (`switch_state`, `set_switch`, `MENU_KEYS`), `src/tmuxctl.py` (`MENU_TEXT`, `MENU_SHORTCUTS`, menu flags), `src/broker.py` (`_focus`), `src/cli.py` (help rows), `README.md` (settings table, focus section, menu), `docs/adr/0001-architecture.md` (attention without focus switching).

Acceptance criteria:
- With `focus` unset, `split` never switches panes automatically and `tabs` still switches windows; an explicit `focus` value overrides the default in both layouts.
- The menu shows the `focus` entry with its live state; toggling it from the menu or `ctl set focus` changes the broker behavior of the running session without a restart.
- `ctl set focus` and the menu change nothing outside the session; the socket protocol gains no settings action.
- Tests cover the layout-dependent default, the live toggle and the broker focus calls; README, --help rows and the help popup change together.

---

### 🎯 [NEXT] F44: Drawn tabs with expanded/collapsed state in the split layout

> - **Note:** Bump: MINOR

Problem: with `layout = split` the session has one window, so the status line shows a single tab `[0] agent`, while the run pane has no tab. The tab bar should look the same in both layouts and let the operator pick a pane by clicking its tab.

Design (agreed): in `split` the status line draws one tab per pane (`[0] agent`, `[1] run`) as plain status text; each tab is wrapped in a tmux user range (`#[range=user|NAME]`, tmux 3.2+) and a mouse binding on the status line selects the pane for the clicked range. Each tab has a state: expanded (shown in a pane) or collapsed. Expanded tabs are styled like the active tab, collapsed ones dimmed; the pane state labels (`[running]`, `[confirm]`, `[reply]`) stay in the tab text. The `tabs` layout keeps native window tabs unchanged.

Rule for places: every tab has a fixed place; clicking a collapsed tab expands it in its place and collapses the tab that held the place. Without a shell tab agent is the left place and run the right place, both expanded, so clicking changes nothing. Clicking an expanded tab is a no-op. Focus, goto and hold keys and the broker focus calls use the same "expand in its place" operation. Free placement of any tab on any pane is out of scope.

Affected: `src/tmuxctl.py` (`TAB_FORMAT`, `STATE_LINE`, `PANE_STATE_LINE`, `look_commands`, the focus and select helpers), `src/ctl.py`, `README.md` (tab and split sections, key help), `docs/adr/0001-architecture.md` (Window layout).

Acceptance criteria:
- In `split` the status line shows a tab per pane with the same look as in `tabs`; expanded and collapsed tabs differ visibly.
- A click on a status-line tab selects its pane; keyboard focus, goto and hold keep working in both layouts.
- `tabs` layout output is unchanged.
- Tests with a stub tmux cover the emitted status format, the range binding and the expand operation; README, --help rows and the help popup change together.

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

### 🎯 [NEXT] F27: Host shell tab in the session workdir with collapse and expand, and pane zoom

> - **Depends on:** `F23`, `F44`
> - **Note:** Bump: MINOR

Wish: besides the agent and run tabs, a third tab with a plain host terminal started in the session workdir, so the operator can run commands without leaving the session; and in the split layout, any pane can be zoomed to the full screen and back.

Design (agreed): panes are expanded or collapsed (see the drawn tabs task). In `split` the shell pane, when expanded, always takes the right place; agent and run share the left place and the operator switches them by clicking their tabs (a click expands the tab in its place and collapses the one that held it). Collapsing the shell keeps its tab and its process; agent (left) and run (right) are shown again. Because the left place always holds agent or run, the broker focus calls need no special case: `confirm` expands run and `reply` expands agent in the left place while the shell stays untouched. The `tabs` layout keeps the shell as a plain third window.

Notes:
- The shell window is a normal tmux window (new-window with the workdir as start directory) running the operator login shell on the host; it never goes through the broker and never receives tokens or socket paths in its environment.
- Collapsed panes live in a hidden holding window and are moved with swap-pane or join-pane; broker focus calls follow the moved panes by pane id.
- Zoom is native tmux (resize-pane -Z, default prefix + z) once panes share one window; add it to the key help and optionally a configurable key.
- Config: key shell (on/off, default off), key for the shell tab toggle.

Acceptance criteria:
- With shell on, a third tab starts in the workdir; with it off the session is unchanged.
- In `split` a click on the shell tab expands it in the right place and a second click collapses it; agent and run return to their places; the shell process survives collapsing.
- With the shell expanded, clicks on agent and run switch the left place; confirm and reply focus calls switch the left place only.
- Zoom and un-zoom work in the split layout and are listed in the key help.
- Tests with a stub tmux cover the emitted commands, collapse and expand, and the broker focus calls with the shell expanded; README, --help rows and the help popup change together.

Independence: the shell is not part of the session steps or the broker; commands typed there never become steps and its state is not shown by the activity indication.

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

### ⚪ [NEW] B13: Session menu overrides survive a relaunch

Problem: per-session option files (`opt-*` in the host hold directory) written by the menu and `ctl set` are never removed, so a relaunch of the same session keeps them, while README says a restart returns to the config values.

Impact: after a restart the auto-confirm switches and focus may silently differ from the flags and config; either clear the overrides at launch or correct the documentation.
