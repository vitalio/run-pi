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
  directory, `SO_PEERCRED` UID + per-launch token authentication
  (`hmac.compare_digest`), strict `ALLOWED_KEYS` per action, and single-session
  binding.
- Approval settings change only from the host (flags, config, tmux keys via
  `run-pi ctl`); the container socket protocol must never carry a settings
  action.
- No presets or role names (plan/work/review) in `run-pi`; callers choose
  settings through flags or `RUN_PI_CONFIG`.

## Self-Management Invariants

- `REPO` (owner/name) is the single source for the `# run-pi-repo:` marker
  in the built executable; `build.py` injects it. `--update`, `--uninstall`
  and `install.sh` act only on files carrying that marker.
- README tables are checked against `--help` by tests: change help rows and
  README together.
- Run `python3 build.py`, `python3 build.py --check`, and
  `sh install.sh --yes >/dev/null` after changing `src/`, `VERSION`, `REPO`,
  or `install.sh`.

## Tool-Agnostic Content

- The repository, docs, tests, task text, and commit messages stay
  tool-agnostic: never name internal tools, hosts, home-directory paths, or the
  owning company. Use neutral words (wrapper, container runtime, host checkout).
- Verification includes a case-insensitive scan of tracked files against a
  local denylist kept outside the repository (for example under
  `$XDG_CONFIG_HOME/run-pi/denylist`): `git grep -i -f <denylist>` must print
  nothing. Never commit the denylist.
