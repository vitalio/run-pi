### 🔎 [REVIEW] F15: Publish with a history free of internal references

> - **Depends on:** `F14`, `F12`, `F13`, `F5`, `F10`
> - **Note:** Local master removed; both --all scans empty; old history kept in a bundle outside the repo

Problem: earlier commits contain the references removed from the tree, so pushing the current history to a public remote would expose them. Rewriting or pushing is decided and approved by the user at that time.

Target: a repository history in which no commit message, diff, tag, or author field matches the local denylist described in `AGENTS.md`, for example a fresh history started from the cleaned tree (squash to a single initial commit) or a filtered rewrite; the old history is kept as a local backup outside the repository.

Acceptance criteria:
- `git log --all -p` and `git log --all --format=%B%an%ae` piped through `grep -i -f <denylist>` print nothing.
- `todo --check`, the test suite, and the build parity check pass on the rewritten history.
- Author identity matches the intended public owner.

- Review (b2f292e — changes requested):
  - Delivered & verified: `main` and `origin/main` are two commits (`6a9b010`, `b2f292e`); `git log main -p` has 0 denylist matches; author and committer are the intended owner; `git grep -i -f <denylist>` prints nothing.
  - To fix:
    1. Local branch `master` (`17132f4`) still holds the old history. `git log --all -p | grep -i -f <denylist>` prints 50 matches, so the acceptance criterion fails. Remove the branch only after confirming the old-history bundle backup exists outside the repo (deletion needs user approval).
    2. Re-run both `--all` scans (diff and message/author) and confirm they print nothing. Then re-run `todo --check`, the test suite, and `python3 build.py --check`.
