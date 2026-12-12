# Study Chatbot

A phased research workspace and study assistant based on the supplied Research Workspace build guide and UI design.

## Product direction

- Document library with private, owner-scoped uploads
- Cited research chat with hybrid retrieval and evidence-based abstention
- Revision packs, quizzes, research comparison, visual study tools, and voice features
- React and TypeScript frontend; FastAPI API; PostgreSQL with pgvector; Redis and Celery workers

## Implementation plan

Follow the guide's phases in order. Start with Phase 1: shared provider interfaces, secure accounts, owner isolation, and the three-pane workspace shell. Do not claim a phase is complete until its acceptance gate passes.

## Reference material

The design and implementation references supplied by the project owner are kept outside this repository. Refer to them when implementing a specific phase. Treat their code as examples to adapt and review, not as production-ready code to run unchanged.

## Run Phase 1

Requires Docker Compose. Copy `.env.example` to `.env` and set `JWT_SECRET` to a random value with at least 32 characters (generate one with `python -c "import secrets; print(secrets.token_urlsafe(48))"`). Start the services with `docker compose up --build -d`, then open http://localhost:5173. Register an account to open its private dashboard. Use HTTPS and enable COOKIE_SECURE when serving outside local development.

The API applies the Alembic migration on startup. Each registration creates one workspace in the same transaction. Run `docker compose exec api python -m pytest -q tests` and `docker compose exec web npm run build` for the account checks and frontend build. GitHub Actions also checks the web proxy and worker against a fresh database.

## Document library

Open Library to drop PDF, DOCX or UTF-8 TXT files, track indexing, preview originals or extracted DOCX text, and organize documents. The default worker downloads BAAI/bge-small-en-v1.5 on first use and stores 384-dimensional embeddings. Set EMBED_MODEL=fake for deterministic offline embedding tests. The tokenizer fetches its vocabulary on first use. PDF pages with fewer than 30 extracted characters are marked for OCR.

Each account has private content-addressed file storage. UI and API reads use the published version. A failed version can be retried from its library row. Beat checks once per minute for abandoned jobs. Rebuild the Compose services after pulling this phase; the API automatically applies migration 0002. Run the integration tests against a disposable Compose stack with EMBED_MODEL=fake.
