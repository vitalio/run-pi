### 🔎 [REVIEW] B14: Run the run binary and the runner resolved at launch inside the tmux windows

> - **Note:** run and the runner are resolved once on the caller PATH and passed on by absolute path; --dry-run shows run, runner and window PATH

Problem: a launcher starts `run-pi` with a pinned toolchain directory first on `PATH` so that `run-pi`, the `run` used by the broker and the runner are the pinned copies. Today only `run-pi` itself is started by absolute path; `run` and the runner are passed by name and resolved again inside the windows, where the shell started by tmux (`default-shell -c`) may change `PATH` in its startup files, so a different `run` or runner can be executed than the one checked with `shutil.which` at launch.

Findings (investigated):
- Every tmux command uses a private per-session server (`tmux -L run-pi-<session>`, `Tmux.argv` in `src/tmuxctl.py`) that run-pi starts itself (`start-server` + `new-session`), so an unrelated running tmux server and its global environment do not affect the windows.
- Both windows get the caller environment plus the `RUN_PI_*` contract (`_child_env(env, contract)` in `src/launcher.py`), including the caller `PATH`.
- The broker in the run window and `ctl` are started by absolute path (`sys.executable` + `os.path.abspath(sys.argv[0])` in `_launch_bound`).
- `run` is passed by name: `cli.main` calls `launch(...)` without `run_bin`, so the handoff and `RunCli` get `"run"` and the broker resolves it from the window `PATH` on each call.
- The runner (the command after `--`, or `pi`) is passed by name in the agent window command (`shlex.join(runner)` in `Tmux.pane_shell`).

Required: resolve `run` and `runner[0]` once at launch with `shutil.which` on the caller `PATH` and pass the absolute paths on: `run` through the handoff to `RunCli` in `serve_pane`, the runner as the first word of the agent window command. A missing binary keeps the explicit error before launch. `--dry-run` prints the resolved `run` path, the resolved runner and the `PATH` given to the windows (one line; both windows share the environment). No new environment variable or config key.

Acceptance criteria:
- With two `run` stubs on `PATH`, the broker calls the earlier one by absolute path, even when the window `PATH` differs from the caller `PATH`.
- The agent window command starts the runner by its absolute path, for the default `pi` runner and for a `--` command.
- The tmux commands target only the private server (`-L run-pi-<session>`) and carry the absolute paths.
- `--dry-run` output shows the resolved `run`, runner and `PATH`; the `--dry-run` row of `--help` (`src/cli.py`) and `README.md` change together; README tests pass.
- Tests with stub `run` and stub tmux cover the cases above.

---

### 🎯 [NEXT] B13: Session menu overrides survive a relaunch

> - **Note:** Bump: PATCH

Problem: per-session option files (`opt-*` in the host hold directory) written by the menu and `ctl set` are never removed, so a relaunch of the same session keeps them, while README says a restart returns to the config values.

Impact: after a restart the auto-confirm switches and focus may silently differ from the flags and config.

Decision (agreed): clear the overrides at launch. Every launch, including a relaunch of a bound session (`-s`), removes the `opt-*` files of that session from the host hold directory (`Layout.hold` in `src/launcher.py`) before the broker starts, so the flags and the config apply again; menu and `ctl set` choices (`write_option` in `src/ctl.py`) last only for the current launch. The README statement stays as it is.

Acceptance criteria:
- After a relaunch, auto-confirm switches and focus equal the flags and config, whatever the menu set before.
- Only `opt-*` files are removed; other files in the hold directory and other sessions are untouched; a missing hold directory or no `opt-*` files is not an error.
- Tests cover a relaunch with stale `opt-*` files and a first launch without them.

---

### 🎯 [NEXT] F46: Default focus auto in both layouts

> - **Note:** Bump: MINOR

Problem: in the split layout the focus default is `manual` (`DEFAULT_FOCUS` in `src/config.py`), so a card waiting for input does not take the keyboard; the operator wants the same automatic switching between run and agent as in `tabs`.

Required: `focus` defaults to `auto` in both layouts as a single default in the config table (`SCHEMA` in `src/config.py`); remove the layout-dependent default (`DEFAULT_FOCUS`, `resolve_focus` and its call in `src/launcher.py`). An explicit `--focus manual`, the config key, the menu entry and `ctl set focus` keep working. Check whether the `ctl` rule "focus toggle needs the launch value" (`src/ctl.py`) is still needed once the value is never unset, and drop it if not.

Acceptance criteria:
- Without a flag or config value, focus is `auto` in `split` and `tabs`; `manual` from a flag or the config still disables switching in both.
- `ctl set focus toggle` works without passing the launch value, or the rule is kept with the reason recorded in this task.
- The `--focus` rows of `--help` (`src/cli.py`), the help popup (`src/ctl.py`), `README.md` and the focus paragraph of `docs/adr/0001-architecture.md` describe the single default; README tests pass.
- `tests/test_config.py` and the affected ctl and launcher tests cover the new default.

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

> - **Depends on:** `F23`, `F44`, `F46`
> - **Note:** Bump: MINOR

Wish: besides the agent and run tabs, a third tab with a plain host terminal started in the session workdir, so the operator can run commands without leaving the session; and in the split layout, any pane can be zoomed to the full screen and back.

Design (agreed): panes are expanded or collapsed (see the drawn tabs task). In `split` the shell pane, when expanded, always takes the right place; agent and run share the left place and the operator switches them by clicking their tabs (a click expands the tab in its place and collapses the one that held it). Collapsing the shell keeps its tab and its process; agent (left) and run (right) are shown again. While the shell is expanded the left place works like the single window of the `tabs` layout: `confirm` expands run and `reply` expands agent in the left place. The `tabs` layout keeps the shell as a plain third window.

Focus with the shell expanded (agreed):
- Expanding the shell tab selects the shell pane.
- While the shell pane is the active pane, broker focus calls (`focus = auto`) only switch which of agent and run is shown in the left place; the active pane stays the shell.
- Once the operator selects the left pane (tab click or tmux keys), focus calls move the focus again as usual.
- State labels, bells and goto keep working; goto is an explicit operator action and moves the focus.

Notes:
- The shell window is a normal tmux window (new-window with the workdir as start directory) running the operator login shell on the host; it never goes through the broker and never receives tokens or socket paths in its environment.
- Collapsed panes live in a hidden holding window and are moved with swap-pane or join-pane; broker focus calls follow the moved panes by pane id.
- Zoom is native tmux (resize-pane -Z, default prefix + z) once panes share one window; add it to the key help and optionally a configurable key.
- Config: key shell (on/off, default off), key for the shell tab toggle.

Acceptance criteria:
- With shell on, a third tab starts in the workdir; with it off the session is unchanged.
- In `split` a click on the shell tab expands it in the right place and selects it, and a second click collapses it; agent and run return to their places; the shell process survives collapsing.
- With the shell expanded, clicks on agent and run switch the left place.
- With the shell expanded and active, confirm and reply switch the left place only and the shell stays the active pane; after the operator selects the left pane, they move the focus as usual.
- Zoom and un-zoom work in the split layout and are listed in the key help.
- Tests with a stub tmux cover the emitted commands, collapse and expand, and the broker focus calls with the shell active and after the operator selects the left pane; README, --help rows and the help popup change together.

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

### ⚪ [NEW] F47: Make the active pane title more noticeable in the split layout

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
