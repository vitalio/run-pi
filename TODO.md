### 🔎 [REVIEW] B22: Phase grace is shorter than run start-up

> - **Note:** PHASE_GRACE raised to 1.5 s above the measured run start-up (up to 0.85 s under load); ADR 0003 updated; test covers an event within the shipped grace

Problem: `PHASE_GRACE` (0.3 s, `src/broker.py`) is shorter than the start-up of run alone (300-380 ms for run -V with run 0.82.0). An auto-confirmed step reports running only after the grace period, so the fallback still shows [confirm] and rings bell_confirm on every auto-confirmed step, contrary to ADR 0003 (`docs/adr/0003-card-phase.md`). Impact: false confirm labels and bells with auto-confirm settings.

Decision: raise the single constant `PHASE_GRACE` to about one second, with a margin over the measured start-up of run; no setting (ADR 0003 rejects one). The cost is accepted: with a run that sends no phase events the fallback `confirm` label and bell appear up to that much later.

Acceptance criteria:
- `PHASE_GRACE` in `src/broker.py` is above the measured start-up of run with a margin; the measured value is stated in the ADR.
- `docs/adr/0003-card-phase.md` (Fallback and Consequences) states the new value instead of "on the order of 0.3 s".
- `tests/test_broker.py` still passes with the constant patched, and a test shows that an event arriving within the new grace period produces no fallback `confirm` and no bell.
- `python3 -m unittest discover -s tests` passes.

---

### 🎯 [NEXT] D10: Design: attention notifications that work for every terminal and OS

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

Wish: when the agent context passes a threshold (for example 90% of a 300k token limit), run-pi sets a pause (hold) that lasts for the whole rest of the session, not for one step, so the operator can decide what to do before the context overflows.

Open questions to settle:
- What the `pi` extension API (`src/ext/run_tool.js`) actually exposes: current context size and model limit; not verified so far. If it exposes none, whether the limit comes from config instead.
- Config keys and flags: threshold in percent, an explicit token limit override; defaults and off state.
- How the extension reports the fill to the broker (a new field on the existing requests or a separate action) and the protocol and `ALLOWED_KEYS` consequences (`src/protocol.py`).
- Pause behavior: reuse the sticky hold of `src/ctl.py`, how it is shown in the status line, how the operator lifts it, and whether it triggers once per session.

Outcome: an ADR in `docs/adr/` with the agreed design and follow-up implementation tasks.

---

### 🎯 [NEXT] F76: Show waiting states as a status card and make working labels readable

> - **Depends on:** `B22`
> - **Note:** Bump: MINOR

Wish: after F75 the status line prints every state (`agent: working | run: running`) and the label colors are poor: working and running labels are barely visible, while the waiting labels stand out as a patch inside tabs. Only a state that needs the operator should draw attention, and a state that resolves itself should not flash.

Behavior:
- The status line no longer prints the state of the windows or panes (`STATE_LINE`, `PANE_STATE_LINE` in `src/tmuxctl.py` leave the status text); working and running states stay visible only in tabs, pane titles and window titles.
- While a window or pane waits for the operator (`confirm`, `reply`), the status line shows a card to the left of the prefix key hint, such as `run: confirm` or `agent: reply`: the whole card in yellow with a padding on both sides, drawn like the prefix mark (`PREFIX_NAME_MARK`). No card when nothing waits. If several states wait at once, one card per state in a row.
- Tab and pane title labels of working states (`working`, `running`) get a readable but calm style (`WORKING_STATE_STYLE`), not the barely visible comment color; waiting labels keep standing out. Pick the colors in this task and keep them consistent with the pane title styling.
- A `confirm` that resolves by itself is not a card: this relies on the longer phase grace of `B22`, nothing else changes there.

Acceptance criteria:
- Tests in `tests/test_tmuxctl.py` cover: no state text in the status line, the card for `confirm` and for `reply`, no card for `working` and `running`, several waiting states in a row, and the new label styles in tabs and pane titles.
- README state list, colors and `--help` rows change together; `tests/test_readme.py` passes.
- `python3 -m unittest discover -s tests` passes.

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

F73: the popup hint bar uses fixed light text on a gray bar (theme independent), but the popup key names use bright cyan `#8be9fd` without a background; check their readability on a light theme together with this task.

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

### ⚪ [NEW] F74: Live-check the popup hint bar colors

Problem: the review of F73 could not view the popup in a live terminal. Check the hint bar (light text on gray) in the help and Settings popups on a dark and a light terminal theme and record the result; fix only if unreadable.
