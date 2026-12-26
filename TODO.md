### 🔎 [REVIEW] B4: Terminal attach shows nothing: controlling terminal is opened read-only

> - **Note:** open_tty now opens the terminal read-write; pty test checks drawn output

Problem: when a bundle is piped on stdin, `run-pi` opens the controlling terminal by its real device path with `open(path, "rb")` (`open_tty` in `src/launcher.py`) and passes it as stdin of `tmux attach-session`. tmux draws through that same descriptor, so a read-only descriptor makes the attach client print nothing: the session is created, but the terminal stays blank and no agent is visible. Reproduced under a pseudo-terminal: with `rb` the attach writes 0 bytes; with a read-write open (`r+b`, unbuffered) it writes the full tmux screen.

Fix: open the terminal read-write (for example `open(path, "r+b", buffering=0)`), still by the real device path and never `/dev/tty`.

Acceptance criteria:
- `open_tty` returns a descriptor that is both readable and writable.
- A pseudo-terminal test (extend `tests/test_attach_pty.py`) fails with a read-only open: it must observe output on the pty master after the attach starts, not only check the device path.
- `python3 build.py`, `python3 build.py --check` and the full test suite pass.
- Bump: `PATCH`
