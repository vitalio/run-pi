### ✅ [DONE] F52: Restore the layout and allow a new shell after the shell exits

> - **Depends on:** `F27`, `B32`
> - **Note:** 2026-12-31, Review passed: pane-died hook hides the open shell with the B32 hide focus rule in split (zoomed or not) and tabs; shell key and menu respawn the kept pane (same pane id and start directory, confirmed on live tmux 3.4); README and --help match; all verification checks pass. Nit: Tmux._target docstring still names only agent and run although it now also targets the shell.

Problem: in the split layout with shell = on, when the operator ends the expanded shell (exit), its pane closes while the hidden pane (run or agent) stays in the holding window, so the split window shows a single pane and the shell tab disappears; a click on the hidden tab still swaps it into the left place, but agent left and run right cannot come back. Context: shell expand and collapse in `src/tmuxctl.py` (`Tmux.shell_command`, `Tmux._shell_collapse`) use swap-pane with a holding window. Impact: the session stays usable but the two-pane view is lost until restart. In `tabs` the shell is its own window; what happens there after exit is not verified (likely the window closes and the shell key targets a missing window).

Agreed behavior (both layouts):
- When the shell process exits, the layout returns to the state of a hidden shell: in `split` agent left and run right, the shell tab hidden; in `tabs` the agent or run window is current. The focus goes to the side the B32 rule for hiding the shell picks (run while a card waits or a step runs, else agent; with `focus = manual` or the lock on, as hiding does).
- The next shell key press (or menu entry) starts a new operator login shell in the session workdir, as at launch, and opens it as today.

Steps:
- Diagnose first: record what happens today after exit in `split` and in `tabs` (live tmux check), and note it in the task.
- Pane ids are passed to the broker and `ctl` at launch (`--panes`), so the restored layout must keep them valid (approach not verified, for example `remain-on-exit` with `respawn-pane` on the shell pane).

Affected: `src/tmuxctl.py` (shell window or pane setup, `Tmux.shell_command`, `Tmux._shell_collapse`), possibly `src/launcher.py` (shell start command), `README.md` (shell section), `src/cli.py` help if the shell text changes; tests in `tests/test_tmuxctl.py` (and `tests/test_launcher.py` if the launch commands change).

Acceptance criteria:
- `split`: after exit in the open shell (zoomed and not) the window shows agent left and run right, the shell tab is hidden, and the focus follows the B32 hide rule; the next shell key opens a new shell in the session workdir.
- `tabs`: after exit the agent or run window is current per the same rule; the next shell key opens a new shell window.
- Hold, goto, focus and tab clicks keep working after a restart of the shell (pane ids stay valid).
- The diagnosis is recorded; `README.md` and `--help` match; the `AGENTS.md` verification commands pass.
- Bump: PATCH

Diagnosis (live tmux 3.4 check):
- `split`: after `exit` the shell pane closes; the window keeps agent and the
  pane that sat in the holding window disappears from view with it (run stays
  in `collapsed`), so the window shows agent alone and the next shell key fails
  with `can't find pane`.
- `tabs`: the shell window closes and tmux selects another window; the next
  shell key fails with `can't find window: shell`.
- Fix approach: `remain-on-exit on` and a `pane-died` pane hook on the shell
  pane hide an open shell as the shell key does; the shell key respawns a dead
  pane (`respawn-pane` keeps the pane id and start directory) before opening.
- An idle tmux 3.4 server may reap the exited shell only on its next child
  exit; with a client attached the status line job (`status-interval 1`)
  provides one every second, so the hook fires within about a second.

---

### ✅ [DONE] B32: Focus follows the active side while agent and run share one place

> - **Note:** 2026-12-31, Review passed: phase-to-focus mapping (auto/step/end commands) verified per layout via tmux command models; shell full view, open-shell swap, hide-follow with @runpi_manual/@runpi_lock, grace fallback and lock/manual covered; README, help and ADR 0003 match; 560 tests, shellcheck, build check pass

Problem: with `focus = auto` in a zoomed `split` window (and in `tabs`) the run window keeps the focus after a step ends; the agent comes to the front only on `[reply]`, so the operator watches a finished step while the model works. Today's rule (`docs/adr/0003-card-phase.md`, Focus; B21, B31) never moves the focus when the call returns.

Agreed rule (with `focus = auto` and the focus lock off): the operator always sees the side that is active now: run while a card waits or a step runs, agent otherwise.
- Run collapsed (agent and run share one place: `tabs`, a zoomed `split` window, `split` with the shell open and run in the left place): run comes to the front on `waiting` and on `running`, including auto-confirmed steps (`running` without `waiting`); when the `run` call returns, the agent comes to the front without waiting for `[reply]`. If the agent is already in front, nothing happens.
- `split` with both panes shown (shell hidden, not zoomed): unchanged (run on `waiting`, agent on confirmation, auto-confirmed steps never switch).
- Shell in full view (`tabs` with the shell window current, or the window zoomed on the shell pane): no automatic switch at all, a waiting card included; the status-line `confirm` card signals it.
- `split` with the shell open, not zoomed: the shell never loses the keyboard focus automatically; every switch (a waiting card included) only swaps the left place between run and agent.
- Hiding the shell (shell key, menu) gives the focus to the side that would be in front without the shell: run while its `@runpi_state` is `confirm` or `running`, else agent. With `focus = manual` or the lock on, hiding behaves as today.
- Unchanged: a `run` without phase events (grace fallback) never moves the focus; goto, the focus lock and `focus = manual` keep their behavior; visibility is checked on the tmux side when the command runs (as in `Tmux.return_command`).

Affected: `src/broker.py` (`CardPhase`, the call end around `with CardPhase`), `src/tmuxctl.py` (`Tmux.return_command`, `Tmux.expand_command`, `Tmux.shell_command`, `Tmux._shell_collapse`), `docs/adr/0003-card-phase.md` (Focus; revisit the rejected "return on call return" alternative), `README.md` (Window states, `--focus`, shell), `src/cli.py` help; tests in `tests/test_broker.py` and `tests/test_tmuxctl.py`.

Acceptance criteria:
- Tests cover `tabs`, zoomed `split`, `split` with the shell open (zoomed and not) and plain `split`: run in front on `waiting` and `running` (auto-confirmed steps included) where run is collapsed; agent in front when the call returns; no switch when the shell is in full view; the shell keeps the keyboard focus in `split`; plain `split` unchanged.
- Hiding the shell fronts run during `confirm`/`running` and agent otherwise; unchanged with `focus = manual` or the lock on.
- Lock, `focus = manual`, goto and the grace fallback behave as before.
- `README.md`, `--help` and ADR 0003 match the behavior; the README/help test passes; the `AGENTS.md` verification commands pass.
- Bump: PATCH

---

### ✅ [DONE] B31: Return the focus to the agent on confirmation only while the run pane stays visible

> - **Note:** 2026-12-31, Review passed: return_command checks shell held and no zoom on the tmux side when running arrives; tabs send nothing; lock/manual/auto/grace unchanged; README, help and ADR 0003 match; 551 tests, shellcheck and build check pass

Problem: with `focus = auto` the confirmation of START STEP fronts the agent (`CardPhase.report`, `running` -> `Broker._focus(WINDOW_PI)` in `src/broker.py`). Wherever agent and run share one place on screen, this hides the step output for the whole step: `tabs`, `split` with the shell open (agent and run share the left place) and a zoomed `split` window.

Agreed rule: auto-focus never hides a running step. On `running` after a waiting card that took the focus, the focus returns to the agent only when the run pane stays on screen (`split` with the shell hidden and the window not zoomed); otherwise the run window or pane keeps the focus and the next `[reply]` fronts the agent as today. No new config key.

Affected: `src/broker.py` (`CardPhase.report`, `Broker._focus`), `src/tmuxctl.py` (likely approach, not verified: the return command checks the visibility on the tmux side when it runs, via `window_zoomed_flag` and the open-shell condition), `docs/adr/0003-card-phase.md` (Focus section), the focus text in `README.md` "Window states" and the `src/cli.py` help; tests in `tests/test_broker.py` and `tests/test_tmuxctl.py`.

Acceptance criteria:
- `split`, shell hidden, not zoomed: the confirmation returns the focus to the agent as before.
- `tabs`, `split` with the shell open and a zoomed `split`: the confirmation leaves the focus and the view on run; `[reply]` then fronts the agent.
- The visibility is evaluated when `running` arrives, so the view the operator has at that moment decides.
- The focus lock, `focus = manual`, auto-confirmed steps and the grace fallback keep their behavior (no switch).
- `README.md`, `--help` and ADR 0003 match the behavior; the README/help test passes.
- Bump: PATCH

---

### ✅ [DONE] F80: Describe the content of the run tool parameters in the tool schema

> - **Depends on:** `B29`
> - **Note:** 2026-12-31, review pass: script and fix_target descriptions match the final user decision verbatim; harness reports descriptions, tests assert content and absence of protocol rules; all AGENTS.md checks pass

The `run` tool schema registered in `src/ext/run_tool.js` (`pi.registerTool`) describes its parameters only as "Script to run" and "Failed step to repair (optional)". The model reads these descriptions while filling the arguments, yet they do not say that `script` is raw bash without Markdown fences or heredoc wrappers, or a Python patch on `text` when `fix_target` is set.

- Describe what each field holds, one line per field:
  - `script`: raw bash without Markdown fences or `RUN_BLOCK`/`RUN_FIX` heredoc wrappers; with `fix_target`, a Python patch on `text`.
  - `fix_target`: the `<session>/<step>` ref of the step to repair, usually the latest failed step or the latest slot of its fix chain; omitted for normal steps.
- Do not restate the tool protocol: the full rule stays in run-block (`agents/run-api.md`, delivered through `run --show --system --transport api_tool`).
- Files: `src/ext/run_tool.js`, `tests/ext_harness.js`, `tests/test_ext.py`, built `run-pi`.

Acceptance criteria:
- The `script` and `fix_target` descriptions state the field content: raw bash without fences or heredoc wrappers, a Python patch on `text` with `fix_target`, and the `<session>/<step>` ref format.
- The descriptions carry no protocol rules (one call per turn, step numbering, `DONE`).
- `tests/ext_harness.js` reports the parameter descriptions and `tests/test_ext.py` asserts these key elements.
- The verification commands from `AGENTS.md` pass.

- Bump: PATCH

- Decision (user, after review): the `script` description says only "heredoc wrappers" and never names run-block transport wrappers (`RUN_BLOCK`/`RUN_FIX`); the descriptions carry no run-block internals.

- Decision (user, after review): the `script` description states the content positively ("Bash script text, executed exactly as given") instead of listing forbidden wrappers, so heredocs inside the script stay clearly allowed; the earlier wording bullets of this card no longer bind.

- Decision (user, after review): the `fix_target` description states only the ref format and when to omit it ("<session>/<step> ref of the failed step to repair"); which fix-chain slot to target stays in the run-block rule.

- Decision (user, after review): `script` reads "Bash script text, executed exactly as given (no Markdown fences); with fix_target, Python code that edits `text`, the failed step's script"; `fix_target` reads "Step ref <session>/<step> (for example s1/3) of the failed step to repair; omit otherwise".

---

### ✅ [DONE] B30: Count the waiting-card badge and longer hold texts in the compact status threshold

> - **Depends on:** `B29`
> - **Note:** 2026-12-31, Review passed: reserve covers the widest card badge, auto marker, longest hold text (auto_max_steps bound, launch-only setting) and hour-long clock, derived from CARD_TEXT/CARD_GAP/CARD_STATES/SPLIT_TABS and hold_label shared with ctl.hold_text; tests cover plain and split layouts; all AGENTS.md checks pass

Problem: compact_threshold in src/tmuxctl.py reserves only state_reserve_text (auto, HOLD and an hour-long wait clock), while status-right also draws the waiting-card badge (_waiting_card, such as ' run: confirm ') before the hints, and hold_text can print longer states ('HOLD all (auto limit reached)', 'HOLD | auto N left'). Evidence: the reserve string in state_reserve_text against _waiting_card and hold_text in src/ctl.py. Impact: on a client slightly wider than the threshold, while a card waits or a long hold state shows, the full key hints are still cut, the case the compact mode exists to avoid.

- Files: `src/tmuxctl.py` (`state_reserve_text`, `compact_threshold`), `src/ctl.py` (`hold_text`, `status_text`), `tests/test_tmuxctl.py`, built `run-pi`.

Acceptance criteria:
- The reserve covers the widest live state status-right can show: the longest `hold_text` variant (`HOLD all (auto limit reached)` or `HOLD | auto N left` at the widest count the settings allow) joined with the hour-long wait clock, and the auto marker.
- The reserve also covers the waiting-card badge at its widest card state and card name, with its trailing space.
- The reserve is derived from the same definitions that render these texts (card states and style text, hold texts), not from a hand-copied string.
- `tests/test_tmuxctl.py` asserts that the threshold is at least the status-left width plus the full key hint, the separator, and the widest state with the card badge, for both the plain and the split layout.
- The verification commands from `AGENTS.md` pass.
- Bump: PATCH

---

### ✅ [DONE] B29: Hide step interrupt where process start times are unavailable and fail ctl interrupt explicitly

> - **Depends on:** `F79`
> - **Note:** 2026-12-31, Review passed: capability probe in runcli gates key, chord, menu entry, hint and ctl help; ctl interrupt exits 2 with the specified error and sends nothing; README, --help and ADR 0002 updated; tests mock both states; verification checks pass

`process_start_time` in `src/runcli.py` reads only `/proc/<pid>/stat`, so on systems without `/proc` (macOS) `write_step_pid` (called from `src/broker.py`) records nothing and `interrupt_step` in `src/ctl.py` always reports "no running step": the interrupt key, chord, menu entry and `run-pi ctl interrupt` silently do nothing. Ctrl+C in the run pane already stops the step there (the broker keeps a no-op SIGINT handler in `src/launcher.py`), so the interrupt controls are hidden instead of ported.

Decisions:

- Availability is decided by capability, not by OS name: one check in `src/runcli.py` (whether `/proc` process stat is readable), referenced by `src/tmuxctl.py`, `src/ctl.py` and `src/cli.py`; Linux behavior stays unchanged.
- Without that capability, `interrupt_key`, `interrupt_chord`, the `interrupt` menu entry (`MENU_ITEMS`) and the `interrupt` word in the status-line key hint are not shown or bound, also when set explicitly in config or `--menu-items` (silently ignored, no config error).
- Without that capability, `run-pi ctl -s S interrupt` sends nothing, writes `run-pi: error: step interrupt is unavailable on this platform; press Ctrl+C in the run pane` to stderr and exits 2.

Acceptance criteria:

- Tests that mock the capability check cover both states on every CI runner: bindings, chord, menu entry and status hint present with it and absent without it (including explicit config); `ctl interrupt` exits 2 with the message above and calls no `os.kill` without it.
- Existing `helpers.requires_proc` tests keep passing on Linux.
- `README.md` and the `--help` rows (`ctl -s S interrupt`, `interrupt_key`) state that interrupt is hidden on systems without `/proc` and that Ctrl+C in the run pane stops the step there; `tests/test_readme.py` passes.
- `docs/adr/0002-step-interrupt.md` Consequences records the platform limitation and the Ctrl+C alternative.
- Verification commands from `AGENTS.md` pass.

- Bump: PATCH

---

### ✅ [DONE] F79: Show only the menu key hint on a narrow window and make the menu mirror every key

> - **Depends on:** `B28`
> - **Note:** 2026-12-31, Review passed: compact status switches at the computed threshold (live on tmux 3.4: width 86 shows only the menu hint, 87 the full hints); shell and zoom menu entries run their key commands; menu letters are the single-character prefix keys and empty keys render without a letter (live display-menu check); checks pass

Wish: on a narrow window the status line cannot show every key hint (`status-right-length` is fixed at 200 and the hints are cut). There it shows only the menu hint, and the menu offers every key action, with menu letters equal to the real prefix keys.

Today (`src/tmuxctl.py`): menu letters work only inside `display-menu`; `MENU_SHORTCUTS` gives menu-only letters (`o`, `s`, `e`, `r`, `f`, `c`, `q`), where `s` (Auto-start) clashes with the shell prefix key and `q` ignores `quit_key`; `_shortcut` falls back to letters that are not prefix keys when a key is not one character; the menu has no shell and zoom entries.

Agreed behavior:
1. Compact status: while `#{client_width}` is below a threshold, status-right shows only the menu hint instead of all key hints, switching live on resize. The threshold is computed (no new setting): the display width of the full key hint (`display_width`) plus a reserve for status-left and the live state, derived from those parts rather than a fixed column count.
2. The menu mirrors every key action: new entries `shell` (only with shell = on) and `zoom` (only in split) run the same actions as their key bindings in `ui_commands`, so the menu covers pause, goto, interrupt, lock, help, quit, shell and zoom.
3. Menu letters equal prefix keys: an entry shows a letter only when its action has a single-character prefix key, and the letter is that key (`quit_key` included). Menu-only entries (hold every step, auto-start, auto-end, auto-reopen, auto-focus, settings) and actions bound only by a chord get no letter; `MENU_SHORTCUTS` and the fallbacks of `_shortcut` go away. An empty `display-menu` key is supported by the tmux documentation, not verified on the installed tmux version; check it live.

Not agreed (ask before implementing): what the compact status shows when the menu has neither a key nor a chord.

Affected: `status_format`, `key_hint`, `MENU_TEXT`, `MENU_SHORTCUTS`, `_shortcut`, `Tmux.menu_command`, `Tmux.ui_commands` in `src/tmuxctl.py`; the `menu_items` default and validation in `src/config.py`; help rows in `src/cli.py` and README together (`tests/test_readme.py`); tests in `tests/test_tmuxctl.py` and `tests/test_config.py`.

Acceptance criteria:
- Below the computed threshold the status line shows only the menu hint; at or above it the full hints, as today; the change follows a resize without restart.
- The menu has shell and zoom entries under the same conditions as their keys, each running the same action as the key.
- Every menu letter is the single-character prefix key of the same action; no other entry has a letter; changing a prefix key changes the menu letter.
- Help and README agree; the unit tests, `python3 build.py --check`, and the install script checks from `AGENTS.md` pass.

- Bump: MINOR

Answer (compact status without a menu key or chord): keep the full key hints at every width; the compact mode applies only when the menu has a key or a chord.

---

### ✅ [DONE] B28: Check the socket peer UID on macOS instead of crashing the broker

> - **Depends on:** `B27`
> - **Note:** 2026-12-30, Review pass: per-platform peer UID (SO_PEERCRED / LOCAL_PEERCRED xucred) with fail-closed lookup and bind-time refusal on unsupported platforms; unit tests for readers, lookup errors and bind; CI matrix ubuntu+macos with /proc-only tests skipped; ADR updated; 528 tests, shellcheck, build check pass locally (macOS CI first runs on this push)

`_peer_uid` in `src/broker.py` reads `socket.SO_PEERCRED`, which exists only on Linux. On macOS the first request (the pending-step query sent on `session_start` by `src/ext/run_tool.js`) raises `AttributeError` in `Broker._handle`, which catches only `OSError`, so the broker exits and the run window disappears. README states install on Linux or macOS; CI runs only `ubuntu-latest`, so the gap is untested.

Fix: resolve the peer UID per platform: `SO_PEERCRED` on Linux, `LOCAL_PEERCRED` at level `SOL_LOCAL` with `struct xucred` on macOS (whether the Python `socket` module exposes these constants on macOS is not verified). The check stays fail-closed per the socket security invariants in `AGENTS.md`: on a platform without a supported method the broker refuses to start with a clear error at `bind`, and a failing peer lookup on one connection rejects that connection without ending the broker. Check that the `/proc` readers (controlling terminal in `src/launcher.py`, process start time in `src/runcli.py`) degrade without errors on macOS.

Affected: `_peer_uid`, `Broker.bind`, `Broker._handle` in `src/broker.py`; the `/proc` readers in `src/launcher.py` and `src/runcli.py` if they fail on macOS; tests in `tests/test_broker.py`; the `test` job of `.github/workflows/ci.yml` (OS matrix `[ubuntu-latest, macos-latest]`); `docs/adr/0001-architecture.md` if it names only `SO_PEERCRED`.

Acceptance criteria:
- On macOS the broker serves requests from the same UID and rejects other UIDs with `forbidden peer`; on Linux the behavior is unchanged.
- A peer lookup error rejects the connection and the broker keeps serving; an unsupported platform fails at `bind` with a clear message.
- The CI `test` job runs on `ubuntu-latest` and `macos-latest`; Linux-only tests are skipped on macOS with a stated reason; the unit tests and checks from `AGENTS.md` pass.

- Bump: PATCH

---

### ✅ [DONE] B27: Keep the run pane open with its exit status when the broker exits

> - **Depends on:** `B25`
> - **Note:** 2026-12-30, Review passed: run pane wraps the broker via the shared exit-report helper; non-zero exit shows the status until Enter, zero exit closes silently; Ctrl+C keeps the pane under bash, dash and zsh; split pane id preserved; all checks pass

The run window (tabs) and the run pane (split) start the broker with the bare `shlex.join(serve)` command in `Tmux.start_commands` (`src/tmuxctl.py`), without a wrapper like `pane_shell` of the agent window and without `remain-on-exit`. When the broker exits with an error (a traceback, `cannot read launch state`, `cannot start broker`), tmux closes the pane at once and its stderr is lost, so the run window vanishes with no diagnostics. Seen on macOS, where the broker crashes on the first request (see the dependent task).

Fix: wrap the run pane command so a non-zero exit prints the exit status and waits for Enter before the pane closes, in line with `pane_shell`; a zero exit (normal shutdown on SIGHUP/SIGTERM) closes the pane as before.

Affected: `Tmux.start_commands` and a run pane wrapper next to `Tmux.pane_shell` in `src/tmuxctl.py`; tests in `tests/test_tmuxctl.py` and the dry-run plan expectations in `tests/test_launcher.py`; README only if it describes the run window lifecycle.

Acceptance criteria:
- In tabs and split, a broker exit with a non-zero status leaves its output on screen with a line naming the status until Enter is pressed.
- A zero exit closes the run pane without a prompt; split still receives the run pane id from `-P -F '#{pane_id}'`.
- The unit tests, `python3 build.py --check`, and the install script checks from `AGENTS.md` pass.

- Bump: PATCH

---

### ✅ [DONE] B25: Pause hint mark can be applied out of order with the marker

> - **Depends on:** `B26`
> - **Note:** 2026-12-30, review pass: set_hold and _pause_served change the marker and apply the hint under pause_lock; lock-held and missing-marker cases covered in test_broker; checks and 521 tests pass

set_hold (`src/ctl.py`) calls `tmux.mark_pause` after releasing `pause_lock`, and `Broker._pause_served` (`src/broker.py`) unlinks the marker and clears the hint without the lock. A press that creates the marker, followed by the end card unlinking it before the press applies its mark, leaves `@runpi_pause` on while no request marker exists; two quick presses can likewise apply their marks in reverse order. Impact: the hint highlight can disagree with the pause request state until the next transition. Low severity, pre-existing ordering not introduced by B24.

Fix: change the marker and apply its hint in one critical section. `set_hold` calls `tmux.mark_pause(state)` while it still holds `pause_lock`; `_pause_served` unlinks the marker and calls `self.mark_pause(False)` under `pause_lock`, as `_pause_started` already does. `mark_pause` is a short tmux `set-option` that ignores failures, so holding the lock around it is acceptable.

Affected: `set_hold` in `src/ctl.py`, `Broker._pause_served` in `src/broker.py`, the `pause_lock` docstring in `src/runcli.py` if it lists what runs under the lock; tests in `tests/test_broker.py` (pause request and hint cases).

Acceptance criteria:
- In `set_hold` and `_pause_served` the marker change and the matching `mark_pause` call run under `pause_lock`; a test shows the lock is held during the `mark_pause` call (for example a non-blocking `flock` attempt on the hold dir fails inside the stub).
- A missing marker in `_pause_served` still returns without touching the hint; existing pause and hint tests pass.

- Bump: PATCH

---

### ❌ [CANCELED] F74: Live-check the popup hint bar colors

> - **Note:** 2026-12-30, Merged into B15

Problem: the review of F73 could not view the popup in a live terminal. Check the hint bar (light text on gray) in the help and Settings popups on a dark and a light terminal theme and record the result; fix only if unreadable.

---

### ✅ [DONE] B26: Drop the stale confirm-flash sentence from the window states help

> - **Depends on:** `F78`
> - **Note:** 2026-12-30, Review pass: help limits the confirm indicator to a run without RUN_BLOCK_PHASE_FD, matching README and ADR 0003; 520 tests, shellcheck and build check pass

The window states paragraph of `--help` in `src/cli.py` still says the broker cannot tell an interactive card from an auto-confirmed one, so confirm may flash; since the phase channel (`docs/adr/0003-card-phase.md`) this is only true for a `run` without `RUN_BLOCK_PHASE_FD`. Impact: help contradicts README and actual behavior.

Affected: the window states help paragraph in `src/cli.py`; README only if it carries the same claim (`tests/test_readme.py` keeps help rows and README in sync).

Acceptance criteria:
- The help no longer states unconditionally that confirm may flash; either the sentence is dropped or it is limited to a `run` without the phase channel, in line with `docs/adr/0003-card-phase.md`.
- Help and README agree; the unit tests pass.

Ordered after F78, which edits the same help text in `src/cli.py`.

- Bump: PATCH

---

### ✅ [DONE] F78: Add a repeatable --prompt/-p flag passed to run

> - **Note:** 2026-12-30, Review pass: -p/--prompt passed in order to run --start for launch and --start-only, usage error with -s or empty text; help, README and ADR 0004 agree; tests and build checks pass

Add `-p, --prompt TEXT` to run-pi as `run-block` has it: repeatable, each text goes to `run --start` as `--prompt` and `run` embeds it in the started session bundle (`===== Prompt =====`). run-pi only passes the texts through, interprets nothing, and adds no preset or role name. Flag only, no config key (the text belongs to one launch). It applies where a session is started: `launch` without a name and `start-only` (`docs/adr/0004-start-only.md`); with an existing session (`-s`) it is a usage error.

Affected: `src/cli.py` (argument parsing, help rows), `src/launcher.py` (`start_session`, `start_only`, `launch`), `src/runcli.py` (`RunCli.start` argv), tests in `tests/test_cli.py`, `tests/test_runcli.py`, `tests/test_launcher.py`; README options table (checked against `--help` by `tests/test_readme.py`).

Acceptance criteria:
- `run-pi -p A -p B ...` calls `run --start --confirm --json-out ... --prompt A --prompt B` in that order; no `-p` leaves the call unchanged.
- `--prompt` with `-s <session>` fails with a clear error and non-zero status; an empty text is rejected.
- Works for `launch` and `start-only`; README and `--help` rows agree.

- Bump: MINOR

---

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

- ✅ [DONE] F73: Mute the bottom hint bar color in the help popup — *2026-12-29, review passed: hint bar light text on muted gray, tests/shellcheck/build check pass; live theme check not possible in review, light theme covered by B15*
- ✅ [DONE] L3: Add CI test and shell-lint commands to AGENTS.md verification — *2026-12-29, Review passed: AGENTS.md verification matches CI checks; unit tests, bash -n, shellcheck, build check and todo --check pass. No release: only AGENTS.md and backlog changed, no shipped deliverables.*
- ✅ [DONE] F68: Highlight the help and menu words while their windows are open — *2026-12-29, review passed: help and menu hint words highlight while their windows are open; tests and checks pass* · depends: `F67`
- ✅ [DONE] F72: Append a caller help file to the help popup — *2026-12-29, review passed: help_file appended after built-in help, validated at launch, vanished file shows a notice; tests and build checks pass* · depends: `F71`, `F69`
- ✅ [DONE] F70: Add a label setting to replace the run-pi name shown in the session — *2026-12-29, review passed: label shown in status line, menu title, quit prompt and exit message; escaped per tmux expansion; invalid values fail at launch; tests and checks pass; released v0.39.0*
- ✅ [DONE] B20: Clear the wait clock before the step result is sent to the agent — *2026-12-29, Review passed: clock cleared before reply; 200x class loop, full suite and checks pass; released as PATCH*
- ✅ [DONE] F71: Make the built-in help compact — *2026-12-29, Review pass: help is compact (<=30 lines, all bindings), dropped facts present in README; tests, shell checks and build check pass. Released as PATCH*
- ✅ [DONE] F69: Show help and settings in a scrollable, closable, styled popup — *2026-12-29, review passed: popups page via less -R with margins, palette styles, close hint; Enter fallback; pipe output unchanged; 456 tests pass. Released as MINOR.* · depends: `F67`
- ✅ [DONE] F67: Highlight active lock, zoom, shell and pause words in the key hint — *2026-12-29, Review passed: all words highlight while their state holds, padding keeps highlights apart, launch hint unchanged, socket protocol unchanged, tests pass; released v0.37.0* · depends: `F65`
- ✅ [DONE] B19: A click on a pane title in split does not select the pane — *2026-12-29, review passed: operator decision applied, README documents the tmux 3.4 limitation; tests and build check pass; docs-only, no release*
- ✅ [DONE] F65: Show the shell tab only while the shell is open — *2026-12-29, review passed: tests, build check, live tmux tab check ok*
- ✅ [DONE] F66: Add --start-only to start a session and print its id as JSON — *2026-12-29, review passed: shared start step, JSON result, help/README parity, 425 tests, build check*
- ✅ [DONE] D9: Design: a supported way to get the session id before the agent starts — *2026-12-29, Interface agreed in docs/adr/0004-start-only.md; implementation in F66*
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
