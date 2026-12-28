### ✅ [DONE] F54: Three tab states shared by both layouts and a more visible prefix bar

> - **Depends on:** `F27`
> - **Note:** 2026-12-28, Review passed: tests green, build check clean, docs and help agree; released as a minor bump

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

Live check (tmux 3.4, en_US.UTF-8): chosen glyphs `▾` (U+25BE) expanded and `▸` (U+25B8) collapsed, one cell each in tmux (`#{w:}`) and wcwidth, East Asian Width `N`; key color `#f1fa8c` (`DRACULA_YELLOW`), contrast 4.21 on `#6272a4` against 3.4 for the cyan fallback.

Rework (operator decision): disclosure triangles `▾`/`▸` read as directions in a tab bar and confuse; a collapsed tab now starts with `_` (like a minimized window) and an expanded tab keeps a one-cell blank in its place, so labels stay aligned.

Rework 2 (operator decision): tabs drop the `[N]` window index and read `▣ agent` / `▁ run` (`▣` U+25A3 expanded, `▁` U+2581 collapsed like a minimized window; one cell each in tmux 3.4 and wcwidth, East Asian Width `A`). A click on an expanded but inactive shell tab only selects the shell pane; only a click on the active shell collapses it; the shell key keeps toggling.

Rework 3 (operator decision): the key hint reads `Ctrl+b: pause goto interrupt help menu quit zoom` with the first letter of each word as the key (a key that is not that letter shows as `x:pause`); `shell` is named only with `mouse = off`, the key stays bound. The default `goto_key` becomes `g` so its word matches the key. The prefix name label changes from green to pink `#ff79c6` (`DRACULA_PINK`), replacing the earlier agreed unchanged label.

Rework 4 (operator decision): hint keys stay underlined without the prefix (no accent color); while the prefix is held the colon after the prefix name disappears.

Rework 5 (operator decision): hint keys are bold instead of underlined, in both states; while the prefix is held they are also yellow.

---

### ✅ [DONE] F27: Pane zoom in the split layout with the host shell tab

> - **Depends on:** `F50`, `F56`
> - **Note:** 2026-12-28, review passed: zoom_key/zoom_chord bind resize-pane -Z in split only; hints, help popup, --help, README and tests consistent; 370 tests pass

Wish: in the split layout any pane, including the host shell pane, can be zoomed to the full screen and back. Closing stage of the host shell initiative: `F49` adds the shell tab, `F50` expands and collapses it in `split`.

Notes:
- Zoom is native tmux (`resize-pane -Z`, default prefix + `z`) once panes share one window.
- Add a configurable key following the existing pattern: `zoom_key` (default `z`, after the prefix) and `zoom_chord` (default `none`, prefix-less) in `src/config.py` (`KEY_NAMES`, key bindings table), bound in `src/tmuxctl.py`, listed in the help popup.

Acceptance criteria:
- Zoom and un-zoom work in the split layout for agent, run and an expanded shell pane through `zoom_key` and `zoom_chord`, and are listed in the key help.
- `zoom_key` and `zoom_chord` can be changed or disabled (`none`) via flags and config like the other keys.
- Tests with a stub tmux cover the emitted commands; README key tables, `--help` rows and the help popup change together.

---

### ✅ [DONE] F56: Interrupt a running step from a host tmux key

> - **Note:** 2026-12-28, review passed: tests, build check, docs and help consistent; released as a MINOR bump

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

### ✅ [DONE] D6: Design: tmux key that interrupts a running step

> - **Note:** 2026-12-28, Design recorded in docs/adr/0002-step-interrupt.md; implementation in F56; run-block SIGINT contract listed in the ADR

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

### ✅ [DONE] F55: Enable the host shell tab by default

> - **Note:** 2026-12-28, Review passed: default on in config, help, README, ADR; suite (352 tests) and build check pass with stdin from /dev/null. Released as MINOR.

Wish: the host shell tab is on by default, like `auto_reopen` since F51; today `shell` defaults to `off` (`src/config.py`, `run-pi config` shows `shell default off`), so the tab stays hidden unless a flag or config line enables it.

Affected: the `shell` default in `src/config.py`; the `--shell` help row in `src/cli.py` and README together; the `shell` row of the README config table; statements on the shell default in `docs/adr/0001-architecture.md`; `tests/test_config.py` and any test that expects the default off.

Acceptance criteria:
- A fresh launch without `shell` set resolves to `on` (`run-pi config` shows `shell default on`): `tabs` gets the third window `[2] shell`, `split` the collapsed shell tab.
- `--shell off` and `shell = off` in the config turn it off.
- `--help`, README and the ADR state the new default; the README help parity tests pass.
- `python3 build.py --check` and the test suite pass.

Test isolation (found while working on this task): with `shell` on by default every `LauncherCase` launch in `tests/test_launcher.py` resolves the real account shell (`shell_argv` falls back to `pwd`, since `self.env` has no `SHELL`), and `FAKE_TMUX` runs the `shell` / `collapsed` window command through `subprocess.run(["sh", "-c", ...])` with the inherited stdin, so a real login shell takes over the TTY of the pane running the suite and the suite hangs.
- `LauncherCase.setUp` pins `shell = off` (tests that need the shell set it, as `ShellWindowTest` does with its stub `SHELL`).
- `FAKE_TMUX` runs window commands with `stdin=subprocess.DEVNULL`, so no test can read the TTY.
- `test_shell_off_leaves_session_unchanged` sets `shell = off` explicitly instead of relying on the default.
- Acceptance: the suite passes without starting an interactive shell and without reading the TTY (for example `python3 -m unittest discover -s tests < /dev/null` finishes).

---

### ✅ [DONE] B16: Reopen of a completed session still asks with auto_reopen on

> - **Note:** 2026-12-28, review passed: auto_reopen exported as on/off; verified against run --config, build check and 351 tests; released as PATCH

Problem: with `auto_reopen = on` (the default since F51, `run-pi config` shows `auto_reopen default on`) the operator still gets the reopen question when the agent continues a completed or archived session. Likely cause (not verified): `build_env` in `src/runcli.py` exports `RUN_BLOCK_AUTO_CONFIRM_REOPEN` as `1`/`0`, while `run -h` (run 0.78.2) documents `RUN_BLOCK_AUTO_CONFIRM_REOPEN=off|on`.

Required first: confirm the cause against `run` (for example a reopen of a completed scratch session with each value); if the cause differs, record the finding in this task before fixing.

Acceptance criteria:
- With `auto_reopen = on` the broker reopen (`_reopen` in `src/broker.py`, `RunCli.reopen` in `src/runcli.py`) proceeds without the question; with `off` the question stays.
- The exported value matches the documented `run` contract; `tests/test_runcli.py` asserts the exact values for both settings.
- The ADR statement on the `auto_reopen` mapping in `docs/adr/0001-architecture.md` matches the code.
- `python3 build.py --check` and the test suite pass.

Finding (confirmed): `run --config` (run 0.78.2) reports `auto_confirm_reopen off (default)` for `RUN_BLOCK_AUTO_CONFIRM_REOPEN=1` and `=0`, and `on (env)` / `off (env)` for `on` / `off`; the exported `1` was ignored, so `run --reopen` always asked.

---

### ✅ [DONE] F50: Expand and collapse the shell pane in the split layout

> - **Depends on:** `F49`
> - **Note:** 2026-12-28, review passed: shell expand/collapse in split verified by stub-tmux pane model, focus keeps active shell, docs and help in sync; follow-up F52 recorded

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

### ✅ [DONE] F49: Host shell tab in the session workdir

> - **Depends on:** `F23`, `F44`, `F46`
> - **Note:** 2026-12-28, review passed: shell tab verified (config, flag, env without contract, split window, docs, tests)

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

### ✅ [DONE] F41: Re-issue a pending step confirmation when a session is bound again

> - **Depends on:** `F40`, `D5`
> - **Note:** 2026-12-28, review passed: resume action, pending_step selection, follow-up delivery, tests, README and ADR verified

Problem: if the session stopped on a card that waited for confirmation, the step stays in `run-block` with `outcome` `proposed` in its `meta.json`, but a resumed session never offers it again.

Required: on binding with `-s`, after the log replay, find a step in the `proposed` state and run it through the normal broker path so the same card is shown and the operator confirms or rejects it at that point.

Acceptance criteria:
- First check with a real pi and record the result in this task: what `pi --continue` does with a tool call that never got a result, and whether the agent receives the result of the re-issued step. Adjust the implementation to that behavior.
- Verify whether `run --show --json` exposes the step `outcome`; otherwise read `meta.json` through the supported interface only and note it.
- A pending `proposed` step is shown again with its card and its result reaches the agent; with no pending step nothing changes.
- Tests with a stub `run` cover pending and no-pending cases; `README.md` is updated.
- `docs/adr/0001-architecture.md` records the re-issue of a pending `proposed` step next to the replay decision.

Findings (recorded during implementation):
- pi check: done against the source of the installed pi 1.11.0 (`pi-ai` `dist/api/transform-messages.js`), not a live model run. `pi --continue` keeps the tool call without a result and never re-executes it; when the next model request is built, pi inserts a synthetic `toolResult` "No result provided" (`isError: true`). The re-issued step's result therefore cannot reach that tool call; it is delivered as a follow-up user message (`pi.sendUserMessage(..., { deliverAs: "followUp" })`, which starts a turn when pi is idle).
- `run --show SESSION --json` exposes `outcome`, `proposed_sha256`, and `fix_target` per step; with `run --show <ref> --script` no `meta.json` access is needed.

---

### ✅ [DONE] D5: Record the run window log replay decision in the architecture ADR

> - **Note:** 2026-12-28, Log replay decision recorded in docs/adr/0001-architecture.md

Problem: `docs/adr/0001-architecture.md` does not describe the replay of finished steps when a session is bound again, nor the `run` calls it relies on (`run --show SESSION --json`, `run --show <ref> --script|--out`), so the ADR no longer matches the behavior in `src/replay.py`.

Context: earlier features recorded their decisions in the ADR within the same change; F40 shipped the replay with README coverage only.

Impact: readers of the ADR miss the data source of the replay, its step order, the skipping of `proposed` steps, the tolerance to missing scripts or output, and the rejected alternative of re-rendered cards (which would need a new `run-block` feature).

Acceptance criteria:
- `docs/adr/0001-architecture.md` describes the replay of finished steps on binding with `-s`: the data source (`run --show SESSION --json`, `run --show <ref> --script|--out`), the step order, the skipping of `proposed` steps, and the tolerance to missing scripts or output.
- The ADR records the rejected alternative of re-rendered cards and why it would need a new `run-block` feature.
- The ADR matches the behavior in `src/replay.py` and `README.md`; `todo --check` passes.

---

### ✅ [DONE] F51: Enable auto_reopen by default

> - **Note:** 2026-12-28, review passed: default on, off via flag/config, auto indicator unaffected, help/README/ADR/tests agree

Wish: a completed or archived session bound with `-s` is reopened without asking by default; turning auto-reopen on must not light the `auto` indicator in the tmux status line.

Affected: the `auto_reopen` default in `src/config.py`, the `--auto-reopen` help row in `src/cli.py`, the flag and config rows in `README.md`, the default in `docs/adr/0001-architecture.md` if it states one, tests in `tests/test_config.py` and `tests/test_cli.py`.

Acceptance criteria:
- With no flag and no config value, `auto_reopen` is `on`: a completed or archived session bound with `-s` is reopened without asking.
- `--auto-reopen off` and `auto_reopen = off` in the config still turn it off.
- With only `auto_reopen = on` (other auto settings off) the `auto` indicator stays off; a test covers it.
- `--help`, README and the ADR agree; the repository verification commands and `todo --check` pass.

---

### ✅ [DONE] F40: Replay the run window log when a session is bound again

> - **Note:** 2026-12-28, review passed: replay of finished steps verified, tests green; released v0.21.0

Problem: when a session is bound again with `-s`, the run window starts empty, so the earlier steps are not visible.

Required: at start of a bound session the run window prints the log of the finished steps in step order, each as the script and its captured output taken from the existing `run --show` calls (`RunCli.show` in `src/runcli.py`), as plain text without re-rendered cards; the replay is printed before the broker waits for the next step. No change in `run-block` is required. Full re-rendered cards would need a new `run-block` feature and are out of scope here; they belong to the `run-block` backlog if wanted.

Acceptance criteria:
- A resumed session shows every finished step (script and output) in order before the first new card; a new session shows nothing extra.
- A step without output or with a missing artifact does not abort the replay.
- Tests with a stub `run` cover the replay order and the empty-session case; `README.md` is updated.

---

### ✅ [DONE] F25: Show effective settings and their sources

> - **Depends on:** `F26`, `B13`, `F48`
> - **Note:** 2026-12-28, review passed: config command, ctl config and menu Settings entry list every config key with source; tests cover flag, config, default and session sources

Problem: the operator cannot see where run-pi settings come from (flag, config file, built-in default) or which config file is in use.

Required: a menu entry and a host command (for example "run-pi config") print every effective setting with its source and the config file path; secrets never appear.

Acceptance criteria:
- Output lists all keys of the config table with value and source.
- Tests cover flag, config and default sources.

---

### ✅ [DONE] F48: Draw a full card frame in the run pane of the split layout

> - **Note:** 2026-12-28, Review passed: frame exported only for split run pane broker calls; env override, start card and tabs verified; tests and build check pass

Draw inline `run` cards with a full frame only where they render in the run
pane of the `split` layout; everywhere else run-pi leaves the card frame to
`run` as before. The `run` side contract is the `card_frame` setting, exported
as `RUN_BLOCK_CARD_FRAME`, with values `open` (run default) and `full`.

- Bump: MINOR

Scope:
- `src/config.py`: key `card_frame` (choice `open|full`, default `full`) stays;
  it applies only to the run pane of the `split` layout.
- `src/runcli.py` `build_env` / `RunCli`: export `RUN_BLOCK_CARD_FRAME` from
  the setting only for the `run` calls of the broker in the run pane of the
  `split` layout; all other calls (the `START SESSION` card of `RunCli.start`
  in the launch terminal, the `tabs` layout, host-side calls) get no
  `RUN_BLOCK_CARD_FRAME` from run-pi.
- `src/launcher.py` `serve_pane`: enable the frame export when the handoff
  carries the split panes.
- A `RUN_BLOCK_CARD_FRAME` already present in the launch environment always
  passes through unchanged and wins over `card_frame`.
- No command-line flag; the `run` user config is never read or modified.
- `README.md` Configuration table: the key applies only to the run pane in
  `split`; precedence there is environment, then run-pi config, then `full`;
  elsewhere the `run` configuration applies as without run-pi.

Acceptance criteria:
- The `START SESSION` card and every `run` call in the `tabs` layout get no
  `RUN_BLOCK_CARD_FRAME` from run-pi (only one inherited from the launch
  environment).
- In `split` the broker's `run` calls get `RUN_BLOCK_CARD_FRAME=full` by
  default and `open` with `card_frame = open`; an invalid value fails with a
  clear config error.
- A `RUN_BLOCK_CARD_FRAME` set in the launch environment passes through
  unchanged in every case.
- Tests in `tests/test_runcli.py`, `tests/test_launcher.py` and
  `tests/test_config.py` cover start, tabs, split default, split `open` and
  the environment override; README and help tables stay consistent;
  `python3 build.py --check` and the test suite pass.

---

### ✅ [DONE] B13: Session menu overrides survive a relaunch

> - **Note:** 2026-12-28, Review passed: overrides cleared at launch, tests cover relaunch and first launch

Problem: per-session option files (`opt-*` in the host hold directory) written by the menu and `ctl set` are never removed, so a relaunch of the same session keeps them, while README says a restart returns to the config values.

Impact: after a restart the auto-confirm switches and focus may silently differ from the flags and config.

Decision (agreed): clear the overrides at launch. Every launch, including a relaunch of a bound session (`-s`), removes the `opt-*` files of that session from the host hold directory (`Layout.hold` in `src/launcher.py`) before the broker starts, so the flags and the config apply again; menu and `ctl set` choices (`write_option` in `src/ctl.py`) last only for the current launch. The README statement stays as it is.

Acceptance criteria:
- After a relaunch, auto-confirm switches and focus equal the flags and config, whatever the menu set before.
- Only `opt-*` files are removed; other files in the hold directory and other sessions are untouched; a missing hold directory or no `opt-*` files is not an error.
- Tests cover a relaunch with stale `opt-*` files and a first launch without them.

---

### ✅ [DONE] F46: Default focus auto in both layouts

> - **Note:** 2026-12-28, review passed: single focus default auto verified by tests, help, README and ADR; Bump: MINOR

Problem: in the split layout the focus default is `manual` (`DEFAULT_FOCUS` in `src/config.py`), so a card waiting for input does not take the keyboard; the operator wants the same automatic switching between run and agent as in `tabs`.

Required: `focus` defaults to `auto` in both layouts as a single default in the config table (`SCHEMA` in `src/config.py`); remove the layout-dependent default (`DEFAULT_FOCUS`, `resolve_focus` and its call in `src/launcher.py`). An explicit `--focus manual`, the config key, the menu entry and `ctl set focus` keep working. Check whether the `ctl` rule "focus toggle needs the launch value" (`src/ctl.py`) is still needed once the value is never unset, and drop it if not.

Acceptance criteria:
- Without a flag or config value, focus is `auto` in `split` and `tabs`; `manual` from a flag or the config still disables switching in both.
- `ctl set focus toggle` works without passing the launch value, or the rule is kept with the reason recorded in this task.
- The `--focus` rows of `--help` (`src/cli.py`), the help popup (`src/ctl.py`), `README.md` and the focus paragraph of `docs/adr/0001-architecture.md` describe the single default; README tests pass.
- `tests/test_config.py` and the affected ctl and launcher tests cover the new default.

---

### ✅ [DONE] B14: Run the run binary and the runner resolved at launch inside the tmux windows

> - **Note:** 2026-12-28, review passed: run and the runner resolved once and passed by absolute path; tests, build check pass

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

### ✅ [DONE] F44: Drawn tabs with expanded/collapsed state in the split layout

> - **Note:** 2026-12-28, review passed: split tabs, range click binding and shared expand operation verified by tests and a real tmux format check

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

### ✅ [DONE] F45: Live focus switch in the menu and a layout-dependent focus default

> - **Note:** 2026-12-28, review passed: live focus switch and layout default verified; follow-up B13 recorded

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

### ✅ [DONE] F43: Default layout auto and highlighted active pane title instead of border color

> - **Note:** 2026-12-28, Review passed: default auto layout; active pane marked by title style; border lines equal; tests, docs and build verified

Problem: the default layout is `tabs`, and in split layout the active pane is shown only by the border line color, which is easy to miss.

Required:
- The default of the `layout` setting is `auto` (`src/config.py`); explicit `tabs` and `split` keep working, and a narrow terminal under `auto` still gives tabs.
- The active pane is marked by its title, not by the border line: the pane border format (`PANE_BORDER_FORMAT` in `src/tmuxctl.py`) styles the title of the active pane like the active tab (`CURRENT_TAB_STYLE`: purple background, dark bold text) and the title of an inactive pane like an inactive tab (`TAB_STYLE`), chosen by `pane_active`.
- The border line color is the same for both panes (`#44475a`) and never changes with focus; the separate active-border style is removed or set equal.
- `README.md` and the help text in `src/cli.py` describe the new default and the title-based marking (tables stay in sync with `--help`).

Acceptance criteria:
- A fresh launch without `layout` set resolves to `auto` in config and help/README tables.
- Tests in `tests/test_tmuxctl.py` and `tests/test_config.py` cover the title styles per active state, the equal border styles and the new default.
- The repository test suite, `python3 build.py --check` and `sh install.sh --yes` pass.

- Review (ce99b19 — changes requested):
  - Delivered & verified: only the planning commit `ce99b19`; nothing else is implemented. The existing suite (273 tests) and `python3 build.py --check` pass on the unchanged code.
  - To fix:
    1. `src/config.py`: the `layout` default is still `("tabs", _choice(LAYOUTS))`; change it to `auto` so that explicit `tabs` and `split` still work.
    2. `src/tmuxctl.py`: `PANE_BORDER_FORMAT` has no per-pane title style; make it pick `CURRENT_TAB_STYLE` or `TAB_STYLE` by `#{pane_active}`.
    3. `src/tmuxctl.py`: `PANE_ACTIVE_BORDER_STYLE` is still `fg=#bd93f9`; remove it or set it to `PANE_BORDER_STYLE` (`#44475a`), and update the `pane-active-border-style` option in the setup commands to match.
    4. `src/cli.py` (help rows for `--layout` and the notes on split borders) and `README.md` (lines for `--layout`, the `layout` config row and the split section about "the active border is purple") still say `default tabs` and describe marking by border color; describe the `auto` default and the title-based marking, keeping the README tables in sync with `--help`.
    5. Tests: `tests/test_config.py::LayoutKeysTest.test_layout_defaults_and_choices` still expects `tabs`, and `tests/test_tmuxctl.py` still expects `pane-active-border-style fg=#bd93f9`; update them and add checks for the title style per `pane_active` state and for the equal border styles.
    6. Rebuild `run-pi`, then pass `python3 build.py --check`, `sh install.sh --yes` and the full suite.

---

- ✅ [DONE] F23: Optional side-by-side layout: agent pane left, run pane right — *2026-12-28, Review pass: split/auto layouts verified; 273 tests pass; Bump: MINOR released* · depends: `F28`, `F38`
- ✅ [DONE] F42: Show a single accented auto marker in the status line instead of the full approval settings — *2026-12-28, review passed: auto indicator label in status line, launch hint keeps details; tests, build check and todo check pass*
- ✅ [DONE] F32: Status line shows launch settings after session menu changes — *2026-12-28, review pass: live status via ctl status verified; tests green; release PATCH* · depends: `F34`
- ✅ [DONE] F38: Dracula palette for the status line and the script preview — *2026-12-28, Review passed: palette constants only, dracula preview style with fallback, tests and README updated. Bump: PATCH*
- ✅ [DONE] F39: Cancel threshold auto-compaction from the run-pi extension — *2026-12-28, Review passed: handler, tests, README and real-pi check verified; suite and build check pass*
- ✅ [DONE] D2: Restore run window history and the pending card when resuming a session — *2026-12-28, Design agreed: plain-text log replay and re-issue of the pending step, split into F40 and F41*
- ✅ [DONE] F34: Prefix-mode look of the status line: highlighted Ctrl+b, accented keys, tinted bar — *2026-12-28, review passed: p(ause) hints, prefix-held highlight of name, keys and bar, PREFIX label removed; tests, build check pass; released v0.11.0* · depends: `F35`
- ✅ [DONE] B11: Flaky test_wrong_peer_uid: client sendall hits BrokenPipe — *2026-12-28, Review passed: broker drains the request before the forbidden-peer reply; 237 tests pass, 200/200 stable runs; released as PATCH*
- ✅ [DONE] F36: Script view header as a full-width line of box-drawing characters — *2026-12-28, review passed: header and footer use box-drawing rule at full width, SCRIPT_MIN_WIDTH kept; tests, build and todo check pass*
- ❌ [CANCELED] B12: Intermittent BrokenPipeError in broker wrong-peer-uid test — *2026-12-28, Duplicate of B11*
- ✅ [DONE] F37: Default focus mode is auto — *2026-12-28, review passed: focus defaults to auto; docs, help and tests consistent; build and 236 tests pass*
- ✅ [DONE] F35: Compact auto-end size format (<50KB) everywhere — *2026-12-28, review passed: formatter, status line, menu, help, README consistent; 236 tests, build and install checks pass*
- ✅ [DONE] B10: Tool call fails with 'cannot reach the broker' when the broker is not listening yet — *2026-12-27, review passed: retry on ENOENT/ECONNREFUSED, errno and path in errors, tests cover all three cases*
- ✅ [DONE] F31: Print the full script with syntax highlighting before the step card — *2026-12-27, Review passed: full script printed between SCRIPT borders after window selection and before execute; optional pygmentize highlighting with plain fallbacks; tests and build pass. Release MINOR* · depends: `B7`
- ✅ [DONE] F33: Clearer tab labels, key hint wording and prefix highlight — *2026-12-27, Review passed: tab labels, hint words and key-segment prefix highlight verified; tests, build check ok*
- ✅ [DONE] F28: Session activity indication and goto key instead of automatic focus switching — *2026-12-27, review passed: window states, bells, goto key, focus setting and startup attention verified; 221 tests pass* · depends: `F26`
- ✅ [DONE] F26: Interactive session menu: checkmarks, inline help, per-session changes, hideable entries — *2026-12-27, review passed: check marks, inline help, per-session state, menu_items verified; follow-up F32 recorded. Bump: MINOR* · depends: `F24`
- ✅ [DONE] L2: Remove the tool-agnostic content section from AGENTS.md — *2026-12-27, Review passed: section removed, no denylist or naming-ban mentions, other sections unchanged; tests and todo --check pass. No release: AGENTS.md is not a shipped deliverable.*
- ✅ [DONE] F24: Clear status line and key help: Ctrl+b, p(ause), q(uit), readable settings — *2026-12-27, review pass: status line, quit key, prefix mode colors verified; tests, build check and tmux style validity ok* · depends: `B5`
- ✅ [DONE] B5: Make the active tmux window tab clearly distinct from the status bar — *2026-12-27, review passed: distinct status/tab styles, tests and build check pass; release PATCH* · depends: `B7`
- ✅ [DONE] B7: Keep focus on the agent window and return to it after a card — *2026-12-27, Review passed: run window created detached, agent window selected explicitly, stub-tmux test covers order; 185 tests pass.* · depends: `B6`
- ✅ [DONE] B6: Menu 'Hold all steps' blanks the agent window — *2026-12-27, Review passed: menu and hold bindings capture ctl output and report via display-message; per-entry tests; 184 tests OK*
- ✅ [DONE] F30: Limit consecutive auto-confirmed steps, then hold every step until the operator releases it — *2026-12-26, Review passed: remediation verified, 182 tests pass, build check ok* · depends: `F29`
- ✅ [DONE] F29: Add --auto-reopen flag matching the auto_reopen config key — *2026-12-26, review passed: flag, precedence, validation, help/README/status line, tests; 170 tests OK*
- ✅ [DONE] B9: test_ext node harness times out in the full suite — *2026-12-26, Review pass: harness env strips inherited RUN_PI_\* via shared helper; full suite green with polluted and clean env; no release (tests-only change)*
- ✅ [DONE] B8: Startup output of the wrapped agent launcher is not visible in the agent window — *2026-12-26, review passed: hold binding separator escaped; PTY test with stub wrapper shows startup lines and answerable prompt; build check, ctl/attach/launch tests pass. test_ext node-harness timeout is unrelated (recorded separately)*
- ✅ [DONE] B4: Terminal attach shows nothing: controlling terminal is opened read-only — *2026-12-26, review passed: open_tty read-write; pty test observes drawn tmux screen; suite and build check pass*
- ✅ [DONE] F22: Cut the first release: verify release readiness on a green main — *2026-12-25, Review pass: build --check and 166 tests pass; release artifacts run-pi and install.sh exist and match README; VERSION 0.1.0 is the first release, tagged without further bump*
- ✅ [DONE] F21: Continue a completed session when it is bound with -s — *2026-12-25, Reopen of bound completed/archived sessions verified; tests moved above main guard; 166 tests pass*
- ✅ [DONE] F20: Attach with the real terminal device, not /dev/tty — *2026-12-25, Pass: real device path resolved (stdout/stderr/stdin, then /proc stat), early failure before start, pty test with real tmux, 160 tests OK, build up to date*
- ✅ [DONE] F19: Attach to the session terminal when the bundle is piped on stdin — *2026-12-25, Reviewed: attach uses /dev/tty, missing terminal fails before session start; tests pass, build current*
- ✅ [DONE] F15: Publish with a history free of internal references — *2026-12-25, Review passed: --all diff and message scans empty, single public author, check/tests/build parity pass* · depends: `F14`, `F12`, `F13`, `F5`, `F10`
- ✅ [DONE] F5: README, install.sh, update and uninstall, CI — *2026-12-25, Reviewed: pipes escaped in README tables, column-count and help parity tests pass; build, shell checks, 151 tests OK* · depends: `F4`, `F6`, `F7`, `F9`, `F8`, `F11`, `F14`, `F12`, `F10`, `B3`, `F17`, `F18`
- ✅ [DONE] F18: Clearer tmux tabs and status line, mouse support and scrollback — *2026-12-24, Reviewed: tab formats and styles use -wg and apply to all windows; 138 tests pass, build current. Note: one transient BrokenPipe in a broker test seen once* · depends: `F17`
- ✅ [DONE] F17: Prefix-based key bindings for pause, help and menu with a visible hint — *2026-12-24, Review passed: 134 tests OK, build up to date; bindings, status hint, validation, dry-run covered* · depends: `B3`
- ✅ [DONE] F16: Abort the launch when the session start is cancelled at the START SESSION card — *2026-12-24, Reviewed: cancel at START SESSION aborts with exit 130 before any state, tmux or agent; --confirm only on bundle start; tests, build parity, ADR verified*
- ✅ [DONE] B3: Enable extended keys on the tmux server so Shift+Enter works in the agent window — *2026-12-24, Review passed: tests green, argv and version branch covered, dry-run and help updated; live Shift+Enter check left to operator* · depends: `B2`
- ✅ [DONE] F10: Live check of launcher with real pi and tmux — *2026-12-24, Review waived by operator* · depends: `F4`, `F6`, `F8`, `F11`, `B2`
- ✅ [DONE] B2: Pass --transport only with --system in the run --show call — *2026-12-24, Verified: argv per scope, stub rejects --transport without --system, build check and 121 tests pass*
- ✅ [DONE] F13: Tidy built/source parity test in test_build.py — *2026-12-24, Reviewed: one helper, single except, no isinstance switch, same cases; 120 tests pass*
- ✅ [DONE] F12: Resolve the bridge socket relative to bridge.json so containers need no env — *2026-12-24, Review passed: relative socket resolved against bridge.json, tests and ADR in place, 120 tests pass, build parity clean* · depends: `F14`
- ✅ [DONE] F14: Remove internal tool and company references from the tree; keep run-pi abstract — *2026-12-24, Review passed: denylist scan of tracked files and HEAD message is empty; 116 tests, build parity and todo --check pass; AGENTS.md rule lists no names*
- ✅ [DONE] F7: Test build.py --check failure paths — *2026-12-24, Review passed: main --check exit codes and help covered in-process; 116 tests pass, build --check ok* · depends: `F9`
- ✅ [DONE] F9: Built executable shares one namespace: config _NAME_RE is shadowed by protocol _NAME_RE — *2026-12-24, Review passed: names renamed, build.py rejects duplicate top-level names, parity test; 114 tests OK, build --check OK*
- ✅ [DONE] F8: Harden broker request line reading — *2026-12-24, Reviewed: limit-sized line with trailing bytes accepted; oversized input drained before the reply; broker tests stable over 8 repeated runs; full suite and build check pass*
- ✅ [DONE] F11: ctl help ignores CLI flag overrides for hold_key/menu_key — *2026-12-24, Verified: help popup passes effective hold/menu keys; tests and build check pass*
- ✅ [DONE] F4: Session start and completion flows — *2026-12-24, Review passed: tests green, build up to date; both entry modes, DONE marker, pack on exit, lock verified* · depends: `F3`
- ✅ [DONE] F6: Hold key, tmux menu, status line hints, and run-pi ctl — *2026-12-24, Review passed: tests (96) and build check pass; bindings, ctl state files, one-shot/sticky, status hints verified* · depends: `F3`
- ✅ [DONE] F3: Launcher: tmux windows, ro/rw dirs, env contract, run tool extension, extensions, -- runner — *2026-12-24, Review passed: 87 tests OK, build --check clean, dry-run shows no secrets, modes/env contract/extension forwarding verified. Live check with real pi moved to a new task.* · depends: `F2`
- ✅ [DONE] B1: Regression test: result comes only from run for completed and archived sessions — *2026-12-24, Verified: step/output/outcome come from run document; tests pass* · depends: `F2`
- ✅ [DONE] F2: run adapter, request protocol, and broker core — *2026-12-24, review passed: 62 tests OK, build up to date, ADR flow, socket security and hold lifecycle verified* · depends: `F1`
- ✅ [DONE] F1: Project skeleton, build.py single-file build, config loader, CLI parsing — *2026-12-24, Review passed: 30 tests, build --check OK, config/CLI match ADR 0001*
- ✅ [DONE] D1: Design run-pi architecture, D9 --json bridge contract, and extension forwarding — *2026-12-24, ADR 0001 recorded; implementation tasks added*
