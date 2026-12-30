# ADR 0002: Interrupt a running step from a host key

## Context

A step that hangs in the run pane can only be stopped with Ctrl+C in that
pane today. The terminal sends SIGINT to the whole foreground process group
of the pane: the broker (`--serve-pane`), the `run` child started by
`RunCli.execute`, and the step processes. `serve_pane` maps SIGINT (like
SIGHUP and SIGTERM) to `broker.shutdown()`, so the broker stops serving and
the run pane closes, which ends the session for the agent.

The operator needs a key that stops only the step, keeps the run pane, the
broker and the session alive, and returns a result to the model. Approval
settings and controls stay host-side (ADR 0001, Hold and keys): the trigger is
a tmux binding through `run-pi ctl`, and the container socket protocol gets no
new action.

What `run` does on SIGINT during a step (whether the step processes stop,
which outcome is recorded, whether END STEP is shown) is not documented by
`run --help`; it only states that `--json-out` is also written on Ctrl+C.

## Decision

### Signal path

- Before `RunCli.execute` starts `run`, the broker writes `step-pid` in the
  host-only hold dir: the pid of the `run` child and its start time (field 22
  of `/proc/<pid>/stat`), written atomically via a temporary file and rename.
  The broker removes the file when the `run` call returns (also on error).
  `RunCli.execute` therefore starts the child with `subprocess.Popen` and
  reports the pid to the broker before waiting.
- `run-pi ctl -s SESSION interrupt` reads `step-pid`, checks that the process
  exists and its start time matches (guards against pid reuse), and sends
  SIGINT to that pid only. run-pi never signals the step processes or their
  group directly: stopping the step belongs to `run`.
- The broker no longer treats SIGINT as shutdown; it ignores SIGINT in the
  run pane and keeps SIGHUP and SIGTERM as shutdown signals. Ctrl+C typed in
  the run pane then reaches `run` and the step like the key does, instead of
  closing the pane.

### Result for the model

The broker returns `outcome` and `output` from the `--json-out` document
unchanged; it adds no text of its own. Without a document the existing
`NOT RUN` path (`run --reject`) applies.

### States

- No step runs (no `step-pid`): `ctl interrupt` sends nothing, shows
  `no running step` through `display-message`, and exits 0.
- START STEP or the reopen card waits: SIGINT is sent; `run` cancels as with
  Ctrl+C and records `aborted`. The broker passes that document through; the
  `NOT RUN` path applies only when `run` wrote no document.
- END STEP waits: SIGINT is sent; the run-block contract below makes it
  confirm the handoff, so the output is not lost.
- run-pi does not need the card phase (D3) for any of these cases.

### Key, chord and menu

- New action `interrupt` in `BINDINGS` with config keys `interrupt_key`
  (default `i`, free among the prefix keys and the menu shortcuts) and
  `interrupt_chord` (default none); the hint reads `i(nterrupt)`.
- The binding asks `confirm-before` (`Interrupt the running step? (y/n)`),
  like quit, then runs `ctl interrupt`, shows `INTERRUPT` and expands the run
  window or pane like hold, so the operator sees END STEP.
- Menu entry `interrupt` (`Interrupt step - stop the running step`) after
  `goto` in `MENU_ITEMS`, shortcut from `interrupt_key` (fallback `i`), with
  the same confirmation.

### run-block dependency

The key is only useful once `run` stops the step itself. Requested behavior
for the run-block backlog:

- The step runs in its own process group. On the first SIGINT during
  execution `run` sends SIGINT to that group; after a grace period
  (`interrupt_grace_ms` / `RUN_BLOCK_INTERRUPT_GRACE_MS`, default 3000 ms)
  SIGTERM, after the same period SIGKILL. A second SIGINT sends SIGKILL at
  once. SIGCONT follows SIGINT and SIGTERM so a step stopped with Ctrl+Z
  handles them. While the step runs its group owns the terminal, so Ctrl+C
  in the pane reaches the step directly.
- The step is recorded with a distinct outcome `interrupted` (exit code 130),
  not `failed`.
- END STEP is shown with the output captured so far and confirmed as usual;
  `auto_confirm_end_bytes` never auto-confirms an interrupted step.
- `--json-out` and `--json` carry `outcome: "interrupted"` and the captured
  `output`.
- SIGINT at START STEP or the reopen card cancels as Ctrl+C does (outcome
  `aborted`); SIGINT at END STEP confirms the handoff like Enter.
- `--help` documents the SIGINT behavior.
- Check: an interactive step `sleep 300` with `--json-out` stops within the
  grace period after `kill -INT <run pid>`, no `sleep` survives, END STEP
  shows, and the document has `outcome: "interrupted"`; the same with
  `--headless --json` without the card.

This is implemented in run-block 0.79.0, the minimum `run` version for the
key. With an older `run` run-pi still passes through whatever `run` records.

## Rejected alternatives

- ctl signals the step process group itself: run-pi would need run-block
  internals (step pgid), against the boundary in `AGENTS.md`.
- ctl signals the broker (SIGUSR1), which forwards to `run`: still needs a pid
  file, adds a hop and gains nothing.
- A socket action for interrupt: the container must not control the host
  flow; the socket carries no control or settings actions.
- Recording an interrupt as a plain `failed` step: the model and the log
  cannot tell an operator interrupt from a failing script.
- Ending the step without END STEP: the operator loses the chance to inspect
  the output and add a prompt.
- The broker appending its own interrupt note to the result: duplicates what
  run-block reports.
- No confirmation on the key: a stray key could kill a long build.

## Consequences

- Ctrl+C in the run pane no longer closes the pane; closing goes through quit
  (`kill-session`, SIGHUP) or SIGTERM.
- The hold dir gains a transient `step-pid` file, written and removed only by
  the broker; ctl only reads it.
- Full effect needs `run` 0.79.0 or newer; with an older `run` the key still
  delivers SIGINT, but the step may keep running.
- The pid check needs process start times from `/proc/<pid>/stat`. Where they
  cannot be read (macOS) the interrupt key, chord, menu entry and hint word are
  hidden (decided by that capability, not by OS name) and `ctl interrupt`
  exits 2 with an error; Ctrl+C in the run pane stops the step there.
