# AI-NO: Node-Based Machine Learning Workflow System

AI-NO lets you build, run and compare machine learning pipelines by connecting nodes in a visual editor. It is an
application that runs on your own computer: no account, database server or Docker needed.

[![Watch the video: from a photo to an answer with AI-NO](https://i.ytimg.com/vi/2kbdaurolvE/maxresdefault.jpg)](https://www.youtube.com/watch?v=2kbdaurolvE)

[Watch the video](https://www.youtube.com/watch?v=2kbdaurolvE) (3:45) · [Download for Windows](https://github.com/MoNafea01/AI-NO/releases/latest)

## Overview

- **Editor**: a React web UI, opened in your browser and served by the app itself (`src/web`)
- **API**: FastAPI (async) + SQLAlchemy + Alembic
- **Engine**: runs the nodes, with scikit-learn and PyTorch

The same code comes in two editions:

| | Local (what users run) | Server |
|---|---|---|
| Database | SQLite, one file | PostgreSQL |
| Runs | a worker process on the computer | Celery workers, with RabbitMQ |
| Users | one, without sign-in | accounts (JWT) |
| Files | `~/.aino`, or `~/.aino-dev` from the source code | a Docker volume |
| Start | the installer, or `python -m app.local` | Docker Compose |

The server edition also runs at https://ai-no-blue.vercel.app, where workflows can be edited but not run. The local app can
[sign in](#signing-in) to it. How it is started decides which server that is, and both can be open at the same time:

| | Server | Projects |
|---|---|---|
| Installed | https://ai-no-blue.vercel.app | `~/.aino` |
| `python -m app.local`, for development | `http://localhost:8000`, the Docker one below | `~/.aino-dev` |

## Using a Trained Model

An **inference flow** answers other programs with what you trained, and never trains itself. Select the node that trained the model or
predicts, choose **Create inference flow**, try it with the sample, and **Publish**. You get an address and a key:

```bash
curl "http://127.0.0.1:8900/api/v1/predict/iris" \
  -H "Authorization: Bearer YOUR_KEY" \
  -H "Content-Type: application/json" \
  -d '{"rows": [[5.1, 3.5, 1.4, 0.2]]}'
```

It answers programs on the same computer while AI-NO is open. The **Endpoint** tab of the flow has examples with your own columns, also
for images, and the versions you published: use an earlier one again, or copy one to a new flow with its own address. In its
**Examples** tab, add images or rows whose right answer you know, and publishing tells you if the new version does worse. They can also come from the test part of the training. The **Monitoring** tab shows how many requests came, how fast they were answered, what failed and what the model answered. How it works: [docs/endpoints.md](docs/endpoints.md).

## Windows Installer

The installer needs no Python. It asks for PyTorch, which only neural networks need: the CPU version, the NVIDIA GPU
version (2.3 GB), or not now. This can be changed later in Settings. A download that was interrupted, also by closing
or updating AI-NO, goes on at the next start; **Cancel** deletes it. AI-NO then opens in a window of its own, or in the browser on
a Windows without WebView2, and closing the window closes it. To build it (needs [Inno Setup 6](https://jrsoftware.org/isinfo.php)
and the built web UI, see below):

```bash
python installer/build.py
```

The result is `installer/dist/AI-NO-Setup-<version>.exe`. It is not signed yet, so Windows warns about an unknown publisher.

An installed AI-NO looks for a new version on GitHub each time it opens (Settings, About, does so at any time). It shows
what is new, and after a click on **Update** it downloads the installer, checks it, closes, installs and opens again.

A new version publishes itself. In the pull request, set `__version__` in `src/app/__init__.py` and say what is new in
`CHANGELOG.md`. Once that is on `main` and the tests pass there, GitHub builds the installer, tries it, and makes the
tag and the release (`.github/workflows/release.yml`). Without a new number, nothing is published.

## Signing In

AI-NO works without an account. **Guest** at the bottom of the side bar signs in to a server or creates an account there; it then shows
your first name. The light next to it is green when everything is synced, an empty ring while something is being sent or
the server can't be reached, and red when a project needs you. **Settings** has your name, password and recovery
question, and **About** has the version of AI-NO on this computer and on the server. **Work offline** in the same menu stops syncing and
looking for updates by itself until you choose **Go online**; your projects work as always, and what changed is synced then. While AI-NO is open, changes of
synced projects show within a few seconds. A project stays on
this computer until you choose **Sync…** in its menu. **Settings**, **Sync** can also do that for every new project, and for
all that are on this computer, and shows how many are done. Then its workflows, nodes and settings are the same on the server and
on every computer where you sign in; results, models, history and data files are not sent. If the server runs workflows,
**This computer** next to **Run** can be changed to **Server**: a run then sends the data files it needs, after asking you, and its
results stay on the server, where you see and download them from the same editor. If the server also
answers programs with its models, the **Inference** tab shows the flows that are there, before those of this computer. **Create inference flow** can also make one there of a model that was
trained on this computer: the server gets a copy of the model, but not your data file. If a project was changed in two
places before it could be synced, AI-NO asks which one to keep, or keeps both.

The table at the top says which server it is. To use another, write its address in `server.env` in the folder of the
projects (`~/.aino` or `~/.aino-dev`) and open AI-NO again. It has to start with `https://`, unless it is on the same computer:

```
SERVER_URL=https://aino.example.com
```

## Run Locally

To run it from the source code, with Python 3.12. Build the web UI once (needs Node.js), and again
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

This opens the editor at http://127.0.0.1:8900, or the next free port (the API is documented at `/docs`). Projects,
datasets and results are stored in `~/.aino-dev` (change it with `--data-dir`); `--port` and `--no-browser` are also available.
Workflows run in a background process on your computer.

**Training on an NVIDIA GPU.** On Windows the command above installs a PyTorch that only
uses the CPU. Replace it once with the GPU build, which also downloads the libraries of NVIDIA, and start AI-NO
again. The GPU is then used automatically; Settings can choose the CPU or the GPU for all networks:

```bash
pip install torch==2.16.0+cu132 --extra-index-url https://download.pytorch.org/whl/cu132
```

**Examples.** Press Examples on the projects page and choose one:

- **Iris flowers**: split the data, scale it, train a classifier, predict and measure.
- **Fashion-MNIST**: recognise ten kinds of clothes with a neural network and a support vector
  classifier, and compare them. Its 2000 photos come with AI-NO, from
  [Zalando's dataset](https://github.com/zalandoresearch/fashion-mnist) (MIT licence).
- **Garbage classification**: recognise images in three ways: a neural network, a support vector
  classifier, and a hybrid of both. It asks for a zip file with one folder of images per class.

`python examples/garbage_classification.py <folder of class folders>` makes the garbage example from a
folder instead. It can also make three published subflows to use in your own workflows; `--as project`
or `--as subflow` chooses beforehand. AI-NO must be running. For the Docker edition add
`--url http://127.0.0.1:8080`; the script then asks for your account.

## Architecture

The local edition, which is what users run. Everything is on one computer:

```
┌──────────────┐   HTTP    ┌──────────────┐  start a run  ┌────────────────┐
│ React web UI │ ────────► │   FastAPI    │ ────────────► │ Worker process │
│  (browser)   │ ◄──────── │ (async API)  │               │    (engine)    │
└──────────────┘  live run └──────┬───────┘               └───────┬────────┘
                  progress        │                               │
                                  └───────────────┬───────────────┘
                                                  │
                                    ┌─────────────▼─────────────┐
                                    │          ~/.aino          │
                                    │  SQLite file and results  │
                                    └───────────────────────────┘
```

The server edition runs the same API and engine, with other parts around them:

```
┌──────────────┐   HTTP    ┌──────────────┐   RabbitMQ    ┌────────────────┐
│ React web UI │ ────────► │   FastAPI    │ ────────────► │ Celery workers │
│  (browser)   │  (nginx)  │ (async API)  │               │    (engine)    │
└──────────────┘           └──────┬───────┘               └───────┬────────┘
                                  │                               │
                                  └───────────────┬───────────────┘
                                                  │
                                    ┌─────────────▼─────────────┐
                                    │  PostgreSQL, and results  │
                                    │     in a Docker volume    │
                                    └───────────────────────────┘
```

### Two-Phase Repository Architecture

- **API layer** (async): `db/sql/repositories/` — CRUD, never touches `.pkl` files
- **Engine layer** (sync): `engine/repositories/execution.py` — `.pkl` I/O + DB reads during execution
- The worker (local process or Celery) is a separate process. Each of its threads creates its own sync DB session via
  `get_sync_session()`
- What passes between nodes is kept as `.pkl`. What a user saves or downloads gets the format of its kind: networks `.pth`,
  tables `.csv`, images `.npz`, scores `.json`, everything else `.joblib`. Several outputs of a node together are a `.zip` of these

## Project Structure

```
installer/                    # Builds the Windows installer
src/
├── web/                      # The editor (React + TypeScript), built into src/app/web
├── docker/                   # The server edition: Dockerfile, Compose files, nginx
├── examples/                 # Scripts that build example projects through the API
├── tests/                    # engine/ and api/ need no database; integration/ does
├── server/                   # Only for the server edition, and not in what users install:
│                             # accounts, sign-in, PostgreSQL and Celery. It imports app/
└── app/                      # What users install
    ├── local.py              # Starts the local edition
    ├── main.py               # Its FastAPI app
    ├── application.py        # The parts of it that the server uses too
    ├── api/v1/endpoints/     # Route handlers: nodes, workflows, projects, subflows, files, …
    ├── core/                 # Settings, ownership checks, safe paths
    │   └── components.json   # The catalog: the one description of every node
    ├── db/sql/
    │   ├── models/           # Project, Workflow, Node, SubflowVersion, SavedNode, User, …
    │   ├── repositories/     # Async CRUD for the API
    │   └── alembic/          # Migrations, for both databases
    ├── engine/
    │   ├── runner.py         # Runs one workflow
    │   ├── dag.py            # Order of the nodes, and the hashes of their results
    │   ├── workflow_executor.py  # Creates a run and hands it to a worker
    │   ├── compute.py        # CPU or GPU, and which PyTorch is there
    │   ├── configs/          # NODE_REGISTRY, built from components.json; ports; defaults
    │   ├── model/            # Create, train, predict and evaluate scikit-learn models
    │   ├── preprocessing/    # Scalers, encoders and other preprocessors
    │   ├── nets/             # Neural networks in PyTorch
    │   ├── other/            # Load, split and join data; save and load nodes
    │   └── repositories/     # Sync: results on disk, saved results, file formats
    └── services/
        ├── node_service.py   # NODE_CLASS_REGISTRY + execute_node()
        ├── local_runner.py   # The worker process of the local edition
        ├── local_edition.py  # Its single user, and its guard against other websites
        ├── torch_setup.py    # Downloads PyTorch for an installed copy
        ├── projects/         # What a project is; synchronising, copying, exporting and deleting it
        └── subflows/         # Publishing, using and updating subflows, and making them out of nodes
```

[AGENTS.md](AGENTS.md) describes the rules and decisions behind each part.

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
- `location_x`, `location_y`, `displayed_name`, `direction`, …: how the editor shows it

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
  "type": "model",
  "family": "linear_models",
  "task": "regression",
  "inputs": null,
  "outputs": [{"name": "Model", "ports": [{"key": "model", "name": "model", "type": "model"}]}],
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
4. Client triggers workflow via `POST /v1/workflows/{project_id}/{id}/run`
5. `WorkflowExecutor` hands the run to a worker (a local process, or Celery on the server), which builds the DAG from port connections and starts each node as soon as the nodes before it have finished
6. Each node's `execute()` loads upstream data via `EnginePersistence.load_port()`
7. Results saved to `.pkl` files + DB via `EnginePersistence.save_result()`

### Engine Execution

`NODE_CLASS_REGISTRY` in `services/node_service.py` maps each `type` of the catalog to its engine class:

```python
NODE_CLASS_REGISTRY = {
    "data_loader": DataLoader,
    "model": Model,
    "fit_model": FitModel,
    "predict": Predict,
    "evaluate": Evaluate,
    "preprocessor": Preprocessor,
    "fit_transform": FitTransform,
    "dense": "DenseLayer",  # by name: loaded only when a network node runs, as it needs PyTorch
    "fit_net": "FitNet",
    # ... more
}
```

Each engine class extends `BaseNode`. The `__init__` extracts metadata (`project_id`, `workflow_id`, `in_ports`) and stores remaining kwargs as `self.params`. The `execute()` method performs the actual work.

### Node ID Generation

Ids are UUIDv7 strings: unique across computers, so projects created locally can later be synced, and sortable by creation time.

## API Endpoints

The most used ones; `/docs` lists them all.

### Authentication (server edition only)
| Method | Endpoint | Description |
|--------|----------|-------------|
| POST | `/api/v1/auth/register` | Create user account |
| POST | `/api/v1/auth/login` | Login (returns access + refresh tokens) |
| POST | `/api/v1/auth/refresh` | Refresh access token (revokes old refresh) |
| POST | `/api/v1/auth/logout` | Revoke refresh token |
| GET, PUT | `/api/v1/auth/me` | Email and name of the account; change the name |
| PUT | `/api/v1/auth/password` | Change the password (signs out the other devices) |
| PUT | `/api/v1/auth/recovery` | Choose another recovery question; needs the password |
| POST | `/api/v1/auth/recovery/question` | The question to answer after forgetting the password |
| POST | `/api/v1/auth/recovery/reset` | Answer it and set a new password |

### Nodes
| Method | Endpoint | Description |
|--------|----------|-------------|
| POST | `/api/v1/nodes/` | Create any node type (unified) |
| GET | `/api/v1/nodes/{id}` | Get node |
| PUT | `/api/v1/nodes/{id}` | Update node (merges gui_meta, selected_output) |
| PUT | `/api/v1/nodes/?project_id={id}` | Save edits of several nodes at once |
| DELETE | `/api/v1/nodes/{id}` | Delete node + .pkl files |
| GET | `/api/v1/nodes/{id}/result` | Preview of what the node last produced |
| GET | `/api/v1/nodes/{id}/download?port=` | Download what the node last produced, whole. With several `port`s: a zip file of them, which a Loader can open again |
| DELETE | `/api/v1/nodes/clear-workflow/` | Delete all nodes of a workflow |
| GET / POST | `/api/v1/nodes/saved` | List saved results, or save the result of a node: one output, or several together (`ports`) |
| GET | `/api/v1/nodes/saved/{id}/download` | Download a saved result |

### Workflows
| Method | Endpoint | Description |
|--------|----------|-------------|
| POST | `/api/v1/workflows/{project_id}/` | Create workflow |
| GET | `/api/v1/workflows/{project_id}/` | List workflows |
| GET | `/api/v1/workflows/{project_id}/{id}` | Get workflow with its nodes |
| PUT | `/api/v1/workflows/{project_id}/{id}` | Update workflow |
| DELETE | `/api/v1/workflows/{project_id}/{id}` | Delete workflow |
| POST | `/api/v1/workflows/{project_id}/{id}/clone` | Clone workflow (new node IDs + port remapping) |
| GET | `/api/v1/workflows/{project_id}/{id}/snapshots` | List saved versions |
| POST | `/api/v1/workflows/{project_id}/{id}/snapshots` | Save a version |
| POST | `/api/v1/workflows/{project_id}/{id}/snapshots/{snapshot_id}/restore` | Restore a version |
| DELETE | `/api/v1/workflows/{project_id}/{id}/snapshots/{snapshot_id}` | Delete a version |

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

### Inference
| Method | Endpoint | Description |
|--------|----------|-------------|
| GET / POST | `/api/v1/inference/` | List inference flows, or create an empty one; it is also a project |
| POST | `/api/v1/inference/from-training` | Make one from a training workflow |
| POST | `/api/v1/inference/{id}/publish` | Keep the flow as its next version |
| GET / PATCH | `/api/v1/inference/{id}/endpoint` | Its address and state; rename, stop or start it, or answer with another version (local edition only) |
| GET | `/api/v1/inference/{id}/endpoint/monitoring?hours=24` | What it did in the last 24, 168 or 720 hours (local edition only) |
| POST | `/api/v1/inference/{id}/versions/{number}/copy` | A new flow from a version, published with its own address and key |
| POST | `/api/v1/predict/{name}` | What programs call, with the key: rows as JSON, or an image (local edition only) |

### Runs
| Method | Endpoint | Description |
|--------|----------|-------------|
| POST | `/api/v1/workflows/{project_id}/{id}/run` | Start a run |
| GET | `/api/v1/workflows/runs/{run_id}/stream` | Follow a run live (server-sent events) |
| GET | `/api/v1/workflows/runs/recent` | The latest runs of all projects: progress, scores or failure |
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

### Settings
| Method | Endpoint | Description |
|--------|----------|-------------|
| GET / PUT | `/api/v1/compute/device` | What networks train on: automatic, CPU or GPU |
| GET | `/api/v1/installation/` | Which PyTorch an installed copy has (local edition only) |
| PUT | `/api/v1/installation/torch` | Download the CPU or GPU version, or remove it (local edition only) |

### Projects & I/O
| Method | Endpoint | Description |
|--------|----------|-------------|
| POST | `/api/v1/projects/` | Create project |
| GET | `/api/v1/projects/` | List projects |
| POST | `/api/v1/files/` | Upload a dataset (csv, tsv, xlsx, or a zip of image folders) |
| POST | `/api/v1/io/export-project` | Export a project as JSON |
| POST | `/api/v1/io/import-project` | Import an exported project |

## Docker Deployment

For the server edition only. Each folder in `src/docker/env` has a `.env.example`: copy it to `.env` next to it and
change the passwords, once:

```bash
cd src/docker/env
for name in app postgres rabbitmq; do cp -n $name/.env.example $name/.env; done
```

`src/server/.env.example` lists the other settings that `env/app/.env` can have. Then:

```bash
cd src/docker
docker compose up -d
```

AI-NO is then at http://127.0.0.1:8080.

A server does not run workflows unless it is told to: it keeps and edits them, and users run them on their own
computers. To let it run them, put `ALLOW_RUNS=true` in `src/docker/env/app/.env` and run `docker compose up -d` again.

A server that runs workflows can also answer programs with what was trained on it: its page then has **Inference**, as
AI-NO on your computer does. The `serving` container keeps the published models in memory and uses the CPU. A user can have
5 endpoints running, and each takes 8 requests at the same time; `ENDPOINTS_PER_USER` and `REQUESTS_PER_ENDPOINT` change
that. On a server that others reach, put HTTPS in front of nginx, or the keys can be read on the way.

To let the worker train on an NVIDIA GPU (the first build downloads a few gigabytes):

```bash
docker compose -f docker-compose.yml -f docker-compose.gpu.yml up -d --build celery-worker
```

Settings > Compute on the server's page then names the GPU, once the worker has started. AI-NO on your computer shows it
too, but what you run there uses that computer.

To have plain `docker compose up` do this every time on a computer with a GPU, put this in
`src/docker/.env`:

```
COMPOSE_PATH_SEPARATOR=,
COMPOSE_FILE=docker-compose.yml,docker-compose.gpu.yml
```

To work on the server's code without building the image after every change:

```bash
docker compose -f docker-compose.yml -f docker-compose.dev.yml up -d
```

The containers then run the code of `src/app` and `src/server`, and restart by themselves after a change to it. Build
(`--build`) the first time, and after a change to `requirements.txt` or the Dockerfile. The editor is the one that
`npm run build` left in `src/app/web`. New migrations run by themselves too.

Without the second file, the containers keep the code they were built with: after a change or a `git pull`, run
`docker compose up -d --build`.

The second file also turns running on. To see the server without it, set `ALLOW_RUNS=false` in `src/docker/.env`.

### A public address for your models

To let programs on other computers ask the published models of your Docker server, for a test or a demo, without a domain or an
open port. It uses [ngrok](https://ngrok.com), with a free account of your own:

1. Copy your authtoken from the ngrok dashboard to `src/docker/.env` (if it is not there, copy `.env.example` next to it):

   ```
   NGROK_AUTHTOKEN=<your token>
   ```

   `NGROK_URL=https://<your ngrok domain>` chooses the address, if you have one there.
2. In `src/docker`, run `docker compose --profile public up -d`.
3. `docker compose logs ngrok` shows the address after `url=`. Use it in place of `http://127.0.0.1:8080`:

   ```bash
   curl "https://<your ngrok domain>/api/v1/predict/iris" \
     -H "Authorization: Bearer YOUR_KEY" \
     -H "Content-Type: application/json" \
     -d '{"rows": [[5.1, 3.5, 1.4, 0.2]]}'
   ```

`docker compose stop ngrok` ends it. It also stays off after the computer restarts, until you run step 2 again.

Only predictions are public, not the page, the accounts or the rest of the API. **Every endpoint that is running can then be asked
by whoever has its key**, and requests and answers pass through ngrok. A request can have 10 MB, and there are about 60 a minute for
each endpoint and 120 for all: `src/docker/nginx/public.conf` has these limits. The free plan of ngrok has
[its own](https://ngrok.com/docs/pricing-limits/free-plan-limits).

### The server on the internet

The repository is ready for [Vercel](https://vercel.com), with a database of [Neon](https://neon.com). Both have a
free plan; Vercel's is only for personal, non-commercial use. This server keeps accounts and projects. It runs nothing
and keeps no data files.

1. In Vercel, choose **Add New → Project** and import this repository. Leave the root folder and the preset as they are.
2. Under **Environment Variables**, add `SECRET_KEY` as a secret. Make one with
   `python -c "import secrets; print(secrets.token_urlsafe(48))"`. Then choose **Deploy**. This first try stops with
   "DATABASE_URL is missing".
3. In the project, open **Storage**, create a **Neon** database on the free plan in Frankfurt, with **Auth** off, and
   connect it to the project for **Production** only. Vercel then knows `DATABASE_URL` by itself.
4. Under **Deployments**, open the menu of the last one and choose **Redeploy**.

`https://<your project>.vercel.app/api/v1/health` then answers `"status":"ok"`. From then on, every merge to `main`
updates the tables and publishes the new version.

To count visits, turn on **Analytics** in the project on Vercel. The page reports only what kind of page was opened,
without ids of projects. Only a build on Vercel contains this: installed copies and other servers report nothing.

**Services:**
| Service | Port | Purpose |
|---------|------|---------|
| fastapi | — | API server |
| serving | — | The API of inference flows, and the published models |
| celery-worker | — | Background task execution |
| celery-beat | — | Periodic task scheduler (no periodic tasks yet) |
| flower | 5555 | Celery monitoring |
| postgres | 5432 | Database |
| rabbitmq | 5672/15672 | Message broker |
| redis | 6379 | Celery result backend (runs keep their status in PostgreSQL) |
| qdrant | 6333/6334 | Vector database (not used yet) |
| nginx | 8080, and 8000 (this computer only) | Reverse proxy: the address to use |
| ngrok | — | The public address, only with `--profile public` |

## Development

### Setup

```bash
cd src
pip install -e ".[dev]"
```

### Commands

From `src/`:

```bash
# Lint and formatting (both are checked by CI)
ruff check app server
ruff format app server

# Tests. Without a database, those in tests/integration are skipped
pytest
TEST_DATABASE_URL="sqlite+aiosqlite:///test.db" pytest

# The local edition
python -m app.local
```

The editor, from `src/web/`:

```bash
npm run dev    # http://localhost:3000, uses the API of a running local edition
npm test
```

The server edition without Docker needs PostgreSQL and RabbitMQ, and the settings of `src/server/.env.example` in
`src/server/.env`:

```bash
# from src/
python -m server.migrate
uvicorn server.main:app --reload --port 8000
celery -A server.celery_app worker --loglevel=info -Q default,workflow_queue
```

## Key Conventions

- **`in_ports`**: `dict[str, str]` — keys are input port `key`s from `components.json`, values are `"node_id:output key"`
- **Input port keys** are written as they were first saved (`"Model"`, `"Fitted Model"`, `"Data"`, `"X"`, `"y"`)
- **`type`** in API responses comes from `node_name` → `NODE_REGISTRY` → `node_type` → `NODE_CLASS_REGISTRY`; it is not stored
- **`selected_output`** stored in `params` for multi-output nodes (e.g., DataLoader has 3 output groups)
- **`gui_meta`** stores `location_x`, `location_y`, `displayed_name`, and the port set shown on the node (`input_group`, `output_group`), and `direction`, the side its outputs are on (no `children`/`parent`)
- **Engine classes** are synchronous, and run in the threads of the worker process, never in the API
- **`self.params`** contains remaining kwargs after BaseNode extracts metadata + user hyperparams merged with defaults
- **Refresh tokens** (server edition): login/refresh revokes ALL previous non-revoked tokens (one active token per user)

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
