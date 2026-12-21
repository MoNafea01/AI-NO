# CLAUDE.md

The agent guide for this repo lives in **[AGENTS.md](AGENTS.md)** — commands,
architecture, the `Project → Workflow → Node` model, the two-phase repository
split, authorization rules, and known pitfalls. Read it first.

## Recent hardening (see AGENTS.md for detail)

- **Object-level authz**: `app/core/ownership.py` — `require_project` /
  `require_node` dependencies. `Project.user_id` is the only ownership anchor;
  everything below is checked transitively. Cross-account access → 404.
- **Workflow endpoints fixed**: `WorkflowRepository.get_for_project()` replaced a
  missing `.get()` that was 500-ing update / delete / clone / all snapshot routes.
- **Snapshot history**: saving after restoring an older version preserves later
  versions. History is ordered by `last_used_at`; at 10 versions the API asks the UI
  to confirm eviction of the least recently used one. Users can delete a single
  snapshot, and undo/redo skip version-number gaps.
- **Destructive endpoint removed**: `DELETE /api/v1/nodes/clear-all` (wiped all
  users' data) and its repo methods are gone.
- **Path containment**: `app/core/paths.py::safe_join` guards `/nodes/save`,
  `/nodes/load`, `io` paths, and `DataLoader.dataset_path`.
- **Config**: `debug=False` default; `SECRET_KEY` / CORS start-up validator;
  `ARTIFACT_DIR` (absolute, volume-backed) replaces the `debug`-driven save dir;
  rate limits on auth + run endpoints.
- **Tests**: `src/tests/integration/` — real-DB httpx tests for auth, authz,
  workflow CRUD, and path safety. Needs Postgres + `pip install -e ".[dev]"`.
