# AI-NO: Node-Based Machine Learning Workflow System

AI-NO is a machine learning workflow platform that lets users build, manage, and execute ML pipelines through a visual node-based editor backed by a FastAPI + Celery architecture.

## Overview

- **Frontend**: React web UI with a visual node editor, served by the API (`src/web`)
- **Backend**: FastAPI (async) + SQLAlchemy + Alembic + PostgreSQL (or SQLite, see [Run Locally](#run-locally))
- **Engine**: Synchronous ML execution layer (scikit-learn, PyTorch)
- **Task Queue**: Celery + RabbitMQ + Redis for background workflow execution
- **Infrastructure**: Docker Compose (FastAPI, Celery worker, Celery beat, Flower, PostgreSQL, RabbitMQ, Redis, Qdrant, Nginx)

## Run Locally

No Docker, database server or account needed. Build the web UI once (needs Node.js), and again
after changing it:

```bash
cd src/web
npm ci
npm run build
```

Then start AI-NO:

```bash
cd src
pip install -r requirements.txt
python -m app.local
```

**Training on an NVIDIA GPU.** On Windows the command above installs a PyTorch that only
uses the CPU. Replace it once with the GPU build (a download of about 2.5 GB), then choose
GPU under "Train on" in a Network Fitter node:

```bash
pip install torch==2.16.0 --index-url https://download.pytorch.org/whl/cu132 --force-reinstall --no-deps
```

**Example.** `python examples/garbage_classification.py <folder of class folders>` recognises
the same images in three ways: a neural network, a support vector classifier, and a hybrid
of both. It asks whether to make one project with three workflows, or three published subflows
to use in your own workflows; `--as project` or `--as subflow` answers beforehand. AI-NO must be running. For the Docker edition add
`--url http://127.0.0.1:8080`; the script then asks for your account.

This opens the editor at http://127.0.0.1:8900 (the API is documented at `/docs`). Projects, datasets and results are stored in
`~/.aino` (change it with `--data-dir`); `--port` and `--no-browser` are also available.
Workflows run in a background process on your computer.

## Architecture

```
┌──────────────┐     HTTP      ┌──────────────┐     Celery     ┌──────────────┐
│ React web UI │ ───────────►  │   FastAPI    │ ────────────►  │ Celery Worker│
│  (Node Ed.)  │               │  (async API) │               │  (sync exec) │
└──────────────┘               └──────────────┘               └──────┬───────┘
                                                                     │
                                          ┌──────────────────────────┤
                                          │                          │
                                     ┌────▼─────┐            ┌──────▼──────┐
                                     │PostgreSQL│            │  .pkl files  │
                                     │  (DB)    │            │  (artifacts) │
                                     └──────────┘            └─────────────┘
```

### Two-Phase Repository Architecture

- **API layer** (async): `db/sql/repositories/` — CRUD, never touches `.pkl` files
- **Engine layer** (sync): `engine/repositories/execution.py` — `.pkl` I/O + DB reads during execution
- Each Celery worker thread creates its own sync DB session via `get_sync_session()`

## Project Structure

```
src/app/
├── api/v1/endpoints/         # FastAPI route handlers
│   ├── auth.py               # Register, login, refresh, logout
│   ├── nodes.py              # Unified node CRUD (POST /v1/nodes/)
│   ├── workflows.py          # Workflow CRUD + run trigger
│   ├── components.py         # Component catalog sync
│   ├── projects.py           # Project management
│   ├── io.py                 # Import/export (JSON)
│   ├── health.py             # Health check
│   └── _helpers.py           # Shared node creation logic
├── core/                     # Auth, config, middleware, security
│   ├── auth.py               # JWT authentication
│   ├── config.py             # Settings from env vars
│   ├── components.json       # Component definitions (source of truth)
│   ├── middleware.py          # CORS, rate limiting, security headers
│   └── security.py           # Password hashing, JWT tokens
├── engine/                   # ML execution engine
│   ├── base_node.py          # BaseNode — extracts metadata, stores params
│   ├── schemas.py            # NodePayload, NodeContext DTOs
│   ├── exceptions.py         # Engine error hierarchy
│   ├── validation.py         # Node parameter validation
│   ├── action_mixin.py       # ActionMixin for action nodes
│   ├── dag.py                # DAG builder, order of the nodes, hashing
│   ├── utils.py              # NodeNameHandler, PayloadBuilder
│   ├── configs/
│   │   ├── registry.py       # NODE_REGISTRY — the engine's view of components.json
│   │   ├── defaults.py       # sklearn class refs + default params
│   │   └── const_.py         # SAVING_DIR, base_dir
│   ├── model/                # Model nodes
│   │   ├── model.py          # Model creation (sklearn instantiation)
│   │   ├── fit.py            # ModelFitter (sklearn .fit())
│   │   ├── predict.py        # ModelPredictor (sklearn .predict())
│   │   └── evaluator.py      # Evaluator (metrics)
│   ├── preprocessing/        # Preprocessor nodes
│   │   ├── preprocessor.py   # Preprocessor creation
│   │   ├── fit.py            # FitPreprocessor
│   │   ├── transform.py      # Transform
│   │   └── fit_transform.py  # FitTransform (multi-output)
│   ├── nets/                 # Neural network nodes
│   │   ├── base_layer.py     # BaseLayer (shared by layer nodes)
│   │   ├── sequential.py     # SequentialNet (chain builder)
│   │   ├── compile.py        # CompileModel
│   │   ├── fit.py            # FitNet (training)
│   │   ├── network.py        # Network: layers, training and prediction in PyTorch
│   │   ├── features.py       # FeatureExtractor (network → features for a classic model)
│   │   ├── dnn_layers.py     # Dense, Dropout, BatchNormalization
│   │   └── cnn_layers.py     # Conv2D, MaxPooling2D
│   ├── other/
│   │   ├── dataLoader.py     # DataLoader (datasets, CSV, images, pkl)
│   │   ├── train_test_split.py
│   │   └── custom.py         # Joiner, Splitter, Node Saver / Loader
│   └── repositories/
│       ├── execution.py      # EnginePersistence (sync .pkl + DB)
│       └── db.py             # get_sync_session, NodeModel, ComponentModel
├── db/sql/
│   ├── models/               # SQLAlchemy ORM models
│   │   ├── user.py           # User (email, hashed_password)
│   │   ├── project.py        # Project
│   │   ├── node.py           # Node (in_ports, gui_meta as JSONB)
│   │   ├── workflow.py       # Workflow, WorkflowRun, WorkflowStep
│   │   ├── workflow_snapshot.py  # Versioned workflow snapshots
│   │   ├── component.py      # Component (category_id FK)
│   │   ├── execution_cache.py
│   │   └── refresh_token.py  # RefreshToken (DB-stored for revocation)
│   └── repositories/         # Async CRUD (API layer)
│       ├── node.py           # NodeRepository (CRUD, upsert, delete_with_files)
│       ├── component.py      # ComponentRepository (sync catalog)
│       └── user.py           # UserRepository
├── services/
│   └── node_service.py       # NODE_CLASS_REGISTRY + execute_node()
├── tasks/
│   └── workflow.py           # Celery task: DAG execution with ThreadPoolExecutor
└── celery_app.py             # Celery app configuration
```

## Node System

### Port-Based Connections

Nodes communicate through **port references** instead of parent/child relationships:

```json
"in_ports": {"Model": "<model id>:model", "X": "<splitter id>:x_train", "y": "<splitter id>:y_train"}
```

Format: `"input key": "node_id:output key"` — the `key`s of the ports in `components.json`.

### Unified Node Endpoint

All node types are created through a single endpoint:

```
POST /api/v1/nodes/?project_id={id}&workflow_id={id}
```

- `node_name`: Node name (e.g., `"data_loader"`, `"linear_regression"`)
- `params`: Node-specific data (dataset name, model params, etc.)
- `in_ports`: What is connected to each input (dict)
- `gui_node_data`: Frontend metadata (position, display name, selected output)

A node's `type` and `task` are not stored: they follow from its `node_name` through `NODE_REGISTRY`,
which maps it to the correct engine class. A `type` sent with a node is ignored.

### Node Registry

`core/components.json` is the one description of every node. Each entry has:

```json
{
  "component_id": 4,
  "display_name": "Ridge Regression",
  "description": "...",
  "name": "ridge",
  "type": "create_model",
  "family": "linear_models",
  "task": "regression",
  "inputs": null,
  "outputs": [{"name": "Model", "ports": [{"key": "model", "name": "model", "type": "node"}]}],
  "parameters": [{"name": "alpha", "type": "float", "default": 1.0}]
}
```

- `type`: the engine class that runs it (a key of `NODE_CLASS_REGISTRY`); a node's `type` in the
  API is the same value. Inside the engine it is called `node_type`
- `family`: what kind of node it is; it groups the Models and Prepare data sections of the palette
- `ports[].key`: identifies the port and never changes (an input's is what `in_ports` uses);
  `ports[].name` is only for showing
- `parameters[].default`: what a new node starts with
- `parameters[].advanced`: `true` for a rarely changed one, shown in the closed Advanced section

`engine/configs/registry.py` builds `NODE_REGISTRY` from it (`node_type`, `category`, `task`,
`defaults`, and the `metadata` a model or preprocessor keeps in its params). Nothing else lists
nodes; `test_every_node_is_described_completely` checks that no field is missing.

### Execution Flow

1. Client sends `POST /v1/nodes/` with `node_name` and `in_ports`
2. `_helpers.py` resolves `node_name` → `NODE_REGISTRY` → `node_type` + `metadata`
3. Node is saved to DB with `in_ports` (no execution yet)
4. Client triggers workflow via `POST /workflows/{id}/run`
5. `WorkflowExecutor` hands the run to a worker, which builds the DAG from port connections and starts each node as soon as the nodes before it have finished
6. Each node's `execute()` loads upstream data via `EnginePersistence.load_port()`
7. Results saved to `.pkl` files + DB via `EnginePersistence.save_result()`

### Engine Execution

```python
# services/node_service.py
NODE_CLASS_REGISTRY = {
    "data_loader": DataLoader,
    "create_model": Model,
    "fit_model": FitModel,
    "predict": Predict,
    "evaluate": Evaluate,
    "create_preprocessor": Preprocessor,
    "fit_preprocessor": FitPreprocessor,
    "transform": Transform,
    "fit_transform": FitTransform,
    "create_input": InputLayer,
    "dense": DenseLayer,
    "conv2d": Conv2DLayer,
    "sequential": SequentialNet,
    "compile": CompileModel,
    "fit_net": FitNet,
    # ... more
}
```

Each engine class extends `BaseNode`. The `__init__` extracts metadata (`project_id`, `workflow_id`, `in_ports`) and stores remaining kwargs as `self.params`. The `execute()` method performs the actual work.

### Node ID Generation

Ids are UUIDv7 strings: unique across computers, so projects created locally can later be synced, and sortable by creation time.

## API Endpoints

### Authentication
| Method | Endpoint | Description |
|--------|----------|-------------|
| POST | `/api/v1/auth/register` | Create user account |
| POST | `/api/v1/auth/login` | Login (returns access + refresh tokens) |
| POST | `/api/v1/auth/refresh` | Refresh access token (revokes old refresh) |
| POST | `/api/v1/auth/logout` | Revoke refresh token |

### Nodes
| Method | Endpoint | Description |
|--------|----------|-------------|
| POST | `/api/v1/nodes/` | Create any node type (unified) |
| GET | `/api/v1/nodes/{id}` | Get node |
| PUT | `/api/v1/nodes/{id}` | Update node (merges gui_meta, selected_output) |
| PUT | `/api/v1/nodes/?project_id={id}` | Save edits of several nodes at once |
| DELETE | `/api/v1/nodes/{id}` | Delete node + .pkl files |
| DELETE | `/api/v1/nodes/` | Clear all nodes in project/workflow |

### Workflows
| Method | Endpoint | Description |
|--------|----------|-------------|
| POST | `/api/v1/workflows/` | Create workflow |
| GET | `/api/v1/workflows/` | List workflows |
| PATCH | `/api/v1/workflows/{id}` | Update workflow |
| DELETE | `/api/v1/workflows/{id}` | Delete workflow |
| POST | `/api/v1/workflows/{id}/run` | Trigger background execution |
| POST | `/api/v1/workflows/{id}/clone` | Clone workflow (new node IDs + port remapping) |
| GET | `/api/v1/workflows/{id}/snapshots` | List snapshots |
| POST | `/api/v1/workflows/{id}/snapshots` | Save snapshot |
| POST | `/api/v1/workflows/{id}/snapshots/restore` | Restore snapshot (new node IDs + port remapping) |

### Subflows
| Method | Endpoint | Description |
|--------|----------|-------------|
| GET | `/api/v1/subflows/` | List subflows, each with its latest version |
| POST | `/api/v1/subflows/` | Create a subflow; it is also a project, so nodes and runs use the project endpoints |
| GET | `/api/v1/subflows/{id}` | Versions, and what stops or warns about publishing |
| POST | `/api/v1/subflows/{id}/publish` | Keep the subflow as its next version |
| DELETE | `/api/v1/subflows/{id}/versions/{number}` | Delete a published version that no workflow uses |
| GET | `/api/v1/subflows/{id}/versions/{number}` | A published version with its nodes and their settings |
| POST | `/api/v1/subflows/{id}/use` | Add a version of the subflow to a workflow as one node |
| POST | `/api/v1/subflows/{id}/copy` | Make another subflow of the canvas, a published version, or a saved one |
| POST | `/api/v1/subflows/from-nodes` | Make a subflow of chosen nodes, and optionally use it in their place |
| GET | `/api/v1/subflows/{id}/uses` | Where the subflow is used, and what updating would cut |
| POST | `/api/v1/subflows/{id}/update-uses` | Move every use to a version, except in workflows that are running |
| GET / POST | `/api/v1/nodes/{id}/subflow-update` | See what a newer version changes in one place, or use it there |
| POST | `/api/v1/nodes/{id}/reset-params` | In a used subflow: put back the subflow's settings in one of its nodes |
| POST | `/api/v1/nodes/{id}/unpack` | Turn a subflow in a workflow into ordinary nodes |

### Runs
| Method | Endpoint | Description |
|--------|----------|-------------|
| POST | `/api/v1/workflows/{project_id}/{id}/run` | Start a run |
| GET | `/api/v1/workflows/runs/{run_id}/stream` | Follow a run live (server-sent events) |
| GET | `/api/v1/workflows/runs/{run_id}` | Run status |
| POST | `/api/v1/workflows/runs/{run_id}/cancel` | Cancel; a second call stops it at once |
| GET | `/api/v1/workflows/{project_id}/{id}/results` | Latest result of every node |

### Components
| Method | Endpoint | Description |
|--------|----------|-------------|
| GET | `/api/v1/components/` | List components |
| GET | `/api/v1/components/{id}` | Get component |
| GET | `/api/v1/components/category/{category}` | Components of one palette section |

The catalog is `src/app/core/components.json`, read only: it comes with each version.

### Projects & I/O
| Method | Endpoint | Description |
|--------|----------|-------------|
| POST | `/api/v1/projects/` | Create project |
| GET | `/api/v1/projects/` | List projects |
| POST | `/api/v1/io/export-project` | Export a project as JSON |
| POST | `/api/v1/io/import-project` | Import an exported project |

## Docker Deployment

```bash
cd src/docker
docker compose up -d
```

To let the worker train on an NVIDIA GPU (the first build downloads a few gigabytes):

```bash
docker compose -f docker-compose.yml -f docker-compose.gpu.yml up -d --build celery-worker
```

To have plain `docker compose up` do this every time on a computer with a GPU, put this in
`src/docker/.env`:

```
COMPOSE_PATH_SEPARATOR=,
COMPOSE_FILE=docker-compose.yml,docker-compose.gpu.yml
```

**Services:**
| Service | Port | Purpose |
|---------|------|---------|
| fastapi | 8000 | API server |
| celery-worker | — | Background task execution |
| celery-beat | — | Periodic task scheduler |
| flower | 5555 | Celery monitoring |
| postgres | 5432 | Database |
| rabbitmq | 5672/15672 | Message broker |
| redis | 6379 | Cache + result backend |
| qdrant | 6333/6334 | Vector database |
| nginx | 8080 | Reverse proxy |

## Development

### Setup

```bash
cd src
pip install -e ".[dev]"
```

### Commands

```bash
# Lint
ruff check src/app/engine

# Auto-fix
ruff check --fix <path>

# Tests (requires running DB)
pytest

# Dev server
uvicorn app.main:app --reload --host 0.0.0.0 --port 8000

# Apply migrations
alembic upgrade head

# Celery worker
celery -A celery_app worker --loglevel=info -Q default,workflow_queue
```

## Key Conventions

- **`in_ports`**: `dict[str, str]` — keys are input port `key`s from `components.json`, values are `"node_id:output key"`
- **Input port keys** are written as they were first saved (`"Model"`, `"Fitted Model"`, `"Data"`, `"X"`, `"y"`)
- **`type`** in API responses comes from `node_name` → `NODE_REGISTRY` → `node_type` → `NODE_CLASS_REGISTRY`; it is not stored
- **`selected_output`** stored in `params` for multi-output nodes (e.g., DataLoader has 3 output groups)
- **`gui_meta`** stores `location_x`, `location_y`, `displayed_name`, and the port set shown on the node (`input_group`, `output_group`), and `direction`, the side its outputs are on (no `children`/`parent`)
- **Engine classes** are synchronous, called via `asyncio.to_thread()` for async endpoints
- **`self.params`** contains remaining kwargs after BaseNode extracts metadata + user hyperparams merged with defaults
- **Refresh tokens**: login/refresh revokes ALL previous non-revoked tokens (one active token per user)

## License

AI-NO is free to use under the [Elastic License 2.0](LICENSE). Its source code is available, but it is not an
"open source" license. In short:

- **You may** use AI-NO for anything, including paid work in a company, change it, and share it. The license puts
  no conditions on the models you train and the results you get.
- **You may not** offer AI-NO, or a changed version of it, to others as a hosted or managed service (SaaS).

If you share a copy, keep the license and copyright notices with it, and say so if you changed it. This is only a
summary: the license itself is what counts. Versions published before this change were under the
[MIT License](LICENSE-MIT.txt), and those copies stay under it. Third-party files keep their own licenses.

[![Ask DeepWiki](https://deepwiki.com/badge.svg)](https://deepwiki.com/MoNafea01/AI-NO)
