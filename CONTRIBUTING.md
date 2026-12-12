# Contributing to R.U.B.A.I

Thanks for helping move R.U.B.A.I forward! This guide explains how to propose a change, from fork to merge.

## Table of contents

- [Before you start](#before-you-start)
- [Workflow at a glance](#workflow-at-a-glance)
- [Branch naming](#branch-naming)
- [Commit messages (Conventional Commits)](#commit-messages-conventional-commits)
- [Opening a pull request](#opening-a-pull-request)
- [Versions and releases](#versions-and-releases)
- [Reporting bugs and suggesting ideas](#reporting-bugs-and-suggesting-ideas)

## Before you start

- Read the [Code of Conduct](CODE_OF_CONDUCT.md): it applies to every interaction in the project.
- Everything in the repository (code, comments, docs, commits, issues, PRs) is written in **English**, so anyone can follow along.
- For a significant change (new feature, large refactor), **open an issue first** to discuss it. This avoids building something that won't be merged.
- Never report a security vulnerability in a public issue: see [SECURITY.md](SECURITY.md).
- Never commit API keys, tokens or `.env` files. Use `.env.example` to document the expected variables.

## Workflow at a glance

`main` is always stable: nobody pushes to it directly. Every change goes through a branch and a pull request.

```bash
# 1. Fork the repo on GitHub (external contributors), then clone your fork
git clone https://github.com/<your-username>/R.U.B.A.I.git
cd R.U.B.A.I
git remote add upstream https://github.com/RubanTome/R.U.B.A.I.git

# 2. Start from an up-to-date main and create one branch per feature
git switch main
git pull upstream main
git switch -c feature/transcription

# 3. One commit per logical change
git add <files>
git commit -m "feat(voice): add speech-to-text transcription"

# 4. Push your branch and open a pull request against main
git push -u origin feature/transcription
```

The maintainer reviews the PR. Once CI is green and the PR is approved, it is merged into `main`.

## Branch naming

Format: `<type>/<short-description-in-kebab-case>`. The name must say what the branch does, so anyone can understand it from the branch list alone.

| Prefix      | Use for                                   | Example                     |
|-------------|-------------------------------------------|-----------------------------|
| `feature/`  | A new feature                             | `feature/transcription`     |
| `fix/`      | A bug fix                                 | `fix/microphone-cutoff`     |
| `docs/`     | Documentation only                        | `docs/installation-guide`   |
| `refactor/` | Restructuring without behavior change     | `refactor/webcam-module`    |
| `test/`     | Adding or fixing tests                    | `test/email-parser`         |
| `chore/`    | Tooling, dependencies, CI                 | `chore/repo-tooling`        |

Avoid generic or tool-generated names such as `patch-1`, `dev`, `my-branch` or `claude/...`.

## Commit messages (Conventional Commits)

The project follows [Conventional Commits](https://www.conventionalcommits.org/en/v1.0.0/). This is what lets the **version number be computed automatically** and the [CHANGELOG](CHANGELOG.md) be generated.

```
<type>(<optional scope>): <description in the imperative mood>

[optional body: why the change was made]

[optional footer: BREAKING CHANGE: ..., Closes #12]
```

| Type       | When to use it                           | Effect on version |
|------------|------------------------------------------|-------------------|
| `feat`     | A new feature                            | minor (`0.1.0` → `0.2.0`) |
| `fix`      | A bug fix                                | patch (`0.1.0` → `0.1.1`) |
| `perf`     | A performance improvement                | patch             |
| `docs`     | Documentation                            | none              |
| `style`    | Formatting, no logic change              | none              |
| `refactor` | Code restructuring                       | none              |
| `test`     | Tests                                    | none              |
| `build`    | Build system, dependencies               | none              |
| `ci`       | GitHub Actions workflows                 | none              |
| `chore`    | Other maintenance                        | none              |
| `revert`   | Reverting a previous commit              | patch             |

A **breaking** change is marked with `!` after the type or a `BREAKING CHANGE:` footer:

```
feat(config)!: replace the YAML config with a TOML file

BREAKING CHANGE: config.yaml is no longer read.
```

Examples of good commits:

```
feat(email): summarize today's unread emails
fix(webcam): fix crash when no camera is plugged in
docs: add installation section to the README
```

Simple rules: one commit = one logical change, short description (under 72 characters), lowercase, no trailing period.

## Opening a pull request

1. **The PR title must also follow Conventional Commits** (e.g. `feat(voice): add wake word detection`). An automated check enforces it, because the title becomes the commit message on `main`.
2. Fill in the PR template: what, why, how to test.
3. Link the related issue with `Closes #number`.
4. Make sure CI passes (lint + tests). Run them locally before pushing if you can: `ruff check .` and `pytest`.
5. Keep the PR small and focused on one topic: it will be reviewed faster.
6. Address review comments by pushing new commits to the same branch.

PRs are merged with **Squash and merge**: all commits of the branch become a single clean commit on `main`, with the PR title as its message. The detailed history stays visible in the PR.

## Versions and releases

The project follows [Semantic Versioning (SemVer)](https://semver.org/): `MAJOR.MINOR.PATCH`.

- **PATCH** (`0.1.0` → `0.1.1`): bug fixes, nothing breaks.
- **MINOR** (`0.1.0` → `0.2.0`): new backward-compatible features.
- **MAJOR** (`1.0.0` → `2.0.0`): breaking changes.
- While the version is `0.x`, the project is in active development; `1.0.0` will mark the first stable release.

Contributors **have nothing to do by hand**: after every merge into `main`, [release-please](https://github.com/googleapis/release-please) keeps a "chore: release x.y.z" PR up to date with the CHANGELOG and the next version. When the maintainer merges that PR, the Git tag and the GitHub release are created automatically.

## Reporting bugs and suggesting ideas

Use the templates in the [Issues](https://github.com/RubanTome/R.U.B.A.I/issues/new/choose) tab. The more precise the report (steps to reproduce, OS, logs), the faster it gets handled.

Thanks for contributing!
