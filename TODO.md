### 🔎 [REVIEW] B19: A click on a pane title in split does not select the pane

> - **Note:** Pane titles stay on top; README documents that tmux 3.4 sends no mouse event for a top title click

Problem: in `split` a click on the title of a pane (its top border line) does not move the focus to that pane. `src/tmuxctl.py` binds the tab click (`MouseDown1Status`) and `MouseDragEnd1Pane` only; no binding exists for a click on the pane border (`MouseDown1Border`). Whether tmux has a default action for that click is not verified.

Required: a click on the title or border of a pane selects that pane, like a click inside it.

Check live in tmux first: which area of the title line tmux reports as the border; the click must not break dragging a border to resize; the result with the focus lock (F59) on and with an open shell (see `F65`; both touch the click handling in `split`).

Affected: the mouse bindings in `src/tmuxctl.py`, the README paragraph on panes and tabs, tests in `tests/test_tmuxctl.py`.

Acceptance criteria:
- In `split` a click on a pane title selects that pane; a click on the already active pane changes nothing.
- Dragging a border still resizes; copy-mode selection with the mouse still works.
- README describes the click; the repository verification commands and the test suite pass.

Live findings (tmux 3.4, side-by-side split, `pane-border-status top`, mouse on):
- No default `MouseDown1Border` binding exists; only `MouseDrag1Border resize-pane -M`.
- A click on the top title line (row 0) fires no key event at all: neither `MouseDown1Border` nor `MouseDown1Pane` nor `MouseDown1Status` bindings run, so no binding can select the pane there.
- Only the vertical divider column fires `MouseDown1Border`, with `mouse_pane` (`=`) set to the left pane.
- With `pane-border-status bottom` a click on a title line fires `MouseDown1Border` with `mouse_pane` set to the pane owning that title, so `select-pane -t =` would work there.
- Open question: move titles to the bottom, or keep them on top and record the tmux limitation.

Decision (operator): keep the pane titles on top and document the tmux limitation in the README paragraph on panes and tabs; no new mouse binding, because a top title click reaches no binding in tmux 3.4.

---

### 🎯 [NEXT] F67: Highlight active lock, zoom, shell and pause words in the key hint

> - **Depends on:** `F65`
> - **Note:** Bump: MINOR

Wish: the key hint in the status line shows which switches are on by highlighting their own word, so the state is visible where the key is written.

Agreed:
- Words: `lock` while the focus lock is on, `zoom` while the active pane is zoomed (`split`), `shell` while the shell is open (see `F65`), `pause` while a pause is requested. The `pause` highlight clears when the pause happens or when the operator cancels the request by pressing the pause key again.
- Style: dark text on cyan `#8be9fd` (bold, like the `auto` indicator); the color is a new palette constant next to the other Dracula constants in `src/tmuxctl.py`, the existing colors stay (purple active tab, pink prefix name, orange `auto`).
- Padding: a highlighted word carries one space of padding inside its background on both sides, so neighboring highlights, the `auto` indicator and the prefix label never merge into one block; unhighlighted words keep their current look (underlined, bold while the prefix is held).
- Not in this task: `help` and `menu` (see the follow-up task).

Check first: where each state comes from for the tmux format (a tmux flag such as `window_zoomed_flag` for zoom; a window or session option written by the host side for lock, shell and pause, as `@runpi_state` is) and that the hint refreshes within the status interval. The source of the "pause requested" state is not verified: look at the hold flow in `src/ctl.py` and `src/broker.py` first.

Affected: the palette constants, `PREFIX_KEY_MARK`, `key_hint`, `_hint` and `status_format` in `src/tmuxctl.py`, the host-side state writer in `src/ctl.py` and `src/broker.py`, the README paragraph on the key hint, `docs/adr/0001-architecture.md`, tests.

Acceptance criteria:
- Each word is highlighted exactly while its state holds and loses the highlight when it ends; the container socket protocol gains no settings action.
- Padding keeps adjacent highlighted words visibly separate.
- The plain-text hint printed at launch (`hint_line`) stays unchanged.
- README describes the highlight and the color; the repository verification commands and the test suite pass.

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

### 🎯 [NEXT] F69: Show help and settings in a scrollable, closable, styled popup

> - **Depends on:** `F67`
> - **Note:** Bump: MINOR

Problem: the help and settings popups (`display-popup -E` with `CLOSE_PROMPT` in `src/tmuxctl.py`) print their text once and wait in `read -r _`: typed characters show up, the text does not scroll, only Enter closes the popup, and the text from `ctl_help_text` (`src/ctl.py`) has no margins or formatting. Whether tmux 3.4 closes such a popup on Esc by itself is not verified.

Agreed:
- Both popups (help and settings) share one viewer.
- The text is rendered in a light Markdown style by run-pi itself, without a new dependency: headings in the palette accent, key names in the cyan of the key hint highlight (`F67`), key/description rows aligned, a margin on every side inside the popup. Colors come from the existing palette constants in `src/tmuxctl.py`, none are duplicated.
- Pager: `less -R`, with Esc bound to quit next to `q`; scrolling by arrows, PgUp/PgDn and the mouse wheel; typed characters are not echoed. Without `less` in `PATH` the popup falls back to the plain output closed by Enter (as `pygmentize` is optional for the script view).

Check first (live, installed `less` and tmux 3.4): that Esc can be bound to quit in the installed `less` (for example through a generated lesskey file in a private temporary location) and that the mouse wheel scrolls inside the popup. If the Esc binding is not possible, stop and bring the result back for a new decision; do not switch the approach inside this task.

Affected: `CLOSE_PROMPT` and the help and settings popup commands in `src/tmuxctl.py` (both places that build them), `ctl_help_text` and the `config` output path in `src/ctl.py`, README (help and menu sections), tests in `tests/test_ctl.py` and `tests/test_tmuxctl.py`.

Acceptance criteria:
- The help and settings popups close on Esc and on `q`, scroll, and show no typed characters.
- Text has margins on all sides and Markdown-style headings and key names; with `NO_COLOR` set or without a TTY the plain text stays readable and unchanged in content.
- Without `less` the popups still open and close with Enter.
- `ctl help` and `config` keep printing the same content to a pipe; README describes the viewer; the repository verification commands and the test suite pass.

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

### ⚪ [NEW] F68: Highlight the help and menu words while their windows are open

> - **Depends on:** `F67`
> - **Note:** Bump: MINOR

Wish: the `help` and `menu` words of the key hint are highlighted (same style and padding as the first highlight task) while the help popup or the menu is open.

Open (check live in tmux before scoping): whether the status line refreshes while a popup or a menu is open; how to know the window is open, since a menu has no close event (a host-side option set before opening and cleared after closing may not be possible for the menu). If the menu cannot be detected, record that and cut the task to `help` or cancel it.

Affected: the help and menu bindings and the key hint in `src/tmuxctl.py`, README, tests.
