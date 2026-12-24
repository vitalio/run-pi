### 🔎 [REVIEW] F19: Attach to the session terminal when the bundle is piped on stdin

> - **Note:** Attach uses /dev/tty; missing terminal fails before session start

Problem: when the launcher is started with the bundle piped on stdin, it reads stdin to the end and later runs the final terminal-multiplexer attach command with the inherited stdin. That stdin is the exhausted pipe, not a terminal, so the attach fails right after the session card with `open terminal failed: not a terminal` and the agent window never appears. The session was already started, so a stale session is left behind.

Reproduce: `printf 'bundle\n' | run-pi` in a real terminal (any bundle), confirm the START SESSION card, observe the failure.

Expected: the attach command gets the controlling terminal (for example by opening `/dev/tty` for stdin of the attach process, or by passing the original terminal descriptor), regardless of how the bundle arrived. The exit code of the attach is still returned unchanged. When no controlling terminal exists, fail with a clear one-line error before starting the session instead of after it.

Acceptance criteria:
- A unit test shows the attach subprocess is started with a terminal stdin when the bundle came from a pipe, and that the missing-terminal case fails early with a clear error and starts no session.
- Existing tests keep passing; README notes that a controlling terminal is required.
