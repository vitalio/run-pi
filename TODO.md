### 🔎 [REVIEW] B29: Hide step interrupt where process start times are unavailable and fail ctl interrupt explicitly

> - **Depends on:** `F79`
> - **Note:** Interrupt key, chord, menu entry and hint hidden without readable /proc process stat; ctl interrupt exits 2 with an explicit error; docs and ADR updated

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

### 🎯 [NEXT] B30: Count the waiting-card badge and longer hold texts in the compact status threshold

> - **Depends on:** `B29`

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

### 🎯 [NEXT] F80: Describe the content of the run tool parameters in the tool schema

> - **Depends on:** `B29`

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
