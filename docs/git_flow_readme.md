# Git Flow Guide

This document describes the recommended Git workflow for feature development, bugfixes, and releases across Development, Beta, and Production environments.

---

## Branch Structure

-   **dev**: Main development branch.
-   **feature-x, feature-y, ...**: Individual feature branches.
-   **bugfix/feature-x, ...**: Bugfix branches for specific features.
-   **release/YYYY-MM-DD**: Release branches for Beta/Production.
-   **beta**: Beta branch for pre-production testing.
-   **main**: Production branch.

---

## End-to-End Workflow

### 1. Start a New Feature

```bash
git checkout dev
git pull origin dev
git checkout -b feature-x
# Develop, commit, push
git push origin feature-x
```

### 2. Merge Feature to dev

```bash
git checkout dev
git pull origin dev
git merge feature-x
git push origin dev
```

-   Deploy `dev` to Development server for testing.

### 3. Bugfix Workflow

```bash
git checkout dev
git pull origin dev
git checkout -b bugfix/feature-y
# Fix bugs, commit, push
git push origin bugfix/feature-y
```

#### Merge Bugfix to dev

```bash
git checkout dev
git pull origin dev
git merge bugfix/feature-y
git push origin dev
```

-   Deploy `dev` to Development server for retesting.

### 4. Prepare Release for Beta

```bash
git checkout dev
git pull origin dev
git checkout -b release/YYYY-MM-DD
git push origin release/YYYY-MM-DD
```

-   Revert or cherry-pick to exclude unfinished features if needed.

### 5. Test Release Branch

-   Deploy `release/YYYY-MM-DD` to Beta server.
-   QA team tests the release branch.

### 6. Merge Release Branch to Beta

```bash
git checkout beta
git pull origin beta
git merge release/YYYY-MM-DD
git push origin beta
```

-   Deploy `beta` to Beta server for final testing.

### 7. Merge Release Branch to Production

```bash
git checkout main
git pull origin main
git merge release/YYYY-MM-DD
git push origin main
```

-   Deploy `main` to Production server.

---

## Summary Table

| Step                | Branch            | Action                  | Server      |
| ------------------- | ----------------- | ----------------------- | ----------- |
| Start Feature       | dev → feature-x   | Checkout, develop, push | Development |
| Merge Feature       | feature-x → dev   | Merge, push             | Development |
| Bugfix              | dev → bugfix/y    | Checkout, fix, push     | Development |
| Merge Bugfix        | bugfix/y → dev    | Merge, push             | Development |
| Prepare Release     | dev → release/\*  | Create, push            | Beta        |
| Test Release        | release/\*        | QA/Testing              | Beta        |
| Merge to Beta       | release/\* → beta | Merge, push             | Beta        |
| Merge to Production | release/\* → main | Merge, push             | Production  |

---

## Best Practices

-   Only merge stable, tested features to release branches.
-   Use bugfix branches for isolated fixes.
-   Never merge unfinished features to Beta or Production.
-   Tag releases for traceability.

---
