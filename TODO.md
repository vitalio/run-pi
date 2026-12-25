### 🔎 [REVIEW] F22: Cut the first release: verify release readiness on a green main

> - **Note:** Readiness verified: CI green on latest main commit, build --check and 166 tests pass, release job files run-pi and install.sh exist and match README install instructions (raw main URL), VERSION 0.1.0. Release tag to be cut on review pass.

- Bump: `MINOR`
- Affected files/symbols: `VERSION`, `run-pi` (built executable), `.github/workflows/ci.yml`, `README.md`, `install.sh`.
- Problem: the project has 19 commits, a `ci.yml` with a tag-gated `release` job and a `VERSION` file, but no release tag has ever been created, so the release job never ran and `install.sh` has nothing to download.
- Change: confirm release readiness so the review of this task produces the first annotated release tag: CI on `main` is green, `VERSION` matches the intended build, `python3 build.py --check` passes, and the `README.md` install instructions match what a tagged release publishes (artifacts listed in the `release` job).
- Acceptance criteria:
  - CI on `main` is green on the latest commit.
  - `python3 build.py --check` and `python3 -m unittest discover -s tests` pass.
  - The files attached by the `release` job exist in the repository and are named as in the install instructions.
