### 🔎 [REVIEW] F64: Move the focus lock flag with the active window or pane

> - **Note:** Lock icon follows the active window or pane; icon is U+26BF

Problem: the focus lock stays bound to the window or pane that was active when it was set. After the operator switches by hand the flag stays on the old tab or pane while auto-focus is off everywhere, so the flag does not show where the focus is held. Wish: the lock follows the active window (`tabs`) or pane (`split`), and the flag always marks the one in front. Design context: `docs/adr/0001-architecture.md` (Focus lock) and README Window states describe the current binding to the window or pane and must change with it.

Acceptance criteria:
- While the lock is on, a manual switch to another window or pane moves the flag to it and removes it from the previous one, in `tabs` and in `split`.
- The lock stays on after the move; the broker still neither switches nor scrolls, and turning it off clears the flag from the current window or pane.
- No leftover flag remains on any other window or pane after several switches.
- The container socket protocol still carries no settings action.
- README, `--help`, help text and the ADR describe the lock as following the active window or pane; the README parity tests pass.
- The repository verification commands and the test suite pass.

Icon: replace the flag (`LOCK_GLYPH` in `src/tmuxctl.py`) with a padlock-like single-cell character if one renders correctly in a live tmux and the operator terminal; wide emoji (such as U+1F512) are not used because they take two cells and shift the tab labels. Candidates to check live: U+26BF and similar symbols; the flag stays when none renders as one cell.

Additional acceptance criteria:
- The lock icon is one cell wide in a live tmux check (recorded in `docs/adr/0001-architecture.md`) and is still defined in one place.
- README, `--help` and help text name the chosen icon; the icon test in `tests/test_tmuxctl.py` follows the constant instead of a literal.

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
