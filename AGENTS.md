# run-pi

Standalone tool-bridge connecting a `run-block` session to `pi` over a local
Unix domain socket and two `tmux` windows (`0:agent` <-> `1:run`).

## Architectural Boundaries

- Keep `run-pi` strictly independent of any container runtime, checkout
  layout, VCS, and mount flags; it knows only `pi`, `run`, a `-- <wrapper>`
  command, and the env contract.
- Do not include legacy clipboard mode (`-c`).
- Card rendering (`START BUNDLE` / `START SESSION`, `START STEP`, `END STEP`,
  session closure) belongs to `run-block`, not duplicated inside `run-pi`.
- Do not rely on heuristic "latest session" discovery; bind explicitly via
  `-s <session>` or `run --start --json`.
- Socket security invariants: Unix socket mode `0600` inside a `0700`
  directory, peer UID check plus a per-launch token compared in constant time,
  a strict allow-list of request keys per action, and single-session binding
  (rationale in `docs/adr/0001-architecture.md`).
- Approval settings change only from the host (flags, config, tmux keys via
  `run-pi ctl`); the container socket protocol must never carry a settings
  action.
- No presets or role names (plan/work/review) in `run-pi`; callers choose
  settings through flags or `RUN_PI_CONFIG`.

## Self-Management Invariants

- `REPO` (owner/name) is the single source for the `# run-pi-repo:` marker
  in the built executable, injected at build time. `--update`, `--uninstall`
  and the installer act only on files carrying that marker.
- README tables are checked against `--help` by tests: change help rows and
  README together.
- Run `python3 -m unittest discover -s tests`, `bash -n install.sh`,
  `shellcheck -S warning install.sh`, and `python3 build.py --check` (the
  CI test job checks); after changing `src/`, `VERSION`, `REPO`, or
  `install.sh`, run `python3 build.py` before them and
  `sh install.sh --yes >/dev/null` after them.
