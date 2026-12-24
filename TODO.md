### 🔎 [REVIEW] F15: Publish with a history free of internal references

> - **Depends on:** `F14`, `F12`, `F13`, `F5`, `F10`
> - **Note:** History squashed into a single clean initial commit; old history kept as a local bundle outside the repo

Problem: earlier commits contain the references removed from the tree, so pushing the current history to a public remote would expose them. Rewriting or pushing is decided and approved by the user at that time.

Target: a repository history in which no commit message, diff, tag, or author field matches the local denylist described in `AGENTS.md`, for example a fresh history started from the cleaned tree (squash to a single initial commit) or a filtered rewrite; the old history is kept as a local backup outside the repository.

Acceptance criteria:
- `git log --all -p` and `git log --all --format=%B%an%ae` piped through `grep -i -f <denylist>` print nothing.
- `todo --check`, the test suite, and the build parity check pass on the rewritten history.
- Author identity matches the intended public owner.
