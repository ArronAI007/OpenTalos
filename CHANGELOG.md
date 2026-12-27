# Changelog

All notable changes to OpenTalos are documented in this file.

The format follows [Keep a Changelog](https://keepachangelog.com/en/1.0.0/) and versions follow Semantic Versioning.

## [Unreleased]

### Added
- Workbench home templates (research report, meeting actions, data analysis, code assistant, doc rewrite, model comparison).
- Task artifact panel with Markdown preview, copy, and Markdown / CSV / Word (`.docx`) export.
- Composer file upload and drag-and-drop support for text/markdown/CSV/JSON/code attachments (up to 5 files, 512 KB each), with readable errors and removable attachment chips.
- Backend task attachment persistence (`POST/GET/DELETE /api/tasks/{id}/attachments`) with per-task isolation, validation and cascade cleanup; uploaded files appear in the task artifact panel with preview/download.
- Project file workspace (`/projects` UI + `/api/projects/{id}/files` APIs) with project creation, text file upload/drag-drop, download and delete; linked from the simple sidebar and breadcrumbs, with one-click project-file reference in tasks.
- Local knowledge index (Local RAG): project files and task attachments are chunked/indexed in SQLite and searched during task sends (`/api/knowledge/search`), with retrieved context injected for citation and visible knowledge-reference labels in the task UI.
- Knowledge base management page (`/knowledge`) with indexed-source list, manual index rebuild, retrieval test, and all/project/task scope switching (`/api/knowledge/sources`, `/api/knowledge/reindex`).
- Optional hybrid local RAG: when a default embedding model is configured, knowledge chunks/queries use embeddings combined with lexical scores, falling back to offline keyword retrieval when embeddings are unavailable.
- Docker build accepts optional `UV_DEFAULT_INDEX` / `NPM_REGISTRY` build args for mirror-friendly builds; docs updated with local knowledge base and hybrid retrieval details.

### Removed
- Removed the entire AgentRL module: its standalone service, GPU/capture workers, desktop supervision, scripts packaging, web routes/API client/navigation, environment configuration, tests and docs.

### Changed
- Simple mode home is now a WorkBuddy-style workbench: centered greeting, scenario category tabs, large composer with local-first/model status footer, suggestion pills, cleaner simple sidebar navigation, and hidden breadcrumb/top bar on the simple home.
- Simple mode sidebar now shows a compact dated recent-task list (with hover actions), hides duplicate search/project/archive sections, adds a local-first status card, and keeps project management available in advanced mode.
- Sidebar defaults to a simplified workbench mode; full developer/admin navigation is available via the **高级模式** toggle; collapsed rail, breadcrumbs and bilingual labels follow the same mode.
- Scenario templates support one-click **直接开始**; top bar shows an automatic model-mode indicator; artifact panel supports type filters and responsive overlay on narrow screens.

## [1.0.0] - 2026-12-23

### Added
- Local-first AI Control Plane positioning and bilingual README first screen (`README.md`, `README.en.md`).
- First-run onboarding wizard with Provider presets and one-click Mock mode (`apps/web/components/onboarding/OnboardingWizard.tsx`, `apps/web/lib/onboarding.ts`).
- One-command self-hosted Docker Compose stack (api / gateway / web) with shared `/data` volume and health checks (`Dockerfile`, `docker-compose.yml`).
- Public docs: Quickstart, privacy/data boundary, positioning comparison, extension guide, workflow examples, and Team Edition / 022 backlog disposition (`docs/`).
- Community workflow: contributing guide, issue templates, PR template, and subscription account pool ToS/compliance assessment record.
- Demo recording script and three end-to-end use cases under `docs/cases/`.
- Open-source governance and CI: `SECURITY.md`, `CODE_OF_CONDUCT.md`, and `.github/workflows/ci.yml` (Web checks, Python tests, README link checks, required docs/022 disposition checks, and Compose config validation).

### Changed
- README first screen now leads with local-first control plane positioning; detailed architecture/features/testing docs remain below.
- Subscription account pool messaging uses a conditional compliance stance: API keys/custom endpoints are the primary narrative until ToS review permits otherwise.

### Known Issues
- v1 desktop releases currently target macOS only (`x86_64`/`arm64`); Linux and Windows desktop packaging are deferred. Without a paid Apple Developer Program account, macOS builds are published as clearly marked `unsigned-preview` artifacts (right-click Open / System Settings approval required).
- Demo GIF/video and full release binaries/signing depend on the release workflow and credentials; see `release/README.md` and `docs/quickstart.md`.
- Team Edition (017–021 enterprise capabilities) is optional and not expanded in this release; see `docs/team-edition.md`.
