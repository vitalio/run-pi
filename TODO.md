### 🎯 [NEXT] D9: Design: a supported way to get the session id before the agent starts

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

### 🎯 [NEXT] B19: A click on a pane title in split does not select the pane

> - **Note:** Bump: PATCH

Problem: in `split` a click on the title of a pane (its top border line) does not move the focus to that pane. `src/tmuxctl.py` binds the tab click (`MouseDown1Status`) and `MouseDragEnd1Pane` only; no binding exists for a click on the pane border (`MouseDown1Border`). Whether tmux has a default action for that click is not verified.

Required: a click on the title or border of a pane selects that pane, like a click inside it.

Check live in tmux first: which area of the title line tmux reports as the border; the click must not break dragging a border to resize; the result with the focus lock (F59) on and with an open shell (see `F65`; both touch the click handling in `split`).

Affected: the mouse bindings in `src/tmuxctl.py`, the README paragraph on panes and tabs, tests in `tests/test_tmuxctl.py`.

Acceptance criteria:
- In `split` a click on a pane title selects that pane; a click on the already active pane changes nothing.
- Dragging a border still resizes; copy-mode selection with the mouse still works.
- README describes the click; the repository verification commands and the test suite pass.

---

### 🎯 [NEXT] F65: Show the shell tab only while the shell is open

> - **Note:** Bump: MINOR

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

### 🎯 [NEXT] L3: Add CI test and shell-lint commands to AGENTS.md verification

Problem: The verification bullet in AGENTS.md lists only the build, build check and install commands, while CI also runs the unit tests and the installer shell checks. An agent that follows AGENTS.md can skip checks that CI enforces.

Outcome: The AGENTS.md verification commands match the checks CI runs, so local verification covers everything CI checks.

Acceptance criteria:
- AGENTS.md verification lists `python3 -m unittest discover -s tests`, `bash -n install.sh` and `shellcheck -S warning install.sh` in addition to the existing commands.
- Every check command in `.github/workflows/ci.yml` is in the AGENTS.md verification list, and every listed command passes.
- `todo --check` passes.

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
