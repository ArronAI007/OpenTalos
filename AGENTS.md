# AGENTS.md

Repository instructions for coding agents working in this checkout.

## Always commit

- Commit every change once the work is done. Never leave completed edits
  uncommitted in the working tree.
- One logical change per commit; keep unrelated refactors out.
- Commit messages follow Conventional Commits, matching the existing history:
  `feat(eval): ...`, `fix(eval): ...`, `docs: ...`.
- Commit the tests and docs that belong to the change; do not split a fix from
  its regression test.

## Verify before committing

```bash
# agent evaluation backend
uv run --project agenteval pytest agenteval/tests -q
bash agenteval/scripts/ci.sh pr

# web app
cd apps/web && npx tsc --noEmit && npx eslint app lib && npx vitest run
```

Build output (`apps/web/.next`, `dist/`) is not tracked; source changes that
affect the desktop app require a rebuild on the operator's machine.
