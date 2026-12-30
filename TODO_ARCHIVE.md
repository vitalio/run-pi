### ✅ [DONE] F77: Return the focus to the agent as the run card needs no action

> - **Note:** 2026-12-30, Review passed: waiting fronts run, confirmation returns to the agent only when the card took the focus, auto-confirmed/fallback/lock/manual never switch; tests, README and help agree; stale help sentence already tracked as B26

Today the run window keeps the focus after its card is confirmed and after the call returns (`CardPhase`, `Broker._focus` in `src/broker.py`; `docs/adr/0003-card-phase.md`), so the operator watches `run` while nothing needs action.

Agreed behavior: the focus moves agent -> run only on a `waiting` card (an action is required); it moves run -> agent right on the `running` phase, when the card is confirmed. A step that runs without a waiting card (auto_start/auto_end) never moves the focus away from the agent. `focus = manual` and the focus lock keep disabling every switch.

Affected: `src/broker.py` (`CardPhase.report`, `_wait`, `_focus`), `docs/adr/0003-card-phase.md` (the focus rule), README and `--help` text of `--focus` and the focus paragraph in `src/cli.py`; tests in `tests/test_broker.py`.

Acceptance criteria:
- `waiting` selects the run window; `running` after a `waiting` selects the agent window again; a later `waiting` (end card) selects run again.
- An auto-confirmed step (no `waiting`, also the grace-period fallback) makes no window switch.
- With the focus lock on or `focus = manual`, no switch happens in either direction.
- Tests cover these cases; README and `--help` rows agree.

- Bump: PATCH

---

### ✅ [DONE] B24: Pause marker rewrite can be read half-written by ctl hold

> - **Note:** 2026-12-30, Review passed: the served swap and ctl hold share an exclusive flock on the hold dir, so a canceled marker is never recreated and readers never see a truncated marker; regression tests in tests/test_broker.py and tests/test_runcli.py, ADR note; all checks pass

Broker._pause_started (`src/broker.py`) truncates `pause-request` and then writes "served"; a concurrent `set_hold` (`src/ctl.py`) read in between sees empty content and treats it as a cancelable request, so the pause could be canceled although it already happened.

Approach: write "served" to a temporary file in the same directory and swap it in with `os.replace`, so a reader sees either the old or the new content, never an empty one. Keep the existing behavior that a marker already removed is not recreated (check existence before the swap, remove the temp file on failure).

Acceptance criteria:
- `_pause_started` never exposes an empty or partial marker: the marker content is always the old value or `PAUSE_SERVED`.
- A missing marker is still not recreated and no temp file is left behind.
- A test in `tests/test_broker.py` covers the swap (marker content is `PAUSE_SERVED` afterwards, absent marker stays absent, no leftover files in the hold dir).
- `python3 -m unittest discover -s tests`, `bash -n install.sh`, `shellcheck -S warning install.sh`, `python3 build.py --check` pass.
- Bump: PATCH

- Review (ee7d49a — changes requested):
  - Delivered & verified: `Broker._pause_started` in `src/broker.py` writes `PAUSE_SERVED` to a `mkstemp` file in the hold dir and swaps it in with `os.replace`, so a reader never sees a truncated marker; the temp file is removed on failure; tests `test_pause_started_swaps_the_marker_atomically` and `test_pause_started_keeps_marker_absent_and_leaves_no_temp` in `tests/test_broker.py` pass; the full suite, `bash -n install.sh`, `shellcheck -S warning install.sh` and `python3 build.py --check` pass.
  - To fix:
    1. `Broker._pause_started` (`src/broker.py`): the `os.path.exists(marker)` check followed by `os.replace` is check-then-act. A `ctl hold` cancel (`set_hold` in `src/ctl.py`) that unlinks the marker between the two calls makes `os.replace` recreate it as `served`. Evidence: an in-process run that unlinks the marker right after `exists` returns True leaves `pause-request` = `served`. Impact: the canceled request comes back without its hold file, so the next `ctl hold` in the same step reads `served`, creates no hold file and the requested pause silently does not happen. The previous `O_WRONLY` open without `O_CREAT` never recreated the marker. Acceptance: a marker removed at any point before the swap is never recreated, and the readers' guarantee (old content or `PAUSE_SERVED`, never truncated) holds.
    2. `tests/test_broker.py`: add a regression test that removes the marker between the existence check and the swap and asserts the marker stays absent and no temp file is left behind.
    3. Keep the `_pause_started` docstring claim "A marker already removed ... is not recreated" accurate for the concurrent case.

---

### ✅ [DONE] B23: Keep the pause hint lit until the end card of the paused step

> - **Note:** 2026-12-30, review passed: start card marks the request served, end card or step end clears it, hold during the pause keeps it; tests, shell checks and build check pass

A requested pause (`ctl hold`) holds the whole step, both the start and the end card, but `Broker._pause_served` (`src/broker.py`) clears the request marker and the `pause` hint on the first waiting card, so the hint disappears while the pause still applies to the end card.

Agreed behavior: the pause stays one request for the whole step (start and end card); the `pause` hint stays lit until the end card of that step has been served or the step ended, then clears. A second `hold` before the first pause still cancels the request.

Affected: `src/broker.py` (`CardPhase._wait`, `_pause_served`, `_hold_release`), `src/ctl.py` (`hold`), `src/tmuxctl.py` (`mark_pause`); tests in `tests/test_broker.py`, `tests/test_ctl.py`; README and `--help` wording of the pause description where it says when the request ends.

Acceptance criteria:
- After the start card is served the hint and the request marker stay; the end card still pauses.
- The hint clears after the end card is served, and when the step ended without an end card.
- Cancel by a second `hold` before the pause and the sticky `hold_all` behavior are unchanged.
- Unit tests cover start-then-end and the no-end-card case; README/`--help` stay consistent (README table test passes).

- Bump: PATCH

---

### ✅ [DONE] F76: Show a confirm card in the status line and draw state labels in the tab style

> - **Depends on:** `B22`
> - **Note:** 2026-12-30, review passed: confirm-only status card, state labels in tab style; tests, shellcheck, build check pass; MINOR release

Wish: after F75 the status line prints every state (`agent: working | run: running`) and the label colors are poor: working and running labels are barely visible, while the waiting labels stand out as a patch inside tabs. Only a state that needs a decision from the operator should draw attention, and a state that resolves itself should not flash.

Behavior:
- The status line no longer prints the state of the windows or panes (`STATE_LINE`, `PANE_STATE_LINE` in `src/tmuxctl.py` leave the status text); the states stay visible only in tabs, pane titles and window titles.
- While the run window or pane waits for a decision (`confirm`), the status line shows the card `run: confirm` to the left of the prefix key hint: the whole card in yellow with a padding on both sides, drawn like the prefix mark (`PREFIX_NAME_MARK`). `reply`, `working` and `running` show no card; no card when nothing waits for a decision.
- Tab and pane title labels of every state (`working`, `running`, `confirm`, `reply`) carry no colors of their own: they are drawn in the text style of their tab or title. Yellow appears only in the confirm card.
- A `confirm` that resolves by itself is not a card: this relies on the longer phase grace of `B22`, nothing else changes there.

Acceptance criteria:
- Tests in `tests/test_tmuxctl.py` cover: no state text in the status line, the card for `confirm`, no card for `reply`, `working` and `running`, and state labels in tabs and pane titles drawn in the tab or title style without own colors.
- README state list, colors and `--help` rows change together; `tests/test_readme.py` passes.
- `python3 -m unittest discover -s tests` passes.

- Bump: MINOR

---

### ✅ [DONE] B22: Phase grace is shorter than run start-up

> - **Note:** 2026-12-30, review passed: grace 1.5 s above measured start-up, ADR updated, test covers event within shipped grace; 500 tests pass

Problem: `PHASE_GRACE` (0.3 s, `src/broker.py`) is shorter than the start-up of run alone (300-380 ms for run -V with run 0.82.0). An auto-confirmed step reports running only after the grace period, so the fallback still shows [confirm] and rings bell_confirm on every auto-confirmed step, contrary to ADR 0003 (`docs/adr/0003-card-phase.md`). Impact: false confirm labels and bells with auto-confirm settings.

Decision: raise the single constant `PHASE_GRACE` to about one second, with a margin over the measured start-up of run; no setting (ADR 0003 rejects one). The cost is accepted: with a run that sends no phase events the fallback `confirm` label and bell appear up to that much later.

Acceptance criteria:
- `PHASE_GRACE` in `src/broker.py` is above the measured start-up of run with a margin; the measured value is stated in the ADR.
- `docs/adr/0003-card-phase.md` (Fallback and Consequences) states the new value instead of "on the order of 0.3 s".
- `tests/test_broker.py` still passes with the constant patched, and a test shows that an event arriving within the new grace period produces no fallback `confirm` and no bell.
- `python3 -m unittest discover -s tests` passes.

---

### ✅ [DONE] F75: Show a working state on the agent tab while the model works

> - **Depends on:** `B21`
> - **Note:** 2026-12-30, review passed: working state, waiting vs working label styles, no bell/goto/focus for working; tests and checks green

Wish: a clear indication of which tab or pane is working and which waits for the operator. Today the agent tab has no label while the model works, and the run label is cleared once a step result goes back, so after `run` finished nothing shows that the model is busy.

Behavior:
- New agent state `working`, shown as `[working]` from the start of a model turn (`turn_start` in `src/ext/run_tool.js`) until `reply` replaces it. `STATES` in `src/protocol.py` and `Broker.notify_state` in `src/broker.py` carry it; session start sets no label.
- Waiting states (`confirm`, `reply`) are visibly different from working states (`working`, `running`): waiting labels are drawn in a noticeable color, working labels muted. Tabs, split pane titles and the status line prefix (`STATE_LINE` in `src/tmuxctl.py`) show the same. Pick the colors and any settings in this task and keep them consistent with the pane title styling of the split layout.
- `working` rings no bell, is not in `ATTENTION_ORDER` (goto never selects it) and does not move the focus. The status clock keeps its meaning.

Acceptance criteria:
- Tests in `tests/test_ext.py`, `tests/test_broker.py`, `tests/test_protocol.py` and `tests/test_tmuxctl.py` cover the new state, its clearing by `reply`, the tab, pane title and status line rendering, and that bell, goto and focus ignore it.
- README state list, colors and `--help` rows change together; `tests/test_readme.py` passes.
- `python3 -m unittest discover -s tests` passes.

---

### ✅ [DONE] B21: Move the focus automatically only when the operator has to act

> - **Note:** 2026-12-30, review passed: focus moves only on a waiting card and on reply; no return after a step or from the grace fallback; tests cover tabs and split; follow-up B22 records the grace period vs run start-up

Problem: with `focus = auto` the operator scrolled the run pane to read history and it jumped back to the bottom although no action was required; the return to the agent after a step can also take the focus while the operator types in pi.

Agreed rule: automatic focus changes only when the operator has to act: a waiting card (`confirm`, focus to the run window or pane) and the model waiting for a reply (`reply`, focus to the agent window or pane). Both may leave copy mode in the target, as the operator must see the newest output. Nothing else moves the focus or the scroll.

Cause (not verified): `Tmux.front_command` (`src/tmuxctl.py`) always ends with `send-keys -X cancel` in the target pane, and the broker `_focus` (`src/broker.py`, `CardPhase`) uses it for every automatic switch, including the return to the agent after a step (`CardPhase.__exit__`) and the fallback after `PHASE_GRACE` when no phase event arrives. `notify_state` for `reply` only sets the label and rings today. See `docs/adr/0003-card-phase.md`.

Steps:
- Diagnose first: record which phase events arrive for auto-confirmed steps and whether the `PHASE_GRACE` fallback fires; note the finding in the task.
- Remove the return to the agent after a step; add the automatic focus to the agent on `reply` (`Broker.notify_state`), still bound by `focus = auto` and the focus lock.
- goto (`Tmux.goto`, key, menu, `ctl goto`) keeps changing focus and scrolling to the bottom.
- Focus lock and `focus = manual` behave as before.

Acceptance criteria:
- Unit tests in `tests/test_tmuxctl.py` and `tests/test_broker.py` cover, in `tabs` and `split`: focus and scroll on `confirm` and on `reply`; no focus change and no copy-mode cancel after a step returns or for auto-confirmed steps; lock and `focus = manual` keep the view; goto unchanged.
- README focus/goto section and ADR 0003 (focus part) match the behavior.
- `python3 -m unittest discover -s tests` passes.

Diagnosis (run 0.82.0): starting `run` alone takes 300-380 ms (`run -V`, five
samples), longer than `PHASE_GRACE` (0.3 s). An auto-confirmed step emits only
`running` (no `waiting`, per ADR 0003), and it arrives after the grace period,
so the fallback fires on every auto-confirmed step: `[confirm]`, bell, focus
to run with copy-mode cancel, and on return focus back to the agent with
another cancel. A full nested probe was not possible: `run` refuses to start
a session from inside a running block.

---

### ✅ [DONE] F73: Mute the bottom hint bar color in the help popup

> - **Note:** 2026-12-29, review passed: hint bar light text on muted gray, tests/shellcheck/build check pass; live theme check not possible in review, light theme covered by B15

Problem: in the popup viewer (`ctl help --popup`, `ctl config --popup`) the bottom hint line (`q close | arrows, ...`, the `less` prompt) is drawn as dark text on bright cyan (`-DP` colors in `src/viewer.py`), which is too loud. The key names in the text are fine.

Change: the prompt background uses a muted shade of the palette cyan (`DRACULA_MUTED_CYAN` in `src/tmuxctl.py`); `KEY_SGR`, headings and `HINT_ACTIVE_STYLE` stay unchanged. No new setting.

Acceptance criteria:
- The hint bar is readable on a dark terminal theme (live check, and a note of the result on a light theme next to `B15`).
- `NO_COLOR` and non-TTY output are unchanged.
- `tests/test_viewer.py` covers the prompt color; the README popup viewer description is updated together.
- `python3 -m unittest discover -s tests`, `bash -n install.sh`, `shellcheck -S warning install.sh`, `python3 build.py --check` pass.

- Bump: PATCH

---

### ✅ [DONE] L3: Add CI test and shell-lint commands to AGENTS.md verification

> - **Note:** 2026-12-29, Review passed: AGENTS.md verification matches CI checks; unit tests, bash -n, shellcheck, build check and todo --check pass. No release: only AGENTS.md and backlog changed, no shipped deliverables.

Problem: The verification bullet in AGENTS.md lists only the build, build check and install commands, while CI also runs the unit tests and the installer shell checks. An agent that follows AGENTS.md can skip checks that CI enforces.

Outcome: The AGENTS.md verification commands match the checks CI runs, so local verification covers everything CI checks.

Acceptance criteria:
- AGENTS.md verification lists `python3 -m unittest discover -s tests`, `bash -n install.sh` and `shellcheck -S warning install.sh` in addition to the existing commands.
- Every check command in `.github/workflows/ci.yml` is in the AGENTS.md verification list, and every listed command passes.
- `todo --check` passes.

---

### ✅ [DONE] F68: Highlight the help and menu words while their windows are open

> - **Depends on:** `F67`
> - **Note:** 2026-12-29, review passed: help and menu hint words highlight while their windows are open; tests and checks pass

Wish: the `help` and `menu` words of the key hint are highlighted (same style and padding as `F67`) while the help popup or the menu is open.

Verified live on tmux 3.4: the status line keeps refreshing while a popup or a menu is open; a key-bound chain `set option ; display-menu ... ; unset option` (same with `display-popup -E`) waits until the window closes (Escape or a chosen item); an external `tmux display-menu` call, as `ctl menu` makes from `run-shell -b`, also returns only after the menu closes.

Agreed:
- Two new session options next to `PAUSE_OPTION`, one for the open help popup and one for the open menu; their conditions join `hint_conditions`, so `help` and `menu` use the `F67` active style and padding.
- `help`: `help_popup` returns a tmux chain that sets the help option, runs `display-popup -E ...` and clears the option, so the key binding and the menu entry "Help" both highlight it.
- `menu`: `show_menu` in `src/ctl.py` sets the menu option before `tmux.execute(display-menu ...)` and clears it in `finally`, which covers the key binding and the menu reopening after a switch.
- Display only: a failure to set or clear the option is ignored, as for `mark_pause`.

Affected: `hint_conditions`, `help_popup`, `menu_command` / `ui_commands` (help entry and binding) and the option constants in `src/tmuxctl.py`; `show_menu` in `src/ctl.py`; the README paragraph on the key hint; `docs/adr/0001-architecture.md`; tests.

Acceptance criteria:
- `help` is highlighted exactly while the help popup is open (from the key or the menu), `menu` exactly while the menu is open, including after a switch reopens it; both lose the highlight on close.
- The container socket protocol gains no settings action; the plain-text launch hint (`hint_line`) stays unchanged.
- README describes the two new highlights; the repository verification commands and the test suite pass.

- Bump: MINOR

---

### ✅ [DONE] F72: Append a caller help file to the help popup

> - **Depends on:** `F71`, `F69`
> - **Note:** 2026-12-29, review passed: help_file appended after built-in help, validated at launch, vanished file shows a notice; tests and build checks pass

Wish: a wrapper that launches run-pi can show its own help text in the help popup, so operators see the wrapper commands next to the run-pi keys.

Agreed:
- Setting `help_file` (flag `--help-file PATH`, config key `help_file`, default none), read on the host like the other settings; the container socket protocol carries no settings action.
- The text is appended after the built-in help; it never replaces it, so the key list always matches the real bindings. The file is plain text or Markdown and goes through the same viewer and styling as the built-in help.
- The file is read when the help opens, so a wrapper may update it during the session. The popup command and `run-pi ctl -s SESSION help` receive the path the way they receive the key settings.
- A missing or unreadable file, invalid UTF-8, or a file above a stated size limit fails at launch with an explicit error naming the path; a file that disappears later shows a one-line notice instead of the appended text.

Affected: `src/config.py` (`SCHEMA`), `src/cli.py` (flag, help row), `src/ctl.py` (help output), `src/tmuxctl.py` (help popup command, menu help entry), README tables and the help section, `docs/adr/0001-architecture.md`, tests; README parity tests pass.

Acceptance criteria:
- With `--help-file` the help popup and `ctl help` show the built-in help followed by the file text; without it nothing changes.
- Invalid or missing files fail at launch with a clear message; the size limit and the behavior for a vanished file are covered by tests.
- `ctl config` shows `help_file` with its source; the repository verification commands and the test suite pass.

---

### ✅ [DONE] F70: Add a label setting to replace the run-pi name shown in the session

> - **Note:** 2026-12-29, review passed: label shown in status line, menu title, quit prompt and exit message; escaped per tmux expansion; invalid values fail at launch; tests and checks pass; released v0.39.0

Wish: a wrapper that launches run-pi can show its own name instead of `run-pi` in the places the operator sees inside the session; the session suffix stays.

Agreed: setting `label` (flag `--label TEXT`, config key `label`, default `run-pi`), read on the host like the other settings; the container socket protocol carries no settings action. The tmux session name (`run-pi-<session>` in `src/tmuxctl.py`, also the server socket name and every `-t` target) does not change; only displayed text does.

Places that show the name today and take the label:
- Status line left part: `status-left` is ` #S | ` (the tmux session name); it becomes the label followed by `-<session>` (for example `my-agent-s2267`), and `status-left-length` follows the text length.
- Menu title: `display-menu -T run-pi`.
- Quit confirmation text: `Quit run-pi and stop the agent? (y/n)`.
- First line of the key help (`ctl_help_text` in `src/ctl.py`): `run-pi key bindings (tmux, host only)`.
- The tmux window exit message `run-pi: exited with ...` (`src/tmuxctl.py`).

Stay `run-pi` (program identity, not branding): command line errors and warnings on stderr, `--help`, the tool messages `run-pi: ...` the extension returns to the agent (`src/ext/run_tool.js`), temporary directory prefixes.

Value rules: text is shown literally, so `#` is escaped for tmux formats; control characters and newlines are rejected with a clear error; an empty value is an error; the maximum length is checked against a stated limit and fails at launch with a message instead of being cut silently. The value reaches `ctl` and the menu commands the same way the key settings do, so the menu and the quit confirmation use it too.

Affected: `src/config.py` (`SCHEMA`), `src/cli.py` (flag, help row, config-source parity), `src/tmuxctl.py` (status-left, menu title, quit text, exit message), `src/ctl.py` (help heading, `config` output), README tables and the status line paragraph, `docs/adr/0001-architecture.md`, tests; README parity tests pass.

Acceptance criteria:
- With `--label X` the status line, the menu title, the quit confirmation, the help heading and the exit message show `X`; without it everything shows `run-pi` as before.
- The status line still ends the name with the session suffix; a label with `#`, spaces or non-ASCII text (`café`) is shown literally; invalid values fail at launch with an explicit error.
- Session names, sockets and `ctl -s` binding are unchanged; `ctl config` shows `label` with its source.
- The repository verification commands and the test suite pass.

- Decision (agreed with the user): the key help heading is out of scope; since F71 the compact help has no heading with the name, so there is nothing to replace, and the `run-pi --help` pointer stays as program identity.

- Bump: MINOR

---

### ✅ [DONE] B20: Clear the wait clock before the step result is sent to the agent

> - **Note:** 2026-12-29, Review passed: clock cleared before reply; 200x class loop, full suite and checks pass; released as PATCH

Problem: `BrokerWaitClockTest.test_step_request_restarts_the_clock_until_its_result` in `tests/test_broker.py` fails intermittently in the full suite (`AssertionError: <timestamp> is not None` at the final `assertIsNone(self.wait())`; reproduced once in three full runs, the other two passed).

Cause (read from `src/broker.py`): the connection handler sends the result with `self._reply(conn, result)` and only afterwards calls `self._wait_end()`, which removes the status clock file. The caller receives the result first and can read the clock before it is cleared, so a client (or the test) that checks right after the reply sees a stale clock. The same gap shows the elapsed time for a moment after the model already got its answer.

Required: stop the clock before the result is sent, so that once a caller has the reply the clock is already gone. Keep the rules of the wait clock: `state` requests do not stop it, a failed or rejected step stops it, a repeated `reply` keeps the running one.

Affected: the order of `_reply` and `_wait_end` in the connection handler in `src/broker.py`; `tests/test_broker.py` (`BrokerWaitClockTest`), README or `docs/adr/0001-architecture.md` only if they state the order.

Acceptance criteria:
- After a step request returns, the wait clock is already cleared in every run; `BrokerWaitClockTest` passes 200 times in a row (a loop over the class, not the full suite).
- The clock still restarts at a step request, survives `state` requests and is cleared after a failed step.
- The repository verification commands and the full test suite pass.

---

### ✅ [DONE] F71: Make the built-in help compact

> - **Note:** 2026-12-29, Review pass: help is compact (<=30 lines, all bindings), dropped facts present in README; tests, shell checks and build check pass. Released as PATCH

Problem: the key help (`ctl_help_text` in `src/ctl.py`) is a long wall of text. Besides the key list it describes the status line, split tabs, auto-focus, the shell tab, approval settings and config key names, all of which README and `--help` already cover.

Required: the help keeps only what the operator needs at hand and points to README and `run-pi --help` for the rest.
- Keep: a heading with the prefix, one short line per active binding (key, word, effect; chords in their own short list), the state labels `[running]`, `[confirm]`, `[reply]` in one line, the meaning of the highlighted hint words in one line, and one closing line naming README and `run-pi --help` for settings and layouts.
- Drop: config key inventories, layout and tab descriptions, auto-focus and shell paragraphs, approval setting explanations and the status line color notes.
- Structure as short sections with a heading each (plain text now; the viewer task renders it in a Markdown style).

Affected: `ctl_help_text` in `src/ctl.py`, the help section of README, tests in `tests/test_ctl.py`.

Acceptance criteria:
- With default settings the help is at most 30 lines and contains every active binding with its key; disabled bindings are shown as disabled or omitted consistently.
- No fact is lost from the project: whatever is dropped stays in README or `--help`; README parity tests pass.
- The repository verification commands and the test suite pass.

---

### ✅ [DONE] F69: Show help and settings in a scrollable, closable, styled popup

> - **Depends on:** `F67`
> - **Note:** 2026-12-29, review passed: popups page via less -R with margins, palette styles, close hint; Enter fallback; pipe output unchanged; 456 tests pass. Released as MINOR.

Problem: the help and settings popups (`display-popup -E` with `CLOSE_PROMPT` in `src/tmuxctl.py`) print their text once and wait in `read -r _`: typed characters show up, the text does not scroll, only Enter closes the popup, nothing says how to leave, and the text from `ctl_help_text` (`src/ctl.py`) has no margins or formatting.

Agreed:
- Both popups (help and settings) share one viewer.
- The text is rendered in a light Markdown style by run-pi itself, without a new dependency: headings in the palette accent, key names in the cyan of the key hint highlight (`F67`), key/description rows aligned, a margin on every side inside the popup. Colors come from the existing palette constants in `src/tmuxctl.py`, none are duplicated.
- Pager: `less -R`; scrolling by arrows, PgUp/PgDn and the mouse wheel; typed characters are not echoed. The popup closes with `q`; Esc is not required (a live check found no way to bind Esc to quit in `less` 590 without breaking scrolling). The pager must not exit by itself on a short text.
- The way out is always visible: the bottom line of the pager (the `less` prompt) reads like `q close | arrows, PgUp/PgDn, wheel scroll`, styled with the palette; verify live that the prompt option shows it in the installed `less`.
- Without `less` in `PATH` the popup falls back to the plain output with a line `Press Enter to close`, as today (the script view treats `pygmentize` as optional the same way).

Check first (live, installed `less` and tmux 3.4): that the mouse wheel scrolls inside the popup and that the custom prompt line shows the close hint.

Affected: `CLOSE_PROMPT` and the help and settings popup commands in `src/tmuxctl.py` (both places that build them), `ctl_help_text` and the `config` output path in `src/ctl.py`, README (help and menu sections), tests in `tests/test_ctl.py` and `tests/test_tmuxctl.py`.

Acceptance criteria:
- The help and settings popups scroll, close on `q`, show no typed characters and tell how to close and scroll on their bottom line.
- Text has margins on all sides and Markdown-style headings and key names; with `NO_COLOR` set or without a TTY the plain text stays readable and unchanged in content.
- Without `less` the popups still open and close with Enter.
- `ctl help` and `config` keep printing the same content to a pipe; README describes the viewer and the close key; the repository verification commands and the test suite pass.

---

### ✅ [DONE] F67: Highlight active lock, zoom, shell and pause words in the key hint

> - **Depends on:** `F65`
> - **Note:** 2026-12-29, Review passed: all words highlight while their state holds, padding keeps highlights apart, launch hint unchanged, socket protocol unchanged, tests pass; released v0.37.0

Wish: the key hint in the status line shows which switches are on by highlighting their own word, so the state is visible where the key is written.

Agreed:
- Words: `lock` while the focus lock is on, `zoom` while the active pane is zoomed (`split`), `shell` while the shell is open (see `F65`), `pause` while a pause is requested. The `pause` highlight clears when the pause happens or when the operator cancels the request by pressing the pause key again.
- Style: dark text on cyan `#8be9fd` (bold, like the `auto` indicator); the color is a new palette constant next to the other Dracula constants in `src/tmuxctl.py`, the existing colors stay (purple active tab, pink prefix name, orange `auto`).
- Padding: a highlighted word carries one space of padding inside its background on both sides, so neighboring highlights, the `auto` indicator and the prefix label never merge into one block; unhighlighted words keep their current look (underlined, bold while the prefix is held).
- Not in this task: `help` and `menu` (see the follow-up task).

Check first: where each state comes from for the tmux format (a tmux flag such as `window_zoomed_flag` for zoom; a window or session option written by the host side for lock, shell and pause, as `@runpi_state` is) and that the hint refreshes within the status interval. The source of the "pause requested" state is not verified: look at the hold flow in `src/ctl.py` and `src/broker.py` first.

Affected: the palette constants, `PREFIX_KEY_MARK`, `key_hint`, `_hint` and `status_format` in `src/tmuxctl.py`, the host-side state writer in `src/ctl.py` and `src/broker.py`, the README paragraph on the key hint, `docs/adr/0001-architecture.md`, tests.

Acceptance criteria:
- Each word is highlighted exactly while its state holds and loses the highlight when it ends; the container socket protocol gains no settings action.
- Padding keeps adjacent highlighted words visibly separate.
- The plain-text hint printed at launch (`hint_line`) stays unchanged.
- README describes the highlight and the color; the repository verification commands and the test suite pass.

---

### ✅ [DONE] B19: A click on a pane title in split does not select the pane

> - **Note:** 2026-12-29, review passed: operator decision applied, README documents the tmux 3.4 limitation; tests and build check pass; docs-only, no release

Problem: in `split` a click on the title of a pane (its top border line) does not move the focus to that pane. `src/tmuxctl.py` binds the tab click (`MouseDown1Status`) and `MouseDragEnd1Pane` only; no binding exists for a click on the pane border (`MouseDown1Border`). Whether tmux has a default action for that click is not verified.

Required: a click on the title or border of a pane selects that pane, like a click inside it.

Check live in tmux first: which area of the title line tmux reports as the border; the click must not break dragging a border to resize; the result with the focus lock (F59) on and with an open shell (see `F65`; both touch the click handling in `split`).

Affected: the mouse bindings in `src/tmuxctl.py`, the README paragraph on panes and tabs, tests in `tests/test_tmuxctl.py`.

Acceptance criteria:
- In `split` a click on a pane title selects that pane; a click on the already active pane changes nothing.
- Dragging a border still resizes; copy-mode selection with the mouse still works.
- README describes the click; the repository verification commands and the test suite pass.

Live findings (tmux 3.4, side-by-side split, `pane-border-status top`, mouse on):
- No default `MouseDown1Border` binding exists; only `MouseDrag1Border resize-pane -M`.
- A click on the top title line (row 0) fires no key event at all: neither `MouseDown1Border` nor `MouseDown1Pane` nor `MouseDown1Status` bindings run, so no binding can select the pane there.
- Only the vertical divider column fires `MouseDown1Border`, with `mouse_pane` (`=`) set to the left pane.
- With `pane-border-status bottom` a click on a title line fires `MouseDown1Border` with `mouse_pane` set to the pane owning that title, so `select-pane -t =` would work there.
- Open question: move titles to the bottom, or keep them on top and record the tmux limitation.

Decision (operator): keep the pane titles on top and document the tmux limitation in the README paragraph on panes and tabs; no new mouse binding, because a top title click reaches no binding in tmux 3.4.

---

### ✅ [DONE] F65: Show the shell tab only while the shell is open

> - **Note:** 2026-12-29, review passed: tests, build check, live tmux tab check ok

Wish: with `shell = on` (the default) the `shell` tab is hidden; `shell_key` (`Ctrl+b s` by default) opens the shell and the same key hides it. The shell process still starts with the session; only its tab and place are shown on demand.

Agreed:
- Works by default with `shell = on`, no new setting; `shell = off` stays as it is. The hint line always lists `shell` among the other keys (`pause goto ... shell`) when `shell = on`, also with `mouse = on`; the current rule that hides it with the mouse on (the shell-key filter before `hint_line` in `src/tmuxctl.py`) goes away.
- Opening the shell shows its tab and gives it the focus. There is no collapsed-but-visible state: collapsing the shell means hiding it, the process keeps running.
- Focus lock (F59): with the lock on, auto-focus never takes the focus from an open shell and never hides it; the lock is switched on by hand only.
- Lock off: auto-focus may take the focus from the open shell. In `tabs` the shell window is deselected and its tab is hidden (the tab is drawn only while the window is selected). In `split` the shell pane only loses the focus and stays on the right; agent and run alternate on the left, as today. Only `shell_key` hides the shell in `split`.
- A click on the open shell tab selects the shell pane when another pane is active and does nothing when the shell is already active; it never hides the shell.

Hiding must be checked live in tmux first (conditional tab format keyed on a window option, as `SPLIT_TAB_FORMAT` and the hidden `collapsed` window already do).

Affected: `TAB_FORMAT`, `CURRENT_TAB_FORMAT`, `SPLIT_TAB_FORMAT`, the shell expand and collapse code, `_focus` interplay and the hint filter in `src/tmuxctl.py` and `src/broker.py`, `src/cli.py` help rows, README (shell tab section, key hint paragraph, `--shell` and `shell_key` rows), `docs/adr/0001-architecture.md` where it describes the shell tab, tests.

Acceptance criteria:
- A fresh session shows no `shell` tab in either layout; `shell_key` opens the shell with the focus and shows its tab; the same key hides it again and the shell process keeps running.
- Lock on: an open shell keeps the focus and stays shown when a card or reply waits. Lock off: in `tabs` the window switches and the shell tab disappears; in `split` the focus moves to the pane that needs input and the shell stays open on the right.
- A click on the open shell tab only selects the shell pane (split) and never hides it.
- The hint lists `shell` with `shell = on` for any `mouse` value and omits it with `shell = off`.
- Help, `--help` and README agree and the README parity tests pass.
- The repository verification commands and the test suite pass.

---

### ✅ [DONE] F66: Add --start-only to start a session and print its id as JSON

> - **Note:** 2026-12-29, review passed: shared start step, JSON result, help/README parity, 425 tests, build check

Implement the `--start-only` option agreed in `docs/adr/0004-start-only.md`: start a new session with the same start path as a launch without `-s`, print one JSON result on stdout and exit without opening tmux.

Affected: `src/launcher.py` (extract the start step from `launch` into one function used by both paths), `src/runcli.py` (route the `run` child stdout to stderr in this mode), `src/cli.py` (option, incompatibility checks, JSON output, help row next to `-s`), README (Options row, Exit codes table), `docs/adr/0001-architecture.md` where it describes the start contract (reference ADR 0004), tests.

Acceptance criteria:
- Without `--start-only`, behavior is unchanged and the existing tests pass.
- `launch` and `--start-only` share one start function; a test shows the environment passed to `run --start --confirm --json-out` is identical for both with the same settings and flags.
- Each of `-s`, `-n/--dry-run`, `-- CMD...`, `--update` and `--uninstall` combined with `--start-only` exits 2 with a message on stderr and nothing on stdout, each tested separately.
- Setting flags and `RUN_PI_CONFIG` are accepted and applied to the start environment.
- Success exits 0 with exactly one stdout line `{"schema": 1, "ok": true, "session": "S"}`; no tmux command runs.
- Cancel exits 130 with one JSON line, `error.code` `cancelled`; failure exits 1 with one JSON line, `error.code` `failed`; with 130 and 1 the line contains `session` whenever `run` returned it (tested for both codes).
- A stub `run` that writes to its stdout leaves only the JSON line on run-pi stdout; its output appears on stderr.
- A terminal on stdin starts a rule-only session; an empty piped bundle fails as in a normal launch.
- `--help` and README agree: an Options row for `--start-only`, and one Exit codes table that lists 0, 1, 2, 10 and 130 together with whether `--start-only` prints JSON for each; the README parity tests pass.
- `python3 build.py`, `python3 build.py --check`, `sh install.sh --yes >/dev/null` and the test suite pass.

---

### ✅ [DONE] D9: Design: a supported way to get the session id before the agent starts

> - **Note:** 2026-12-29, Interface agreed in docs/adr/0004-start-only.md; implementation in F66

Problem: a wrapper that launches run-pi with a bundle on stdin cannot learn the id of the new session before the agent starts. run-pi creates the session internally (`RunCli.start` in `src/runcli.py` runs `run --start --confirm --json-out`, called from `src/launcher.py`) and opens the tmux windows in the same call, so the id is known only inside run-pi.

Context: the wrapper must write a per-session record keyed by the session id before the agent first step. Today it repeats the internal start step: it calls `run --start --confirm --json-out PATH` itself with the environment run-pi builds for its own `run` calls (currently `RUN_BLOCK_HANDOFF=tool`, set in `src/runcli.py`), reads `session` from the result and then launches `run-pi -s SESSION`. That start call and its environment are internal details of run-pi, not a documented interface.

Impact: any change to how run-pi starts a session (flags, environment, confirm behavior, result format) silently breaks the wrapper or makes it start sessions that differ from what run-pi would create. The wrapper tests stub the tools, so they do not catch this; it shows up only at a manual launch after a toolchain refresh.

Requested capability: a supported, documented way to get the session id before the agent starts, with the same start semantics run-pi uses itself. Candidate shapes:
- A mode that starts a new session from the stdin bundle (start card and confirm included), prints one JSON result on stdout (`{"ok": true, "session": "..."}`, or `ok: false` with an `error.code` that tells a cancel from a failure) and exits without opening tmux, so the caller can then run `run-pi -s SESSION`.
- A start hook that runs with the session id before the agent window opens and can abort the launch on failure.

Constraints:
- No change to the current behavior of run-pi without the new option.
- The result is machine-readable and stable across versions; the exit codes for cancel and failure are documented.
- run-pi stays independent of any container runtime, checkout layout and VCS (`AGENTS.md`); the new interface must not carry a settings action in the container socket protocol.

Open questions to settle: which shape (mode or hook, or both); the flag name and where it sits next to `-s` in `src/cli.py`; the exact JSON fields and `error.code` values; exit codes for ok, cancel and failure; whether the same environment and start card as the normal launch are guaranteed by sharing one code path with `launcher`; how the bundle on stdin and a later `-s SESSION` launch fit together (the session left unattended between the two calls).

Outcome: an ADR in `docs/adr/` with the agreed interface and follow-up implementation tasks (code, tests, README and `--help` rows together).

---

- ✅ [DONE] L1: Review AGENTS.md: remove implementation details — *2026-12-29, Pass: AGENTS.md holds only invariants and verification commands; socket rationale is in docs/adr/0001-architecture.md; tests, build check and todo --check pass. No release: documentation-only change* · depends: `L2`
- ✅ [DONE] F60: Show the time since the last model response in the status line — *2026-12-29, Review passed: wait clock shown in status line, no protocol/config change; 409 tests pass; release MINOR* · depends: `F57`
- ✅ [DONE] F64: Move the focus lock flag with the active window or pane — *2026-12-29, review passed: lock icon (U+26BF) follows the active window or pane in tabs and split; tests, build check pass*
- ✅ [DONE] F59: Lock the focus on the current window or pane with its own key — *2026-12-29, review passed: lock key, chord, menu entry and ctl set lock verified; tests pass; shared icon format marks tab and pane title* · depends: `F57`, `F58`
- ✅ [DONE] F63: Follow the run card phase for the run tab label and focus — *2026-12-29, review passed: phase channel, broker mapping, fallback, docs and tests verified; released v0.31.0* · depends: `F41`
- ✅ [DONE] D3: Design: report the run card phase (confirm vs running) to run-pi — *2026-12-29, ADR 0003 records the phase channel mapping; follow-up F63*
- ✅ [DONE] F53: Start a rule-only session when run-pi runs on a TTY without a bundle — *2026-12-29, review passed: rule-only start on a terminal works, piped and empty bundle paths kept, help/README/ADR consistent, tests and build check pass*
- ✅ [DONE] F58: Auto-focus always switches and scrolls the target to the bottom — *2026-12-29, Review passed: focus and goto select the target and leave copy mode; manual never switches; tests, build check pass*
- ✅ [DONE] F62: Show the hint letter underlined and bold without a background in both prefix states — *2026-12-29, review passed: hint letter bold+underlined, no colors, same in both prefix states; tests and build check pass; PATCH release*
- ✅ [DONE] F61: Keep the hint letter text color when the prefix is held, change only its background — *2026-12-29, review passed: hint letter keeps text color, bg #282a36 differs from held-prefix bar; tests and build check pass*
- ✅ [DONE] B18: Launcher spawns one tmux process per command — *2026-12-29, review passed: one batched tmux call for post-pane commands, constant invocation count tested, failure aborts launch, suite green*
- ✅ [DONE] F57: Status bar look: tab separators, key letter backgrounds, no expanded glyph — *2026-12-29, review passed: separators, no expanded glyph, key backgrounds; tests pass; released v0.29.1*
- ✅ [DONE] B17: Unreachable socket test waits for the full connect retry limit — *2026-12-29, review passed: short connect limit (0.3 s), fake server stops with the harness, test now ~0.3 s, suite passes (375 tests). No release: only tests changed*
- ✅ [DONE] F54: Three tab states shared by both layouts and a more visible prefix bar — *2026-12-28, Review passed: tests green, build check clean, docs and help agree; released as a minor bump* · depends: `F27`
- ✅ [DONE] F27: Pane zoom in the split layout with the host shell tab — *2026-12-28, review passed: zoom_key/zoom_chord bind resize-pane -Z in split only; hints, help popup, --help, README and tests consistent; 370 tests pass* · depends: `F50`, `F56`
- ✅ [DONE] F56: Interrupt a running step from a host tmux key — *2026-12-28, review passed: tests, build check, docs and help consistent; released as a MINOR bump*
- ✅ [DONE] D6: Design: tmux key that interrupts a running step — *2026-12-28, Design recorded in docs/adr/0002-step-interrupt.md; implementation in F56; run-block SIGINT contract listed in the ADR*
- ✅ [DONE] F55: Enable the host shell tab by default — *2026-12-28, Review passed: default on in config, help, README, ADR; suite (352 tests) and build check pass with stdin from /dev/null. Released as MINOR.*
- ✅ [DONE] B16: Reopen of a completed session still asks with auto_reopen on — *2026-12-28, review passed: auto_reopen exported as on/off; verified against run --config, build check and 351 tests; released as PATCH*
- ✅ [DONE] F50: Expand and collapse the shell pane in the split layout — *2026-12-28, review passed: shell expand/collapse in split verified by stub-tmux pane model, focus keeps active shell, docs and help in sync; follow-up F52 recorded* · depends: `F49`
- ✅ [DONE] F49: Host shell tab in the session workdir — *2026-12-28, review passed: shell tab verified (config, flag, env without contract, split window, docs, tests)* · depends: `F23`, `F44`, `F46`
- ✅ [DONE] F41: Re-issue a pending step confirmation when a session is bound again — *2026-12-28, review passed: resume action, pending_step selection, follow-up delivery, tests, README and ADR verified* · depends: `F40`, `D5`
- ✅ [DONE] D5: Record the run window log replay decision in the architecture ADR — *2026-12-28, Log replay decision recorded in docs/adr/0001-architecture.md*
- ✅ [DONE] F51: Enable auto_reopen by default — *2026-12-28, review passed: default on, off via flag/config, auto indicator unaffected, help/README/ADR/tests agree*
- ✅ [DONE] F40: Replay the run window log when a session is bound again — *2026-12-28, review passed: replay of finished steps verified, tests green; released v0.21.0*
- ✅ [DONE] F25: Show effective settings and their sources — *2026-12-28, review passed: config command, ctl config and menu Settings entry list every config key with source; tests cover flag, config, default and session sources* · depends: `F26`, `B13`, `F48`
- ✅ [DONE] F48: Draw a full card frame in the run pane of the split layout — *2026-12-28, Review passed: frame exported only for split run pane broker calls; env override, start card and tabs verified; tests and build check pass*
- ✅ [DONE] B13: Session menu overrides survive a relaunch — *2026-12-28, Review passed: overrides cleared at launch, tests cover relaunch and first launch*
- ✅ [DONE] F46: Default focus auto in both layouts — *2026-12-28, review passed: single focus default auto verified by tests, help, README and ADR; Bump: MINOR*
- ✅ [DONE] B14: Run the run binary and the runner resolved at launch inside the tmux windows — *2026-12-28, review passed: run and the runner resolved once and passed by absolute path; tests, build check pass*
- ✅ [DONE] F44: Drawn tabs with expanded/collapsed state in the split layout — *2026-12-28, review passed: split tabs, range click binding and shared expand operation verified by tests and a real tmux format check*
- ✅ [DONE] F45: Live focus switch in the menu and a layout-dependent focus default — *2026-12-28, review passed: live focus switch and layout default verified; follow-up B13 recorded*
- ✅ [DONE] F43: Default layout auto and highlighted active pane title instead of border color — *2026-12-28, Review passed: default auto layout; active pane marked by title style; border lines equal; tests, docs and build verified*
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
