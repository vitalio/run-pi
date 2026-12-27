### 🔎 [REVIEW] B11: Flaky test_wrong_peer_uid: client sendall hits BrokenPipe

> - **Note:** Broker drains the request before the forbidden-peer reply; flake fixed (200/200), regression test added

Problem: `tests/test_broker.py` `test_wrong_peer_uid` fails intermittently (about 1 run in 4) with `BrokenPipeError` in `raw()` at `conn.sendall`. In `src/broker.py` a peer with a forbidden UID gets the `forbidden peer` error and the connection is closed without the request being read. Suspected cause (verify first, not yet confirmed): closing a Unix socket with unread request data resets the peer, so the client can fail on `sendall` or lose the reply on `recv`. A real client (the extension) would then also miss the rejection reason, so a test-only tolerance for `BrokenPipeError` is not the intended fix: it could move the flake to `recv` and leave the broker behavior unchanged.

Outcome: a client always receives the `forbidden peer` reply, and the test is stable.

Approach:
- First reproduce the flake with a repeated run of the single test and identify which call fails (`sendall` or `recv`) and why.
- Fix the broker so a rejected peer's reply is delivered reliably, for example by reading the pending request (bounded in size and time) or by a graceful shutdown before close, without weakening the SO_PEERCRED check and without any change in what a forbidden peer can do.
- If the reproduction shows a different cause, record it in the task note and adjust the fix; do not just swallow the exception in the test.

Acceptance criteria:
- `tests/test_broker.py` `test_wrong_peer_uid` passes in at least 200 consecutive runs; the test asserts the `forbidden peer` error and does not catch `BrokenPipeError` or `ConnectionResetError`.
- The same reliable-reply behavior holds for the other early-close rejection paths in `src/broker.py`, or the task note states why they are unaffected.
- A forbidden peer still gets no step executed and no row logged.
- `python3 build.py`, `python3 build.py --check`, `sh install.sh --yes >/dev/null` and the test suite pass.

Findings:
- Reproduced 7/200 before the fix, always `BrokenPipeError` at `sendall`:
  the broker replied and closed before the client wrote its request. Linux
  also sets `ECONNRESET` on the peer when an AF_UNIX socket closes with
  unread data, so `recv` could lose the reply as well.
- Fix: the broker drains the request line (bounded by `MAX_REQUEST_BYTES`
  and `READ_TIMEOUT`) before the `forbidden peer` reply; the request is
  never parsed, so nothing executes and nothing is logged.
- Other rejection paths (`request too large`, `unauthorized`, protocol
  errors) already reply after the line was read, so they are unaffected.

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

### 🎯 [NEXT] F34: Prefix-mode look of the status line: highlighted Ctrl+b, accented keys, tinted bar

> - **Depends on:** `F35`
> - **Note:** Bump: MINOR

Problem: while the tmux prefix is held, the status line looks unpleasant: everything except the key letters turns reddish, the key letters are inverted against the rest, and a PREFIX label appears in front of the tabs. Without the prefix the hints lost the `p(ause)` form and read worse.

Required (colors live only in constants of `src/tmuxctl.py`; the active tab styles `TAB_STYLE` and `CURRENT_TAB_STYLE` stay unchanged):
- Without the prefix: hints in the `p(ause) h(elp) m(enu) q(uit)` form plus `Tab:goto`, no per-letter highlight; the `Ctrl+b, then` text stays plain.
- While the prefix is held: ` Ctrl+b ` (with a space on each side, like a tab) is white on a muted gruvbox-style green; the whole status bar background becomes slightly lighter; the keys that can be pressed (first letters and `Tab`) are black on white.
- The `PREFIX` label in `status-left` and the orange `PREFIX_KEYS_STYLE` are removed.
- `--help` (`src/cli.py`), `ctl help` (`src/ctl.py`) and `README.md` describe the behavior in words without naming colors, and change together because `tests/test_readme.py` checks the README against `--help`.

Acceptance criteria:
- `status_format` output carries the prefix-conditional styles for `Ctrl+b`, the keys and the bar; no `PREFIX` text remains in `look_commands`.
- Tests in `tests/test_tmuxctl.py` cover the normal and prefix-held formats and the removal of the label.
- `python3 build.py`, `python3 build.py --check`, `sh install.sh --yes >/dev/null` and the test suite pass.

---

### ⚪ [NEW] F23: Optional side-by-side layout: agent pane left, run pane right

> - **Depends on:** `F28`
> - **Note:** Bump: MINOR

Today the session has two windows (`0:agent`, `1:run`) and only one is visible, so the run card is hidden unless the user switches tabs. Add a config key `layout` (`tabs` default, `split`, `auto`): with `split`, one window holds the agent pane on the left and the run pane on the right (vertical divider, `split-window -h`), the agent pane focused at start. With `auto`, `split` is used when the terminal is at least `split_min_cols` columns wide at launch, otherwise `tabs`; the width is checked once at start (no re-layout on resize; a dynamic switch via a `client-resized` hook is a separate later task).

Open points to settle while scoping: pane width ratio (config key or fixed), the default and unit of `split_min_cols`, how the HOLD action focuses the run pane (select-pane instead of select-window), how the broker locates the run pane/window for focus calls, and whether the tab look settings still apply.

Acceptance criteria:
- `layout=tabs` behaves exactly as now.
- `layout=split` starts both panes in one window, agent left and focused; HOLD and the broker focus calls work with panes.
- `layout=auto` picks `split` or `tabs` by the launch width against `split_min_cols`; tests cover both sides of the threshold.
- `--dry-run`, README config table, `--help` rows and tests updated together.

---

### ⚪ [NEW] D2: Restore run window history and the pending card when resuming a session

> - **Note:** Bump: MINOR

Wish: when a session is bound again with -s, the run window should show the earlier log with all cards, and if the session stopped on a card that needs confirmation, show that same card and wait at that point.

To settle: which data the step store already keeps (cards, outputs, pending confirmation), whether the card renderer can replay a finished step, how a pending confirmation is detected and re-issued to the agent, and what changes the owning step-runner needs. Split into follow-up tasks per repository once feasibility is known.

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

---

### ⚪ [NEW] F32: Status line shows launch settings after session menu changes

> - **Depends on:** `F34`

The status-right text (auto-start/auto-end/auto-reopen) is built once at launch, so after a per-session change from the menu it no longer matches the live state. Impact: misleading status line until restart.
