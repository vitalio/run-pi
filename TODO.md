### 🔎 [REVIEW] B23: Keep the pause hint lit until the end card of the paused step

> - **Note:** Pause request stays served from the start card until the end card or step end; hold during the pause keeps it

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

### 🎯 [NEXT] F77: Return the focus to the agent as the run card needs no action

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

### 🎯 [NEXT] F78: Add a repeatable --prompt/-p flag passed to run

Add `-p, --prompt TEXT` to run-pi as `run-block` has it: repeatable, each text goes to `run --start` as `--prompt` and `run` embeds it in the started session bundle (`===== Prompt =====`). run-pi only passes the texts through, interprets nothing, and adds no preset or role name. Flag only, no config key (the text belongs to one launch). It applies where a session is started: `launch` without a name and `start-only` (`docs/adr/0004-start-only.md`); with an existing session (`-s`) it is a usage error.

Affected: `src/cli.py` (argument parsing, help rows), `src/launcher.py` (`start_session`, `start_only`, `launch`), `src/runcli.py` (`RunCli.start` argv), tests in `tests/test_cli.py`, `tests/test_runcli.py`, `tests/test_launcher.py`; README options table (checked against `--help` by `tests/test_readme.py`).

Acceptance criteria:
- `run-pi -p A -p B ...` calls `run --start --confirm --json-out ... --prompt A --prompt B` in that order; no `-p` leaves the call unchanged.
- `--prompt` with `-s <session>` fails with a clear error and non-zero status; an empty text is rejected.
- Works for `launch` and `start-only`; README and `--help` rows agree.

- Bump: MINOR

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
