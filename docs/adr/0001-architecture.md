# ADR 0001: run-pi architecture

Status: accepted (design session D1)

## Context

An earlier internal prototype runs `pi` inside a container and
bridges its `run(script, fix_target?)` tool to `run-block` over a Unix socket
and two `tmux` windows. It mixes two concerns: the generic bridge between
`pi` and `run`, and deployment specifics (container runtime, host checkout,
mounts, gateway status line). The bridge is worth publishing; the rest is not.

`run-block` 0.66 now provides the contract the prototype lacked
(`docs/adr/0005` in `run-block`): `run --start --json`, `run --propose --json`,
`run --reject --json`, `run --json-out PATH <ref>` for interactive steps,
`run --done --json --no-archive`, `run --show --system --transport api_tool`,
and the settings `auto_confirm_start`, `auto_confirm_allow`,
`auto_confirm_end_bytes`, `large_output_bytes`.

## Decision

### Split

- `run-pi` (this repository, public): launcher, broker, `pi` extension, config.
  Knows nothing about container runtimes, checkouts, VCS, or mounts.
- Container wrapper (internal, separate): thin command that `run-pi ... --
  <wrapper>` invokes; it builds the container `pi` command line from the
  env contract. Owns mounts, the host checkout check, and gateway extensions.

### CLI

    run-pi [-s SESSION] [-m MODEL] [-t THINKING] [-e EXT]...
           [--auto-start off|clean] [--auto-allow CATS]
           [--auto-end-bytes N] [--auto-reopen on|off] [-- CMD...]

- Without `-s`, run-pi starts the session itself through `run --start`: from
  a bundle piped on stdin (`todo ID -B | context | run-pi`), or a rule-only
  session when stdin is a terminal; an empty piped bundle fails. With `-s`, it
  binds an existing session.
  No "latest session" discovery. No clipboard mode.
- Default runner is local `pi`. With `-- CMD...` run-pi only exports the env
  contract and executes CMD; it never appends `pi` flags, because paths seen
  inside a container differ from host paths. The wrapper builds the `pi`
  command (`--no-extensions -e ...`) from the env.
- Precedence: flag > `[default]` config section > built-in default.
- No presets and no role concepts (plan/work/review) in run-pi: callers such
  as the wrapper choose settings through flags or their own `RUN_PI_CONFIG`.
  The only env inputs are `RUN_PI_CONFIG` and `RUN_PI_STATE_DIR`.

### Host-to-wrapper env contract

`RUN_PI_SESSION`, `RUN_PI_RO_DIR`, `RUN_PI_RW_DIR`, `RUN_PI_SOCKET`,
`RUN_PI_SYSTEM_FILE`, `RUN_PI_USER_FILE`, `RUN_PI_EXT_FILE` (the run tool
extension), `RUN_PI_EXTENSIONS` (newline-separated extra extension paths),
`RUN_PI_MODEL`, `RUN_PI_THINKING`, `RUN_PI_SESSION_DIR` (per-session `pi`
history), `RUN_PI_RESUME` (`0`|`1`). All paths are host paths. The bridge
token is delivered through `bridge.json` in the read-only dir, not env.

`bridge.json` stores `socket` relative to its own directory (`../rw/run-pi.sock`);
the extension resolves it against the `bridge.json` it loaded (also one chosen
by `RUN_PI_BRIDGE`), so a container needs no env. Assumption: the container
keeps `ro` and `rw` as siblings with the same relative layout, wherever they
are mounted. `RUN_PI_SOCKET` stays a higher-priority override and absolute
`socket` values keep working. The host-side `MAX_SOCKET_PATH` check still
validates the absolute path.

### Session start and cancel contract

When run-pi starts a session (from a piped bundle or rule-only), it calls
`run --start --confirm --json-out PATH`, so the operator can continue or
cancel at the START SESSION card. On cancel `run` exits 130 and PATH holds
`{"ok": false, "error": {"code": "cancelled", ...}, "session": "<name>"}`;
the session directory keeps a `cancelled` marker. run-pi then stops before
creating any state directory, window or agent process, prints
`run-pi: session start cancelled` to stderr and exits 130 (no `error:`
prefix). It never deletes the cancelled session. Other start failures keep
exit code 1. Binding with `-s SESSION` and `--dry-run` never start a
session and never pass `--confirm`.
`--start-only` runs this same start step without opening tmux and reports
the result as one JSON line (`docs/adr/0004-start-only.md`).

### Read-only and read-write dirs

- `RO` (`0700` dir, files `0400`): `system.md` and `user.md` (from
  `run --show --system|--user --transport api_tool`), the run tool extension,
  `ext/` copies of configured extensions, `bridge.json` (socket, session,
  token). `RW` (`0700`): only the `0600` socket.
- `system.md` already carries the tool-call rule through
  `--transport api_tool`, so the prototype `tool-note.md` is dropped.

### Config

`~/.config/run-pi/config` (INI, stdlib `configparser`):

    [default]
    model = ...
    thinking = ...
    extensions = /path/pi-agent-budget.js, ...
    auto_start = off | clean
    auto_allow = git-history, ...
    auto_end_bytes = 0
    auto_reopen = on | off
    large_output_bytes = 100000
    tool_result_max_bytes = 524288
    prefix = C-b           ; tmux prefix of the private run-pi server
    hold_key = p           ; prefix-table keys; tmux key name, none = off
    help_key = h
    menu_key = m
    interrupt_key = i
    hold_chord = none      ; optional root-table chords (no prefix)
    help_chord = none
    menu_chord = none
    interrupt_chord = none

### Approval levels

The broker exports the effective values to every `run` call as
`RUN_BLOCK_AUTO_CONFIRM_START`, `RUN_BLOCK_AUTO_CONFIRM_ALLOW`,
`RUN_BLOCK_AUTO_CONFIRM_END_BYTES`, `RUN_BLOCK_AUTO_CONFIRM_REOPEN`,
`RUN_BLOCK_LARGE_OUTPUT_BYTES` (env wins over `run` config files; the user `run` config is never edited).

- START STEP without findings: `auto_start=clean` skips Enter.
- START STEP with findings: needs an explicit `y` unless every finding is in
  `auto_allow`. Never auto-confirmed: findings outside `auto_allow`,
  `unicode-spoof`, step conflicts, syntax errors. `--fix` uses the same card
  and settings; `max_fix_attempts` stays a `run` setting.
- END STEP: auto-confirmed up to `min(auto_end_bytes, large_output_bytes)`
  bytes; above `large_output_bytes` an explicit `y` stays.
- Bytes, not tokens: `run` does not count tokens. Spend budgeting is
  `pi-agent-budget`'s job.
- `tool_result_max_bytes` caps the text returned to the model. It is
  independent from the approval budget.
- Reopening a completed or archived session (a bound `-s` session, or the
  human continuing the chat after a `[S] DONE`): `--propose` fails with
  `session_completed`, so the broker calls `run --reopen S --json-out PATH`
  on the inherited TTY (window `1:run` selected, hold honored) and retries
  the proposal once. It reopens at most once per completed state; an
  active session never reaches it. `-y` is not used, because it would also
  skip START STEP; `auto_reopen` (default `on`) is exported unchanged as
  `RUN_BLOCK_AUTO_CONFIRM_REOPEN=on|off`, the values `run` documents (it
  ignores `1`/`0`); `on` skips only the question. A declined reopen returns
  `outcome: not-run` and proposes no step. Session state stays owned by
  `run-block`.
- Not applicable: step conflicts (the broker allocates steps through
  `--propose`).

### Step flow (per `run` tool call)

1. Validate the request (below).
2. `run --propose --json [--fix-target REF] --reasoning-file ...` writes the
   candidate step and returns `proposed_sha256` and findings.
3. `tmux select-window` to `1:run`; run
   `run --expect-sha256 H --json-out PATH <session>/<step>` (or the `--fix`
   form) on the TTY, so `START STEP`, `END STEP`, `e(dit)`, `i(nfo)`, and
   scrollback behave as in plain `run`.
4. Read PATH, return `output` (capped) and `prompt` (see below), select `0:agent`.
5. If `run` died without PATH, call `run --reject` and return `NOT RUN`.
6. A model reply ending in `[S] DONE` goes through `agent_end` to the broker,
   which calls `run --done --json --no-archive -m NOTE --report-file F`.
   On exit run-pi packs a completed session with `run --clean S`.

### Log replay on binding

When the run window starts, after the broker binds its socket and before it
waits for the first request, it prints the log of the finished steps of the
session as plain text, so a session bound again with `-s` keeps its history
visible. A session started from a bundle has no finished steps and prints
nothing extra.

- Data source: only the existing `run` interface through `RunCli`:
  `run --show SESSION --json` for the step list, then
  `run --show <ref> --script` and `run --show <ref> --out` for each step.
  run-pi never reads `run-block` session files directly.
- Order: steps sort by number, each fix slot right after its base step
  (`3`, `3_1`, `3_2`, `4`); names of another form sort last.
- Skipped: entries without a step name and steps whose `outcome` is
  `proposed` (written by `--propose`, not run yet); a pending last step is
  re-issued instead (below).
- Per step: the script in the script preview format (Python for a step with
  `fix_target`), the captured output verbatim (nothing when empty), and a
  line `[<ref>] <status>` (the `outcome` when there is no `status`).
- Tolerance: a missing script or output prints
  `[<ref>] script|output not available: <reason>` and the replay goes on; a
  failed step listing prints one warning to stderr and the broker starts
  normally. The replay never blocks the session.

### Pending step re-issue on binding

A session stopped on a step card keeps its last step `proposed` in
`run-block`, while the pi process that made the tool call is gone.

- pi behavior, checked in the source of pi 1.11.0 (`pi-ai`
  `transform-messages.js`): `pi --continue` loads the tool call without a
  result and never runs it again; when it builds the next model request it
  inserts a synthetic `toolResult` `No result provided` with `isError`. The
  re-issued step therefore cannot answer that tool call.
- Trigger: on `session_start` the extension sends the `resume` socket action
  (only `action` and `token`, no settings) without awaiting it, so pi
  finishes starting. The broker accepts requests only after the log replay
  and handles `resume` once per launch.
- Selection: from `run --show SESSION --json`, the last step in step order is
  re-issued only when its `outcome` is `proposed`; an older proposed step
  followed by finished ones is left alone. The list carries
  `proposed_sha256` and `fix_target`, and `run --show <ref> --script` gives
  the script, so run-pi never reads `meta.json`.
- Path: steps 3-5 of the step flow under the step's own number and hash (the
  `--fix` form for a fix slot), so the same START STEP card asks the
  operator to confirm or reject it.
- Delivery: the reply carries `step`, `outcome`, `output`, and `prompt`; the
  extension sends them as one follow-up user message (`deliverAs:
  followUp`), which starts a turn when pi is idle. With nothing pending the
  reply has an empty `step` and nothing is sent.
- Rejected: re-issuing from the run pane before the broker serves (the
  broker has no channel to push a result to the extension; the `resume`
  request is that channel); answering the original tool call (pi has
  already closed it with the synthetic result).

### Hand-off label (run-block dependency)

END STEP and START SESSION cards say `Copy to clipboard?`, hard-coded in
`run-block` (`src/ui.py`, `_clipboard_prompt_line()`), and Enter really copies
to the clipboard. `clipboard=never` would remove the END STEP card. run-block
gets a `handoff=tool` setting (`RUN_BLOCK_HANDOFF`): a model-oriented label,
no clipboard use. The broker sets it for every `run` call.
Starting a session with a card and a machine-readable result needs
`run --start --json-out PATH` (today `--start` shows the card without data and
`--start --json` returns data without the card). Both are run-block tasks.

### Reasoning and prompt

- Reasoning (display only): the extension takes the `text` blocks that precede
  the matching `toolCall` in the current assistant message (via
  `ctx.sessionManager`; `thinking` blocks are never used) and sends them to
  the broker as `reasoning`. The broker strips control and ANSI sequences,
  caps the size, and passes it to `run --propose --reasoning-file`, so it
  shows in the `START STEP` reasoning field and in `plan.md`. It is never
  returned to the model.
- Prompt: text the human writes with `p(rompt)` (`<step>/prompt.md`) must reach
  the model as a user message, not inside the tool result. `run` reports
  `output` (without the prompt) and `prompt` (or null) next to the unchanged
  `tool_result`. The broker returns both; the extension returns `output` as
  the tool result and calls `pi.sendUserMessage(prompt, {deliverAs: "steer"})`,
  which `pi` delivers after the tool results of the turn and before the next
  model request. A skipped step (`NOT RUN`) with a prompt works the same way.

### Hold and keys

- Hold: `run` gets `RUN_BLOCK_AUTO_CONFIRM_HOLD_FILE=<host path>`. While that
  file exists at decision time, every `auto_confirm_*` decision (start, allow,
  end, reopen) is ignored and the normal cards with `p(rompt)` are shown. It
  is checked at each decision, so pressing the key while a step runs still
  affects `END STEP`.
- `hold_key` (default `p`, pressed after `prefix`, default `C-b`): a tmux
  binding that runs `ctl hold` (it creates the file and prints `HOLD`) and
  selects `1:run`; pressed again before the pause happens it cancels the
  request (`HOLD canceled`). One-shot: the broker removes the file when that
  `run` call exits. `help_key` (default
  `h`) opens the help popup; `menu_key` (default `m`): `tmux display-menu` with
  `Hold next step`, `Hold all steps` (sticky on/off), and `Help`. The optional
  `*_chord` keys bind the same actions without the prefix; no function keys
  are bound by default. The prefix is set only on the private server.
- Discoverability: the tmux status line always shows the key hints and the
  effective settings (`C-b: p pause | h help | m menu | start=clean end=20000`,
  plus `HOLD`; highlighted while the prefix is pressed); the settings part is
  printed by `run-pi ctl status` on every refresh from the launch values plus
  the per-session overrides in the hold dir, so menu changes show at once
  without a second copy in a tmux option; `1:run` prints the same hint at
  start; `Help` opens a popup
  (`run-pi ctl help`); `--help` and the README list the keys.
- Label: `label` (default `run-pi`, `--label`) replaces only the displayed
  name: the status line left part `<label>-<session>`, the menu title, the
  quit prompt and the agent window exit message. The tmux session and server
  name `run-pi-<session>`, its sockets and `ctl -s` binding never change, and
  stderr messages, `--help` and the extension tool messages keep `run-pi` as
  program identity. tmux expands formats in menu titles and commands,
  `run-shell` commands, prompts and `status-left` (the last two also through
  strftime), so the label is escaped once per expansion (`#` doubled, plus `%`
  doubled where strftime applies) instead of being restricted. It reaches
  `ctl menu` as a flag, like the key settings; invalid values (empty, control
  characters, line breaks, longer than the stated limit) fail at launch.
- Caller help: `help_file` (`--help-file`, default none) is appended after
  the built-in help, never replacing it, so the key list always matches the
  bindings. It is a host setting like the others and reaches `ctl help` and
  `ctl menu` as an absolute path flag with the key settings; the file is read
  when the help opens (wrappers may rewrite it). The launch reads it once and
  fails on a missing, unreadable, non-UTF-8 or oversized file; later failures
  show a one-line notice. Control characters are replaced before display so
  the file cannot drive the terminal.
- Interrupt: `interrupt_key` (default `i`) asks to confirm, then
  `run-pi ctl interrupt` sends SIGINT to the `run` child of the running step
  (recorded as `step-pid` in the hold dir); the broker no longer stops on
  SIGINT. Design: `docs/adr/0002-step-interrupt.md`.
- `run-pi ctl hold|sticky|help` is the same executable, invoked by tmux on the
  host. It only writes state files in a host-only dir (not mounted into the
  container); the broker reads them before each `run` call.
- The container can never change approval settings: the socket protocol has
  no settings action (neither loosening nor tightening).

- Attention without focus switching: the broker writes a display state
  (`running`, `confirm`, `reply`) to the window option `@runpi_state`; tab and
  status formats read it, `goto` selects the waiting window (confirm first),
  and `focus = auto` switches the window or pane automatically to the
  active side (run while a card waits or a step runs, the agent otherwise;
  layout rules in `docs/adr/0003-card-phase.md`)
  (selecting it and leaving copy mode, so its newest output shows),
  `focus = manual` never does. The default is `auto` in both layouts, so a
  card waiting for input takes the keyboard in `split` as in `tabs`; one
  default keeps the value always set. The value is a live host-side session
  option like the auto-confirm switches: the menu and `ctl set focus` write it
  to the host state directory and the broker reads it before every switch, so
  the socket protocol still carries no settings. The extension reports
  only the fixed display states `working`, `reply` and `idle` through the
  `state` socket action (token-authenticated, strict key list); it carries no
  settings. The
  run tab follows the card phase that `run` reports
  (`docs/adr/0003-card-phase.md`), so auto-confirmed cards show no `confirm`.
- Wait clock: the broker writes the epoch time of the last model answer to
  `wait-since` in the host state directory when a step request arrives
  (restarting it) or the agent reports `reply` (kept if already running), and
  removes it just before the step result is sent back (so a caller holding
  the result never sees a stale clock), at `working` or `idle`, and at bind.
  `ctl status` prints the elapsed time (`m:ss`, `h:mm:ss` from one hour) on
  every status refresh, so the socket protocol and the config gain nothing; a tmux
  option would need the broker to rewrite it every second, and tmux formats
  have no current time to subtract from.
- Focus lock: the lock key, the menu entry `lock` and `ctl set lock` set the
  session option `@runpi_lock` and a marker in the host state directory (an
  `opt-` file, cleared at launch like the other session switches). While the file
  exists the broker neither switches nor scrolls; `focus` keeps only `manual`
  and `auto`, so the lock is a separate host-side switch and the socket
  protocol still carries no settings. The lock follows the active
  window (`tabs`) or pane (`split`): the icon is drawn only where the tab or
  pane title formats find the window or pane in front (the current-window
  tab format for window tabs, the pane that is active outside the holding window
  for pane tabs and titles), so a switch by hand moves it without any hook or
  per-window state and no mark is left behind. An earlier design bound the
  option to the window or pane active when the lock was set; the flag then
  stayed on the old tab. Tab and pane title formats read their icons from one
  shared format (`icons_format`). The lock icon is a squared key (U+26BF):
  in a live tmux 3.4 the cursor advanced one cell for it (as for U+2691 and
  U+26B7), but two for the padlock emoji (U+1F512), which would shift the tab
  labels. Rendering in the operator terminal font is not covered by that
  check; the icon is defined once, as `LOCK_GLYPH`.
- Key hint highlight: the status line draws the words `lock`, `zoom`,
  `shell`, `help`, `menu` and `pause` in bold dark text on cyan (padded by
  one space) while their state holds, read by tmux conditions on every
  redraw (at most `status-interval` 1 later): the session options
  `@runpi_lock`, `@runpi_pause`, `@runpi_help` and `@runpi_menu`,
  `window_zoomed_flag`, and the open shell (the shell window is current in
  `tabs`; in `split` a pane named `shell` is in the agent window, not
  held). `ctl hold` writes the request marker `pause-request` in
  the host state directory and sets `@runpi_pause`; pressed again while the
  marker exists it cancels the request, removing the hold file only when the
  request created it, so sticky or a served hold stays. When an earlier
  card waits (the pause happened) the broker marks the request `served`, so
  the hint stays and `ctl hold` keeps it; it removes the marker and the
  option when the end card waits, when the `run` call ends, and at bind.
  `ctl hold` and the served swap run under an exclusive `flock` on the hold
  directory, so a cancel and the swap never interleave: a canceled marker is
  never recreated, and the swap (`os.replace` of a temporary file) never
  exposes a truncated marker.
  The help key and the menu entry run the chain
  `set-option @runpi_help 1 ; display-popup -E ... ; set-option -u
  @runpi_help`, whose tail tmux runs only after the popup closes; `ctl menu`
  sets `@runpi_menu` around its `display-menu` call, which returns once the
  menu closes, so a switch that reopens the menu sets it again. Both writes
  are display only (a failure is ignored). The socket protocol carries none
  of it. A `#()` status command cannot style the key hint, so the state
  needs a tmux option; the plain launch hint (`hint_line`) carries no
  highlight.

### Window layout

`layout = tabs` keeps two windows. `layout = split` (or the default `auto` on
a terminal at least `split_min_cols` wide at launch, checked once) splits the
run pane off the agent window with `split-window -h -d -l <100-ratio>%`.
Focus, hold, goto, state labels and bells then target tmux pane ids (`%N`),
which follow the pane content, instead of window names. The ids exist only
at launch: `new-session` and `split-window` print them (`-P -F '#{pane_id}'`).
The launcher writes the handoff after `new-session` (and the shell window),
so it carries the agent (and shell) pane id; the broker reads its own (run)
pane id from `TMUX_PANE`. Key bindings and the menu are created after all
panes exist and pass the ids to `ctl` as `--panes AGENT,RUN[,SHELL]`.
In both layouts the options and bindings after the panes exist go to tmux as
one `;`-joined invocation (`Tmux.batch`), which stops at the first failing
command; `attach-session` stays a separate call on the terminal.
`@runpi_state` becomes a pane option, and the
pane option `@runpi_name` names the pane in the border title (programs in
the pane cannot overwrite it, unlike the pane title). The border format picks
the title style by `#{?pane_active,...}` (the active and inactive tab styles)
while both border lines share one color, so focus shows in the title rather
than in an easy-to-miss line color. `--dry-run` prints placeholder ids.

In `split` the window list draws one tab per named pane
(`#{W:#{P:...}}`) instead of the single window tab, so both layouts show
the same `agent` and `run` tabs, without window indexes. Both layouts share
three tab states built from two styles and a one-cell mark on collapsed
tabs only (`▁`, like a minimized window, one cell in a live tmux, so the
bar stays aligned; an expanded-tab mark was dropped as visual noise), with
a thin `│` separator between neighboring tabs (the window separator in
`tabs`, part of every pane tab after the first in `split`, where one
window entry draws all tabs): active (the current window, or the active
pane of the agent window, styled like the active pane title), expanded
inactive, and collapsed. The last two share the inactive style, like minimized
windows that differ only by their mark, so the tab bar always agrees with the
pane titles; a separate dimmed collapsed style was dropped as hard to read.
Tree-style disclosure triangles (`▾`/`▸`) were rejected too: nothing unfolds
below a tab, so in a tab bar they read as directions.
Each tab is a user range (`#[range=user|NAME]`, tmux 3.2+); a root
`MouseDown1Status` binding matches `mouse_status_range` and runs the same
expand operation as focus, hold, goto and the broker; clicks outside a tab
keep the default `select-window`. Every tab has a fixed place (agent left,
run right): it is expanded while shown and collapsed while the window is
zoomed on the other pane. Expanding is `select-pane -Z`, so a collapsed tab
takes the zoomed view and the holder collapses, while an expanded tab only
gets the focus. Free placement of any tab on any pane is out of scope.

With `shell = on` (the default; `off` drops it) the shell is a third named
pane. Collapsed panes wait in a hidden holding window (`collapsed`, created
before the run pane so the handoff also carries the shell pane id). The tab
bar loops over the panes of every window in the fixed order agent, run, shell
and is drawn only in the list entry of the agent window; the shell tab is
drawn only while the shell pane is not held, so a hidden shell has no tab and
there is no collapsed shell tab. The shell key opens the shell by swapping it
with run into the right place (`swap-pane -d`) and selecting it; agent and run
then share the left place and swap with each other; hiding swaps back to agent
left and run right, so the shell process survives. A shell tab click only
gives the open shell the focus (`select-pane -Z`) and never hides it; only the
shell key does. Each operation is a
tmux-side `if-shell -F -t <pane>` test on the window of a pane, so clicks need
no host process. goto uses the same expand commands; broker focus does too
except with the shell open, where it only swaps agent and run in the left
place so the shell keeps the keyboard, and switches nothing while the window
is zoomed on the shell (`docs/adr/0003-card-phase.md`). Both
then leave copy mode in the target (`send-keys -X cancel` when `pane_mode`
is `copy-mode`), so its last line is visible.
Rejected: tracking the placement in a tmux option (drifts when the operator
moves panes by hand) and a `ctl` round trip per click (a host process per
click).

In `tabs` the shell window draws its tab only while it is the current window
(the inactive tab format is empty for the window named `shell`), so the shell
key selects it and, from the shell window, returns to the last window. Every
window tab draws its own style and, unless it is the first entry
(`window_start_flag`), the separator in front of it; the window styles stay
`default` and tmux adds no window separator, so the empty shell entry leaves
no stray separator after the last visible tab. Rejected: an always visible
collapsed shell tab (the bar shows the shell only while it is in use).

### Security invariants

Socket `0600` in a `0700` dir; peer UID check (`SO_PEERCRED` on Linux,
`LOCAL_PEERCRED` `struct xucred` on macOS; any other platform fails at `bind`,
a failed lookup rejects only that connection) plus per-launch token via
`hmac.compare_digest`; strict `ALLOWED_KEYS` per action (reject
`sandbox`, `workdir`, `approve_cmd`, `config`, cross-session `fix_target`);
one session per broker; extension uses `sock.setTimeout(0)` (human review may
take minutes); errors returned with `isError` carry a short message, never a
stack trace.

### Extensions

Configured `extensions` are copied into `RO/ext/` (`0400`) and passed as
`--no-extensions -e ...` for local `pi`, or listed in `RUN_PI_EXTENSIONS` for
wrappers (e.g. `pi-agent-budget`).

### Layout and build

`src/` modules: `cli`, `config`, `runcli` (all `run`
invocations, one canonical place), `protocol` (request validation), `broker`,
`tmuxctl` (windows, keys, status line), `ctl` (`run-pi ctl`), `replay` (log replay on binding), `launcher` (dirs, env contract, extensions), `ext/run_tool.js`.
`build.py` concatenates them into one executable `run-pi` with `VERSION`
injected and the JS embedded as a string; `.gitattributes` marks the built
file `-diff`. Standard-library Python only (3.9+).

## Prior art

Checked the examples shipped with the installed `pi` (1.11.0) that load via
`--no-extensions -e`:

- `permission-gate.ts`: regex list (`rm -rf`, `sudo`, `chmod 777`) on the
  built-in `bash` tool, `ui.select` Yes/No, blocks without UI.
- `confirm-destructive.ts`: confirms session clear/switch only.
- `plan-mode/`: read-only allowlist and plan tracking, no approval ledger.
- `preset.ts`: named presets for model, thinking, tools, prompt (pi-level;
  run-pi has none, see CLI).

None offers risk categories with per-category allowance, a persisted step
ledger, `e(dit)` before run, `i(nfo)`, sandbox modes, or `--fix` repair.
`run-block` is therefore kept. Not surveyed: third-party `pi` packages (needs
network access); revisit if a candidate appears.

## Rejected alternatives

- Appending `pi` flags to the `--` command: breaks with container paths.
- Env overrides for every setting: collide with the `RUN_PI_*` host contract.
- Presets in run-pi: role names belong to callers, not to the bridge.
- Settings actions in the container socket: a compromised container could
  weaken approvals.
- Rendering cards in run-pi: duplicates `run-block` and loses scrollback.
- Re-rendered `START STEP` / `END STEP` cards in the log replay: run-pi must
  not render cards, and the existing `run --show` calls return only the raw
  script and output of a finished step, so re-rendering its cards would need
  a new `run-block` feature.
  The plain-text log covers the history; full cards belong to the `run-block`
  backlog.
- `clipboard=never` to avoid clipboard use: removes the END STEP card.

## Consequences

- run-pi depends on `run-block` >= the release that adds `handoff=tool`,
  `--start --json-out`, `auto_confirm_reopen`, `auto_confirm_hold_file`, and
  the `output` / `prompt` result fields; until then labels say `Copy to clipboard?`.
- The interrupt key needs `run-block` 0.79.0 or newer, which stops the running
  step on SIGINT (`docs/adr/0002-step-interrupt.md`).
- The wrapper must translate host paths from the env contract for its container.
