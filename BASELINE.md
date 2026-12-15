# Sprint 0 Baseline

Date: 2026-12-15

## 1. Environment & Stack Startup

- Copied `.env.example` to `.env` with `JWT_SECRET` set (64 chars), `EMBED_MODEL=fake`, `STT_PROVIDER=fake`, `TTS_PROVIDER=fake`, and `LLM_PROVIDER=fake`.
- **Startup issue encountered & resolved:** Initial `docker compose up --build -d` failed to bind `0.0.0.0:8000` (`port is already allocated`) because an older `sprint0baseline-*` Compose stack was already running on ports `8000` and `5173`. Stopped the `sprint0baseline-*` containers and re-ran `docker compose up -d`; all 6 services (`db`, `redis`, `api`, `worker`, `beat`, `web`) started cleanly and `alembic upgrade head` succeeded.

## 2. Automated Checks

### Backend Tests
Command:
```bash
docker compose exec api python -m pytest -q tests
```
Result: **PASS**
```text
................................                                         [100%]
32 passed in 31.18s
```
No red tests.

### Frontend Build
Command:
```bash
docker compose exec web npm run build
```
Result: **PASS**
```text
> build
> tsc --noEmit && vite build

vite v6.4.6 building for production...
transforming...
node_modules/@xyflow/react/dist/index.js (1:0): Module level directives cause errors when bundled, "use client" in "node_modules/@xyflow/react/dist/index.js" was ignored.
✓ 68 modules transformed.
rendering chunks...
computing gzip size...
dist/index.html                   0.35 kB │ gzip:   0.26 kB
dist/assets/index-D5fY11Rg.css   24.50 kB │ gzip:   5.36 kB
dist/assets/index-BC6NARQQ.js   492.02 kB │ gzip: 163.54 kB
✓ built in 2.08s
```

## 3. Manual End-to-End Flow (`http://localhost:5173`)

Tested with a 2-page generated PDF (`sample_study_notes.pdf`):

1. **Register:** `POST /api/auth/register` (`201 Created`) succeeded and redirected to `/`.
2. **Upload PDF:** `POST /api/documents` (`202 Accepted`) queued `sample_study_notes.pdf`, and the worker transitioned it to `ready`.
3. **Ask a question:** `POST /api/conversations` (`201 Created`) and `POST /api/chat/ask` (`200 OK`) returned an extractive answer for `"What is two-phase locking?"`.
4. **Open a citation:** Clicked `sample_study_notes [ 1 ]`; `GET /api/chunks/{id}` (`200`) and `GET /api/chunks/{id}/highlight` (`200`) opened the `Sources` panel with the highlighted PDF page image (`Page 1`) and extracted text.
5. **Finish session & download pack:** Clicked `Finish session` (`POST /api/packs` -> `202 Accepted`), navigated to `/revision`, opened the `ready` pack, and downloaded the Markdown export (`11,354` bytes).

### Failures & Observations Recorded
- **No red tests or build failures.**
- **Client network abort during chat:** `POST /api/chat/ask` logged `net::ERR_ABORTED` alongside `200 OK` in the browser network HUD (and `POST /api/conversations` logged `status: 0` before `201`), indicating an aborted duplicate/stream request in the client.
- **Extractive baseline quality (expected with `LLM_PROVIDER=fake`):** Heading lines in the chat answer were labeled `Uncited sentence`, only the first sentence of the definition was returned, and the revision pack repeated the full source blockquote verbatim across sections.
- **HTML pack download in automated browser:** `GET /api/packs/{id}/download/html` was blocked by the automated browser sandbox policy (`DOWNLOAD_BLOCKED` for `text/html`), whereas Markdown download succeeded.

## 4. Gate Status

- **Gate:** Passed. Backend tests (`32 passed`) and frontend build (`tsc --noEmit && vite build`) are green; no red tests required fixing.
