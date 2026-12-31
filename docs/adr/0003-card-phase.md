# ADR 0003: Follow the run card phase for the run tab label and focus

## Context

The broker marks the run window `confirm` before `RunCli.execute` starts
`run` and `running` only after it returns, because it cannot tell when the
operator confirmed a card. The run tab therefore shows `[confirm]` for the
whole time a step executes, auto-confirmed steps flash `[confirm]` (and may
ring `bell_confirm`), and `focus = auto` switches to the run window even when
no card waits. Parsing the terminal output of `run` is rejected: card
rendering belongs to `run-block` (`AGENTS.md`).

`run-block` reports the phase itself on an inherited descriptor named by
`RUN_BLOCK_PHASE_FD=N` (run-block task F195; `run --help` documents it). One
NDJSON line per transition:
`{"schema": 1, "event": "phase", "phase": ..., "card": ..., "ref": ...}`.

- Phases: `waiting` (with `card`: `start`, `end`, `reopen`, `session`),
  `running`, and an explicit `done`; EOF without `done` counts as completion.
- `card` is present only with `waiting`. `ref` is the step ref for step runs
  (also at the reopen card of a step run) and the session name for
  `run --reopen SESSION` and `run --start --confirm`.
- Modal confirmations, the prompt editor and the info view over a card stay
  inside the current `waiting`. Auto-confirmed cards emit no `waiting`.
- Ctrl+C or SIGINT during execution moves to `waiting` with `card: end`;
  cancellation at a card emits `done`.
- A broken or closed descriptor never affects the step; the step child and
  hooks never inherit it. An older `run` writes nothing.

## Decision

### Channel in run-pi

- `RunCli` stays the only place that invokes `run`: for a step run (also
  `--fix` and the re-issue of a pending step) and for `--reopen` it creates a
  pipe, passes the write end through `pass_fds` and `RUN_BLOCK_PHASE_FD`,
  closes its own copy of the write end, and reads lines while it waits for
  the child. Each valid event goes to an `on_phase(phase, card)` callback;
  the broker maps phases to display state and never sees raw lines.
- An event whose `ref` does not match the call, an unknown `phase` or
  `schema`, or a line that is not valid JSON is ignored; an invalid line
  stops reading for the rest of the call (the pipe is still drained so `run`
  never blocks).
- No version check: support is detected only by events arriving.
- START SESSION (launcher, before the broker exists) is out of scope.

### Display state, bell, goto

| Event | Run tab | `bell_confirm` | goto |
|---|---|---|---|
| before the first event | `running` | no | not selected |
| `waiting` (any card) | `confirm` | rings on each entry | selects run |
| `running` | `running` | no | not selected |
| `done` / EOF | unchanged until the call returns, then cleared as today | - | - |

A step with manual START and END rings twice, once per card. goto and
`ATTENTION_ORDER` need no change.

### Focus

The operator sees the side that is active now: run while a card waits or a
step runs, the agent otherwise. With `focus = auto` and the lock off:

- Agent and run share one place (`tabs`, a zoomed `split` window, `split`
  with the shell open): run comes to the front on `waiting` and on
  `running`, auto-confirmed steps (`running` without `waiting`) included;
  when the `run` call returns the agent comes to the front without waiting
  for `reply`. An agent already in front is left alone (no copy-mode exit).
- Both panes shown (`split`, shell hidden, not zoomed): `waiting` selects
  run; `running` after a `waiting` that selected run selects the agent again,
  because the confirmed card needs no action and the step output stays on
  screen; an auto-confirmed step and the call return move nothing.
- Shell in full view (`tabs` with the shell window current, a window zoomed
  on the shell pane): nothing switches, a waiting card included; the
  status-line `confirm` card signals it.
- Shell open, not zoomed: no switch takes the keyboard from the shell; every
  switch only swaps run and agent in the left place (`swap-pane -d` keeps
  the active position).
- Hiding the shell (shell key, menu) gives the focus to the side in front
  without it: run while its `@runpi_state` is `confirm` or `running`, else
  the agent. The key is a tmux binding, so the focus mode is mirrored in the
  session option `@runpi_manual` (set at launch and by `ctl set focus`)
  next to `@runpi_lock`; with either set, hiding only swaps the panes back.

The broker only maps phases to three calls: `select_window` (`waiting`, and
`reply`), `step_focus(fronted)` (`running`) and `end_focus` (call return,
only when an event arrived). tmux checks the view when each command runs
(`Tmux.auto_command`, `Tmux.step_command`, `Tmux.end_command`), so the view
the operator has at that moment decides. A call without any event (the
grace-period fallback) never moves the focus. goto is unchanged; the focus
lock and `focus = manual` disable every switch.

### Fallback

If no event arrives within a grace period after `run` starts (a single
constant in the broker, 1.5 s; no setting), the broker assumes a `run`
without the channel: `confirm` and bell, but no focus change. The start-up
of `run` alone (`run -V`, run 0.82.0) measured 300-380 ms on an idle host
and up to 0.85 s at a load average of 5, so the grace period keeps a margin
over it; a start-up that still exceeds it makes an auto-confirmed step
report `running` only after the fallback. Events that arrive later still
update the label.

## Rejected alternatives

- Parsing the terminal output of `run`: fragile, duplicates card knowledge.
- A state file polled by the broker: polling misses short phases and leaves
  stale state after a crash.
- A hook command per transition: one process per transition, quoting and
  hook restrictions in `run-block`.
- Detecting support by a version number or the `--help` text: a release
  version must not be hardcoded ahead of release, and parsing help text is
  as fragile as parsing output; the absence of events is enough.
- Keeping the focus on the run pane during `running` while the agent pane
  shows beside it: the operator watches `run` although nothing needs an
  action.
- Returning the focus to the agent at the confirmation in every layout: where
  agent and run share one place, the agent hides the step output for the
  whole step.
- Keeping run in front after the call returns until `reply` (the earlier
  rule): where agent and run share one place the operator watches a finished
  step while the model works.
- Reading the layout in the broker before the return (a tmux query): one more
  process per step and a gap between the query and the switch, while the
  tmux condition is evaluated as the command runs.
- A config key for the return: auto-focus never hides a running step, so no
  layout needs it.
- Returning focus to the agent when the call returns with both panes shown:
  the step output and the agent are already on screen, so the switch only
  takes the focus and leaves copy mode while the operator reads or types.
- Selecting run over an open shell, as goto and tab clicks do: an automatic
  switch would take the keyboard while the operator types in the shell.
- Asking `run-pi ctl` for the focus mode when the shell is hidden: one process
  per key press, while a session option is read by tmux directly.
- A setting for the grace period: one more option without a real use.

## Consequences

- Auto-confirmed steps show no `[confirm]` and ring no bell; they front
  run only where agent and run share one place; the known limit in ADR 0001
  and `README.md` goes away with a `run` that supports `RUN_BLOCK_PHASE_FD`.
- With an older `run` the label and bell appear up to one grace period later
  and a waiting card no longer takes focus; goto still selects it.
- `RunCli.reopen` moves from `subprocess.run` to the same pipe-reading wait
  as `RunCli.execute`.
