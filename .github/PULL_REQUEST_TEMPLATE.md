## Summary

<!-- What changed and why? Link related issue if any. -->

## Verification

<!-- Paste commands run and their results. -->

- [ ] `cd apps/web && npx tsc --noEmit && npx eslint app lib components && npx vitest run`
- [ ] `.venv/bin/pytest tests -q` (if Python changed; do not export `PYTHONPATH=packages`)
- [ ] `python3 scripts/check_readme_links.py --readme README.md --offline` (if docs changed)
- [ ] `python3 scripts/check_readme_links.py --readme README.en.md --offline` (if docs changed)
- [ ] `docker compose config` / Compose smoke (if Docker/compose changed)

## Docs & scope

- [ ] Updated docs/README/CHANGELOG where behavior changed
- [ ] No API keys, subscription tokens, private keys, or private local paths included
- [ ] This change fits open-source v1 scope (local-first control plane); enterprise MaaS expansion / Team Edition backlog is discussed separately if affected (`docs/team-edition.md`)

## Screenshots / notes

<!-- UI changes: before/after screenshots; release changes: signing/unsigned details. -->
