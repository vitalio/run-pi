### 🔎 [REVIEW] F52: Restore the layout and allow a new shell after the shell exits

> - **Depends on:** `F27`, `B32`
> - **Note:** Shell exit hides the open shell with the hide focus rule; the shell key respawns the kept pane in the session workdir (split and tabs)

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

### 🎯 [NEXT] D11: Design: replace the tabs layout with a split started zoomed

> - **Depends on:** `F52`

Idea: a zoomed `split` window already shows one place at a time like `tabs`. If `split` started zoomed on a narrow terminal is good enough, `tabs` could go away, and switching between one place and two places would be just the zoom key; this also answers the wish to switch from `tabs` to `split` in a running session, which is impossible today (`resolve_layout` in `src/tmuxctl.py` checks the width once at launch; the broker and `ctl` get pane ids via `--panes` at launch).

Known differences to weigh:
- In `tabs` agent and run always have the full window; in a zoomed `split` every switch resizes panes, so pi redraws and run output reflows; unzooming on a narrow terminal gives two cramped panes.
- `layout = auto` picks `tabs` below `split_min_cols`; `card_frame` applies only to the run pane of `split`.
- `tabs` needs none of the zoom, holding-window and swap conditions (`Tmux.expand_command`, `Tmux.return_command`, `Tmux.shell_command`), which caused the special cases of B31, B32 and F52.

Open questions to settle:
- Live check on narrow and wide terminals: redraw of pi and reflow of run output on each zoom switch; record the observed results in the ADR.
- Replace `tabs` entirely, or keep it and add a live layout switch instead; what happens to `layout`, `split_min_cols` and existing configs (compatibility, SemVer kind).
- How the shell, hold, goto, focus (B32 rule), tab clicks and the status card behave in the remaining layout.

Outcome: an ADR in `docs/adr/` with the decision, rejected alternatives and the observed live results, and follow-up implementation tasks (code, tests, README and `--help` rows together).

---

### 🎯 [NEXT] D10: Design: attention notifications that work for every terminal and OS

> - **Depends on:** `B15`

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

> - **Depends on:** `F79`, `D11`

Problem (not verified): README says the script view is highlighted by `pygmentize` with the `dracula` style (`src/scriptview.py`). If that style colors plain text near white (`#f8f8f2`) without a background, the text may be hard to read on a light terminal theme.

Required first: check the output on a light theme; if confirmed, agree on a fix (for example a configurable style or no highlighting) before scoping.

F73: the popup hint bar uses fixed light text on a gray bar (theme independent), but the popup key names use bright cyan `#8be9fd` without a background; check their readability on a light theme together with this task.

Merged from F74 (review of F73 could not view the popup live): also check the hint bar (light text on gray) in the help and Settings popups on a dark and a light terminal theme and record the result; fix only if unreadable.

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

---

### ⚪ [NEW] B33: ADR 0001 still says a waiting card takes the keyboard in split

Problem: `docs/adr/0001-architecture.md` (Attention without focus switching) still states that with the default `focus = auto` "a card waiting for input takes the keyboard in `split` as in `tabs`". Evidence: since the active-side focus rule, `Tmux.auto_command` never switches away from a shell in full view and only swaps agent and run in the left place while the shell is open, so the shell keeps the keyboard (ADR 0003 Focus, README Window states). Impact: the ADR contradicts ADR 0003 and the README for the shell cases.
- Bump: PATCH
