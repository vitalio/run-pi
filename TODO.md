### 🎯 [NEXT] B5: Make the active tmux window tab clearly distinct from the status bar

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

### ⚪ [NEW] F23: Optional side-by-side layout: agent pane left, run pane right

> - **Note:** Bump: MINOR

Today the session has two windows (`0:agent`, `1:run`) and only one is visible, so the run card is hidden unless the user switches tabs. Add a config key `layout` (`tabs` default, `split`): with `split`, one window holds the agent pane on the left and the run pane on the right (vertical divider, `split-window -h`), the agent pane focused at start.

Open points to settle while scoping: pane width ratio (config key or fixed), how the HOLD action focuses the run pane (select-pane instead of select-window), how the broker locates the run pane/window for focus calls, whether the tab look settings still apply, and the minimum terminal width for `split`.

Acceptance criteria:
- `layout=tabs` behaves exactly as now.
- `layout=split` starts both panes in one window, agent left and focused; HOLD and the broker focus calls work with panes.
- `--dry-run`, README config table, `--help` rows and tests updated together.
