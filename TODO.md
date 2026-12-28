### 🔎 [REVIEW] F57: Status bar look: tab separators, key letter backgrounds, no expanded glyph

> - **Note:** Tab separators in both layouts, no expanded-tab glyph, key letter backgrounds; README and ADR updated

Wish: tabs in the tmux status bar merge into one block (in `split` all inactive tabs share one background), the key letters of the hint are hard to read, and the expanded-tab glyph adds visual noise.

Affected: `src/tmuxctl.py` (`EXPANDED_GLYPH`, `_TAB_LABEL`, `TAB_FORMAT`, `CURRENT_TAB_FORMAT`, `SPLIT_TAB_FORMAT`, the `window-status-separator` option, `PREFIX_KEY_MARK`, `PREFIX_KEY_STYLE`, `HINT_KEY_STYLE`), the README sections on tabs and key hints, tests in `tests/test_tmuxctl.py`.

Acceptance criteria:
- A thin line (`│`) in a muted palette color on the bar background sits between every two neighboring tabs, in both layouts (window tabs in `tabs`, pane tabs in `split`).
- An expanded tab has no glyph; a collapsed tab keeps the low bar (`▁`); the active and inactive tab styles stay as they are.
- Each key letter of the hint has a background: a calm one (palette current-line color) while the tmux prefix is not held, a bright one with dark text while it is held; the prefix name label stays as it is.
- All colors come from the existing palette constants; README describes the new look.
- The repository verification commands and the test suite pass.

---

### 🔎 [REVIEW] B17: Unreachable socket test waits for the full connect retry limit

> - **Note:** Unreachable socket test passes a short connect limit; the fake server stops when the harness exits (10 s -> 0.3 s)

Problem: `test_ext.SocketResolutionTest.test_unreachable_relative_socket_is_error`
takes about 10 s. The extension retries the connection up to its default limit
(10 s) because the test passes no connect limit, and the fake server thread
blocks in `accept()` until its own 10 s timeout before `run_step` returns.

Acceptance criteria:
- The test passes a short connect limit to the harness.
- `run_step` stops the fake server thread as soon as the harness exits, so no
  socket test waits for the server timeout.
- The test still checks that the call fails and reaches no server.
- The test suite passes.

---

### 🎯 [NEXT] F58: Auto-focus always switches and scrolls the target to the bottom

> - **Note:** Bump: PATCH

Wish: with `focus = auto` the broker always shows the window or pane that waits for the operator, and the operator sees the newest output there.

Affected: `focus_command`, `expand_command`, `_place_command` and `select` in `src/tmuxctl.py`, `_focus` in `src/broker.py`, the focus help rows in `src/cli.py` and `src/ctl.py`, the README focus sections, the attention statement in `docs/adr/0001-architecture.md`, tests in `tests/test_tmuxctl.py` and `tests/test_broker.py`.

Acceptance criteria:
- With `focus = auto` the broker switch also selects the target while the shell is expanded in `split`; the exception where only the left place switches without selecting is removed, and help, README and ADR say so.
- Whenever the broker or the goto key brings a window or pane to the front, a target that is in copy mode leaves it, so its last line is visible.
- `focus = manual` still never switches or scrolls.
- The repository verification commands and the test suite pass.

---

### 🎯 [NEXT] F53: Start a rule-only session when run-pi runs on a TTY without a bundle

> - **Note:** Bump: MINOR

Wish: run-pi can be started on its own like `run`: without `-s` and without a bundle on stdin it starts a rule-only session, so the agent gets the rules for working with the tool. Today `main` in `src/cli.py` fails with "bind a session with -s SESSION or pipe a bundle on stdin".

Affected: `main` in `src/cli.py`, `RunCli.start` in `src/runcli.py` (`run --start --confirm --json-out` without a bundle on the TTY), the `-s` help row in `src/cli.py` and README together, the launch statement in `docs/adr/0001-architecture.md`, tests in `tests/test_cli.py` and `tests/test_runcli.py`.

Acceptance criteria:
- Without `-s` and with stdin on a TTY, run-pi starts a rule-only session through `run --start` and launches the agent bound to it; cancelling the START SESSION card still exits with 130.
- A piped bundle still starts a session from it; an empty piped bundle still fails with the existing error.
- `--help`, README and the ADR describe the three start modes consistently; the README help parity tests pass.
- `python3 build.py --check` and the test suite pass.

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

Follow-up wiring (agreed): run-pi follow-up tasks depend on `F41`, since both change the confirm path in `src/broker.py`; the design itself has no prerequisite.

---

### 🎯 [NEXT] F60: Show the time since the last model response in the status line

> - **Depends on:** `F57`
> - **Note:** Bump: MINOR

Wish: show how long ago the model finished its last turn, so the operator can judge whether the next request still fits the provider prompt cache. It is plain elapsed time, not a countdown: no threshold, no config key.

Design (agreed): the clock starts when the model ends a turn (a step request reaches the broker, or the model waits for the operator with state `reply`) and runs through `confirm`, `running` and `reply`, including the time a step executes, until the next model request goes out (the step result is returned to the agent or the `reply` state is cleared). The status line shows it as `m:ss` (`h:mm:ss` from one hour) next to the current state and refreshes with the status line.

Affected: `_mark` and `notify_state` in `src/broker.py` (start of the wait), `status_text` in `src/ctl.py`, `status_format` and `state_text` in `src/tmuxctl.py`, the README status line section, `docs/adr/0001-architecture.md`, tests.

Acceptance criteria:
- While the agent waits the status line shows the elapsed time since the model last answered; it resets at each new model request and is absent while the model works.
- The container socket protocol gains no settings action; no new config key.
- The repository verification commands and the test suite pass.

---

### 🎯 [NEXT] F59: Lock the focus on the current window or pane with its own key

> - **Depends on:** `F57`, `F58`
> - **Note:** Bump: MINOR

Wish: while `focus = auto` the operator can lock the focus on the current window or pane, so the broker stops switching until the lock is removed; the lock is clearly marked.

Design (agreed):
- Name `lock`: config keys `lock_key` (default `l`, pressed after the prefix) and `lock_chord` (default none), hint word `lock`, a menu entry `lock` with a check mark (after `focus`) and `run-pi ctl set lock [on|off|toggle]`. Same duplicate-key checks and README table as the other bindings.
- A live host-side switch stored like the other menu switches (cleared at launch); the container socket protocol carries no settings action.
- The lock binds to the window (`tabs`) or pane (`split`) that is active when it is set; it stays until it is turned off with the same key, also after the operator switches by hand. `focus` itself keeps only `manual` and `auto`.
- A lock icon marks the locked window or pane in its tab and in the pane title (`PANE_BORDER_FORMAT`); tab and title read icons from one shared format so later icons are added in one place. The icon is a single-cell character chosen by a live check in tmux (candidates: a flag, a diamond, a circled dot); wide emoji are not used.

Affected: `src/config.py` (`SCHEMA`, `KEY_NAMES`, `BINDINGS`, `MENU_ITEMS`), `src/ctl.py` (`SWITCHES`, switch keys, help text), `src/tmuxctl.py` (`MENU_TEXT`, `MENU_SHORTCUTS`, `ACTION_LABELS`, tab and title formats), `_focus` in `src/broker.py`, `src/cli.py` help rows, README tables, `docs/adr/0001-architecture.md`, tests.

Acceptance criteria:
- With the lock on the broker does not switch windows or panes and does not scroll; with it off auto-focus works as before.
- The key, the chord, the menu entry and `ctl set lock` work and show the state; the hint, help, `--help` and README agree and the README parity tests pass.
- The locked window or pane shows the icon in its tab and, in `split`, in its pane title.
- The repository verification commands and the test suite pass.

---

### ⚪ [NEW] F47: Make the active pane title more noticeable in the split layout

> - **Depends on:** `F27`, `F54`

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

---

### ⚪ [NEW] F52: Restore the split places when an expanded shell exits

> - **Depends on:** `F27`

Problem: in the split layout with shell = on, when the operator ends the expanded shell (exit), its pane closes while the hidden pane (run or agent) stays in the holding window, so the split window shows a single pane and the shell tab disappears; a click on the hidden tab still swaps it into the left place, but agent left and run right cannot come back. Context: shell expand and collapse in src/tmuxctl.py use swap-pane with a holding window. Impact: the session stays usable but the two-pane view is lost until restart.

---

### ⚪ [NEW] D7: Design: dashboard that manages several sessions in one screen

Wish (distant idea): one screen with several run-pi sessions, for example four panes, each pane showing its own session with the usual tabs.

Open questions to settle:
- Nested tmux (an outer tmux with one pane per session attaching to the session tmux) against another approach; how the prefix keys of the outer and inner levels stay apart, and how the two status lines and the mouse behave.
- Where it lives: run-pi stays independent of any layout and runtime (`AGENTS.md`), so it is probably a separate layer above run-pi.
- How the operator sees which session waits for a decision, and how the later pipe mode would fit in.

Outcome: an ADR in `docs/adr/` with the agreed design and follow-up tasks, or a decision not to build it.

---

### ⚪ [NEW] D8: Design: pipe mode that forwards model replies between sessions

Wish (distant idea): when the model of one session waits for the operator, its reply can be forwarded to another session whose agent also waits for the operator. Every forward needs manual confirmation; the replies of the model are forwarded, not the output of `run`. The exact contract is still to be worked out.

Open questions to settle:
- What the `pi` extension (`src/ext/run_tool.js`) can expose as the last model reply, and how it reaches the host without a settings action in the container socket protocol.
- Who confirms and how (menu entry, key, `ctl` command), and where the forwarded text arrives in the target session.
- How it relates to the dashboard idea and to the `ALLOWED_KEYS` rules in `src/protocol.py`.

Outcome: an ADR in `docs/adr/` with the agreed contract and follow-up tasks.

---

### ⚪ [NEW] B18: Launcher spawns one tmux process per command

Problem: `launcher.launch()` starts a separate `tmux` process for every look
option and key binding (34 child processes per launch). In the tests each one
starts the Python fake tmux, so one `launch()` takes about 1.45 s and
`tests/test_launcher.py` takes most of the suite time (about two thirds of
130 s); a real launch also pays the process cost.

Context: `new-session` already chains commands with `;`. Batching changes the
failure behavior (a tmux command sequence stops at the first failing command,
while separate calls ignore single failures such as an option unknown to an
old tmux) and the tests that read the fake tmux log one command per call.

Impact: slow test feedback; extra process spawns on every launch.
