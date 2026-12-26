### 🔎 [REVIEW] B8: Startup output of the wrapped agent launcher is not visible in the agent window

> - **Note:** Cause: the hold key binding was split at the unescaped ';', so select-window run executed during setup and the run window was shown on attach, hiding the wrapper output. The tail of the binding is now escaped. Verified with a PTY test with a stub wrapper.

Problem: when run-pi starts the agent through a wrapper (-- <wrapper>), the status lines that the wrapped launcher prints to stderr before the agent starts (sign-in status of its gateways, and possibly a request to press Enter) are not visible in the agent window. The same launcher started from a plain terminal script shows them. The operator cannot tell whether the launcher waits for input.

Cause not proven. Suspects in the pane start sequence: the agent pane command starts in a detached session of default size before the client attaches (no gate on attach, unlike a start that waits for the broker socket), later tmux commands and a resize on attach, and the active window being the run window at start (see the focus task).

Required: reproduce with a stub wrapper that prints two lines to stderr, waits for Enter and then starts a full-screen program; find which step hides the lines; fix so the lines stay visible in window 0 after attach (for example start the pane command only after the client attached and the size is known).

Acceptance criteria:
- A test with a stub wrapper (PTY attach, as in the existing attach test) shows both lines in the agent pane contents after attach, and a prompt waiting for Enter is visible and answerable there.
- No change to the wrapper contract; README notes the startup order if it changes.

---

### 🎯 [NEXT] F29: Add --auto-reopen flag matching the auto_reopen config key

> - **Note:** Bump: MINOR

The auto-confirm settings auto_start, auto_allow and auto_end_bytes have launch flags, but auto_reopen (on/off) is config-only. Add --auto-reopen on|off with the same precedence (flag > config > default off), a row in --help, the README flag table and the status line, and validation of the value (usage error, exit 2).

Acceptance criteria:
- Tests cover flag over config, invalid value, and the env contract passed to the step runner.
- README flag table and --help stay in sync (the readme test passes).

---

### 🎯 [NEXT] B6: Menu 'Hold all steps' blanks the agent window

> - **Note:** Bump: PATCH

Problem: choosing the menu entry that sets hold-all-steps on replaces the content of the agent window with the text "sticky on"; the agent output disappears and the tmux session had to be closed.

Required: menu actions call the host control command without writing into the agent pane terminal; the result is shown only in the status line or a transient tmux message, and the agent window stays untouched.

Acceptance criteria:
- No menu or key binding sends output to the agent pane.
- Unit tests cover the emitted menu commands for every entry.

---

### 🎯 [NEXT] F30: Limit consecutive auto-confirmed steps, then hold every step until the operator releases it

> - **Depends on:** `F29`
> - **Note:** Bump: MINOR

Wish: auto-confirmation must not run unattended without bound. After N steps in a row that ran without a manual confirmation, run-pi switches on the sticky hold (confirm every step) and keeps it until the operator explicitly switches it off.

Required:
- Config key auto_max_steps (integer, default 0 = no limit) and flag --auto-max-steps N (flag > config > default); invalid values are a usage error (exit 2).
- The broker keeps a per-session counter of steps that started while no hold was set. When it reaches N, the broker switches the sticky hold on (the same state the sticky command and menu entry control), so the step runner shows its normal prompts and ignores all auto-confirm decisions for every following step.
- The sticky hold stays on until the operator switches it off explicitly (sticky off command, menu entry, or key); nothing releases it automatically, and a manual confirmation of a step does not release it. Switching it off (by any means) resets the counter to zero and automatic confirmation resumes.
- A step that ran under a one-shot hold also resets the counter.
- The status line shows the limit and the remaining count while auto-confirmation is active, and shows HOLD all with a note that the limit caused it (a marker file next to the sticky flag records the reason; switching sticky off removes it).
- The counter is not persisted: a restart or session re-bind starts from zero; a sticky hold set by the limit does not survive it either.
- Only meaningful when an auto-confirm setting is active; with all auto settings off the counter is not touched.

Acceptance criteria:
- Tests cover: limit 0; limit reached switches sticky on exactly once and every later step is held; a manual confirmation does not release it; explicit sticky off releases it, resets the counter and resumes auto-confirmation; one-shot hold resets the counter; invalid value; flag over config; no counting when auto settings are off.
- --help rows, README flag and config tables, and the status line text change together.

---

### 🎯 [NEXT] B7: Keep focus on the agent window and return to it after a card

> - **Depends on:** `B6`
> - **Note:** Bump: PATCH

Problem: after start the run window is the active one and focus stays there, so the agent output (including the launcher status lines) is not visible and the operator does not know where input goes.

Required: the agent window is active right after start. Keeping or returning focus after a card is governed by the focus setting of the activity indication task (auto mode only).

Acceptance criteria:
- Start state: agent window selected; a test with a stub tmux covers it.

---

### 🎯 [NEXT] B5: Make the active tmux window tab clearly distinct from the status bar

> - **Depends on:** `B7`
> - **Note:** Bump: PATCH

Problem: the tab style of the current window is `fg=black,bg=green,bold`, which equals the default tmux status bar fill (green), so the active tab looks unfilled while inactive tabs (`fg=colour245,bg=colour236`) look like highlighted buttons. The active window is easy to misread.

Required:
- Set an explicit status bar fill (`status-style`) so the bar background is neutral and never equal to the active tab fill.
- Give the active tab a fill and text color that differ from both the bar and the inactive tabs (for example bold light text on a saturated background), with inactive tabs dimmer than the bar text.
- Keep the look in one place in the tmux look commands; update `--dry-run` output expectations and tests that assert the style options; document the colors in `README.md` if mentioned.

Acceptance criteria:
- `--dry-run` shows `status-style`, `window-status-style` and `window-status-current-style` with three pairwise different backgrounds or clearly different foregrounds.
- Unit tests cover the emitted options; `python3 build.py --check` passes.

---

### 🎯 [NEXT] F24: Clear status line and key help: Ctrl+b, p(ause), q(uit), readable settings

> - **Depends on:** `B5`
> - **Note:** Bump: MINOR

Problem: the status line shows "C-b: p pause | h help | m menu | start=clean end=20000". "C-b" is unclear, and "start=clean end=20000" does not say what it means or which modes exist.

Required:
- Write the prefix as "Ctrl+b" (map tmux key names to readable form) in the status line and help.
- Show keys as p(ause), h(elp), m(enu), q(uit).
- Add a quit key (config quit_key, default q, plus quit_chord like the other keys) that asks for confirmation and then ends the session cleanly (stops the agent and closes the tmux session).
- Replace "start=... end=..." with self-explanatory text, for example "auto-start: off|clean" and "auto-end: up to N bytes", and document the allowed modes in the help popup and README.
- Menu content (labels, check marks, explanations) belongs to the interactive menu task, not here.

Acceptance criteria:
- --help rows, README tables, help popup and tests change together.
- Quit works from the key, and an unconfirmed quit changes nothing.

Additional required (mode indication, like vi):
- While the prefix is held, the whole status bar changes color and shows a mode label (for example PREFIX), via a client_prefix conditional on status-style; it returns to normal after the key.
- Highlight each key letter of the hint individually (the p in p(ause), and so on) instead of reversing the whole hint block.
- Tests cover the emitted conditional format; README documents the colors.

---

### 🎯 [NEXT] F26: Interactive session menu: checkmarks, inline help, per-session changes, hideable entries

> - **Depends on:** `F24`
> - **Note:** Bump: MINOR

Wish: the tmux menu should show the current state of every switchable setting and let the operator change it for the running session, with a short explanation of each entry shown in the menu itself.

Required:
- Entries (names used by the config list below): hold (hold next step), hold_all (hold every step), auto_start (skip Enter on clean START STEP), auto_end (auto-confirm END STEP up to N bytes), auto_reopen (reopen a completed session without asking), help, quit.
- A check mark prefix is shown while an on/off setting is on and is absent while it is off. The menu is built when it opens from the live state (not a static list), and reopens after a toggle so the new state is visible.
- Every entry carries a short one-line explanation in the menu label or a dim line under it.
- Changes apply to the current session only: they live in per-session host state, are read by the broker for each step, and never rewrite the config file; a restart returns to the config values. Toggling auto_end uses the configured byte limit (or a documented default when the config value is 0).
- Hideable entries: config key menu_items (comma list of the names above, default all) and flag --menu-items LIST (flag overrides config). Hidden entries do not appear in the menu; the key bindings and ctl commands stay unchanged.
- Menu actions never write into the agent pane (see the related menu bug task).

Acceptance criteria:
- Tests with a stub tmux cover the check mark states, the reopened menu, per-session state reaching the next step, hidden entries, and an unknown name in menu_items failing with a usage error.
- --help rows, README tables and the help popup change together.

---

### 🎯 [NEXT] F28: Session activity indication and goto key instead of automatic focus switching

> - **Depends on:** `F26`
> - **Note:** Bump: MINOR

Wish: the broker must not switch the visible window by itself; instead tmux shows what is happening and where attention is needed.

Required:
- Config key focus (manual|auto, default manual). manual: no automatic window switching at all; auto: today behavior (run window while a card needs input, agent window afterwards).
- Per-window state shown on the tab label and in the status line: running (a step is executing), confirm (the run window waits for the operator: START STEP, END STEP, reopen), reply (the model finished its turn and waits for the operator in the chat). The state lives in a window option written by the broker; the tab formats read it.
- The reply state comes from the pi extension: on the end-of-turn event it sends a state notification to the broker and clears it on the next tool call or turn start (use a turn-start event if pi exposes one). The socket action carries only a fixed enum of display states (no settings), stays token-authenticated and subject to the strict key allow-list.
- Bell per state: config keys bell_confirm and bell_reply (on/off) ring the tmux bell on the matching window so the tab flashes; running never rings.
- Goto key: config goto_key (default Tab, after the prefix) and goto_chord (default none) select the window that needs attention (confirm first, then reply); no-op when nothing waits.
- Known limit: the broker cannot tell an interactive card from an auto-confirmed one, so with auto-confirm settings the confirm mark may flash briefly while a step runs; an exact signal would need support from the step runner and is out of scope here.

Acceptance criteria:
- manual mode never emits a select-window call from the broker; auto mode keeps the existing calls.
- Tests with a stub tmux cover the three states, bells on and off, goto priority, the new socket action (valid, unknown value, wrong token), and clearing of the reply state.
- --help rows, README tables, key help and the menu entry list (goto) change together.

Startup attention: the wrapped agent launcher may print status lines and wait for Enter before the agent starts. While the agent window waits for such input, show an attention state on its tab (same marks and bell settings as the confirm state), so a waiting launcher is not mistaken for a hang.

---

### ⚪ [NEW] F23: Optional side-by-side layout: agent pane left, run pane right

> - **Depends on:** `F28`
> - **Note:** Bump: MINOR

Today the session has two windows (`0:agent`, `1:run`) and only one is visible, so the run card is hidden unless the user switches tabs. Add a config key `layout` (`tabs` default, `split`): with `split`, one window holds the agent pane on the left and the run pane on the right (vertical divider, `split-window -h`), the agent pane focused at start.

Open points to settle while scoping: pane width ratio (config key or fixed), how the HOLD action focuses the run pane (select-pane instead of select-window), how the broker locates the run pane/window for focus calls, whether the tab look settings still apply, and the minimum terminal width for `split`.

Acceptance criteria:
- `layout=tabs` behaves exactly as now.
- `layout=split` starts both panes in one window, agent left and focused; HOLD and the broker focus calls work with panes.
- `--dry-run`, README config table, `--help` rows and tests updated together.

---

### ⚪ [NEW] F25: Show effective settings and their sources

> - **Depends on:** `F26`
> - **Note:** Bump: MINOR

Problem: the operator cannot see where run-pi settings come from (flag, config file, built-in default) or which config file is in use.

Required: a menu entry and a host command (for example "run-pi config") print every effective setting with its source and the config file path; secrets never appear.

Acceptance criteria:
- Output lists all keys of the config table with value and source.
- Tests cover flag, config and default sources.

---

### ⚪ [NEW] D2: Restore run window history and the pending card when resuming a session

> - **Note:** Bump: MINOR

Wish: when a session is bound again with -s, the run window should show the earlier log with all cards, and if the session stopped on a card that needs confirmation, show that same card and wait at that point.

To settle: which data the step store already keeps (cards, outputs, pending confirmation), whether the card renderer can replay a finished step, how a pending confirmation is detected and re-issued to the agent, and what changes the owning step-runner needs. Split into follow-up tasks per repository once feasibility is known.

---

### ⚪ [NEW] F27: Host shell window in the session workdir, pane zoom, and window-to-pane placement

> - **Depends on:** `F23`
> - **Note:** Bump: MINOR

Wish: besides the agent and run windows, a third window with a plain host terminal started in the session workdir, so the operator can run commands without leaving the session; and in the split layout, any pane can be zoomed to the full screen and back.

Notes for scoping:
- Zoom is native tmux (resize-pane -Z, default prefix + z) once two panes share one window; add it to the key help and optionally a configurable key.
- The shell window is a normal tmux window (new-window with the workdir as start directory) running the operator login shell on the host; it never goes through the broker and never receives tokens or socket paths in its environment.
- Placement: in the tabs layout it is a third tab. In the split layout the window cannot be shown in two places at once, so choosing which pane displays it means swapping it with the content of the chosen pane (swap-pane or join-pane) and swapping back; settle the UX (menu entries "Shell in left pane" / "Shell in right pane" / "Back") and make the focus calls of the broker follow the moved panes.
- Config: key shell (on/off, default off), key for the shell window, and a menu entry name for the session menu list.

Acceptance criteria:
- With shell on, a third window starts in the workdir; with it off the session is unchanged.
- Zoom and un-zoom work in the split layout and are listed in the key help.
- Tests with a stub tmux cover the emitted commands, the swap and swap-back, and the broker focus calls after a swap; README, --help rows and the help popup change together.

Independence: the shell window is not part of the session steps or the broker; commands typed there never become steps and its state is not shown by the activity indication.
