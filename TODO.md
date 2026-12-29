### 🔎 [REVIEW] F69: Show help and settings in a scrollable, closable, styled popup

> - **Depends on:** `F67`
> - **Note:** Help and settings popups page a margined, palette-styled document through less -R (q closes, arrows/PgUp/PgDn/wheel scroll, close hint on the prompt line); Enter fallback without less; plain pipe output unchanged. Wheel verified live in a tmux 3.4 pane with less 590; inside display-popup not verified headless.

Problem: the help and settings popups (`display-popup -E` with `CLOSE_PROMPT` in `src/tmuxctl.py`) print their text once and wait in `read -r _`: typed characters show up, the text does not scroll, only Enter closes the popup, nothing says how to leave, and the text from `ctl_help_text` (`src/ctl.py`) has no margins or formatting.

Agreed:
- Both popups (help and settings) share one viewer.
- The text is rendered in a light Markdown style by run-pi itself, without a new dependency: headings in the palette accent, key names in the cyan of the key hint highlight (`F67`), key/description rows aligned, a margin on every side inside the popup. Colors come from the existing palette constants in `src/tmuxctl.py`, none are duplicated.
- Pager: `less -R`; scrolling by arrows, PgUp/PgDn and the mouse wheel; typed characters are not echoed. The popup closes with `q`; Esc is not required (a live check found no way to bind Esc to quit in `less` 590 without breaking scrolling). The pager must not exit by itself on a short text.
- The way out is always visible: the bottom line of the pager (the `less` prompt) reads like `q close | arrows, PgUp/PgDn, wheel scroll`, styled with the palette; verify live that the prompt option shows it in the installed `less`.
- Without `less` in `PATH` the popup falls back to the plain output with a line `Press Enter to close`, as today (the script view treats `pygmentize` as optional the same way).

Check first (live, installed `less` and tmux 3.4): that the mouse wheel scrolls inside the popup and that the custom prompt line shows the close hint.

Affected: `CLOSE_PROMPT` and the help and settings popup commands in `src/tmuxctl.py` (both places that build them), `ctl_help_text` and the `config` output path in `src/ctl.py`, README (help and menu sections), tests in `tests/test_ctl.py` and `tests/test_tmuxctl.py`.

Acceptance criteria:
- The help and settings popups scroll, close on `q`, show no typed characters and tell how to close and scroll on their bottom line.
- Text has margins on all sides and Markdown-style headings and key names; with `NO_COLOR` set or without a TTY the plain text stays readable and unchanged in content.
- Without `less` the popups still open and close with Enter.
- `ctl help` and `config` keep printing the same content to a pipe; README describes the viewer and the close key; the repository verification commands and the test suite pass.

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

### 🎯 [NEXT] F71: Make the built-in help compact

> - **Note:** Bump: PATCH

Problem: the key help (`ctl_help_text` in `src/ctl.py`) is a long wall of text. Besides the key list it describes the status line, split tabs, auto-focus, the shell tab, approval settings and config key names, all of which README and `--help` already cover.

Required: the help keeps only what the operator needs at hand and points to README and `run-pi --help` for the rest.
- Keep: a heading with the prefix, one short line per active binding (key, word, effect; chords in their own short list), the state labels `[running]`, `[confirm]`, `[reply]` in one line, the meaning of the highlighted hint words in one line, and one closing line naming README and `run-pi --help` for settings and layouts.
- Drop: config key inventories, layout and tab descriptions, auto-focus and shell paragraphs, approval setting explanations and the status line color notes.
- Structure as short sections with a heading each (plain text now; the viewer task renders it in a Markdown style).

Affected: `ctl_help_text` in `src/ctl.py`, the help section of README, tests in `tests/test_ctl.py`.

Acceptance criteria:
- With default settings the help is at most 30 lines and contains every active binding with its key; disabled bindings are shown as disabled or omitted consistently.
- No fact is lost from the project: whatever is dropped stays in README or `--help`; README parity tests pass.
- The repository verification commands and the test suite pass.

---

### 🎯 [NEXT] F70: Add a label setting to replace the run-pi name shown in the session

> - **Note:** Bump: MINOR

Wish: a wrapper that launches run-pi can show its own name instead of `run-pi` in the places the operator sees inside the session; the session suffix stays.

Agreed: setting `label` (flag `--label TEXT`, config key `label`, default `run-pi`), read on the host like the other settings; the container socket protocol carries no settings action. The tmux session name (`run-pi-<session>` in `src/tmuxctl.py`, also the server socket name and every `-t` target) does not change; only displayed text does.

Places that show the name today and take the label:
- Status line left part: `status-left` is ` #S | ` (the tmux session name); it becomes the label followed by `-<session>` (for example `my-agent-s2267`), and `status-left-length` follows the text length.
- Menu title: `display-menu -T run-pi`.
- Quit confirmation text: `Quit run-pi and stop the agent? (y/n)`.
- First line of the key help (`ctl_help_text` in `src/ctl.py`): `run-pi key bindings (tmux, host only)`.
- The tmux window exit message `run-pi: exited with ...` (`src/tmuxctl.py`).

Stay `run-pi` (program identity, not branding): command line errors and warnings on stderr, `--help`, the tool messages `run-pi: ...` the extension returns to the agent (`src/ext/run_tool.js`), temporary directory prefixes.

Value rules: text is shown literally, so `#` is escaped for tmux formats; control characters and newlines are rejected with a clear error; an empty value is an error; the maximum length is checked against a stated limit and fails at launch with a message instead of being cut silently. The value reaches `ctl` and the menu commands the same way the key settings do, so the menu and the quit confirmation use it too.

Affected: `src/config.py` (`SCHEMA`), `src/cli.py` (flag, help row, config-source parity), `src/tmuxctl.py` (status-left, menu title, quit text, exit message), `src/ctl.py` (help heading, `config` output), README tables and the status line paragraph, `docs/adr/0001-architecture.md`, tests; README parity tests pass.

Acceptance criteria:
- With `--label X` the status line, the menu title, the quit confirmation, the help heading and the exit message show `X`; without it everything shows `run-pi` as before.
- The status line still ends the name with the session suffix; a label with `#`, spaces or non-ASCII text (`café`) is shown literally; invalid values fail at launch with an explicit error.
- Session names, sockets and `ctl -s` binding are unchanged; `ctl config` shows `label` with its source.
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

---

### ⚪ [NEW] F68: Highlight the help and menu words while their windows are open

> - **Depends on:** `F67`
> - **Note:** Bump: MINOR

Wish: the `help` and `menu` words of the key hint are highlighted (same style and padding as the first highlight task) while the help popup or the menu is open.

Open (check live in tmux before scoping): whether the status line refreshes while a popup or a menu is open; how to know the window is open, since a menu has no close event (a host-side option set before opening and cleared after closing may not be possible for the menu). If the menu cannot be detected, record that and cut the task to `help` or cancel it.

Affected: the help and menu bindings and the key hint in `src/tmuxctl.py`, README, tests.

---

### ⚪ [NEW] F72: Append a caller help file to the help popup

> - **Depends on:** `F71`, `F69`
> - **Note:** Bump: MINOR

Wish: a wrapper that launches run-pi can show its own help text in the help popup, so operators see the wrapper commands next to the run-pi keys.

Agreed:
- Setting `help_file` (flag `--help-file PATH`, config key `help_file`, default none), read on the host like the other settings; the container socket protocol carries no settings action.
- The text is appended after the built-in help; it never replaces it, so the key list always matches the real bindings. The file is plain text or Markdown and goes through the same viewer and styling as the built-in help.
- The file is read when the help opens, so a wrapper may update it during the session. The popup command and `run-pi ctl -s SESSION help` receive the path the way they receive the key settings.
- A missing or unreadable file, invalid UTF-8, or a file above a stated size limit fails at launch with an explicit error naming the path; a file that disappears later shows a one-line notice instead of the appended text.

Affected: `src/config.py` (`SCHEMA`), `src/cli.py` (flag, help row), `src/ctl.py` (help output), `src/tmuxctl.py` (help popup command, menu help entry), README tables and the help section, `docs/adr/0001-architecture.md`, tests; README parity tests pass.

Acceptance criteria:
- With `--help-file` the help popup and `ctl help` show the built-in help followed by the file text; without it nothing changes.
- Invalid or missing files fail at launch with a clear message; the size limit and the behavior for a vanished file are covered by tests.
- `ctl config` shows `help_file` with its source; the repository verification commands and the test suite pass.

---

### ⚪ [NEW] B20: Find the intermittent unit test failure in the full suite

Problem: one full run of python3 -m unittest discover -s tests reported FAILED (failures=1) while the next five runs on the same tree passed; the failing test was not captured.
Context: seen once while preparing a commit; the suite has timing-sensitive pty and broker tests.
Impact: guarded commit and CI steps can abort at random.
