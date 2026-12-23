# AI-NO — Development Roadmap

## Current State (2026-12-20)

- **61 catalog components**: sklearn models, preprocessors, NN layers, actions, data/IO, custom
- **Two editions, one codebase**: local (`python -m app.local`: SQLite, no login, runs on the
  user's computer) and cloud (PostgreSQL, accounts, Celery). They do not talk to each other yet
- **Done towards sync**: UUID ids, dataset uploads, project export/import, result previews
- **Web UI**: React, one UI for both editions, served by the API itself
- **Missing**: installer, accounts inside the local app, sync, quota, billing, deployment

## How the Product Works

The user installs one application. It starts a local server and opens the UI in the browser.

| | Guest | Signed in, no quota left | Signed in, with quota |
|---|---|---|---|
| Build and run workflows on this computer | yes | yes | yes |
| Sync projects to the cloud | no | yes, up to the storage limit | yes, up to the storage limit |
| Run on our servers | no | no, offers to buy | yes |

- **No user types.** What an account may do follows from its balance, never from a `tier`
  column. A subscription or a purchase only adds to the balance.
- **Running locally is free and unlimited for everyone**, including guests and offline use.
- **Two separate quotas**: compute (seconds of server time) and storage (bytes synced).
- The server enforces quota. The UI only reflects it, since a local app can be modified.
- Signing in keeps the guest's projects. They are synced only if the user chooses to.
- Every run picks its runtime: *this computer* or *server*. The choice applies to the whole run.

## Delivery Order

### 1. Web UI (React)
- [x] One UI for both editions; `/health` → `mode` decides whether to show the login page
- [x] Projects, node editor, parameters, run / cancel, results, datasets, templates, snapshots
- [x] Live run updates over SSE (see *Progress*)
- [x] The server serves the built UI
- [x] Delete the Flutter app (`ai_gen/`)
- [x] Bug: after a run ends, a node can keep its "running" animation until the page is reloaded,
  although every node finished. Find whether the last update is lost on the server side (SSE) or
  in the UI, and add a test that follows a run to its end
- [x] Advanced parameters: the less common ones are marked `"advanced": true` in
  `components.json` and shown in a closed Advanced section. Every node with randomness has a
  `random_state` seed there (models, Data Loader, Network Builder, Network Fitter, Train Test
  Split); an empty seed gives a different result on every run

### Clean-up of the node catalog
- [x] 1. The catalog is served from `components.json`; no tables, no `sync-catalog`, no
  `component_id`, no `api_call`
- [x] 2. Drop `nodes.type` and `nodes.task`; take them from the registry by `node_name`
- [x] 3. One description per node: merge `registry.py` into `components.json`, with a test that
  every node is complete
- [x] 4. A stable `key` for each port, used by the UI and `ports.py` instead of positions and names.
- [x] Save outputs by key too (`"node_id:key"` instead of `"node_id:group:port"`), so that a
  node's outputs can be reordered
- [x] Drag a node's ports into another order, in the side panel
- [x] While a run lasts, only the flows it runs are locked; the others can be edited
- [x] One migration that creates every table, instead of the 15 from before the first release
- [x] Remove repository methods nothing calls (the async half of `ExecutionCacheRepository`,
  `delete_many`, `get_by_pk`, `get_by_node_name`, `create_step`, `update_step_status`,
  `delete_node_files`)

### Tidier cables ✅
- [x] Show a cable as two markers with the output's name, one at each end; pick one for an empty
  input from a list. Only the drawing changes, not the connection

### Undo and redo ✅
- [x] Take back single changes (Ctrl+Z, Ctrl+Shift+Z), kept in the browser tab; the versions in History stay apart

### Finding projects ✅
- [x] Filter the projects by model and by dataset, read from the nodes of their workflows

### File formats ✅
- [x] Save and download each result in the format of its kind: networks `.pth`, scikit-learn `.joblib`, tables `.csv`
  with their column names, images `.npz`

### 2. Installer
- [x] Windows application that needs no Python; data stays in `~/.aino` (`installer/`)
- [x] PyTorch is chosen while installing (CPU, NVIDIA GPU or not now) and can be changed in Settings
- [x] A window of its own instead of a browser tab. It shows the same local pages, not the website
- [x] The license is shown and has to be accepted, and is installed with those of the libraries
- [x] Opens in a few seconds, also the first time, and shows the logo moving while it starts and closes
- [x] Looks for a new version on GitHub when it opens, and installs it after a click. A new version number on `main` publishes the release by itself
- [ ] Sign it, so that Windows does not warn about an unknown publisher

### Server code apart from the app ✅
- [x] What a user installs (`src/app`) holds no server code. `src/server` has the accounts, sign-in, Celery and the
  PostgreSQL settings, and imports `src/app`, never the other way round. A test and the installer's build check it
- [x] The local `users` table keeps one row with an id and preferences, which owns the projects. Accounts and tokens are
  in tables that only the server has. When the local app gets accounts (step 4), it adds a small table for the linked one

### 3. Cloud deployment
- [ ] Domain, HTTPS, automated backups of database and files
- [ ] Object storage for artifacts and datasets instead of a local volume
- [ ] Isolate runs from each other: no access to other users' files. For memory and CPU see *Limits before runs are
  opened* in step 5

### 4. Accounts in the local app, and sync
- [x] A guest, or signed in from the header; the session is kept in the OS credential store
- [x] A forgotten password is replaced by answering a question the user chose
- [ ] Email verification, and password reset by email
- [ ] Per-project switch: *this computer only* / *synced*. Datasets are asked about separately
- [x] The server stores projects with the ids they have on the computer (`/api/v1/sync`)
- [x] A project is known by a fingerprint of its content; a write based on an old one is refused
- [x] Deletions are kept as markers, otherwise the other side restores the project
- [x] The local app sends and fetches the synced projects. On a conflict it lets the user keep
      either copy or both; it never overwrites silently

### 5. Run on the server, and quota

**Limits before runs are opened.** `ALLOW_RUNS` stays off for the public until the first three are done. Today one user
can take every worker process, and nothing limits the threads or the memory of a run.
- [ ] Per user: how many runs may be active and how many may wait (to start with: 1 and 3)
- [ ] Per run: a fixed number of threads for PyTorch and the numeric libraries. Worker processes × threads must not
  exceed the cores
- [ ] For the server: a memory limit on the worker container, and a limit on the size of a dataset. Measure real
  workflows first: free memory ÷ memory of a run also limits the number of processes
- [ ] Later, when many people use it: each run in a container of its own with its own memory limit, so that a heavy run
  can't stop the others. `worker_max_memory_per_child` is no protection: it acts only after a run has ended

**The rest**
- [ ] Runtime picker; hidden until this works end to end
- [ ] Upload the design and the datasets it needs (skip files the server already has, by hash)
- [ ] A cloud run executes a frozen copy of the design, so later edits do not affect it
- [ ] Balance, reservations and the out-of-quota state (see *Quota*)
- [ ] Template blueprints (see *Templates on the Server*)

### 6. Payments
- [ ] See Phase 4 below. A payment adds one ledger entry, keyed by the provider's event id

### 7. Using trained models: inference and deployment (idea, not looked into yet)
- [ ] After training, a stage where the models are used: a trained workflow answers new data,
  from API calls or from a stream of data, instead of only being run again from the editor.
  How it is served, where it runs and what it costs are still to be worked out

## Design: Messages Between App and Server

Three hops with different needs, so no single tool for all of them:

| Hop | How | Why |
|---|---|---|
| App → server (start, cancel, sync) | HTTPS + outbox | survives being offline and crashes |
| Server API → workers | RabbitMQ + outbox | already in use |
| Progress → app and UI | SSE | pushed, works behind home routers |

Kafka is not needed: the volume is a few events per node, and it cannot be exposed to desktop
applications. Reconsider only if several services have to replay the same large event stream.

**Outbox.** Write the change and a row in `outbox` in the same transaction. A background task
sends the rows and marks them delivered, retrying with growing delays. On the server this
replaces publishing right after `create_run`: today a crash between the two leaves a
`pending` run that blocks its workflow until someone cancels it.

**At least once + idempotent.** A message may arrive twice, so every command has an id made by
the sender. The run id is generated by the app; receiving it again returns the existing run
and charges nothing.

**Progress.** `GET /workflows/runs/{id}/stream` is an SSE stream of the run's *current state*
(status of the run and of every step), sent when the client connects and again after every
change. There is no event log to replay: a client that was offline gets the newest state on
reconnecting, so a lost message can only delay an update, never falsify it.

**Trust.** Never send `.pkl` files between app and server for loading: unpickling runs code.
The server computes every node itself from the design and datasets, and the app receives
previews. Downloading a trained model is an explicit export.

## Design: Templates on the Server

A template is stored as a `.pkl`, which may not leave the computer. What syncs instead is its
**blueprint**: the workflow that produced it.

- Saving a template records its blueprint automatically: the chosen node, and a frozen copy of
  every node it depends on. Frozen, so that editing the workflow later does not silently change
  everything that uses the template. A link to the original workflow is kept for display.
- On this computer nothing changes: the template loads its `.pkl` directly.
- On the server, a workflow that uses a template runs the blueprint first, then itself. The
  result is stored there and reused, so each version of a template is computed and charged once.
- A blueprint may contain other templates; they are resolved the same way.
- Datasets used by the blueprint must be synced too, and the user is told which ones.
- Templates without a blueprint (saved before this exists, or built from a loaded `.pkl`): the
  user is asked to pick the workflow and node that produce it. Until then the workflow runs on
  this computer only, and the runtime picker says why.
- A trained template is trained again on the server, so its weights may differ slightly unless
  the models have a `random_state`. Templates of untrained architectures are identical.

## Design: Quota

- Append-only ledger: `credit_entries(user_id, amount, reason, reference)` with a unique
  `(reason, reference)`. The balance is its sum; entries are never edited.
- Starting a run **reserves** credit; finishing it charges the actual time and releases the rest.
  This keeps two simultaneous runs from spending the same balance.
- The reservation also limits the run's duration, so the balance cannot go far below zero.
- Charged: worker seconds × rate of the machine (CPU / GPU). Not charged: waiting in the
  queue, cached nodes, and runs that failed because of us.
- When the reservation is used up, the run becomes `out_of_quota`: the current node stops and
  returns to `pending`; completed nodes keep their results. After buying, `run` with `[]`
  continues from there. The user can also continue on their own computer, where every node is
  computed again.
- The continuation relies on each node's saved result, which exists today. *Snapshots* are
  something else: saved versions of the design.
- A node interrupted half-way starts over. Checkpoints inside neural network training can
  follow later.
- New accounts get free compute once, set by the `FREE_COMPUTE_SECONDS` environment variable:
  a small amount while testing, `0` to switch it off in production.
- Free storage is `FREE_STORAGE_MB` (100 by default). Above it, syncing more is refused;
  nothing already stored is deleted.
- Purchased credit does not expire.

## Later Ideas

- [ ] Pro subscriptions with more credit that expires each period
- [ ] Free credit once per verified person or payment card, to prevent abuse
- [ ] Price per second, and GPU machines

---

# Later Phases

Phases 1 (free-tier limits) and 3 (cloud execution) were replaced by the sections above.

## Phase 2 — GenAI Nodes

### LLM Client Abstraction
- [ ] Create `app/engine/genai/llm_client.py` — unified client wrapping Groq/OpenAI/Cohere
- [ ] Backend selection via `GENERATION_BACKEND` config (already exists in `core/config.py`)
- [ ] Token counting and cost estimation per call
- [ ] Streaming support (SSE for token-by-token output)

### GenAI Engine Nodes
- [ ] `text_generator` — prompt → text completion (Groq/OpenAI)
- [ ] `chat_completion` — multi-turn conversation with system prompt
- [ ] `text_embedder` — text → vector embeddings (Cohere/OpenAI)
- [ ] `vector_store_upsert` — store embeddings in Qdrant
- [ ] `vector_store_retrieve` — semantic search against Qdrant
- [ ] `rag_chain` — retriever + generator pipeline
- [ ] `prompt_template` — templated prompts with `{variable}` interpolation
- [ ] `text_splitter` — chunk text for embedding (recursive character splitter)
- [ ] `summarizer` — text summarization node
- [ ] `classifier_llm` — zero-shot text classification

### GenAI Registry + Validation
- [ ] Add all GenAI nodes to `NODE_REGISTRY` in `registry.py`
- [ ] Add validation rules to `validation.py`
- [ ] Create `app/engine/genai/` module with engine classes
- [ ] Add GenAI defaults to `defaults.py`

### GenAI Token Tracking
- [ ] Create `UsageEvent` model (user_id, node_type, tokens_in, tokens_out, cost_usd, timestamp)
- [ ] Track token usage per execution in `_execute_node()`
- [ ] Aggregate usage for billing

---

## Phase 4 — Payment & Billing (Stripe Integration)

### DB Models
- [ ] `Plan` — name, price, compute credit per period, storage limit
- [ ] `Subscription` — user_id, plan_id, status, stripe_subscription_id, current_period_end
- [ ] `PaymentMethod` — user_id, stripe_payment_method_id, is_default
- [ ] `Invoice` — user_id, amount, status, stripe_invoice_id, line_items JSON

### Stripe Integration
- [ ] Stripe SDK setup in `app/core/billing.py`
- [ ] Checkout session creation (`POST /billing/checkout`)
- [ ] Webhook endpoint (`POST /billing/webhooks/stripe`) handling:
  - `checkout.session.completed`
  - `invoice.paid`
  - `customer.subscription.updated`
  - `customer.subscription.deleted`
- [ ] Subscription lifecycle management (create, upgrade, downgrade, cancel)

### API Endpoints
- [ ] `GET /billing/plans` — list available plans
- [ ] `POST /billing/subscribe` — create subscription
- [ ] `GET /billing/subscription` — current subscription status
- [ ] `POST /billing/cancel` — cancel subscription
- [ ] `GET /billing/invoices` — invoice history
- [ ] `GET /billing/usage` — usage breakdown

### What a Payment Does
- [ ] Subscription: adds credit every period. One-time purchase: adds credit once
- [ ] Both write to the credit ledger; nothing else changes about the account
- [ ] Enterprise: custom limits, priority support, on-premise deployment

---

## Phase 5 — Marketplace (Schema Selling)

### DB Models
- [ ] `MarketplaceItem` — seller_id, name, description, price, category, snapshot JSON, preview_image, download_count, rating, status
- [ ] `MarketplacePurchase` — buyer_id, item_id, price_paid, purchased_at
- [ ] `MarketplaceReview` — user_id, item_id, rating, text
- [ ] `SellerProfile` — user_id, display_name, total_earnings, stripe_connect_account_id

### Workflow Export/Import
- [ ] `POST /workflows/{id}/export` — serialize workflow as portable JSON (nodes, connections, params, component refs)
- [ ] `POST /workflows/{id}/import` — import from exported JSON, remap IDs
- [ ] Export format versioning for backward compatibility

### Marketplace API
- [ ] `POST /marketplace/items` — publish a schema
- [ ] `GET /marketplace/items` — browse/search with filters (category, price, rating)
- [ ] `GET /marketplace/items/{id}` — item detail + reviews
- [ ] `POST /marketplace/items/{id}/purchase` — buy a schema
- [ ] `POST /marketplace/items/{id}/import` — import purchased schema into project
- [ ] `GET /marketplace/sales` — seller dashboard (earnings, download stats)
- [ ] `POST /marketplace/items/{id}/review` — leave a review

### Payment Splitting (Stripe Connect)
- [ ] Seller onboarding via Stripe Connect
- [ ] Platform commission (e.g., 20%) on each sale
- [ ] Automatic payout to sellers on schedule
- [ ] Refund handling

### Content Moderation
- [ ] Published schemas require admin approval
- [ ] Review queue endpoint (`GET /admin/marketplace/pending`)
- [ ] Approve/reject workflow

---

## Phase 6 — Additional ML/DL Modules

### Sklearn Additions
- [ ] Feature selection: `SelectKBest`, `mutual_info`, `chi2`
- [ ] Dimensionality reduction: `PCA`, `TSNE`, `UMAP`
- [ ] Clustering: `KMeans`, `DBSCAN`, `AgglomerativeClustering`
- [ ] Model selection: `GridSearchCV`, `RandomizedSearchCV`, `cross_val_score`
- [ ] Pipeline: `Pipeline`, `ColumnTransformer`
- [ ] Metrics: add `confusion_matrix`, `classification_report`, `roc_auc`

### Deep Learning Extensions
- [ ] Recurrent layers: `LSTM`, `GRU`, `SimpleRNN`
- [ ] Attention: `MultiHeadAttention`, `TransformerBlock`
- [x] Batch normalization
- [ ] Layer normalization
- [ ] Optimizers: expose the learning rate, and more optimizers (Adagrad)
- [ ] Loss functions: expose more PyTorch losses
- [ ] Callbacks: EarlyStopping, ModelCheckpoint, TensorBoard
- [ ] Transfer learning: pretrained model loader (ResNet, BERT)

### Data Processing
- [ ] Feature engineering: `PolynomialFeatures`, `InteractionOnlyFeatures`
- [ ] Text preprocessing: `TfidfVectorizer`, `CountVectorizer`, `HashingVectorizer`
- [ ] Time series: `TimeSeriesSplit`, lag features, rolling stats
- [x] Image loading: a zip file with one folder per class
- [ ] Image augmentation layers

---

## Phase 7 — Platform Hardening

### Security
- [ ] API key management for LLM providers (encrypted storage)
- [ ] Prompt injection protection for GenAI nodes
- [ ] Input sanitization on all user-provided params
- [ ] CORS configuration for production
- [ ] Rate limiting applied to all endpoints (currently auth and run only)
- [ ] Audit logging for sensitive operations

### Observability
- [ ] Structured logging with correlation IDs
- [ ] Prometheus metrics endpoint
- [ ] OpenTelemetry tracing for execution flows
- [ ] Alerting for failed executions, quota breaches

### Deployment
- [ ] TLS termination in Nginx
- [ ] Horizontal auto-scaling for Celery workers
- [ ] Database connection pooling tuning
- [ ] Health check endpoints for all services

### Developer Experience
- [ ] Swagger/OpenAPI docs auto-generation (FastAPI built-in, enable in production)
- [ ] Pre-commit hooks for ruff (already have `.pre-commit-config.yaml`)
- [ ] Integration test suite for GenAI nodes
- [ ] Load testing script for execution pipeline
