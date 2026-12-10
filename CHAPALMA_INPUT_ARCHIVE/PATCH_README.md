# Applying the review patch (development only)

This branch contains the original archives plus a compressed unified diff:
`CHAPALMA_INPUT_ARCHIVE/UPDATE_PATCH.diff.gz.b64`.

From a clean disposable checkout of this repository, decode it:

```bash
base64 -d CHAPALMA_INPUT_ARCHIVE/UPDATE_PATCH.diff.gz.b64 | gzip -d > /tmp/chapalma-update-review.patch
git apply --check /tmp/chapalma-update-review.patch
```

Only after reviewing the diff, apply it to a separate working copy:

```bash
git apply /tmp/chapalma-update-review.patch
```

The patch paths start at `chapalma_update/`, so apply it from the repository root after extracting `chapalma_update_kit.zip` there (or adjust the working directory accordingly). Never apply it to a production VPS directly. Run all tests and the deployment preflight on an isolated environment first.

See `UPDATE_AUDIT_2026-12-10.md` for the tested scope and outstanding gates.
