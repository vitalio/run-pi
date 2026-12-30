### 🔎 [REVIEW] B25: Pause hint mark can be applied out of order with the marker

> - **Depends on:** `B26`
> - **Note:** set_hold and _pause_served apply the pause hint under pause_lock together with the marker change; lock-held test added

set_hold (`src/ctl.py`) calls `tmux.mark_pause` after releasing `pause_lock`, and `Broker._pause_served` (`src/broker.py`) unlinks the marker and clears the hint without the lock. A press that creates the marker, followed by the end card unlinking it before the press applies its mark, leaves `@runpi_pause` on while no request marker exists; two quick presses can likewise apply their marks in reverse order. Impact: the hint highlight can disagree with the pause request state until the next transition. Low severity, pre-existing ordering not introduced by B24.

Fix: change the marker and apply its hint in one critical section. `set_hold` calls `tmux.mark_pause(state)` while it still holds `pause_lock`; `_pause_served` unlinks the marker and calls `self.mark_pause(False)` under `pause_lock`, as `_pause_started` already does. `mark_pause` is a short tmux `set-option` that ignores failures, so holding the lock around it is acceptable.

Affected: `set_hold` in `src/ctl.py`, `Broker._pause_served` in `src/broker.py`, the `pause_lock` docstring in `src/runcli.py` if it lists what runs under the lock; tests in `tests/test_broker.py` (pause request and hint cases).

Acceptance criteria:
- In `set_hold` and `_pause_served` the marker change and the matching `mark_pause` call run under `pause_lock`; a test shows the lock is held during the `mark_pause` call (for example a non-blocking `flock` attempt on the hold dir fails inside the stub).
- A missing marker in `_pause_served` still returns without touching the hint; existing pause and hint tests pass.

- Bump: PATCH

---

### 🎯 [NEXT] B27: Keep the run pane open with its exit status when the broker exits

> - **Depends on:** `B25`

The run window (tabs) and the run pane (split) start the broker with the bare `shlex.join(serve)` command in `Tmux.start_commands` (`src/tmuxctl.py`), without a wrapper like `pane_shell` of the agent window and without `remain-on-exit`. When the broker exits with an error (a traceback, `cannot read launch state`, `cannot start broker`), tmux closes the pane at once and its stderr is lost, so the run window vanishes with no diagnostics. Seen on macOS, where the broker crashes on the first request (see the dependent task).

Fix: wrap the run pane command so a non-zero exit prints the exit status and waits for Enter before the pane closes, in line with `pane_shell`; a zero exit (normal shutdown on SIGHUP/SIGTERM) closes the pane as before.

Affected: `Tmux.start_commands` and a run pane wrapper next to `Tmux.pane_shell` in `src/tmuxctl.py`; tests in `tests/test_tmuxctl.py` and the dry-run plan expectations in `tests/test_launcher.py`; README only if it describes the run window lifecycle.

Acceptance criteria:
- In tabs and split, a broker exit with a non-zero status leaves its output on screen with a line naming the status until Enter is pressed.
- A zero exit closes the run pane without a prompt; split still receives the run pane id from `-P -F '#{pane_id}'`.
- The unit tests, `python3 build.py --check`, and the install script checks from `AGENTS.md` pass.

- Bump: PATCH

---

### 🎯 [NEXT] B28: Check the socket peer UID on macOS instead of crashing the broker

> - **Depends on:** `B27`

`_peer_uid` in `src/broker.py` reads `socket.SO_PEERCRED`, which exists only on Linux. On macOS the first request (the pending-step query sent on `session_start` by `src/ext/run_tool.js`) raises `AttributeError` in `Broker._handle`, which catches only `OSError`, so the broker exits and the run window disappears. README states install on Linux or macOS; CI runs only `ubuntu-latest`, so the gap is untested.

Fix: resolve the peer UID per platform: `SO_PEERCRED` on Linux, `LOCAL_PEERCRED` at level `SOL_LOCAL` with `struct xucred` on macOS (whether the Python `socket` module exposes these constants on macOS is not verified). The check stays fail-closed per the socket security invariants in `AGENTS.md`: on a platform without a supported method the broker refuses to start with a clear error at `bind`, and a failing peer lookup on one connection rejects that connection without ending the broker. Check that the `/proc` readers (controlling terminal in `src/launcher.py`, process start time in `src/runcli.py`) degrade without errors on macOS.

Affected: `_peer_uid`, `Broker.bind`, `Broker._handle` in `src/broker.py`; the `/proc` readers in `src/launcher.py` and `src/runcli.py` if they fail on macOS; tests in `tests/test_broker.py`; the `test` job of `.github/workflows/ci.yml` (OS matrix `[ubuntu-latest, macos-latest]`); `docs/adr/0001-architecture.md` if it names only `SO_PEERCRED`.

Acceptance criteria:
- On macOS the broker serves requests from the same UID and rejects other UIDs with `forbidden peer`; on Linux the behavior is unchanged.
- A peer lookup error rejects the connection and the broker keeps serving; an unsupported platform fails at `bind` with a clear message.
- The CI `test` job runs on `ubuntu-latest` and `macos-latest`; Linux-only tests are skipped on macOS with a stated reason; the unit tests and checks from `AGENTS.md` pass.

- Bump: PATCH

---

### 🎯 [NEXT] F79: Show only the menu key hint on a narrow window and make the menu mirror every key

> - **Depends on:** `B28`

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

---

### 🎯 [NEXT] D10: Design: attention notifications that work for every terminal and OS

> - **Depends on:** `F52`

Wish: when the agent needs the operator (the run window waits for a decision, or the model waits for a reply) the operator is told outside the tmux window: by the title or bell state of the terminal tab, and by an OS notification. The solution must not depend on one terminal, one OS or a local session, so it works for all users, including a session reached over ssh.

Today: `bell_confirm` and `bell_reply` write a BEL to the pane tty (`src/tmuxctl.py`, `src/broker.py`); whether the bell reaches the outer terminal and marks its tab depends on the terminal and the tmux `bell-action`, not verified. The private tmux server sets no outer terminal title (no `set-titles`), and nothing sends an OS notification.

Candidate channels (each independent, each off or on by a host-side setting, none required):
- Terminal title through tmux `set-titles` with a format carrying the state and the label; works wherever the terminal accepts a title and travels over ssh.
- The existing bell, with a check of what actually reaches the outer terminal.
- Terminal notification sequences through tmux passthrough; depends on the terminal and the tmux version.
- A host-side notify command run by run-pi on each transition into `confirm` or `reply`, with the state, the label and the session in its environment; the caller chooses the program, so run-pi stays independent of any OS or desktop (`AGENTS.md`). It runs where run-pi runs, so over ssh it does not reach the operator desk; the design must say how the other channels cover that case.

Constraints:
- Settings only from the host (flags, config); the container socket protocol never carries a settings action.
- Default behavior unchanged; no presets or role names in run-pi.
- One notification per transition, not per status tick; the notify command is run without a shell string built from untrusted text and with a time limit.

Open questions to settle: one `notify` setting with a channel list against separate keys, and how it relates to `bell_confirm` and `bell_reply`; per-state choice (`confirm` and `reply`); title format and what clears it; the notify command contract (argv or shell, environment names, exit status, timeout, failure reporting); behavior over ssh; what live checks prove each channel in common terminals (a table of observed results goes into the ADR).

Outcome: an ADR in `docs/adr/` with the agreed channels, settings and contract, and follow-up implementation tasks (code, tests, README and `--help` rows together).

---

### 🎯 [NEXT] D4: Design: sticky pause when the context fill passes a threshold

> - **Depends on:** `D10`

Wish: when the agent context passes a threshold (for example 90% of a 300k token limit), run-pi sets a pause (hold) that lasts for the whole rest of the session, not for one step, so the operator can decide what to do before the context overflows.

Open questions to settle:
- What the `pi` extension API (`src/ext/run_tool.js`) actually exposes: current context size and model limit; not verified so far. If it exposes none, whether the limit comes from config instead.
- Config keys and flags: threshold in percent, an explicit token limit override; defaults and off state.
- How the extension reports the fill to the broker (a new field on the existing requests or a separate action) and the protocol and `ALLOWED_KEYS` consequences (`src/protocol.py`).
- Pause behavior: reuse the sticky hold of `src/ctl.py`, how it is shown in the status line, how the operator lifts it, and whether it triggers once per session.

Outcome: an ADR in `docs/adr/` with the agreed design and follow-up implementation tasks.

---

### ⚪ [NEW] B15: Check the dracula script highlighting on light terminal themes

> - **Depends on:** `F79`

Problem (not verified): README says the script view is highlighted by `pygmentize` with the `dracula` style (`src/scriptview.py`). If that style colors plain text near white (`#f8f8f2`) without a background, the text may be hard to read on a light terminal theme.

Required first: check the output on a light theme; if confirmed, agree on a fix (for example a configurable style or no highlighting) before scoping.

F73: the popup hint bar uses fixed light text on a gray bar (theme independent), but the popup key names use bright cyan `#8be9fd` without a background; check their readability on a light theme together with this task.

Merged from F74 (review of F73 could not view the popup live): also check the hint bar (light text on gray) in the help and Settings popups on a dark and a light terminal theme and record the result; fix only if unreadable.

---

### ⚪ [NEW] F52: Restore the split places when an expanded shell exits

> - **Depends on:** `F27`, `B15`

Problem: in the split layout with shell = on, when the operator ends the expanded shell (exit), its pane closes while the hidden pane (run or agent) stays in the holding window, so the split window shows a single pane and the shell tab disappears; a click on the hidden tab still swaps it into the left place, but agent left and run right cannot come back. Context: shell expand and collapse in src/tmuxctl.py use swap-pane with a holding window. Impact: the session stays usable but the two-pane view is lost until restart.

---

### ⚪ [NEW] F47: Make the active pane title more noticeable in the split layout

> - **Depends on:** `F27`, `F54`, `D4`

Wish: in `split` it is not clear enough which pane is active; only the title style (`PANE_TITLE_STYLE` in `src/tmuxctl.py`) marks it.

Tried and rejected:
- Background change (dim the inactive pane or tint the active one): a fixed color can conflict with the terminal palette (light themes, other dark themes).
- Accent border lines: tmux colors border cells next to the active pane, so the shared junction at the top lights up a part of the other pane's line.
- A marker before the name of the active pane (checked live): not liked.

Candidate (to check live first): the accent title bar of the active pane spans the full width of its top border line (`PANE_BORDER_FORMAT` in `src/tmuxctl.py`), the inactive title stays as it is; pane backgrounds and border lines stay unchanged. If it does not work in tmux or is not liked, cancel this task and keep the current title.

Live check of the candidate: `fill=` in the active title style (`#[... fill=<accent>]` in `pane-border-format`) works on tmux 3.4 but does not cover the full width of the line; a width-dependent pad (`#{p#{pane_width}:...}`) is not expanded by tmux 3.4. Deferred: the need for the change is not decided.

---

### ⚪ [NEW] D7: Design: dashboard that manages several sessions in one screen

> - **Depends on:** `F47`

Wish (distant idea): one screen with several run-pi sessions, for example four panes, each pane showing its own session with the usual tabs.

Open questions to settle:
- Nested tmux (an outer tmux with one pane per session attaching to the session tmux) against another approach; how the prefix keys of the outer and inner levels stay apart, and how the two status lines and the mouse behave.
- Where it lives: run-pi stays independent of any layout and runtime (`AGENTS.md`), so it is probably a separate layer above run-pi.
- How the operator sees which session waits for a decision, and how the later pipe mode would fit in.

Outcome: an ADR in `docs/adr/` with the agreed design and follow-up tasks, or a decision not to build it.

---

### ⚪ [NEW] D8: Design: pipe mode that forwards model replies between sessions

> - **Depends on:** `D7`

Wish (distant idea): when the model of one session waits for the operator, its reply can be forwarded to another session whose agent also waits for the operator. Every forward needs manual confirmation; the replies of the model are forwarded, not the output of `run`. The exact contract is still to be worked out.

Open questions to settle:
- What the `pi` extension (`src/ext/run_tool.js`) can expose as the last model reply, and how it reaches the host without a settings action in the container socket protocol.
- Who confirms and how (menu entry, key, `ctl` command), and where the forwarded text arrives in the target session.
- How it relates to the dashboard idea and to the `ALLOWED_KEYS` rules in `src/protocol.py`.

Outcome: an ADR in `docs/adr/` with the agreed contract and follow-up tasks.
