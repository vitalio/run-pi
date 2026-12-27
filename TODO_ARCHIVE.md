### ✅ [DONE] F26: Interactive session menu: checkmarks, inline help, per-session changes, hideable entries

> - **Depends on:** `F24`
> - **Note:** 2026-12-27, review passed: check marks, inline help, per-session state, menu_items verified; follow-up F32 recorded. Bump: MINOR

Wish: the tmux menu should show the current state of every switchable setting and let the operator change it for the running session, with a short explanation of each entry shown in the menu itself.

Required:
- Entries (names used by the config list below): hold (hold next step), hold_all (hold every step), auto_start (skip Enter on clean START STEP), auto_end (auto-confirm END STEP up to N bytes), auto_reopen (reopen a completed session without asking), help, quit.
- A check mark prefix is shown while an on/off setting is on and is absent while it is off. The menu is built when it opens from the live state (not a static list), and reopens after a toggle so the new state is visible.
- Every entry carries a short one-line explanation in the menu label or a dim line under it.
- Changes apply to the current session only: they live in per-session host state, are read by the broker for each step, and never rewrite the config file; a restart returns to the config values. Toggling auto_end uses the configured byte limit (or a documented default when the config value is 0).
- Hideable entries: config key menu_items (comma list of the names above, default all) and flag --menu-items LIST (flag overrides config). Hidden entries do not appear in the menu; the key bindings and ctl commands stay unchanged.
- Menu actions never write into the agent pane (see the related menu bug task).

Acceptance criteria:
- Tests with a stub tmux cover the check mark states, the reopened menu, per-session state reaching the next step, hidden entries, and an unknown name in menu_items failing with a usage error.
- --help rows, README tables and the help popup change together.

---

### ✅ [DONE] L2: Remove the tool-agnostic content section from AGENTS.md

> - **Note:** 2026-12-27, Review passed: section removed, no denylist or naming-ban mentions, other sections unchanged; tests and todo --check pass. No release: AGENTS.md is not a shipped deliverable.

Problem: AGENTS.md section "Tool-Agnostic Content" turned a one-off history cleanup into a permanent rule: a ban on naming internal tools, hosts and the owning company, plus a verification scan against a local denylist kept outside the repository. No such standing rule is intended.

Outcome: AGENTS.md has no "Tool-Agnostic Content" section and no mention of the denylist or of the naming ban. Closed tasks in TODO_ARCHIVE.md that mention the denylist stay as historical records.

Acceptance criteria:
- `git grep -i denylist -- AGENTS.md` prints nothing.
- AGENTS.md has no rule about naming internal tools, hosts or companies.
- Other AGENTS.md sections are unchanged.
- The repository verification commands and `todo --check` pass.

---

### ✅ [DONE] F24: Clear status line and key help: Ctrl+b, p(ause), q(uit), readable settings

> - **Depends on:** `B5`
> - **Note:** 2026-12-27, review pass: status line, quit key, prefix mode colors verified; tests, build check and tmux style validity ok

Problem: the status line shows "C-b: p pause | h help | m menu | start=clean end=20000". "C-b" is unclear, and "start=clean end=20000" does not say what it means or which modes exist.

Required:
- Write the prefix as "Ctrl+b" (map tmux key names to readable form) in the status line and help.
- Show keys as p(ause), h(elp), m(enu), q(uit).
- Add a quit key (config quit_key, default q, plus quit_chord like the other keys) that asks for confirmation and then ends the session cleanly (stops the agent and closes the tmux session).
- Replace "start=... end=..." with self-explanatory text, for example "auto-start: off|clean" and "auto-end: up to N bytes", and document the allowed modes in the help popup and README.
- Menu content (labels, check marks, explanations) belongs to the interactive menu task, not here.

Acceptance criteria:
- --help rows, README tables, help popup and tests change together.
- Quit works from the key, and an unconfirmed quit changes nothing.

Additional required (mode indication, like vi):
- While the prefix is held, the whole status bar changes color and shows a mode label (for example PREFIX), via a client_prefix conditional on status-style; it returns to normal after the key.
- Highlight each key letter of the hint individually (the p in p(ause), and so on) instead of reversing the whole hint block.
- Tests cover the emitted conditional format; README documents the colors.

---

### ✅ [DONE] B5: Make the active tmux window tab clearly distinct from the status bar

> - **Depends on:** `B7`
> - **Note:** 2026-12-27, review passed: distinct status/tab styles, tests and build check pass; release PATCH

Problem: the tab style of the current window is `fg=black,bg=green,bold`, which equals the default tmux status bar fill (green), so the active tab looks unfilled while inactive tabs (`fg=colour245,bg=colour236`) look like highlighted buttons. The active window is easy to misread.

Required:
- Set an explicit status bar fill (`status-style`) so the bar background is neutral and never equal to the active tab fill.
- Give the active tab a fill and text color that differ from both the bar and the inactive tabs (for example bold light text on a saturated background), with inactive tabs dimmer than the bar text.
- Keep the look in one place in the tmux look commands; update `--dry-run` output expectations and tests that assert the style options; document the colors in `README.md` if mentioned.

Acceptance criteria:
- `--dry-run` shows `status-style`, `window-status-style` and `window-status-current-style` with three pairwise different backgrounds or clearly different foregrounds.
- Unit tests cover the emitted options; `python3 build.py --check` passes.

---

### ✅ [DONE] B7: Keep focus on the agent window and return to it after a card

> - **Depends on:** `B6`
> - **Note:** 2026-12-27, Review passed: run window created detached, agent window selected explicitly, stub-tmux test covers order; 185 tests pass.

Problem: after start the run window is the active one and focus stays there, so the agent output (including the launcher status lines) is not visible and the operator does not know where input goes.

Required: the agent window is active right after start. Keeping or returning focus after a card is governed by the focus setting of the activity indication task (auto mode only).

Acceptance criteria:
- Start state: agent window selected; a test with a stub tmux covers it.

---

### ✅ [DONE] B6: Menu 'Hold all steps' blanks the agent window

> - **Note:** 2026-12-27, Review passed: menu and hold bindings capture ctl output and report via display-message; per-entry tests; 184 tests OK

Problem: choosing the menu entry that sets hold-all-steps on replaces the content of the agent window with the text "sticky on"; the agent output disappears and the tmux session had to be closed.

Required: menu actions call the host control command without writing into the agent pane terminal; the result is shown only in the status line or a transient tmux message, and the agent window stays untouched.

Acceptance criteria:
- No menu or key binding sends output to the agent pane.
- Unit tests cover the emitted menu commands for every entry.

---

### ✅ [DONE] F30: Limit consecutive auto-confirmed steps, then hold every step until the operator releases it

> - **Depends on:** `F29`
> - **Note:** 2026-12-26, Review passed: remediation verified, 182 tests pass, build check ok

Wish: auto-confirmation must not run unattended without bound. After N steps in a row that ran without a manual confirmation, run-pi switches on the sticky hold (confirm every step) and keeps it until the operator explicitly switches it off.

Required:
- Config key auto_max_steps (integer, default 0 = no limit) and flag --auto-max-steps N (flag > config > default); invalid values are a usage error (exit 2).
- The broker keeps a per-session counter of steps that started while no hold was set. When it reaches N, the broker switches the sticky hold on (the same state the sticky command and menu entry control), so the step runner shows its normal prompts and ignores all auto-confirm decisions for every following step.
- The sticky hold stays on until the operator switches it off explicitly (sticky off command, menu entry, or key); nothing releases it automatically, and a manual confirmation of a step does not release it. Switching it off (by any means) resets the counter to zero and automatic confirmation resumes.
- A step that ran under a one-shot hold also resets the counter.
- The status line shows the limit and the remaining count while auto-confirmation is active, and shows HOLD all with a note that the limit caused it (a marker file next to the sticky flag records the reason; switching sticky off removes it).
- The counter is not persisted: a restart or session re-bind starts from zero; a sticky hold set by the limit does not survive it either.
- Only meaningful when an auto-confirm setting is active; with all auto settings off the counter is not touched.

Acceptance criteria:
- Tests cover: limit 0; limit reached switches sticky on exactly once and every later step is held; a manual confirmation does not release it; explicit sticky off releases it, resets the counter and resumes auto-confirmation; one-shot hold resets the counter; invalid value; flag over config; no counting when auto settings are off.
- --help rows, README flag and config tables, and the status line text change together.

- Review (e320494 — changes requested):
  Delivered & verified: auto_max_steps config/flag/help/README, broker counter and sticky switch, ctl status and sticky-off reset; 182 tests pass, build --check ok.
  To fix:
  1. `tests/test_broker.py`: `AutoLimitTest` is defined after the `if __name__ == "__main__": unittest.main()` guard, so running the file directly skips it. Move the guard to the end of the file.
  2. `tests/test_ctl.py`: `test_hint_line_shows_limit_only_when_set` tests `tmuxctl.hint_line`; move it to the tmuxctl-mirroring test file (or the existing place for hint_line tests).
  3. `src/broker.py` `_limit_check`: `open(...).close()` without `with`; use a `with` block or a shared touch helper (also used by `ctl.set_sticky`).

---

### ✅ [DONE] F29: Add --auto-reopen flag matching the auto_reopen config key

> - **Note:** 2026-12-26, review passed: flag, precedence, validation, help/README/status line, tests; 170 tests OK

The auto-confirm settings auto_start, auto_allow and auto_end_bytes have launch flags, but auto_reopen (on/off) is config-only. Add --auto-reopen on|off with the same precedence (flag > config > default off), a row in --help, the README flag table and the status line, and validation of the value (usage error, exit 2).

Acceptance criteria:
- Tests cover flag over config, invalid value, and the env contract passed to the step runner.
- README flag table and --help stay in sync (the readme test passes).

---

### ✅ [DONE] B9: test_ext node harness times out in the full suite

> - **Note:** 2026-12-26, Review pass: harness env strips inherited RUN_PI_* via shared helper; full suite green with polluted and clean env; no release (tests-only change)

Root cause: `tests/test_ext.py` `ExtensionTest.setUpClass` builds the harness env as `dict(os.environ, RUN_PI_BRIDGE=...)`. When the suite runs inside a live run-pi session, an inherited `RUN_PI_SOCKET` (which `src/ext/run_tool.js` `loadBridge` prefers over the socket in `bridge.json`) points the harness at the real broker; the request waits for human review (no timeout by design) and the 60 s subprocess timeout fires. Not a node v24 problem. The sibling test at `tests/test_ext.py:162` already strips `RUN_PI_*`.

Scope:
- In `tests/test_ext.py`, build the `ExtensionTest` harness env from `os.environ` without any `RUN_PI_*` keys, then set `RUN_PI_BRIDGE` (share one small helper with the existing strip at line ~162, no duplication).
- Keep `src/ext/run_tool.js` precedence unchanged (env socket wins is intended and tested).

Acceptance criteria:
- `python3 -m unittest discover -s tests` passes when run inside a session that exports `RUN_PI_SOCKET`, `RUN_PI_SESSION`, etc., and when run with a clean env.
- `tests.test_ext` finishes in seconds, not at the 60 s timeout.
- No other test relies on inherited `RUN_PI_*` variables (checked via grep of `os.environ` use in `tests/`).

---

### ✅ [DONE] B8: Startup output of the wrapped agent launcher is not visible in the agent window

> - **Note:** 2026-12-26, review passed: hold binding separator escaped; PTY test with stub wrapper shows startup lines and answerable prompt; build check, ctl/attach/launch tests pass. test_ext node-harness timeout is unrelated (recorded separately)

Problem: when run-pi starts the agent through a wrapper (-- <wrapper>), the status lines that the wrapped launcher prints to stderr before the agent starts (sign-in status of its gateways, and possibly a request to press Enter) are not visible in the agent window. The same launcher started from a plain terminal script shows them. The operator cannot tell whether the launcher waits for input.

Cause not proven. Suspects in the pane start sequence: the agent pane command starts in a detached session of default size before the client attaches (no gate on attach, unlike a start that waits for the broker socket), later tmux commands and a resize on attach, and the active window being the run window at start (see the focus task).

Required: reproduce with a stub wrapper that prints two lines to stderr, waits for Enter and then starts a full-screen program; find which step hides the lines; fix so the lines stay visible in window 0 after attach (for example start the pane command only after the client attached and the size is known).

Acceptance criteria:
- A test with a stub wrapper (PTY attach, as in the existing attach test) shows both lines in the agent pane contents after attach, and a prompt waiting for Enter is visible and answerable there.
- No change to the wrapper contract; README notes the startup order if it changes.

---

### ✅ [DONE] B4: Terminal attach shows nothing: controlling terminal is opened read-only

> - **Note:** 2026-12-26, review passed: open_tty read-write; pty test observes drawn tmux screen; suite and build check pass

Problem: when a bundle is piped on stdin, `run-pi` opens the controlling terminal by its real device path with `open(path, "rb")` (`open_tty` in `src/launcher.py`) and passes it as stdin of `tmux attach-session`. tmux draws through that same descriptor, so a read-only descriptor makes the attach client print nothing: the session is created, but the terminal stays blank and no agent is visible. Reproduced under a pseudo-terminal: with `rb` the attach writes 0 bytes; with a read-write open (`r+b`, unbuffered) it writes the full tmux screen.

Fix: open the terminal read-write (for example `open(path, "r+b", buffering=0)`), still by the real device path and never `/dev/tty`.

Acceptance criteria:
- `open_tty` returns a descriptor that is both readable and writable.
- A pseudo-terminal test (extend `tests/test_attach_pty.py`) fails with a read-only open: it must observe output on the pty master after the attach starts, not only check the device path.
- `python3 build.py`, `python3 build.py --check` and the full test suite pass.
- Bump: `PATCH`

---

### ✅ [DONE] F22: Cut the first release: verify release readiness on a green main

> - **Note:** 2026-12-25, Review pass: build --check and 166 tests pass; release artifacts run-pi and install.sh exist and match README; VERSION 0.1.0 is the first release, tagged without further bump

- Bump: `MINOR`
- Affected files/symbols: `VERSION`, `run-pi` (built executable), `.github/workflows/ci.yml`, `README.md`, `install.sh`.
- Problem: the project has 19 commits, a `ci.yml` with a tag-gated `release` job and a `VERSION` file, but no release tag has ever been created, so the release job never ran and `install.sh` has nothing to download.
- Change: confirm release readiness so the review of this task produces the first annotated release tag: CI on `main` is green, `VERSION` matches the intended build, `python3 build.py --check` passes, and the `README.md` install instructions match what a tagged release publishes (artifacts listed in the `release` job).
- Acceptance criteria:
  - CI on `main` is green on the latest commit.
  - `python3 build.py --check` and `python3 -m unittest discover -s tests` pass.
  - The files attached by the `release` job exist in the repository and are named as in the install instructions.

---

### ✅ [DONE] F21: Continue a completed session when it is bound with -s

> - **Note:** 2026-12-25, Reopen of bound completed/archived sessions verified; tests moved above main guard; 166 tests pass

Problem: the README says `-s SESSION` binds an existing session that may be active, completed, or archived, and `auto_reopen` is documented as confirming the reopen. The broker, however, obtains every step with `run --propose --json --session S`, and for a completed session that command exits with code 2 and `{"error": {"code": "session_completed"}}` (for an archived session it first unpacks the archive and then fails the same way). No code path in the launcher reopens the session, so the first tool call in a bound completed session fails and the session cannot be continued.

Impact: continuing a finished session after a follow-up request, the documented use of `-s`, does not work; an archived session is left unpacked after the failed attempt.

External prerequisite (run-block F183) is delivered: `run --reopen SESSION [-y] (--json | --json-out PATH)` unpacks an archived session, clears the completed mark, asks unless `-y`, `--headless` or `RUN_BLOCK_AUTO_CONFIRM_REOPEN` is on, and reports `reopened` or an error code `declined` / `not_found` / `usage` / `session_cancelled` (there is no `not_completed` code; verify the exact envelope and the behavior for an already active session against `run --help` and a real call before coding). Session state stays owned by run-block; run-pi must not touch session files or marker layout.

Changes (`src/runcli.py`, `src/broker.py`, `docs/adr/0001-architecture.md`, `README.md`, `tests/helpers.py`):
- `RunCli.reopen(session)` runs `run --reopen SESSION --json-out PATH` like `RunCli.execute` (inherited TTY because the question needs a real TTY, result read from the `--json-out` file, not captured stdout), with the env from `build_env`. It returns normally on `reopened`, raises a distinct error for `declined`, and a generic error for other codes.
- `Broker.run_step` reopens at most once per bound session, only after `propose` fails with `session_completed`, then retries the proposal once. The broker selects the `1:run` window around the reopen and honors a hold, as for execute. A declined reopen returns an `outcome: not-run` result with a clear message and no step is proposed.
- Update the ADR reopen paragraph (currently describing `-y` and `auto_reopen` mapping) and README `-s` / `auto_reopen` text to describe the explicit reopen.

Acceptance criteria:
- Tests (extend `FAKE_RUN` in `tests/helpers.py`) bind a completed session and an archived one, send a tool call, and get the output of the new step, not an error and not an older step.
- Tests cover `auto_reopen` on and off (env passed to `run`) and the declined case (not-run result, no proposal made).
- An already active session never calls reopen.
- `python3 build.py --check` and the test suite pass.

- Review (e30a4de — changes requested):
  Delivered & verified: `RunCli.reopen`, `Broker._propose`/`_reopen` (once per completed state, retry once, hold and window handling), declined -> not-run, ADR and README text, `FAKE_RUN` extensions; 166 tests pass, `build.py --check` ok, denylist scan clean.
  To fix:
  1. `tests/test_broker.py`: `BrokerReopenTest` is defined after the `if __name__ == "__main__": unittest.main()` guard, so running the file directly skips it. Move the class above the guard (the guard stays last in the file); the full suite must still pass.

---

### ✅ [DONE] F20: Attach with the real terminal device, not /dev/tty

> - **Note:** 2026-12-25, Pass: real device path resolved (stdout/stderr/stdin, then /proc stat), early failure before start, pty test with real tmux, 160 tests OK, build up to date

Problem: since the attach was changed to take its stdin from `open("/dev/tty")` (`open_tty()` in `run-pi`), starting the launcher with the bundle piped on stdin still fails right after the session card, now with `open terminal failed: can't use /dev/tty`. The terminal multiplexer client resolves the name of its stdin with `ttyname()` and rejects the literal name `/dev/tty`; a descriptor opened from `/dev/tty` always reports that name. The session was already started, so a stale session is left behind.

Verified: in a pseudo-terminal, `attach-session` with stdin opened from `/dev/tty` fails with the message above, while the same command with stdin opened from the real device path of the controlling terminal (for example `/dev/pts/22`, obtained with `os.ttyname()` of a terminal descriptor) attaches normally.

Expected: `open_tty()` opens the real device path of the controlling terminal. Take it from `os.ttyname()` of the first of stdout, stderr (and stdin) that is a terminal; when none is, resolve it from the controlling terminal number in `/proc/self/stat` (character device major 136 maps to `/dev/pts/<minor>`). When no controlling terminal can be resolved, fail before the session is started with a clear one-line error. Never hand the attach a descriptor whose `ttyname()` is `/dev/tty`.

Acceptance criteria:
- A test running the launcher in a real pseudo-terminal with the bundle piped on stdin and a real multiplexer binary (private socket, no network) shows the attach succeeds; it fails on a descriptor opened from `/dev/tty` and passes on the resolved device path.
- Unit tests cover the resolution order (stdout, stderr, stdin, then the controlling terminal number) and the early failure without a terminal.
- Existing tests keep passing; README keeps the terminal requirement note accurate.

---

### ✅ [DONE] F19: Attach to the session terminal when the bundle is piped on stdin

> - **Note:** 2026-12-25, Reviewed: attach uses /dev/tty, missing terminal fails before session start; tests pass, build current

Problem: when the launcher is started with the bundle piped on stdin, it reads stdin to the end and later runs the final terminal-multiplexer attach command with the inherited stdin. That stdin is the exhausted pipe, not a terminal, so the attach fails right after the session card with `open terminal failed: not a terminal` and the agent window never appears. The session was already started, so a stale session is left behind.

Reproduce: `printf 'bundle\n' | run-pi` in a real terminal (any bundle), confirm the START SESSION card, observe the failure.

Expected: the attach command gets the controlling terminal (for example by opening `/dev/tty` for stdin of the attach process, or by passing the original terminal descriptor), regardless of how the bundle arrived. The exit code of the attach is still returned unchanged. When no controlling terminal exists, fail with a clear one-line error before starting the session instead of after it.

Acceptance criteria:
- A unit test shows the attach subprocess is started with a terminal stdin when the bundle came from a pipe, and that the missing-terminal case fails early with a clear error and starts no session.
- Existing tests keep passing; README notes that a controlling terminal is required.

---

### ✅ [DONE] F15: Publish with a history free of internal references

> - **Depends on:** `F14`, `F12`, `F13`, `F5`, `F10`
> - **Note:** 2026-12-25, Review passed: --all diff and message scans empty, single public author, check/tests/build parity pass

Problem: earlier commits contain the references removed from the tree, so pushing the current history to a public remote would expose them. Rewriting or pushing is decided and approved by the user at that time.

Target: a repository history in which no commit message, diff, tag, or author field matches the local denylist described in `AGENTS.md`, for example a fresh history started from the cleaned tree (squash to a single initial commit) or a filtered rewrite; the old history is kept as a local backup outside the repository.

Acceptance criteria:
- `git log --all -p` and `git log --all --format=%B%an%ae` piped through `grep -i -f <denylist>` print nothing.
- `todo --check`, the test suite, and the build parity check pass on the rewritten history.
- Author identity matches the intended public owner.

- Review (b2f292e — changes requested):
  - Delivered & verified: `main` and `origin/main` are two commits (`6a9b010`, `b2f292e`); `git log main -p` has 0 denylist matches; author and committer are the intended owner; `git grep -i -f <denylist>` prints nothing.
  - To fix:
    1. Local branch `master` (`17132f4`) still holds the old history. `git log --all -p | grep -i -f <denylist>` prints 50 matches, so the acceptance criterion fails. Remove the branch only after confirming the old-history bundle backup exists outside the repo (deletion needs user approval).
    2. Re-run both `--all` scans (diff and message/author) and confirm they print nothing. Then re-run `todo --check`, the test suite, and `python3 build.py --check`.

---

### ✅ [DONE] F5: README, install.sh, update and uninstall, CI

> - **Depends on:** `F4`, `F6`, `F7`, `F9`, `F8`, `F11`, `F14`, `F12`, `F10`, `B3`, `F17`, `F18`
> - **Note:** 2026-12-25, Reviewed: pipes escaped in README tables, column-count and help parity tests pass; build, shell checks, 151 tests OK

Affected: `README.md`, `install.sh`, `.github/workflows/ci.yml`, `AGENTS.md`.
- README per the standalone CLI layout (overview, Quick Installation, Quick Start, Commands, Options, Environment, config and presets reference); `--help` parity; `--update [--check|--force]` and `--uninstall [--purge]` with the repo marker check; CI and tag release per the release rules.
Acceptance criteria:
- `README.md` options table matches `--help`; `bash -n install.sh` and `shellcheck -S warning install.sh` pass; CI checks the tag against `VERSION`.

- Review (589e886 — changes requested):
  - Delivered & verified: `python3 build.py --check`, `bash -n install.sh`, `shellcheck -S warning install.sh` and 150 unit tests pass; `--help` lines are within 100 columns; install, `--update --check` (via `RUN_PI_UPDATE_URL`), and `--uninstall` work end to end; the CI tag-vs-`VERSION` check, release job, and `REPO` marker flow are in place; git identity is correct. Preserve all of this.
  - To fix:
    1. `README.md` Commands and Options tables: cells such as `ctl -s S sticky [on|off]`, `--update [--check|--force]`, `--auto-start off|clean` contain a raw `|` inside a table cell, which splits the row on GitHub even within backticks. Escape them (`\|`) and adjust `tests/test_readme.py` (`test_every_help_row_is_documented`) to compare against the escaped form, so help/README parity still holds with one match per row.
    2. Acceptance: every README table row renders with the right column count (check by splitting rows on unescaped `|`), and the test fails when a row is missing.

---

### ✅ [DONE] F18: Clearer tmux tabs and status line, mouse support and scrollback

> - **Depends on:** `F17`
> - **Note:** 2026-12-24, Reviewed: tab formats and styles use -wg and apply to all windows; 138 tests pass, build current. Note: one transient BrokenPipe in a broker test seen once

The agent and run windows are hard to tell apart, tabs cannot be clicked, and wheel scrolling is jerky because tmux mouse mode is off.

Affected: `src/config.py`, `src/tmuxctl.py`, `src/cli.py` (`--help`), `tests/test_config.py`, `tests/test_launcher.py`.
Acceptance criteria:
- Window tabs are explicit: the active tab is highlighted, inactive tabs are muted, and names show the index and role (for example ` 0 agent ` and ` 1 run `); window renaming is disabled so the names stay stable.
- The status line shows the session name on the left; on the right the key hint from the prefix task, the effective start/end settings, and `HOLD` while a hold is set.
- New config key `mouse` (`on|off`, default `on`) sets the tmux `mouse` option, so tabs are clickable and the wheel scrolls tmux history.
- `history-limit` is raised to 50000 and `set-clipboard on` is set.
- When `xclip` is available on the host, a mouse drag in copy mode copies the selection to the clipboard through it; when it is missing nothing is bound and no error is shown.
- `--help` documents `mouse` and notes that with the mouse on, terminal text selection needs Shift+drag.
- Tests assert the tmux argv lists for both `mouse` values and with and without `xclip`.

- Review (ed14f25 — changes requested):
  - Delivered & verified: 138 tests pass, build is up to date, mouse config key, history-limit, set-clipboard, xclip binding, help text, window rename to agent.
  - To fix:
    1. `src/tmuxctl.py` `look_commands`: `window-status-format`, `window-status-current-format`, `window-status-style` and `window-status-current-style` use `-w` without `-g` or `-t`, so they apply only to the currently selected window (0:agent). Verified on a real tmux server: window 1 keeps the default `#I:#W#{flags}` format and no style. Make them apply to every window (use `-g`, or set per window with `-t`), so both tabs show ` N role ` and the muted/active styles.
    2. `tests/test_ctl.py` `test_look_mouse_values_and_tabs`: assert the corrected argv. Add a check, for example via a real tmux when available or a scope assertion, that the formats cover both windows.

---

### ✅ [DONE] F17: Prefix-based key bindings for pause, help and menu with a visible hint

> - **Depends on:** `B3`
> - **Note:** 2026-12-24, Review passed: 134 tests OK, build up to date; bindings, status hint, validation, dry-run covered

Direct function-key bindings (`hold_key` F9, `menu_key` F10) clash with terminal shortcuts. Move the run-pi keys behind the tmux prefix and show the real combination in the status line.

Affected: `src/config.py`, `src/tmuxctl.py`, `src/ctl.py` (help text), `src/cli.py` (`--help`), `tests/test_config.py`, `tests/test_launcher.py`, `tests/test_ctl.py`.
Acceptance criteria:
- New config key `prefix` (default `C-b`), validated like other tmux keys, applied with `set-option prefix` only on the private `run-pi` tmux server.
- Keys are bound in the `prefix` key table: `hold_key` default `p` (hold the next step, shows the run window), `help_key` default `h` (new key, opens the help popup), `menu_key` default `m` (menu). All three are configurable; `none` disables a key; duplicates among them are rejected.
- Optional root-table chords via new config keys (for example `hold_chord`, `help_chord`, `menu_chord`), default `none`; they bind without the prefix (`bind-key -n`) and never default to function keys.
- The status line always shows the effective prefix and keys, for example `C-b: p pause | h help | m menu`, derived from the configuration and never hardcoded; while the prefix is pressed (`client_prefix`) the hint is highlighted.
- Old defaults F9 and F10 are removed; `--help`, the help popup, and the menu entries show the new keys.
- Tests cover the bindings, the status text for a non-default prefix, validation, and `--dry-run` output.

---

### ✅ [DONE] F16: Abort the launch when the session start is cancelled at the START SESSION card

> - **Note:** 2026-12-24, Reviewed: cancel at START SESSION aborts with exit 130 before any state, tmux or agent; --confirm only on bundle start; tests, build parity, ADR verified

Problem: `RunCli.start` runs `run --start --json-out` and only checks that a session name came back. An operator who abandons the session at the START SESSION card still gets tmux windows, the bridge files and the agent.

Contract (inline, provided by `run`): `run --start --confirm --json-out PATH` shows the card and asks the operator to continue or cancel. On cancel it exits 130 and PATH holds `{"ok": false, "error": {"code": "cancelled", ...}, "session": "<name>"}`; the session directory keeps a `cancelled` marker. Without `--confirm` there is no prompt.

Affected: `src/runcli.py` (`RunCli.start`, a distinct error for the cancelled case), `src/launcher.py` (`launch`), `src/cli.py` (`main` exit code and message), `tests/test_runcli.py` or equivalent, `tests/test_launcher.py`, `tests/test_cli.py`, `docs/adr/0001-architecture.md`.

Behaviour:
- When the launcher starts a session from a piped bundle it always passes `--confirm` to `run --start`. Binding with `-s SESSION` is unchanged.
- On `cancelled` it stops before any file is written under the state directories, before `Layout`, `prepare`, tmux, and the agent command; it prints `run-pi: session start cancelled` to stderr and returns exit code 130. No traceback.
- Other start errors keep their current message and exit code 1.
- The cancelled session is left as `run` keeps it; the launcher does not delete or clean it.

Acceptance criteria:
- Tests with a stub `run`: cancel results in exit 130, the stub agent and tmux are never invoked, the state directory is untouched; a normal start still proceeds; `run` is called with `--confirm` only when a bundle is piped.
- The ADR documents the cancel contract and exit code next to the env contract.
- Text stays tool-agnostic (wrapper, caller; no names of upper layers).

Design notes:
- `src/runcli.py`: add `RunCancelled(RunError)`; `RunCli.start` adds `--confirm` to `run --start --json-out PATH` (the bundle is only ever piped in the start path) and raises it when the document has `ok` false and `error.code == "cancelled"`; any other failed document keeps the existing `RunError` message. The existing assertion on `args[:2]` in `tests/test_runcli.py` must be updated for the new argument list; extend the fake `run` stub with a cancel switch.
- `src/cli.py`: `main` catches `RunCancelled` before the generic `(LauncherError, RunError, TmuxError)` handler, prints `run-pi: session start cancelled` to stderr (no `error:` prefix) and returns 130.
- `src/launcher.py`: `launch` needs no cleanup logic; `runcli.start` already runs before `Layout`, `session_lock`, `prepare`; tests must prove it by checking the state dir stays empty.
- Dry-run and `-s SESSION` paths never call `start`, so they never pass `--confirm`.

---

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
