# ADR 0004: Start a session without launching the agent (`--start-only`)

## Context

A wrapper that launches run-pi with a bundle on stdin must write a record
keyed by the session id before the agent takes its first step. run-pi
creates the session internally (`RunCli.start` runs
`run --start --confirm --json-out PATH` with the environment from
`build_env`, called from `launch`) and opens the tmux windows in the same
call, so the id is known only inside run-pi. Wrappers therefore repeat the
internal start call and its environment, which are not a documented
interface: any change to flags, environment, confirm behavior or the result
format silently breaks them or makes them start sessions that differ from
the ones run-pi creates.

## Decision

### Option

- `--start-only` starts a new session exactly as a launch without `-s`
  would, prints one JSON result on stdout and exits without opening tmux.
  The caller then launches `run-pi -s SESSION`.
- It accepts every setting flag and `RUN_PI_CONFIG`, so a caller passes one
  flag set to both calls. The start environment depends on settings
  (`auto_start`, `auto_allow`, `auto_end_bytes`, `auto_reopen`,
  `large_output_bytes`); settings that affect only tmux or pi are validated
  and have no effect on the start.
- It is incompatible with `-s`, `-n/--dry-run`, `-- CMD...`, `--update` and
  `--uninstall`: a usage error, exit 2.
- A bundle on stdin starts a session from the bundle; a terminal on stdin
  starts a rule-only session, as a normal launch does.
- Repeatable `-p/--prompt TEXT` texts reach `run --start` as `--prompt`
  in order, as in a launch without `-s`; run-pi interprets none of them.
  They belong to one start, so they have no config key, and with `-s` they
  are a usage error (exit 2).

### One start path

- The start step (TTY handling, `RunCli.start`, the `build_env`
  environment, the confirm card) moves into one function used by both
  `launch` and `--start-only`; no second implementation of the start exists.
- In `--start-only` the stdout of the `run` child goes to the stderr of
  run-pi, so stdout carries only the JSON result. Diagnostics go to stderr.

### Result

One JSON line on stdout for exits 0, 130 and 1:

- ok, exit 0: `{"schema": 1, "ok": true, "session": "S"}`; `session` is
  always present and non-empty.
- cancel, exit 130:
  `{"schema": 1, "ok": false, "session": "S", "error": {"code": "cancelled", "message": "..."}}`.
- failure, exit 1:
  `{"schema": 1, "ok": false, "session": "S", "error": {"code": "failed", "message": "..."}}`.
- With 130 and 1, `session` is present whenever `run` returned a name.
  run-pi never deletes that session; it may remain on disk (a cancelled one
  keeps its `cancelled` marker, see ADR 0001) and cleanup belongs to the
  caller.
- Exit 2 (usage or configuration error) prints no JSON, only the message on
  stderr: a parse error may happen before `--start-only` is recognized.
- Callers must tolerate a missing or unparsable line with 130 and 1 (for
  example after an interpreter crash) and treat it as a failure.

### Schema

- `schema` is 1. Adding a field does not change it; removing a field or
  changing the meaning of a field or of an `error.code` value raises it.
- Callers must ignore unknown fields; otherwise adding a field would be a
  breaking change. Callers check `schema` and fail on a value they do not
  support.

### Exit codes

The existing codes stay: 0 success, 1 runtime error, 2 usage error, 130
start cancelled. The option introduces no new code.

## Rejected alternatives

- A start hook that runs with the session id before the agent window opens:
  run-pi would execute an arbitrary caller command and need contracts for
  its environment, timeout, output, failure handling and the `-s` case,
  without a gain over two calls.
- Both a mode and a hook: two contracts to maintain; a hook can be designed
  later if a real need appears.
- A subcommand `run-pi start`: a separate parse branch that shares less code
  with `launch`; `config` and `ctl` are different kinds of actions.
- JSON with an `error.code` for exit 2: not reliable before the option is
  parsed, and exit 2 already means the call was built wrongly.

## Consequences

- Wrappers stop repeating the internal `run --start` call; the start
  semantics stay identical to a normal launch by construction.
- The session stays unattended between the two calls; `-s` already binds an
  existing session and takes the per-session lock at launch.
- Without the option, behavior is unchanged.
