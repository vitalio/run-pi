# run-pi

Bridge a `run-block` session to `pi` over a local Unix socket and two `tmux`
windows.

`run-pi` launches `pi` in a private `tmux` session: window `0:agent` runs the
agent, window `1:run` runs a broker that executes tool calls through `run`
with interactive approval. It knows only `pi`, `run`, an optional
`-- <wrapper>` command, and the `RUN_PI_*` environment contract. Approval
settings change only from the host.

## Quick Installation

Install on Linux or macOS:

```sh
curl -fsSL https://raw.githubusercontent.com/vitalio/run-pi/main/install.sh | sh
```

Check for updates, self-update in place, or uninstall:

```sh
run-pi --update --check
run-pi --update
run-pi --uninstall [--purge]
```

From a checkout, build and install the local copy:

```sh
python3 build.py
sh install.sh [--dir DIR] [--name CMD] [--yes]
```

`install.sh` uses the `run-pi` file next to it when run from a checkout,
otherwise downloads it (`RUN_PI_UPDATE_URL` overrides the URL). It checks the
`# run-pi-repo:` marker and Python syntax, and warns when the name already
exists elsewhere in `PATH`. Requires `python3` (standard library only), `curl`
for downloads, and `tmux`. The interrupt key needs `run` (run-block) 0.79.0 or
newer to stop the step; an older `run` gets the SIGINT, but the step may keep
running.
Optionally, `pygmentize` (Pygments) in `PATH` highlights the script preview.

## Quick Start

Start a new session from a bundle:

```sh
context ... | run-pi
```

Start a rule-only session (no bundle, stdin is the terminal):

```sh
run-pi
```

Bind an existing session and choose a model:

```sh
run-pi -s SESSION -m MODEL -t high
```

See which config file is used and where each setting comes from:

```sh
run-pi config -m MODEL
```

Hold the next step from another terminal, and keep up to date:

```sh
run-pi ctl -s SESSION hold
run-pi --update --check
```

## Commands

| Command | Description |
| --- | --- |
| `config [options]` | Print the config file path, then every config key with its value and source (flag, config or default); takes the setting flags of a launch (-m, -t, -e, --auto-*, --focus, --layout, --shell, --menu-items). |
| `ctl -s S hold` | Hold the next step; a second call before the pause cancels it (host only; also the hold key). |
| `ctl -s S goto` | Select the window that needs attention: confirm first, then reply; nothing happens when none waits (goto key). |
| `ctl -s S interrupt` | Send SIGINT to the run process of the running step (interrupt key, after a confirmation); prints 'no running step' and sends nothing when none runs. Needs run 0.79.0 or newer to stop the step. On systems without /proc (such as macOS) it sends nothing and exits 2; Ctrl+C in the run pane stops the step there. |
| `ctl -s S sticky [on\|off]` | Hold every step on/off; no argument toggles. |
| `ctl -s S set NAME [on\|off]` | Switch auto_start, auto_end, auto_reopen, focus or lock for this session only; no argument toggles (auto_end uses auto_end_bytes, or 20000 (<20KB) when it is 0; lock icon follows the active window or pane). |
| `ctl -s S menu` | Open the session menu with live state (menu key); takes the key flags, --help-file, --menu-items, --shell, the --auto-* flags and --focus. |
| `ctl -s S help` | Print the key help (menu Help entry; takes the key flags and --help-file; a leading --popup shows it in the popup viewer). |
| `ctl -s S config` | Print the settings like 'config'; a value changed from the menu shows the source session (menu Settings entry; takes --KEY VALUE flags; a leading --popup shows it in the popup viewer). |
| `--update [--check\|--force]` | Replace this executable with the latest release. --check only reports (exit 10 when an update exists); --force reinstalls. |
| `--uninstall [--purge]` | Remove this executable; --purge also deletes the state directory and the config file. |

## Options

| Option | Description |
| --- | --- |
| `-s, --session SESSION` | Bind an existing run-block session (active, completed, or archived; the first tool call reopens a completed one, asking first only when auto_reopen is off). Without it, a bundle on stdin starts a new session, and a terminal on stdin starts a rule-only session. |
| `--start-only` | Start a new session as a launch without -s would, print one JSON line on stdout (see [Exit codes](#exit-codes)) and exit without opening tmux; then launch `run-pi -s SESSION`. Takes the setting flags and RUN_PI_CONFIG; not with -s, -n, -- CMD..., --update or --uninstall (exit 2). The stdout of run goes to stderr. |
| `-p, --prompt TEXT` | Text passed to 'run --start' as --prompt; run embeds it in the started session bundle (===== Prompt =====). Repeatable, passed in order, must not be empty; only where a session is started (a launch without -s, --start-only), with -s exit 2. No config key. |
| `-m, --model MODEL` | Model name (config: model). |
| `-t, --thinking LEVEL` | Thinking level: off, minimal, low, medium, high, xhigh (config: thinking). |
| `-e, --extension PATH` | Extra pi extension; repeatable. Replaces config 'extensions'. |
| `--auto-start off\|clean` | Skip Enter on START STEP without findings (config: auto_start; default off). |
| `--auto-allow CATS` | Comma-separated finding categories confirmed automatically (config: auto_allow). |
| `--auto-end-bytes N` | Auto-confirm END STEP up to N bytes (config: auto_end_bytes; default 0). |
| `--auto-reopen on\|off` | Reopen a completed or archived bound session without asking (config: auto_reopen; default on). |
| `--auto-max-steps N` | After N auto-confirmed steps in a row, hold every step until 'ctl sticky off' (config: auto_max_steps; default 0 = no limit). |
| `--focus manual\|auto` | manual never switches the visible window or pane; auto keeps the active side in front, leaving copy mode there: run while a card waits or a step runs and the agent once the call returns or the model waits for a reply, where agent and run share one place (tabs, a zoomed split window, an open shell); with both split panes shown run only for a waiting card and the agent again once it is confirmed; never away from a shell in full view (config: focus; default auto in both layouts; the menu switches it per session). |
| `--layout tabs\|split\|auto` | tabs: agent and run windows as tabs; split: one window with the agent pane left (split_ratio percent, default 50) and the run pane right; auto: split when the terminal has at least split_min_cols columns (default 160) at launch, else tabs (config: layout; default auto). |
| `--shell on\|off` | on adds the shell: the operator login shell on the host, started in the session workdir without the RUN_PI_* contract; it is not part of the session steps (config: shell; default on). Its tab stays hidden until shell_key opens the shell with the focus; the same key hides it again, giving the focus to run while a card waits or a step runs and to the agent otherwise, and the process keeps running. When the shell exits, it is hidden the same way and the next shell_key starts a new shell in the session workdir. |
| `--menu-items LIST` | Comma list of menu entries to show: hold, goto, interrupt, hold_all, auto_start, auto_end, auto_reopen, focus, lock, shell, zoom, settings, help, quit (config: menu_items; default all). |
| `--label TEXT` | Name shown instead of run-pi in the status line (followed by -SESSION), the menu title, the quit prompt and the agent window exit message; shown literally, 1-32 characters without control characters or line breaks (config: label; default run-pi). |
| `--help-file PATH` | Text or Markdown file shown in the help popup and 'ctl help' after the built-in key help, read each time the help opens; UTF-8, at most 65536 bytes; a missing or invalid file fails at launch, one that vanishes later shows a one-line notice (config: help_file; default none). |
| `-n, --dry-run` | Print the env contract, the resolved run and runner paths, the window PATH, and tmux commands; change nothing. |
| `--check` | With --update: report only; exit 10 when a newer version exists. |
| `--force` | With --update: reinstall even when the version is current. |
| `--purge` | With --uninstall: also delete state and config. |
| `-V, --version` | Print the version and exit. |
| `-h, --help` | Print this help and exit. |

Precedence: flag > `[default]` section of the config file > built-in default;
`run-pi config` shows which one set each value.
With `-- CMD...`, `run-pi` exports the `RUN_PI_*` contract and runs `CMD`
instead of `pi`. `--update` verifies the repository marker and Python syntax of
the download and replaces the executable atomically; `--uninstall` verifies the
marker before removing it and keeps state and config unless `--purge` is given.

## Environment

| Variable | Description |
| --- | --- |
| `RUN_PI_CONFIG` | Config file (default ~/.config/run-pi/config); must exist when set. |
| `RUN_PI_UPDATE_URL` | Override the download URL used by --update. |
| `RUN_PI_STATE_DIR` | State directory (default ~/.local/state/run-pi). |

## Configuration

The config file is INI with a single `[default]` section. Callers pick
different settings by pointing `RUN_PI_CONFIG` at different files.

```ini
[default]
model = MODEL
thinking = medium
auto_start = clean
auto_allow = docs, tests
```

| Key | Default | Description |
| --- | --- | --- |
| `model` | `unset` | Model name. |
| `thinking` | `unset` | off, minimal, low, medium, high, xhigh. |
| `extensions` | `none` | Extra pi extensions, comma or newline separated. |
| `auto_start` | `off` | `off` or `clean`: skip Enter on START STEP without findings. |
| `auto_allow` | `none` | Finding categories confirmed automatically. |
| `auto_end_bytes` | `0` | Auto-confirm END STEP up to N bytes. |
| `auto_reopen` | `on` | `on` reopens a completed or archived bound session without asking; `off` asks first. |
| `auto_max_steps` | `0` | After N auto-confirmed steps in a row, hold every step until `ctl sticky off` (0 = no limit). |
| `large_output_bytes` | `100000` | Output size treated as large by the step runner. |
| `card_frame` | `full` | Frame of inline cards drawn by `run` in the run pane of the `split` layout: `full` (all sides) or `open`. Exported there as `RUN_BLOCK_CARD_FRAME`; a `RUN_BLOCK_CARD_FRAME` already set in the launch environment wins, then this key, then `full`. Elsewhere (the `START SESSION` card, the `tabs` layout) run-pi exports nothing and the `run` configuration applies as without run-pi. |
| `tool_result_max_bytes` | `524288` | Cap on a tool result returned to pi. |
| `menu_items` | all | Menu entries to show (comma list of hold, goto, interrupt, hold_all, auto_start, auto_end, auto_reopen, focus, lock, shell, zoom, settings, help, quit). |
| `label` | `run-pi` | Name shown in the session: the left part of the status line (`<label>-<session>`, for example `my-agent-s2267`), the menu title, the quit prompt and the agent window exit message. Shown literally (`#`, `%`, spaces and non-ASCII text such as `café` included); 1-32 characters, no control characters or line breaks; an invalid value fails at launch. The tmux session and server name stay `run-pi-<session>`; error messages, `--help` and the tool messages to the agent keep `run-pi`. |
| `help_file` | `none` | Caller help text (plain text or Markdown) appended after the built-in help in the help popup and `ctl help`; see Help below. |
| `mouse` | `on` | tmux mouse support (`on`/`off`). |
| `focus` | `auto` | `auto` keeps the active side in front and leaves copy mode there so the newest output shows: run while a card waits or a step runs and the agent once the call returns or the model waits for a reply, where agent and run share one place (`tabs`, a zoomed `split` window, an open shell); with both `split` panes shown run only for a waiting card and the agent again once it is confirmed; never away from a shell in full view (see Window states); `manual` never switches the visible window or pane. The value applies to both layouts; the menu entry `focus` switches it for the running session. |
| `layout` | `auto` | `tabs`: windows `0:agent` and `1:run`; `split`: one window, agent pane left (focused at start), run pane right; `auto`: `split` when the terminal is at least `split_min_cols` columns wide at launch, else `tabs`. |
| `split_ratio` | `50` | Percent of the width taken by the agent pane in `split` (10-90), applied once at launch. |
| `split_min_cols` | `160` | Terminal columns at launch from which `auto` picks `split`. |
| `shell` | `on` | `on` adds the tab `shell` (a third window in `tabs`, a pane in the right place in `split`), shown only while the shell is open: the operator login shell on the host, started in the session workdir. |
| `bell_confirm` | `off` | `on` rings the tmux bell on the run window when it waits for you (`[confirm]`). |
| `bell_reply` | `off` | `on` rings the tmux bell on the agent window when the model waits for you (`[reply]`). |
| `prefix` | `C-b` | tmux prefix key. |
| `hold_key` | `p` | Key after the prefix: hold the next step. |
| `goto_key` | `g` | Key after the prefix: select the window that needs attention (confirm first, then reply). |
| `help_key` | `h` | Key after the prefix: help popup. |
| `menu_key` | `m` | Key after the prefix: menu. |
| `quit_key` | `q` | Key after the prefix: confirm, then stop the agent and close the session. |
| `shell_key` | `s` | Key after the prefix with `shell = on`: open the shell (its tab shows and gets the focus) or hide it again (the focus goes to run while a card waits or a step runs, else to the agent); the process keeps running, and after it exits the key starts a new shell. |
| `interrupt_key` | `i` | Key after the prefix: confirm, then stop the running step (SIGINT to its `run` process). Hidden on systems without `/proc` (such as macOS), where Ctrl+C in the run pane stops the step. |
| `zoom_key` | `z` | Key after the prefix in `split`: zoom the active pane (agent, run or the open shell) to the whole window and back. |
| `lock_key` | `l` | Key after the prefix: lock the focus on the current window or pane until pressed again (see Window states). |
| `hold_chord` | `none` | Prefix-less binding for hold. |
| `goto_chord` | `none` | Prefix-less binding for goto. |
| `help_chord` | `none` | Prefix-less binding for help. |
| `menu_chord` | `none` | Prefix-less binding for the menu. |
| `quit_chord` | `none` | Prefix-less binding for quit. |
| `shell_chord` | `none` | Prefix-less binding for the shell tab. |
| `interrupt_chord` | `none` | Prefix-less binding for interrupt. |
| `zoom_chord` | `none` | Prefix-less binding for zoom. |
| `lock_chord` | `none` | Prefix-less binding for the focus lock. |

Keys inside the tmux session are pressed after the prefix. `none` disables a
key. The status line shows the keys as one short line,
`Ctrl+b: pause goto interrupt lock help menu quit`, plus `zoom` in `split` and
`shell` with `shell = on` for any `mouse` value (the shell tab stays hidden
until the key opens it). The first letter of each word
(underlined, bold while the prefix is held) is the key; a key that is not that letter shows as
`x:pause`, and chords follow after `|` (`F6:menu`). A word whose switch is on
is highlighted in bold dark text on cyan (`#8be9fd`), padded by one space inside
its background so neighboring highlights stay apart: `lock` while the focus
lock is on, `zoom` while the active pane is zoomed, `shell` while the shell is
open, `help` while the help popup is open (from the key or the menu), `menu`
while the menu is open (also when a switch reopens it), and `pause` while a
pause is requested; the pause holds both cards of the step, and the `pause`
highlight ends when its end card waits for Enter or the step ends without one,
or when the hold key, pressed again before the first paused card, cancels the
request (pressed during the pause it keeps it). The launch hint stays plain
text. On a client narrower than the full hints plus the left part, a waiting
card and the live state (an hour-long wait clock with `auto` and the longest
HOLD text), the status line shows only the menu key (`Ctrl+b: menu`, or its
chord) and switches back on resize; without a menu key or chord the full hints
always show. After the
keys an `auto` indicator (bold dark text on orange `#ffb86c`)
lights up while
auto-start or auto-end is on
(`auto_start` is not `off` or `auto_end_bytes` is above 0; auto-reopen does
not count); with both off no indicator is shown.
HOLD appears while a hold is set, and with `auto_max_steps` the remaining
auto-confirmed steps (or HOLD all when the limit caused it). While the agent
waits, the time since the model last answered follows as `m:ss` (`h:mm:ss`
from one hour), for example `HOLD | 4:07` (see Window states). The menu shows
the live settings, and the launch hint prints them in words:
`auto-start: off|clean` (`auto_start` modes: `off` asks at every START STEP,
`clean` skips Enter when there are no findings), `auto-end: off` or a
limit such as `auto-end: <50KB` (`auto_end_bytes`; KB is 1000 bytes, MB is
1000 KB, other sizes are shown in bytes such as `<1500B`),
`auto-reopen: off|on`, and `auto-max: N steps` with `auto_max_steps`. Quit
asks `(y/n)`; any other answer changes nothing. A pause makes `run-block`
wait for Enter even when auto-confirm would apply.

The interrupt key (`interrupt_key`, default `i` after the prefix;
`interrupt_chord` for a prefix-less binding; also the menu entry `interrupt`
and `run-pi ctl -s SESSION interrupt`) asks
`Interrupt the running step? (y/n)`, then sends SIGINT to the `run` process of
the running step only and shows the run window or pane. `run` stops the step
and shows END STEP with the output captured so far; the model gets the
recorded outcome (`interrupted`) and output unchanged. Without a running step
it shows `no running step` and sends nothing. Ctrl+C in the run pane reaches
`run` and the step the same way and no longer closes the pane (quit does).
On systems without `/proc` (such as macOS) the start time of the step process
is unavailable: the interrupt key, chord, menu entry and status-line word are
not shown, also when set in the config or `--menu-items`, and
`run-pi ctl -s SESSION interrupt` sends nothing, prints an error and exits 2.
Ctrl+C in the run pane stops the step there.

The menu (`menu_key`) is built when it opens from the live state: an on/off
entry carries a check mark while it is on, every entry has a short
explanation, and a switch reopens the menu with the new state. Changes apply
to the running session only; they are kept in the host state directory, are
read for each step, never rewrite the config file, and a restart returns to
the config values. Auto-end switched on uses `auto_end_bytes`, or 20000 bytes
(`<20KB`) when that is 0. The `focus` entry
(`run-pi ctl -s SESSION set focus`) switches automatic focus; the broker reads
it before every window or pane switch. The `lock` entry
(`run-pi ctl -s SESSION set lock`) locks the focus like the lock key.
The menu offers every key action: `shell` with `shell = on` and `zoom` in
`split` run the same commands as their keys. An entry's letter is the prefix
key of its action when that key is one character (changing `quit_key` to `x`
makes `x` the Quit letter); menu-only entries and actions bound only by a
chord or a longer key name have no letter.
`menu_items` (or `--menu-items`) hides entries; key bindings and `ctl`
commands are unchanged. Menu actions never write into the agent pane.

The Settings entry (`run-pi ctl -s SESSION config`) opens a popup with the
config file path and every config key with its value and source: `flag` (a
launch flag, passed on by the menu), `config` (the config file, read when the
popup opens), `default`, or `session` (changed from the menu for this
session). `run-pi config [options]` prints the same table on the host without
a session. Only config keys are printed; tokens and environment values never
appear.

The help (help key or menu entry, `ctl help`) is a short reference: every
key binding (prefix keys, `disabled` when unset; chords only when set), the
state labels, the highlighted words, and a pointer to this README and
`run-pi --help` for settings and layouts.

A wrapper can add its own text with `help_file` (`--help-file PATH`): the
file follows the built-in help, which it never replaces, so the key list
always matches the real bindings. Lines starting with `#` become headings,
the other lines paragraphs, styled like the built-in help. The file is read
each time the help opens, so the wrapper may update it during the session; a
relative path resolves against the launch directory. A missing or unreadable
file, invalid UTF-8, or a file above 65536 bytes fails at launch with an
error naming the path; a file that vanishes or turns invalid later shows a
one-line notice instead of its text.

The help popup (help key or menu entry) and the Settings popup share one
viewer (`ctl help --popup`, `ctl config --popup`): the text gets a margin on
every side, headings in bold purple (`#bd93f9`), key names in cyan
(`#8be9fd`) with aligned descriptions, and is paged by `less -R`. Arrows,
PgUp/PgDn and the mouse wheel scroll, typed characters are not echoed, and
`q` closes the popup; the bottom line always reads
`q close | arrows, PgUp/PgDn, wheel scroll` in light text (`#f8f8f2`) on a muted
gray bar (`#44475a`), also for a short text. `NO_COLOR` keeps the layout without
colors. Without `less` in `PATH` the text is followed by
`Press Enter to close` and Enter closes the popup. To a pipe both commands print the plain text unchanged.

The left part of the status line shows `label` and the session, `run-pi-S1` by
default and `my-agent-S1` with `label = my-agent`; its width follows the text.

The status line uses the Dracula palette: a dark bar (`#282a36`) with light
text (`#f8f8f2`) and tabs in three states, the same in both layouts: the
active tab in bold dark text on purple (`#bd93f9`), an expanded inactive tab
on `#44475a`, and a collapsed tab in the same style as the inactive one, told
apart only by its mark: a collapsed tab starts with `▁` (a minimized window,
one cell wide, so labels stay aligned), an expanded tab has no mark. A thin
`│` line in `#44475a` on the bar background separates every two neighboring
tabs, so tabs sharing one background still read apart.
In `tabs` the current window is the active tab and every other window is
collapsed, so tabs read `agent │ ▁ run`.
While the prefix is held the prefix name turns into a bold dark label on pink
(`#ff79c6`) without its colon and the keys that can be pressed next (the
underlined first letters) turn bold; the bar and tabs keep their colors. With the mouse on,
terminal text selection needs Shift+drag.
Shift+Enter inserts a new line; use Ctrl+J if the terminal cannot report
modifiers.

With `layout = split` both panes share one window, divided vertically. The
status line still draws a tab per pane, `agent` and `run`, with the
same labels and look as in `tabs`. Each tab has a fixed place (agent left, run
right) and a state: expanded (no mark) while its pane is shown, or collapsed
(`▁`) while the window is zoomed on the other pane (prefix, then `z`). The tab
of the active pane is the active tab (purple, like its pane title); the other
tabs, expanded or collapsed, use the inactive style like the inactive pane
title. A click on a tab shows its pane in its
place: a collapsed tab takes the zoomed view and the other tab collapses, an
expanded tab only gets the focus. Focus switching, the hold key and goto do
the same. Tab clicks need tmux 3.2 or later and the mouse on. The
pane borders carry the titles `agent` and `run` with the same state labels as
the tabs (`[working]`, `[running]`, `[confirm]`, `[reply]`). The title of the
active pane is styled like the active tab (bold dark text on purple
`#bd93f9`), the other title like an inactive tab (on `#44475a`); both border
lines stay `#44475a` whatever the focus. A click on a pane title selects
nothing: tmux (checked with 3.4) sends no mouse event for the title line above
side-by-side panes, so a pane is selected by its tab or a click inside it.
Focus switching, the hold key and goto select panes by their tmux pane ids
instead of windows. The width for `layout = auto` is checked once at launch; a
later resize keeps the layout.

With `shell = on` (the default) a third tab `shell` runs the operator
login shell (`SHELL`, else the account shell, started with `-l`) on the
host in the session workdir: a third window in `tabs`, a pane in `split`.
It never goes through the broker: commands typed there never become steps,
the window shows no state and goto never selects it, and
`env -u` drops every `RUN_PI_*` contract variable (socket and session paths)
from its environment; the token is never in any environment.

The shell starts with the session, but its tab stays hidden until
`shell_key` (default `s` after the prefix) opens it: the tab shows and the
shell gets the focus. The same key hides it again and the shell process keeps
running; a hidden shell draws no tab at all. Hiding it gives the focus to the
side that would be in front without the shell: run while its state is
`[confirm]` or `[running]`, else agent. With the focus lock on or
`focus = manual` the key only hides the shell. Auto-focus never hides the
shell and never switches away from a shell in full view (its window current in
`tabs`, or the `split` window zoomed on the shell pane), a waiting card
included; the status line card `run: confirm` shows that a card waits.

In `tabs` the shell window draws its tab only while it is the current window:
the key selects it, and from the shell window leaves it as above (to the last
window with the lock on or `focus = manual`).

In `split` the hidden shell pane waits in the holding window `collapsed`,
which draws no tab. Opening it moves it into the right place and selects the
shell pane, while run moves to the holding window. Agent and run then share
the left place: a click on their tab expands it there and collapses the one
that held it, and hold and goto do the same and select that pane.
Auto-focus only swaps agent and run in the left place and leaves the keyboard
where it is, so typing in the shell is never interrupted (unless the window is
zoomed on the left place, where it selects the pane). A click on the open
shell tab selects the shell pane while another pane is active and does nothing
once it is active; it never hides the shell. Only `shell_key` (or the exit of
the shell process, see below) hides it: agent returns to the left place and
run to the right one, and the shell process keeps running in the holding
window.
State labels, bells and goto follow the panes by their tmux pane ids wherever
they are.

When the shell process exits (`exit` or Ctrl+D in the open shell), the shell
is hidden as `shell_key` hides it, with the same focus rule: in `split` agent
returns to the left place and run to the right one, in `tabs` the shell
window is left. tmux keeps the exited pane (`remain-on-exit`), so the pane ids
stay the same, and the next `shell_key` (or the menu entry `shell`) starts a
new login shell in the session workdir and opens it.

The zoom key (`zoom_key`, default `z` after the prefix, as in plain tmux;
`zoom_chord` for a prefix-less binding) zooms the active pane of the `split`
window (agent, run or the open shell) to the whole window and back
(`resize-pane -Z`). While the window is zoomed the tab of the hidden pane is
collapsed (`▁`); a click on the agent or run tab, focus, hold and goto show
their pane in the zoomed view (auto-focus not while the zoomed view is the
shell). The key is bound and shown only in `split`.

## Script preview

Before each interactive step the run window prints the full proposed script
between a top line `─── SCRIPT <ref> ───` (padded with `─` to the width) and a
bottom line of `─` of the same length. `<ref>` is `session/N`, or
`--fix <target>` for a fix step; the width follows the terminal, at least 40
columns. The script is never truncated or modified.

When stdout is a terminal, `NO_COLOR` is unset, and `pygmentize` is in `PATH`,
the script is highlighted (`bash`, or `python` for a fix step) in the
`dracula` style and the border lines are dim. When that style is not available
(older Pygments), the default style is used. Otherwise, or when `pygmentize`
fails, the script is printed as plain text without an error. `pygmentize` is
an optional external program; `run-pi` itself uses only the Python standard
library.

## Log replay

When the run window starts, it prints the log of the session's finished steps
in step order before the broker waits for the next step. Each step shows its
script in the script preview format, its captured output as plain text, and a
line `[<ref>] <status>`. A proposed step that has not run yet is skipped (see
Pending step on resume), and a new session has no finished steps, so it
prints nothing. The log comes from `run --show SESSION --json` and
`run --show <ref> --script|--out`. If a script or output is missing, the
replay prints a short note and goes on. If the step list cannot be read, it
prints a warning and the broker starts normally. The `START STEP` and
`END STEP` cards are not re-rendered.

## Pending step on resume

If the session stopped while a step card waited for confirmation, its last
step stays proposed in `run-block`. When the bound session starts again, the
pi extension asks the broker for that step, and after the log replay the run
window shows it again with its `START STEP` card, the same script and hash,
so you confirm or reject it then. pi answers the tool call of the earlier
launch with an error result (`No result provided`) by itself, so the result
of the re-issued step reaches the agent as a follow-up user message that
names the step and its outcome. This happens once per launch and only when
the last step is still proposed; otherwise nothing changes. The step comes
from `run --show SESSION --json` (`outcome`, `proposed_sha256`,
`fix_target`) and its script from `run --show <ref> --script`.

## Window states

With `focus = auto`, the default in both layouts, the broker keeps the side
that is active now in front: run while a card waits for input or a step runs,
agent once the call returns or the model waits for a reply. It selects that
window or pane and leaves copy mode there, so the newest output shows. With
both `split` panes on screen the step output stays visible beside the agent,
so only a waiting card selects run (details below). Nothing else moves the
focus or the scroll.
With `focus = manual` it never does. In every mode tmux shows where attention
is needed: the tab label carries the state of a window, kept in the window
option `@runpi_state` (a pane option shown on the pane border with
`layout = split`), and the status line shows a card while a step card waits
for your decision.

- `[working]` - the model works on a turn. The pi extension reports it at
  every turn start; it stays while the step requests of the turn are handled
  until `[reply]` replaces it. Session start sets no label.
- `[running]` - a step request is being handled, including the step output
  after you confirm START STEP.
- `[confirm]` - a card in the run window waits for you (START STEP, END STEP,
  reopen).
- `[reply]` - the model finished its turn and waits for you in the chat. The
  pi extension reports it at the end of a turn; the next turn start replaces
  it with `[working]` and a step request clears it. The socket action carries
  only these fixed display states and is token-authenticated like the others.

State labels in tabs and split pane titles carry no colors of their own: they
are drawn in the text style of their tab or title, so the label of the active
tab reads like its name. Only a step card that waits for your decision draws
attention: while the state is `[confirm]` the status line shows the card
`run: confirm` left of the prefix key hint, in bold dark text on yellow
(`#f1fa8c`) padded on both sides like the held prefix name. `[reply]` and the
working states show no card, and the card vanishes once the step card is
answered.

While the agent waits, the status line shows how long ago the model finished
its last turn, so you can judge whether the next request still fits the
provider prompt cache. The clock starts when a step request reaches the broker
or the state turns `[reply]`, runs through `[confirm]`, `[running]` and
`[reply]` (including the time a step executes), and stops when the step result
goes back to the agent or `[reply]` gives way. It is plain elapsed time
(`m:ss`, `h:mm:ss` from one hour) with no threshold and no config key, and is
absent while the model works.

`bell_confirm` and `bell_reply` ring the tmux bell on the matching window so
its tab flashes; `[working]` and `[running]` never ring and goto never
selects them. The goto key (`goto_key`, default
`g` after the prefix; `goto_chord` for a prefix-less binding; also the menu
entry `goto` and `run-pi ctl -s SESSION goto`) selects the window that needs
attention, confirm first, then reply, leaves copy mode there, and does nothing
when none waits. With `-- CMD...` the agent tab shows `[confirm]` from the
start until the agent reports in, so a launcher waiting for Enter is not
mistaken for a hang.
`focus = manual` (or the menu entry `focus`) turns automatic switching off.

The lock key (`lock_key`, default `l` after the prefix; `lock_chord` for a
prefix-less binding; also the menu entry `lock` and
`run-pi ctl -s SESSION set lock [on|off]`) locks the focus: while
the lock is on the broker neither switches windows or panes nor scrolls, even
with `focus = auto`. A key icon (`⚿`, one cell wide) marks the window tab
(`tabs`) or pane tab and title (`split`) in front. The icon follows the
active window or pane, so a switch by hand moves it and leaves no mark on the
previous one; the lock stays on until it is turned off with the same key, which
clears the icon. `focus` keeps its own value. The menu entry shows a check mark
while it is on. The lock lives in the host state directory and a launch clears
it.

`run` itself reports when a card waits: every step and reopen call gets a pipe
named by `RUN_BLOCK_PHASE_FD`, on which `run` writes each card phase
(`docs/adr/0003-card-phase.md`). An auto-confirmed card therefore shows no
`[confirm]` and rings no bell, while each waiting card rings the bell once
(with `bell_confirm = on`). The focus follows the phases by the view tmux shows
when each switch runs:

- Agent and run share one place (`tabs`, a zoomed `split` window, or `split`
  with the shell open): run comes to the front at each waiting card and when
  the step runs, an auto-confirmed step included, and the agent comes back as
  soon as the call returns, without waiting for `[reply]`. An agent already in
  front stays as it is, copy mode included.
- Both `split` panes on screen (shell hidden, window not zoomed): a waiting
  card selects run, its confirmation gives the focus back to the agent pane
  (the card needs no action and the step output stays visible), and an
  auto-confirmed step never switches.
- Shell in full view (its window current in `tabs`, or the window zoomed on
  the shell pane): nothing switches, a waiting card included.
- Shell open beside agent and run (not zoomed): every switch only swaps agent
  and run in the left place; the shell keeps the keyboard.

A `run` without the phase channel reports nothing: after a
short grace period run-pi shows `[confirm]` and rings, but leaves the focus and
the scroll as they are, because an auto-confirmed step may report its phase
only after that period.

A controlling terminal is required, even when the bundle is piped on stdin:
the tmux attach reads the real device path of that terminal (never the
name `/dev/tty`, which tmux rejects). Without one, `run-pi` fails before
starting any session.

## Auto-compaction

The bundled pi extension cancels pi's automatic compaction when the context
fill passes pi's threshold (`session_before_compact` with reason `threshold`),
so the operator alone decides when to compact. A manual `/compact` and pi's
recovery from a context overflow (reason `overflow`) are left untouched.

## Exit codes

| Code | Meaning | `--start-only` stdout |
| --- | --- | --- |
| 0 | Success | one JSON line {"schema": 1, "ok": true, "session": "S"} |
| 1 | Runtime error | one JSON line with ok false and error.code failed |
| 2 | Usage or configuration error | no JSON; the message goes to stderr |
| 10 | --update --check: an update is available | not used |
| 130 | Session start cancelled | one JSON line with ok false and error.code cancelled |

The `--start-only` error line has the form
`{"schema": 1, "ok": false, "session": "S", "error": {"code": "failed", "message": "..."}}`;
`session` is present whenever `run` returned a name, and run-pi never deletes
that session. Callers ignore unknown fields, check `schema`, and treat a
missing or unparsable line as a failure (`docs/adr/0004-start-only.md`).
