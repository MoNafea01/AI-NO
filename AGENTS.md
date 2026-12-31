# AI-NO — Agent Guide

## Commands
```sh
# run from src/
ruff check app server         # Lint (CI gate)
ruff format --check app server  # Format check (CI gate); `ruff format app server` to fix
ruff check --fix <path>       # Auto-fix lint issues
pytest                        # Unit tests; tests/integration/ needs a database + pytest-asyncio
                              # (set TEST_DATABASE_URL to Postgres or sqlite+aiosqlite:///<file>,
                              # and run both before merging; without a DB they are skipped)
python -m app.local           # Local edition: SQLite, no login, no Docker (http://127.0.0.1:8900)
uvicorn server.main:app --reload --port 8000  # Server edition; its settings are in server/.env
# Or in Docker, from src/docker/: runs this code and reloads it
docker compose -f docker-compose.yml -f docker-compose.dev.yml up -d
python -m server.migrate      # Create or update the database of the server edition
# web UI, from src/web/ (Node.js):
npm ci && npm run build       # Type-check and build into src/app/web, which the API serves
npm run dev                   # http://localhost:3000, forwards /api to the local edition
npm test                      # Tests of the graph logic
```

## Two editions, one codebase

| | Server: `src/server` around `src/app` | Local: `src/app` alone |
|---|---|---|
| Database | PostgreSQL, migrated by `server/migrate.py` | SQLite file, created and migrated at start-up |
| Runs | Celery worker (`server/tasks.py`) | worker process (`services/local_runner.py`) |
| User | accounts + JWT | one implicit user, no auth routes |
| Data | `server/.env` settings | `LOCAL_DATA_DIR`; no `.env` |

- **`server` imports `app`, never the other way round**, and only `app` is installed on a user's computer. Code or a
  library that only the server needs goes in `src/server`; `tests/test_server_split.py` and `installer/build.py` refuse
  it anywhere else. Code of the local app that *talks* to the server (sign-in, sync) belongs in `app`.
- `server/__init__.py` replaces `app.core.config.settings`, so import `server` before any other part of `app`.
  `server/application.py` puts its own functions in place of `get_current_user` and `may_start_run` (`core/auth.py`), and
  gives `build_application` the function that hands a run to Celery (`app.state.submit_run`).
- **Development and installed copies are apart**: `python -m app.local` uses `~/.aino-dev` and the server at
  `http://localhost:8000` (the defaults in `core/config.py`). `--installed` uses `~/.aino` and the public server
  (`_use_installed_settings` in `app/local.py`). `/health` says `installed`, so neither takes the other for itself.
- `app` alone has no sign-in. With the server's settings and without the server's `get_current_user`, it refuses everybody.

- **Windows installer** (`installer/`): `python installer/build.py` puts a private Python, the locked libraries of
  `requirements.txt` and the app in one folder, and Inno Setup makes the `.exe`. A library the local edition starts to
  need goes in `requirements.in` too. An installed copy is started with `--installed`, which sets `AINO_TORCH_DIR`:
  only then can the app download, swap or remove PyTorch (`services/torch_setup.py`) and close itself. It has no
  console, so it logs to `~/.aino/aino.log`. NVIDIA's libraries are not next to PyTorch's there, so `compute.add_torch`
  puts their folders in `PATH`: without it `import torch` works, but the first convolution on the GPU ends the process.
- **Its window** (`services/window.py`) is pywebview in a process next to the server, with only the installed copy: from
  the source code the browser is used, and so it is where WebView2 is missing. Closing the window stops the server and
  the other way round. Before it closes it asks about a running workflow, and waits for the page's `beforeunload` to
  stop objecting, which means that every edit is saved. pywebview is in `installer/requirements.txt` only.
- **Account menu** (`web/src/Account.tsx`): the owner's first name, and one light for all synced projects
  (`syncLight.ts`). The server's page has the same menu without the light. Accounts from before the name was
  asked have none, and the page asks at the next start.
- **Versions**: `app.__version__` is the only one, for the installer and the server; `/health` and the header
  `X-API-Version` say it. A server deployed between two releases also says its commit (`BUILD`).
- **Account** (`services/account.py`): the local app can sign in to a server; a guest never contacts it. Its backend
  talks to the server, not the page. It keeps only the refresh token, in `services/credentials.py`, and never the
  password. The address is `SERVER_URL`, from `server.env` in the data folder first. Plain `http` only to this computer.
- **Forgotten password**: no emails are sent. An account has a question its owner chose, and a hashed answer
  (`security.hash_answer`: case and spaces don't count). Five wrong answers block recovery for an hour. A new
  password ends every session.
- **Sync** (`services/projects/`, used by both editions; endpoints in `server/sync.py`): what is synced is the
  *design* of a whole project, without results, history or files. It is compared by a fingerprint of its content, so an
  endpoint that edits projects needs to do nothing for it, but a **new column that is part of the design must be added**
  to `Design` and `design_of` in `design.py`. Paths are sent as file names only. `POST /sync/projects` stores up to 50 projects with the
  queries of one (`put_designs`), and answers for each apart: 412 if it changed since `base`, 410 if it was deleted, 403 if another account has it. The
  app also keeps a request below the 4.5 MB of Vercel. `PUT` for a single one is what AI-NO 0.2.0 sends. The server
  remembers fingerprints in `project_fingerprints`, valid as long as the project's stamp is the same. `ProjectRepository` leaves a `DeletedProject` row at every deletion.
  The local side is `services/sync.py`: a task that compares both sides with `SyncedProject.base` (what they were when
  they were last the same), a few seconds after any request that is not a GET, when the window is shown again, and every
  half an hour while a page is in use. A project that is only on the server is fetched, unless it is off here; one that is only here is sent
  only if the user switched it on, or with "Sync new projects automatically" (`preferences.sync_new_since`: by account,
  the id after which a project counts as new). While a page is in use, both sides also ask `GET /sync/changes` every 3 seconds
  (`store.stamps`: only ids and times are read), and compare the designs only after that answer changed. A
  hidden page asks nothing, and one that nobody touches asks every 15 seconds after a minute and no more after five
  (`web/src/pace.ts`): each question keeps the database of the server awake, and that is what its free plan limits. Its subflows go along. `store.delete_projects` is the one way to delete a
  project with all that belongs to it. In the UI: `web/src/Sync.tsx`.
  A project has one id everywhere, so it belongs to the first account that synced it. With another one its status is
  `other_account`, and the user can sync a copy (`ProjectSync.copy`, `copy_together`): subflows of the other account are
  copied along, and the projects synced with this account use those copies.
- **Running on the server** (`services/runs_there.py`, endpoints `/api/v1/server/…`, local edition only): offered in the
  editor when the sync answer says `can_run`. The project must be synced, so both sides have the same ids: `start` first waits
  until the last edits are there (`ProjectSync.send_now`), then sends the data files the server lacks or has otherwise
  (compared by SHA-256), only after the user agreed (409 with `files`, then `send_files=true`). Runs and results stay on
  the server; the page asks for them through the same paths with `/server` in front (`RunPlace` in `web/src/api.ts`), and only
  the ones in `_ALLOWED` are passed on. A result is fetched when the user downloads it. Saved results are not sent.
  The GPU or CPU there is a choice of the account, apart from the one of this computer (`/server/compute/device`).
- **Inference flows of the server** (`endpoints/flows_there.py`, `/api/v1/on-server/…`, local edition only): shown in the app
  when the sync answer says `can_serve`. They are only there and are never synced. The request is passed on as it is, if its
  path is in `_ALLOWED`: a new call that the pages of a flow make must be added there. `web/src/where.tsx` decides whom these
  pages ask: inside `<OnServer>`, `useApi()` puts `/on-server` in front of every path. So what is in `editor/` uses `useApi()`,
  and the imported `api` only for what is always of this computer, such as the components. Their address is `/server/inference/…`.
- **Sending what was trained here** (`/api/v1/on-server/from-here`): `services/inference/sending.py` packs a draft and its
  results into a zip, `server/received.py` (`/api/v1/received`) makes the flow. Never let the server open a joblib file or
  pickle of a user's computer. Models go as skops, networks as `.pth`, and `server/opening.py` opens them in a process of
  its own. skops stops code, but scikit-learn follows the numbers in a model without checking them (a damaged tree crashes
  the process), so `opening.py` checks them, and refuses every class it does not know. **A new model or preprocessor in
  the catalog needs a look there**: `tests/engine/test_opening.py` tries every one, but only you can tell whether it has
  native code that trusts its attributes. The server must give the same answer to the sample as the computer did.
- **Working offline** (`services/offline.py`): the user's choice, kept as a file in the data folder. Whatever contacts the
  internet without being asked must check `offline.is_on()`; `AccountLink` refuses every request to the server then.
- **Updates** (`services/updates.py`): only an installed copy looks at `RELEASES_URL`, and only a published release with
  a higher number and an `.exe` with a SHA-256 counts. The version is `app.__version__` and nowhere else:
  a new number on `main` is published to all users by itself (`release.yml`), so change it only for a release, with a
  part for it in `CHANGELOG.md`. The installer
  is started with `/SILENT /OPEN=1`, closes AI-NO with `--stop`, and opens it again.
- PyTorch may be missing. Import it inside functions or in `engine/nets`, which `node_service.py` loads only for a
  network node, and call `compute.need_torch()` first where a user can get there.
- Start the local one with `python -m app.local`.
- Branch on `settings.is_local` only where a shared function must differ. Endpoints,
  repositories and the engine are shared: no PostgreSQL-only SQL or column types there. Use
  `db/sql/column_types.py` (`IdType`, `JsonB`, `UtcDateTime`) and `WorkflowRunRepository`'s
  `_lock_workflow` instead of `FOR UPDATE`.
- A query that returns several rows needs an `ORDER BY` if their order matters (`Node.id` is the order of creation):
  PostgreSQL changes it after updates. The tests make SQLite give unordered rows the other way round.
- Create engines with `db/sql/setup.py`; it turns on foreign keys and WAL for SQLite.
- The window waits for the API to start, so nothing that `app.main` imports may load NumPy, pandas or scikit-learn at
  once: use `np = lazy("numpy")` (`core/lazy.py`), or import it in the function. `tests/test_start_up.py` checks it.
- The migrations of `app` run on both databases (SQLite goes through alembic batch mode). To write one, set
  `LOCAL_DATA_DIR` to a folder for trying things and use `alembic` in `app/db/sql/`. The server's own tables (`accounts`,
  `refresh_tokens`) have another metadata, `server/alembic/` and version table, and are migrated after them. The first one,
  `c1d2e3f4a5b6`, creates every table; `test_migrations.py` checks that together they make what
  the models describe. The local edition migrates with SQLite's foreign keys off (rebuilding a
  table would otherwise run cascades) and checks them all afterwards.
- The local API has no login; `LocalOnlyMiddleware` rejects foreign `Host` / `Origin` headers
  and other senders,
  so that other websites and computers cannot use it. Never bind it to anything but 127.0.0.1.
- The local runner executes one run at a time (`LOCAL_WORKERS`), kills a worker that outlives
  a cancelled or timed-out run, and fails leftover runs at start-up.
- `import app.main` must not load PyTorch or scikit-learn (it would triple the start-up
  time): only `services/node_service.py` imports node classes, and only workers import it.

## Web UI (`src/web`, React + TypeScript + React Flow)

- One UI for both editions: `/health` → `mode` decides whether to show the login page.
- `api.ts` is the only file that talks to the API; `graph.ts` holds the pure graph logic
  (tested). `editor/useWorkflow.ts` owns one workflow: edits apply at once and are saved in
  order; the React Query cache is the only copy of the nodes. `edits.ts` collects the edits of a second into one
  `PUT /nodes/?project_id=`, with the last value of each. Anything else that is sent goes through `save`, or waits
  for `settled()`, so that the collected edits go first.
- Undo and redo (`steps.ts`): a step is the difference between the nodes before and after a change, kept in the tab's
  `sessionStorage` (never in `workflow_snapshots`: those are the versions a user saves). In `useWorkflow`, `patch` / `add` /
  `remove` are steps, and `put` / `erase` are not; everything changed in one go is one step. A value that is no longer what
  the step left is not touched. Deleted nodes come back under new ids, which `Steps.rename` puts in the other steps.
  Restoring a saved version is one step too (`store.restore`). `store.reload()` forgets the steps, so call it when the
  server replaced nodes in another way.
- In an edit, null for a `gui_meta` setting removes it.
- A connection is written only to the target's `in_ports`.
- `PUT /nodes/{id}` replaces `params` as a whole: send all of them.
- Run progress is state, not events: every message of `/runs/{id}/stream` is the complete run,
  so reconnecting is always enough to catch up.
- Times: `started_at` and `finished_at` of a run and of each step, both empty for a step that had nothing to do (skipped or
  reused). `payload.seconds` of a node is how long its result took, so a reused one keeps it. The editor counts by the
  clock of where it runs (`now` in each message). A long job says how far it is with `engine/progress.py::progress_report`,
  kept in `WorkflowStep.progress` at most once a second; a scikit-learn `fit` cannot say. A network adds its `history`,
  at most 50 epochs (`epochs_shown`, also used by the preview), which `editor/TrainingChart.tsx` draws.
- When a run ends, `sync_finish` deletes all but the last 50 runs of its workflow (`KEPT_RUNS`), with their steps. One that
  says why a node is failed or skipped stays until that node runs again.
- **View images** on a Data Loader reads its zip or folder directly (`engine/gallery.py`, `GET /nodes/{id}/images`), so it
  works before a run and nothing is kept. It counts classes by the same rule as the training (`images.py::_class_of`).
- **View table** does the same for a CSV, TSV or Excel file (`engine/table.py`, `GET /nodes/{id}/table` and `/table/rows`).
  The Data Loader reads the file with the same `read_table`, so the columns and types are those of the training.
- The bell lists the runs of all projects (`GET /workflows/runs/recent`, and through `/server` those there); it has no
  table of its own. `engine/outcome.py` keeps what a run came to in `WorkflowRun.result["scores"]` when it ends, as a
  later run replaces the results of the nodes. What was seen is kept in the browser. The rules of what to say, and when
  to interrupt with a toast, are in `web/src/notices.ts`.
- Words are in `web/src/i18n/` (`en.ts`, `ar.ts` with the same keys, node names in `nodes.ts`): write no text in a component. Read `msg`
  while rendering, never once at the top of a module; a memoized component calls `useT()`. The shell mirrors in Arabic (logical CSS only).
- Three themes ("bench", the default, "circuit" and "metro"), each in light and dark, chosen in Settings.
  `appearance.ts` keeps the choice in the browser (so the first paint is right) and in `users.preferences`
  (`/preferences/`, so it survives a cleared browser); the copy with the later `updated_at` wins.
  `colours.ts` turns the user's own colours into tokens, set on `<html>` over the theme's. Themes differ only by the tokens in `themes.css`:
  A part with its own colour ("Parts" there) also has its own `color-scheme`, so `light-dark()` tokens suit its background.
  `styles.css` must not name a theme or hold a colour. Only drawn shapes (cables, grid, logo) ask for the theme.
- `core/web.py` serves the build; unknown addresses outside `/api` open the UI. `src/app/web` is git-ignored; the
  Dockerfile builds it.

## Architecture

`Project → Workflow → Node`. Workflows are tabs. Each workflow has its own subset of nodes and runs independently.

```
src/app/
  api/v1/endpoints/    # FastAPI route handlers
  application.py       # build_application(): what both editions share
  main.py              # The application of the local edition
  core/                # Config, middleware, who a request is from
    ownership.py       # require_project / require_node deps — object-level authz
    paths.py           # safe_join() — filesystem path containment
    ids.py             # new_id() / parse_id() / the Id type of API ids
    ports.py           # remap_port_refs() — pure "node_id:output key" rewriting
    web.py             # Serves the built web UI
    storage.py         # Per-project upload dirs, resolve_dataset_path(), remove_project_files()
  local.py             # Launcher of the local edition
  engine/              # Node execution engine
    base_node.py       # __init__ extracts metadata, stores remaining in self.params
    exceptions.py      # Exception hierarchy for engine errors
    result.py          # Result type helper
    action_mixin.py    # ActionMixin shared by action nodes (resource resolution)
    model/             # Model, Fit, Predict, Evaluate
    preprocessing/     # Preprocessor, FitPreprocessor, Transform, FitTransform
    nets/              # Neural network layers
    other/             # DataLoader, Splitter, Joiner, etc.
    repositories/      # EnginePersistence (sync, worker)
      execution.py     # EnginePersistence: save_result, load_data, load_node_meta, load_node_data
      saved.py         # Saved results: their files, levels, moving, copying, deleting
      db.py            # get_sync_session, NodeModel, ComponentModel (sync SQLAlchemy)
    schemas.py         # NodePayload, NodeContext (Pydantic DTOs)
    workflow_executor.py  # Creates a run and hands it to what the application says
    runner.py          # run_workflow_job(): executes one run, whatever started it
    cancellation.py    # Cooperative cancel checks (between nodes and training batches)
    progress.py        # How far the running node is (batches, images)
    outcome.py         # What a run came to, in a few numbers
    compute.py         # CPU or GPU: what this computer has, what a node asked for
    finite.py          # NaN / infinite values in the data of a model
    images.py          # Image datasets (zip or folder with one folder per class), and the images of requests
    table.py           # Tables in files: what the Data Loader reads, and what View table shows
    preview.py         # Bounded JSON-safe summaries of results
  db/sql/              # SQLAlchemy models + Alembic migrations
    models/
      user.py          # User model (id and preferences; it owns the projects)
    repositories/      # Async CRUD (API layer)
      node.py          # NodeRepository: async CRUD + delete_with_files
      workflow.py      # WorkflowRepository.get_for_project(wf_id, project_id) — the ownership-safe fetch
      component.py     # ComponentRepository: async CRUD + clear_all
      user.py          # UserRepository: only_one(), the user of this computer
  services/
    node_service.py    # NODE_CLASS_REGISTRY mapping, execute_node()
    projects/          # design.py: what a project is; store.py: sync and delete; copy.py: copy, export, import
    subflows/          # blueprint.py: what one gives; use.py, update.py, fold.py: in workflows
    local_runner.py    # Worker process of the local edition
    torch_setup.py     # Downloads PyTorch for an installed copy
    local_edition.py   # Its implicit user and request guard
src/server/            # Not in what users install
  config.py            # ServerSettings: PostgreSQL, Celery, SECRET_KEY, ...
  main.py              # Its application
  endpoints.py         # Register, login, refresh, logout
  security.py          # Passwords, JWT, signed_in_user(), rate limits
  models.py            # Account (same id as its User), RefreshToken
  accounts.py          # AccountRepository
  celery_app.py, tasks.py  # Runs through Celery
  migrate.py, alembic/ # The app's migrations, then its own
```

- **DataLoader**, **Splitter**, **FitTransform** now inherit from `BaseNode` (not standalone).

- The models and datasets a project uses are never stored: `ProjectRepository.get_used` reads them from its nodes
  for the filters of the projects page.

## Two-Phase Repository Architecture

- **API layer** (async): `db/sql/repositories/node.py` — CRUD-only, never touches .pkl files
- **Engine layer** (sync): `engine/repositories/execution.py` — `.pkl` I/O + DB reads during execution
- **The worker** (Celery or local) runs in a separate process with its own sync session (`get_sync_session()`)
- `EnginePersistence` is a stateless static-method class — each method creates its own sync session

## Authorization (object-level)

- `Project` anchors everything below it (workflow, node, run, snapshot, cache), which is
  owned transitively. `SavedNode` is the one other model with a `user_id`: saved
  nodes belong to a user and can be used across their projects.
- API routes get ownership via `Depends` on `app/core/ownership.py`:
  - `require_project` — resolves `project_id` (path or query) to a project owned by the
    caller; **400** if `project_id` missing, **404** (never 403) if not owned.
  - `require_node` — resolves `node_pk` → its project → caller.
- `run`/`list_runs` also re-check `WorkflowRepository.get_for_project`; `get_run_status`
  walks run → workflow → project → user.
- Adding a project-scoped route? Add `_project=Depends(require_project)` (or
  `node=Depends(require_node)`) — don't hand-roll the check.

- A project id that arrives in a request **body** (export, saved results) is checked with
  `get_owned_project(request, project_id, user)`, not `require_project`.
- The node catalog is `core/components.json`, served read only by `/components/` through
  `core/catalog.py`. It is not in the database: a new version brings its nodes, with
  nothing to sync. A node refers to its entry by `node_name`.
- It is the only description of a node: `engine/configs/registry.py` builds `NODE_REGISTRY`
  (`node_type`, family, task, defaults, metadata) from it. To add a node, add one entry with
  `type` (the engine class, `node_type` in the code), `family`, `task` and a `default` for every
  parameter, plus its engine class and its `ports.py` entry; `test_every_node_is_described_completely` names what is missing.

## Execution semantics

- Executing a node only ever writes its `payload` and `status`. Name, type, params, ports
  and `gui_meta` belong to the editor — `save_result` must not touch them.
- Edges are read from `in_ports` (`dag.build_dag`); a node does not know what it feeds.
- Every port in `components.json` has a `key`; its `name` is only for showing and may change.
  A connection is saved as `in_ports[<input key>] = "<node id>:<output key>"`, so ports can move
  and be renamed, but a key in use can only change with a migration. Outputs with the same key
  give the same value, whatever group they are in. The `"0:0"`, `"0:1"` places inside an artifact
  are private to `engine/configs/ports.py` and the nodes that write them.
- A port's `type` in `components.json` is the kind of value: `data`, `model`, `fitted_model`, `preprocessor`,
  `fitted_preprocessor`, `layer`, `network`, `node` (anything but data), or `any`. `core/catalog.py::accepts`
  is the one rule of what fits what; the API sends it as each input's `accepts`. The UI refuses other connections
  (`graph.ts::whyNot`) and so does the runner (`connections.py::wrong_inputs`), for imports and the API. A Saver
  records the kind (`SavedNode.port_type`), which is what a `node_loader` then gives.
  A Saver has one input, `Result`, and a Loader one output, `result`, both `any`. The editor gives the Loader's output the kind of
  what it loads (`graph.ts::componentOf`), and cuts the cables that do not fit when another thing is chosen. Until 0.5.0 they had
  two ports each; `services/projects/one_port.py` converts designs that still do, for the database, sync and imported files.
- `engine/configs/ports.py` says what each output key returns. Add an entry there with every
  new output key; a port without one is an error, never the whole result. Load a single output with `EnginePersistence.load_port` / `load_output`.
- `gui_meta.input_group` / `output_group` only choose which of the catalog's port groups the
  editor shows. Connections (`in_ports`) alone decide what runs, so switching needs no new run.
  `gui_meta.direction` (`right`, `down`, `left`, `up`) is the side the outputs are on.
- `gui_meta.input_order` / `output_order` are lists of port keys: the order the editor shows them in, in every group. Ports
  that are not listed come after, and an empty list is the catalog's order. Only the editor reads them (`graph.ts::inOrder`).
- `gui_meta.marked_inputs` lists the inputs whose cable is drawn as a marker at each end (`Markers.tsx`). It is on the target,
  since an input has one cable. The connection stays an ordinary one in `in_ports`; a new cable to the input clears its entry.
- A data loader may be created without a dataset; running it without one is the error.
- A **Saver** writes to `node_path` (a folder) as `file_name`. In the local edition that may be any folder of the
  computer, picked with `GET /folders/` (which only exists there); on a server the folder is only part of its name.
- **Saved results** (`saved_nodes`, `engine/repositories/saved.py`) are results kept to be used again, by a Saver
  or with "Save result". `project_id` / `workflow_id` give the **level**: both set (one workflow, the default), only
  the project, or neither (all of the user's projects). The level decides where one is *offered*; a `node_loader`
  names it by `saved_id` and may read any that its owner has, so copied workflows and restored versions keep working.
  - "Save result" keeps the result as it is. A name it already used at that level is a 409: `replace` it, or use
    another name if a Saver keeps it up to date (`updates`). A Saver saves on every run, and replaces only
    what it saved itself. Loaders that ran keep their result until they run again. The saver's `level` parameter and
    the level in the Saved tab are kept the same.
  - **Formats** (`engine/repositories/formats.py::format_of`): a network is `.pth` (its layers and weights as plain values,
    opened with `weights_only=True`), a table `.csv`, images, sparse, joined or very wide data `.npz`, scores `.json`, anything else
    `.joblib`. The kind of result decides, not the user. Between nodes everything stays an internal `.pkl`.
    A saved table is kept as `.joblib` so that its types stay exact, and becomes CSV when downloaded or when it is saved
    in a folder of the user's. A picked file's extension also tells its kind (`KINDS`, `graph.ts::FILE_KINDS`).
  - **Column names**: data goes between nodes as plain arrays. What loads a table keeps the names in `payload.columns`
    (by output key) and `engine/columns.py::columns_of` traces any other output back to it; numbered names otherwise.
  - **All outputs** of a node can be saved together (`ports` of `POST /nodes/saved`): a `.zip` with a file for each and
    `outputs.json`, which says what they are (`formats.py::write_outputs`), also what Download gives for several. `SavedNode.outputs`
    lists them, and the editor copies that list to the loader's `params.outputs`. These are then its outputs everywhere: ask
    `catalog.output_port(name, key, params)` and `graph.ts::componentOf`, never the catalog's own ports of a `node_loader`. If the
    saved result has other outputs by the time it runs, the loader fails and says so. A zip in a project's folder is a dataset
    anyone could have made, so only one picked on this computer (`GET /folders/outputs`) is opened
    by a Loader. A Data Loader reads the `X` and `y` of one (`formats.py::read_dataset`), but never a `.joblib` in it.
  - Moving one to where a loader that uses it could no longer see it is a 409 with `used_in`; the UI offers a copy.
  - Deleting a workflow or project deletes what is saved in it, or moves it up with `?keep_saved=project|user`.
  - A loader's `node_path` is a file instead: one picked on this computer, or one in the project's artifact folder.
- **Subflows** (`services/subflows/blueprint.py`, `/subflows`, table `subflow_versions`) are groups of nodes with inputs and outputs. A subflow
  *is* a project with `kind="subflow"` and one workflow, so the editor, runs, history and files need nothing special, and
  it is renamed and deleted through `/projects`. `ProjectRepository`'s lists and "delete empty" leave subflows out.
  - Its `subflow_input` and `subflow_output` nodes are its ports; a version names them by the node's id and by
    its name, unique among the subflow's inputs or outputs. Restoring history gives nodes new ids, but keeps names. They
    hand over what is connected to them. What is connected to a Subflow Input is only there to try the subflow.
  - `POST /subflows/{id}/publish` keeps what leads to a Subflow Output as the next numbered version, which never changes.
    Mistakes in the design are a 400 with `problems`; nodes without a result since the last change are a 409 with
    `untested`, unless the request says `untested: true`. `GET /subflows/{id}` gives both beforehand.
  - A Subflow Input's kind comes from what uses it, the strictest if several do. The port kind `any` exists only for these
    two nodes (`catalog.accepts`); `connections.py` and `whyNot` in `graph.ts` look through a Subflow Input.
  - `connections.py` and `whyNot` look through a Subflow Output in the same way.
  - `POST /subflows/{id}/copy` (`services/projects/copy.py`) makes an independent subflow of the canvas, of a published `version`,
    or of a `snapshot_id` of its history. It is published at once if it gives what a published version gives.
  - `DELETE /subflows/{id}/versions/{number}` is a 409 while a workflow uses that version. `Project.deleted_version` keeps
    its number from being used again, as history may still name it (`_next_number`).
- **A subflow in a workflow** (`services/subflows/use.py`, `POST /subflows/{id}/use`) is a `subflow` node, only a frame, plus a real
  copy of each node of the version. `nodes.parent_id` names the frame and `origin_id` the version's node.
  - Cables go to the copies of the subflow's ports, never to the frame. `runner.py` leaves frames out, and a run that
    starts from one starts from the nodes in it. Everything else (cache, results, reasons) sees ordinary nodes.
  - `subflow` is not in `components.json`. Code that creates rows must add frames before the nodes in them, and remap
    `parent_id` like the ports: clone, snapshots and project import do.
  - The subflow's uploaded files are copied into the project that uses it.
  - The UI keeps the flat list and folds it only to draw: `subflowParts`, `cables` and `realConnection` in `graph.ts`.
  - `POST /nodes/{id}/unpack` ("Edit in this workflow") leaves ordinary nodes, with their connections and results.
  - A result does not depend on the subflow's ports on the way to it (`ports.without_subflow_ports`, used by `runner.py`), so
    nodes made into a subflow, or taken out of one, are not computed again.
  - `POST /subflows/from-nodes` (`services/subflows/fold.py`, "Save as subflow") makes a subflow of chosen nodes. What they take from
    outside becomes Subflow Inputs, what others take from them Subflow Outputs. Savers stay outside. With `replace`, the
    chosen rows go into the frame with their results. `POST /subflows/from-nodes/ports` says beforehand which ports it
    would have and which nodes outside need each output; the dialog shows that.
  - A use stays on its version until the user moves it (`services/subflows/update.py`): `POST /nodes/{id}/subflow-update` for
    one, `POST /subflows/{id}/update-uses` for all but those running. Nodes are matched by `origin_id`, then by name, and
    keep their results if nothing about them changed. The `GET` of each says which connections would be cut.
  - The params of the nodes in a use can be changed there with the ordinary `PUT /nodes/{id}`. Nothing extra is stored: a
    change is what differs from the version in use. An update keeps it, or lists it under `lost` if its node goes.
    `POST /nodes/{id}/reset-params` goes back to the version's. The frame's `params.files` holds the names that the subflow's
    files got here, so choosing another file with the same name still counts as a change.
  - Deleting a subflow first turns its uses into ordinary nodes (`let_go`), or is a 409 while one runs. An import or a
    restored history whose subflow or version is gone does the same (`unpack_strays`).
  - A subflow cannot be used in another subflow.
- **Inference flows** (`/inference`, design in `docs/endpoints.md`) use what was trained and never learn. One *is* a project with
  `kind="inference"` and one workflow. `catalog.why_not_in` says which nodes each kind of project can have; every way to add
  nodes must ask it. The UI gets the same answer as `in_inference` in `/components`.
  - `inference_request` names the columns a program sends, or has one column of type `image` with its `shape`, and a sample for "Try" (an ordinary run), `inference_trained`
    holds a saved fitted model or preprocessor (`params.saved_id`), `inference_response` is the answer. One Request and one
    Response at most.
  - `services/inference/draft.py` (`/inference/from-training`, "Create inference flow") makes the first draft: it follows the data
    back from a predictor or fitter, and everything behind it must be up to date. The flow gets its own copies of what was trained,
    saved at the level of its project. `params.source` of a Trained node is the output in the training it is a copy of; `PUT` uses
    it to give the flow a newer training. The UI drops it when the user chooses a result from elsewhere.
  - `services/inference/copies.py` makes a new flow from a version and publishes it at once; `PATCH …/endpoint` with `version`
    lets another version answer.
  - `services/inference/publish.py` keeps a flow as a numbered `InferenceVersion`, with its own copies of what was trained in
    `core/storage.py::versions_dir`. `Answerer` (`answer.py`) answers rows from memory, with the same functions as the nodes;
    publishing tries the sample row with it, and serving uses it.
  - `services/inference/versions.py`: `InferenceVersion.tried` keeps what a version answered to each example, as neither ever
    changes. So its score is always with the examples of now, and `POST …/versions/{n}/try` only tries the new ones (the UI asks
    for it). `POST …/versions/{n}/open` puts a version on the canvas under its own node ids. `take` makes its results saved ones
    again; `saved_at` tells whether one is still there, and `publish._essence` compares by it.
  - `services/inference/examples.py` keeps the golden set of a flow (`InferenceExample`; images in `examples_dir`) and
    judges any `Answerer` with it. `publish.check` tries the canvas and the version in use, and a worse score is one of its
    warnings.
    `held_out.py` finds the part of the training data that the model did not see.
  - `engine/seen.py` keeps a fingerprint (8 bytes of the SHA-256) of each image file or table row that a model learned from, in
    `ARTIFACT_DIR/_seen`. `trained_on["seen"]` names the file, and all that was trained on the same rows shares it; it goes when
    nothing names it. The rows are found by splitting their numbers again, so a splitter without a random state gives "not
    known", as does what was saved before this. `versions.results` and `publish._try` leave out what one of the versions has seen
    when they compare.
  - Publishing also makes the flow's `Endpoint`: a name in the address and the hash of a key. Programs send
    rows to `POST /predict/{name}`. `services/inference/serving.py` answers them in a process of its own, `aino-serving`, which
    holds the version each endpoint uses and is started again if it stops or hangs. The database says what should run, and
    `endpoint.py::_follow` tells `serving` after each change. `params.names` of the Response names the classes. Only the serving process opens models, always on the CPU.
  - **On a server** (`settings.can_serve`: `ALLOW_RUNS` and `SERVES_MODELS`, which Docker sets) `server/serving.py` is the
    application of `main.py` plus `answers_router`, the endpoints of `endpoint.py` and `examples.py`. It is always **one**
    process, as `serving` and `monitor` live in its memory, while `main.py` has several. So nginx sends `/api/v1/inference` and
    `/api/v1/predict` to it, and a path that needs those two must be under them. Its process for models starts in
    `server/model_process.py`, or it would have the settings of the local edition. A flow deleted by the other application is
    looked for every minute. Names of endpoints are unique for a user only: the key says whose it is.
    `ENDPOINTS_PER_USER` and `REQUESTS_PER_ENDPOINT` are the limits. Nothing of this is on Vercel.
  - `services/inference/monitoring.py` counts what programs ask (`predict`, not `try`): numbers for each hour and version in
    `EndpointHour`, never what was sent. New numbers must be ones that can be added up (`Counts.add`).
    They are compared with `trained_on["answers"]`, how often the model saw each answer in its training
    (`lineage.count_answers`); what was saved before this has none, and is not compared.
  - `engine/lineage.py` follows data back over the connections. A saved model keeps in `SavedNode.trained_on` which
    preprocessors its data went through, by the fingerprint of what is in them, and publishing warns if the flow differs.
    A new node that a request can pass goes in `lineage.STEPS` and `answer._DOES`.
  - It uses saved results of any project. Deleting that project, or its workflow, moves what is used to the level `user`
    (`saved.release`).
  - They are not synced: each is only where it was made, and `store.designs` and `sync._only_here` leave them out.
- Nodes that work for their side effect (`node_saver`) have `"outputs": null` in the catalog.
- A node runs only if every upstream node has `completed`; otherwise it becomes `skipped`
  with the reason in `step.error`. Independent branches keep running.
- A node starts as soon as every node before it has finished (`ReadyQueue` in `dag.py`, the loop in `runner.py`), so
  separate flows and branches never wait for each other. At most `runner.MAX_NODES` run at once (4, or the number of cores
  if lower): each holds its own copy of its data. Its hash is computed only then, because it needs its parents' hashes.
  - Only one network trains at a time (`_ONE_AT_A_TIME`): dropout uses PyTorch's global random numbers, so two together
    would change each other's results. For the same reason, building or using a network must not draw from them
    (`_Module` in `nets/network.py`).
  - Before each start the run checks for a cancel and the time limit. What has not started then stays `pending`.
  - The API accepts cycles. Their nodes, and those after them, never become ready, and are `skipped` at the end.
- `run` with `[]` runs everything not `completed` plus dependents; changing a node's
  `params` / `in_ports` resets it to `pending`.
- `run` with node ids ("Run from here") runs them and what comes after, and first whatever those need that has not
  completed. Other nodes that use what ran only go back to `pending`.
- Snapshot saves append a new version even after restoring an older one; saving never
  truncates later versions. Workflows keep at most 10 snapshots. At capacity, the API
  returns 409 with the least-recently-used candidate until the UI confirms its `evict_id`.
  `last_used_at` is set on save and updated on restore; History lists most recently used
  first and supports explicitly deleting one snapshot.
- Cache: `payload.exec_hash` records which execution produced the `.pkl`. A cache hit needs
  that hash to match *and* the file to exist, because each execution overwrites the file.
- `engine/finite.py`: nodes that train or predict refuse NaN and infinite values in X and y and say what to do
  (`data_problem`). NaN in X is allowed for scikit-learn models that handle it (their `allow_nan` tag: trees, forests).
- `payload.exec_inputs` keeps what that hash was made of, so `engine/recompute.py` can say why a node ran again
  (`step.result.reason`, sent as the step's `reason`). Anything added to `compute_node_hash` belongs there too.
- A completed node whose `.pkl` was deleted from outside runs again when a run needs it.
- `.pkl` files are unpickled only from `ARTIFACT_DIR/{project_id}` — unpickling runs code,
  so never widen this to uploads or user-chosen paths.
  Saved results (`ARTIFACT_DIR/_saved/<id>.<format>`) are opened only when the project's owner also owns
  them. In the local edition, a file the user saved or picked on this computer is opened too.
- `save_node` nodes are never cached. Files a node reads (`dataset_path`,
  `node_path`, `saved_id`) are part of its cache key.
- `GET /nodes/{id}/result` serves `payload.preview`, built by the worker when it saves the
  result. The API unpickles nothing, except a saved table that it sends as CSV. Other node responses strip the preview: build them with
  `_helpers.node_response`, never `node.__dict__`.
- Run status: `pending → running → completed | completed_with_errors | failed`, or
  `pending → cancelled`, `running → cancelling → cancelled`. Change it only through the
  conditional updates in `WorkflowRunRepository` (`sync_start`, `sync_finish`, `cancel`).
- Try the API with `postman/AI-NO.postman_collection.json` (folder 1 is a full example run).
- One active run per workflow: `run` returns 409 while another is pending, running or
  cancelling. `create_run` and `sync_start` lock the workflow row to enforce it, so never
  create or restart a run any other way. A node that outlives its run saves nothing
  (`cancellation.raise_if_run_over`).
- A run holds the flows it is about (`WorkflowRun.node_ids`, found by `dag.flows_to_run` when it is created): every
  node connected to one that has to run. Until it ends, changing their parameters or cables, or deleting them, is a
  409 (`_helpers.require_not_running`), and the editor refuses it first (`useWorkflow.ts::free`). Moving and renaming
  are fine, and so is everything in the other flows. A node added meanwhile waits for the next run.
- A server refuses runs (403) unless `ALLOW_RUNS=true`; the page then hides the Run buttons (`can_run` of
  `GET /health`). `docker-compose.dev.yml` turns it on. `ALLOW_UPLOADS=false` does the same to data files
  (`can_upload`).
- How often somebody may try to sign in, recover an account or start a run is counted in the database
  (`rate_limits`, `server/security.py::RateLimiter`), because a server can be several processes. The caller is the
  address that connected, or `CLIENT_ADDRESS_HEADER` behind a proxy that overwrites that header.
- The public server runs on Vercel: `vercel.json` and `pyproject.toml` in the root folder, `src/vercel_app.py`
  (settings and start) and `src/vercel_build.py` (web UI and migrations). It installs only the packages listed in
  that `pyproject.toml`, so nothing that a request imports may need scikit-learn, pandas or PyTorch; only runs do.
  There is no disk that lasts and no worker. A request or an answer holds at most 4.5 MB. Merging to `main` publishes it.
  Visits are counted by Vercel Web Analytics, which is only in a build made there (`import.meta.env.ON_VERCEL`).
- A run fails itself shortly before `RUN_TIME_LIMIT`, because the process is then
  killed without warning. If the worker died, `expire_stale` fails the run once it is past
  the limit; it is called when a run is read or a new one is requested.
- Cancelling takes effect before the next node or training batch; a scikit-learn `fit`
  always finishes first. A second cancel releases a run whose worker died.
- If the broker is unreachable, `run` marks the run failed and returns 503. Nothing reads
  Celery results (`task_ignore_result=True`).
- `engine/nets/network.py` is the only file that builds and trains networks (PyTorch). Layer
  nodes store a description (`Layer`); a `Network` artifact holds layers plus NumPy weights,
  never a torch object, so it opens on any computer. Shapes are height, width, channels.
- One setting of the user (`auto` / `cpu` / `gpu`, `/compute/device`) says what all networks train and predict on;
  the runner hands it to `engine/compute.py` when a run starts. It is no param, so it never makes a result old.
  Predictions use the CPU if there is no GPU. `GET /compute/` tells the UI what there is; it asks
  a separate process, because the API never loads PyTorch (`services/torch_process.py::with_torch` is how it saves,
  publishes or downloads a network: a process, `aino-torch`, that stays open for 5 minutes after its last work, always
  uses the CPU, and is closed when PyTorch is changed). On a server it is the worker's GPU, which the worker
  records when it starts (`server/compute.py`, table `worker_gpu`). The sync answer has it too, for the user's
  computer to show. It never changes what can be chosen there, as runs from there stay on that computer.
- Raise `ENGINE_VERSION` in `engine/dag.py` when a node gives other results for the same
  inputs, or old cached results keep being served.
- scikit-learn nodes get images flattened to rows (`utils.as_rows` / `model_input`).

## Filesystem & config safety

- `ARTIFACT_DIR` (setting, absolute, default `data/artifacts`) is the only place node
  `.pkl` artifacts are written. `engine/configs/const_.py::SAVING_DIR` = `abspath(ARTIFACT_DIR)`;
  **not** derived from `debug` anymore. Docker sets it under the `aino_data` volume.
- Any caller-supplied path fragment (a loader's `node_path`, `io` paths) must go
  through `core.paths.safe_join(base, *parts)` — it rejects absolute paths and `..` and
  returns HTTP 400. `dataset_path` goes through `core.storage.resolve_dataset_path`.
- Uploads (`/files`, csv/tsv/xlsx and zips of images, which are never unpacked to disk) live in `FILE_STORAGE_PATH/projects/<project_id>/`
  and are readable by that project only; files directly in `FILE_STORAGE_PATH` are shared.
  API and worker must see the same `FILE_STORAGE_PATH` and `ARTIFACT_DIR`.
- `Settings` defaults: `debug=False`; CORS methods/headers are explicit lists, not `*`.
  A `model_validator` of `ServerSettings` refuses to start when `ENV` is non-dev and `SECRET_KEY` is a
  placeholder / < 32 chars, or CORS is `*` with credentials.
- `limiter.per_minute(...)` (`server/security.py`) is applied to `/auth/login|register|refresh` and, through
  `limit_runs`, to `POST /workflows/{p}/{w}/run`, keyed by client IP. Tests disable it (`limiter.enabled = False`).
  Behind nginx the IP comes from `X-Forwarded-For`, which nginx overwrites and the API trusts
  (`FORWARDED_ALLOW_IPS`), so the containers of the API must have no port of their own.
- `docker/nginx/public.conf` is what the internet gets with `--profile public` (ngrok): `POST /predict/<name>` and nothing
  else. Never point a tunnel at port 80 or at the local edition, see `docs/public-endpoints.md`.
- In the local edition, `services/inference/public.py` does the same: a second small application on a port of its own, with
  `predict_router` only, and the tunnel leads there. Which flows are public is kept in memory, for 8 hours at most.

## Key Conventions

- **Ids** of users, projects, workflows, nodes, runs, steps, snapshots and saved results are UUIDv7
  strings from `core.ids.new_id()`. They sort by creation time, so `order_by(id)` is
  chronological, and they never clash between computers. Type them `Id` in endpoints and
  schemas. Catalog entries keep their integer `component_id` from `components.json`.
- **Engine classes** use `ActionMixin` for resource resolution (action nodes)
- **Engine classes** are synchronous, wrapped in `asyncio.to_thread()` for async endpoints
- **`__init__` extracts metadata + stores inputs**; `execute()` performs DB reads + computation
- **`self.params`** stores remaining kwargs after BaseNode extracts metadata + user hyperparams merged with defaults
- **API fields**: `id`, `payload`, `type`, `in_ports`, `gui_meta`.
- **Model/Preprocessor** explicitly add `model_name`/`model_type`/`task` to `self.params` for DB persistence; `.node_params()` filters these out before passing to sklearn
- **`node_type`** in `payload_configs()` must match a key in `NODE_CLASS_REGISTRY`
- **`load_handler`** → `build_payload` → `EnginePersistence.save_result()` is the canonical save flow
- **workflow_id** is injected into every node's data by `WorkflowExecutor`

## Important Files

| File | Purpose |
|---|---|
| `app/engine/base_node.py` | Extracts metadata, delegates to subclass `payload_configs()` |
| `app/engine/model/model.py` | Model creation engine |
| `app/engine/preprocessing/preprocessor.py` | Preprocessor creation engine |
| `app/engine/repositories/execution.py` | EnginePersistence — sync persistence for .pkl + DB |
| `app/engine/workflow_executor.py` | Background DAG execution |
| `app/engine/schemas.py` | NodePayload, NodeContext DTOs |
| `app/engine/exceptions.py` | Error hierarchy |
| `app/engine/action_mixin.py` | Shared action resolution mixin |
| `app/engine/configs/const_.py` | NODES_ORDERING, DICT_NODES, MULTI_CHANNEL_NODES |
| `app/db/sql/repositories/node.py` | Async NodeRepository (CRUD, delete_with_files) |
| `app/services/node_service.py` | NODE_CLASS_REGISTRY |
| `app/core/auth.py` | `get_current_user`: the one user, or what the server puts in place |
| `app/core/ownership.py` | `require_project` / `require_node` authz dependencies |
| `app/core/paths.py` | `safe_join()` path containment |
| `app/core/ports.py` | `remap_port_refs()` (shared by clone + snapshot restore) |
| `server/endpoints.py` | Register, login, refresh, logout (rate-limited) |
| `app/api/v1/endpoints/nodes.py` | Unified node CRUD, `/{id}/result`, `/{id}/download`, saved results |
| `app/api/v1/endpoints/inference.py` | Inference flows: list, create, draft from a training, publish, versions, and what was trained that they can use |
| `app/api/v1/endpoints/endpoint.py` | The endpoint of a flow (rename, stop, new key), and `/predict/{name}` for programs; local edition only |
| `app/api/v1/endpoints/subflows.py` | Subflows: list, create (also from nodes), copy, publish, delete versions, use in a workflow, update uses |
| `app/api/v1/endpoints/files.py` | Dataset upload / list / delete |
| `tests/integration/` | httpx AsyncClient over a real database; `test_local_edition.py` starts the local edition as a process; `flow.py` builds and runs workflows through the API |

## Known Pitfalls

- `@property node_name` on Model/Preprocessor blocks `setattr` — BaseNode handles this with property check
- JWT auth required on all endpoints except `/health` (server edition)
- `project_id` is now **required and ownership-checked** on node + workflow routes
  (`list_nodes`, `create_node`, `clear-project`, `clear-workflow`);
  a missing one is 422/400, someone else's is 404
- `DELETE /api/v1/nodes/clear-all` and `NodeRepository.clear_all` / `clear_all_with_files`
  were **removed** (they wiped every user's data). Use `clear-project` / `clear-workflow`.
- `WorkflowRepository` has no `.get()` — use `.get_by_id()` or `.get_for_project()`
- Exports hold the design only (no results, no dataset files). Ids in them only link the
  file's own parts; import always creates new ones.
- `Node.type` / `Node.task` are properties that look the `node_name` up in `NODE_REGISTRY`
  (`"general"` for an unknown name). Do not pass them to `Node(...)`.
- An export is a `Design` (`services/projects/design.py`), as in sync, with a `format_version` (`copy.py`); only files of the
  current one can be imported. Raise it when `Design` changes: there is no support for older files.
- Re-running a workflow re-executes node constructors — each `Model.__init__` → `execute()` → `EnginePersistence.load_data()` + `EnginePersistence.save_result()` overwrites the .pkl
- Snapshot restore is `workflows.py::_apply_snapshot`; don't re-implement the delete-then-recreate-with-remap dance
- Snapshot LRU tracking uses `workflow_snapshots.last_used_at`.
