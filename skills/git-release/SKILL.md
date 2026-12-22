---
name: Git Release
description: Prepare release notes, version bumps, and GitHub releases
---

# Git Release

## Workflow

1. Read `references/release-policy.md` for versioning and note format.
2. Inspect merged changes since the previous tag:
   `git log --oneline $(git describe --tags --abbrev=0)..HEAD`
   and `git diff --stat $(git describe --tags --abbrev=0)..HEAD`.
3. Summarize changes into Added / Changed / Fixed / Removed sections.
4. Propose the version bump and the release notes before changing any file
   or tag. Wait for approval.
5. Only after approval: update the version, commit, tag, and draft the
   GitHub release.
