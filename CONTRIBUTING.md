# Contributing to AI-NO

Thank you for your interest in contributing to AI-NO! This guide will help you get started.

## Development Setup

### Prerequisites

- Python 3.11+
- PostgreSQL
- Redis
- [uv](https://docs.astral.sh/uv/) (recommended) or pip

### Getting Started

```bash
# Clone the repository
git clone https://github.com/MoNafea01/AI-NO.git
cd AI-NO

# Install dependencies
cd src
uv sync --all-extras
# or: pip install -e ".[dev]"

# Start the local edition
python -m app.local

# Or the server edition, which needs PostgreSQL and RabbitMQ.
# Edit server/.env with their addresses and passwords
cp server/.env.example server/.env
python -m server.migrate
uvicorn server.main:app --reload --port 8000

# In a separate terminal, start the Celery worker
celery -A server.celery_app worker --loglevel=info -Q default,workflow_queue
```

### Running with Docker

From `src/docker/`, with the code of this folder, reloaded after a change (see "Docker Deployment" in the readme):

```bash
docker compose -f docker-compose.yml -f docker-compose.dev.yml up -d --build
```

## Code Style

We use [Ruff](https://docs.astral.sh/ruff/) for linting and formatting.

```bash
# Check for issues
ruff check src/app/engine

# Auto-fix issues
ruff check --fix src/app/engine

# Format code
ruff format src/app src/server
```

### Key Conventions

- **Engine classes** are synchronous, wrapped in `asyncio.to_thread()` for async endpoints
- **Two-phase repository pattern**: async repos for API layer, sync repos for Celery workers
- **Port-based connections**: `in_ports`/`out_ports` are `dict[str, str]` keyed by the input port's `key`
- **Node PK** is single-column `id` (BigInteger, uuid-based)
- **No comments** unless explicitly requested
- **`components.json`** is the source of truth for port keys and component definitions

## Project Structure

```
src/app/         # What users install
  api/           # FastAPI route handlers
  core/          # Config, middleware, ownership checks
  engine/        # Node execution engine
  db/sql/        # SQLAlchemy models + Alembic migrations
  services/      # Business logic services
src/server/      # Accounts, PostgreSQL and Celery: only for the server edition
```

## Submitting Changes

1. Create a feature branch from `new_architecture`:
   ```bash
   git checkout -b feature/your-feature
   ```

2. Make your changes and ensure lint passes:
   ```bash
   ruff check src/app src/server
   ```

3. Commit with a descriptive message following [Conventional Commits](https://www.conventionalcommits.org/):
   ```
   feat: add new data loader node type
   fix: resolve port resolution in action nodes
   docs: update README with setup instructions
   ```

4. Push and open a Pull Request against `new_architecture`.

## Pull Request Guidelines

- Keep PRs focused on a single change
- Include a clear description of what changed and why
- Ensure all existing tests pass
- Add tests for new functionality when possible
- Update documentation if your change affects the public API

## Reporting Issues

- Use the [GitHub Issues](https://github.com/MoNafea01/AI-NO/issues) tracker
- Include steps to reproduce for bug reports
- Check existing issues before creating new ones

## Questions?

Open a [Discussion](https://github.com/MoNafea01/AI-NO/discussions) for general questions and ideas.
