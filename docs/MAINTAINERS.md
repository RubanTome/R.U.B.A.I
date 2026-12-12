# Maintainer Guide

This document lists the one-time GitHub settings, then the normal lifecycle of a change and of a release. It is meant for the repository owner and future maintainers.

## 1. One-time GitHub settings

### General (Settings → General)

- **Features**: enable *Issues*. *Discussions* is optional, useful for community questions.
- **Pull Requests**:
  - ✅ *Allow squash merging*, with *Default commit message* = **Pull request title**
  - ❌ uncheck *Allow merge commits* and *Allow rebase merging* (linear history, one clean commit per PR)
  - ✅ *Always suggest updating pull request branches*
  - ✅ *Automatically delete head branches* (merged branches are deleted automatically)

### Protect the main branch (Settings → Rules → Rulesets → New branch ruleset)

- **Ruleset name**: `main`, **Enforcement status**: *Active*
- **Bypass list**: add **Repository admin** (you), so you can merge the release PR if needed
- **Target branches**: *Include default branch*
- Enable:
  - ✅ *Restrict deletions*
  - ✅ *Block force pushes*
  - ✅ *Require linear history*
  - ✅ *Require a pull request before merging*
    - *Required approvals*: `0` while you are the only maintainer (raise to `1` when other maintainers join)
    - ✅ *Dismiss stale pull request approvals when new commits are pushed*
    - ✅ *Require conversation resolution before merging*
  - ✅ *Require status checks to pass*, then add (they show up after CI has run once):
    - `Lint (ruff)`
    - `Tests (Python 3.11)`, `Tests (Python 3.12)`, `Tests (Python 3.13)`
    - `Build Docker`
    - `Conventional Commits`

### Actions (Settings → Actions → General)

- **Workflow permissions**: *Read repository contents and packages permissions* is enough (each workflow declares its own permissions)
- ✅ **Allow GitHub Actions to create and approve pull requests**: **required** for release-please to open the release PR
- **Fork pull request workflows**: keep *Require approval for first-time contributors* (protects against malicious PRs)

### Security (Settings → Security / Code security)

- ✅ *Private vulnerability reporting* (used by SECURITY.md)
- ✅ *Dependency graph*, *Dependabot alerts*, *Dependabot security updates*
- ✅ *Secret scanning* and *Push protection* (blocks a push that contains an API key)

### Repository home page

On the main page, click the gear next to **About**: add a description, *topics* (e.g. `assistant`, `jarvis`, `voice-assistant`, `claude`, `python`) and check *Releases*.

### Optional: token for release-please

PRs created with the default `GITHUB_TOKEN` do not trigger CI. The release PR will therefore have no green checks, and you will need your bypass permission to merge it. To avoid that:

1. Create a *fine-grained personal access token* (account Settings → Developer settings) scoped to this repository, with read/write on *Contents* and *Pull requests*.
2. Add it as the `RELEASE_PLEASE_TOKEN` secret (repository Settings → Secrets and variables → Actions).

The workflow picks it up automatically.

## 2. Lifecycle of a change

```
issue  →  feature/... branch  →  conventional commits  →  PR  →  green CI + review  →  Squash and merge into main
```

1. Create one branch per feature from `main`, with a clear name: `git switch -c feature/transcription` (see [branch naming](../CONTRIBUTING.md#branch-naming))
2. One commit per logical change, using Conventional Commits (see [CONTRIBUTING.md](../CONTRIBUTING.md))
3. Open a PR against `main`. The title must follow Conventional Commits (checked automatically)
4. CI runs ruff, pytest and the Docker build
5. Once everything is green and approved: **Squash and merge**

## 3. Lifecycle of a release

You never pick or type the version number by hand.

1. After every merge into `main`, the **Release** workflow opens or updates a PR named `chore: release x.y.z`. It contains the updated CHANGELOG and the next version, computed from the commits:
   - only `fix:` → patch: `0.1.0` → `0.1.1`
   - at least one `feat:` → minor: `0.1.0` → `0.2.0`
   - a breaking change (`feat!:` or `BREAKING CHANGE:`) → major (a minor bump while on `0.x`)
2. Leave that PR open as long as you want to accumulate changes.
3. When you want to publish, **merge the release PR**: the `vX.Y.Z` tag and the GitHub release are created automatically.

### Going to 1.0.0

The project starts at `0.x` (active development). When R.U.B.A.I is stable enough for daily use, force version 1.0.0 with an empty commit on `main` (through a PR):

```bash
git commit --allow-empty -m "chore: release 1.0.0" -m "Release-As: 1.0.0"
```

## 4. Recommended labels

GitHub's default labels are enough (`bug`, `enhancement`, `documentation`, `good first issue`, `help wanted`). Tag simple issues with **good first issue**: GitHub highlights them to new contributors.
