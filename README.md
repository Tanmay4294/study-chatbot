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

To change the embedding model, set `EMBED_MODEL` to another 384-dimensional model and run `docker compose exec api python -m worker.reembed` after recreating the services. The command re-embeds current versions that use a different model and skips the rest. Add `--force` to rebuild every current version. Lists of documents, conversations and packs accept `limit` (1 to 200, default 100) and `offset` query parameters.

## Cited chat and passage search

In Chat, select ready documents, enter a question, and choose Send. Use Saved conversation to reopen a thread. Click a citation to inspect the original page with highlighted PDF blocks, a DOCX section, or numbered TXT lines. Select **Search within this passage** or enter a PDF page to narrow subsequent requests. Semantic search returns passages directly and supports keyword, vector, hybrid and cross-encoder reranked modes.

By default the server generates extractive answers without an API key. The legacy LLM_PROVIDER=fake setting selects this deterministic mode. For model-generated answers and follow-up rewrites, set LLM_PROVIDER=openai, LLM_MODEL to a chat-completions model available to your account, and LLM_API_KEY in the backend environment. That provider receives the question, selected evidence, and limited history for rewriting. The first neural search downloads model weights into the shared model volume. Run docker compose up --build -d after updating to apply migration 0003.

The Retrieval evaluation workflow indexes the three fixture PDFs and the five real study-note sets. It runs both labeled question sets and reports the false-refusal rate for every mode. Re-run it from GitHub Actions to obtain fresh benchmark artifacts. See [measured results and failure analysis](evals/results/observations.md) and the [citation review worksheet](evals/results/citation-review.csv).

## Revision packs

Finish a saved chat session or choose a conversation or collection in Revision to queue a pack. Repeating the request with the same sources, session revision and settings reuses its pack. After another chat turn, Regenerate creates a new pack while preserving the earlier one. The worker uses the configured OpenAI provider for structured generation or the default extractive provider for local source excerpts. It skips content categories the source or model did not supply. Priorities use a simple source-length and heading heuristic, so review them yourself. Download HTML for offline search and flashcards or Markdown for editing. Use the browser print command to save a PDF.

## Practice and study analytics

Generate a quiz from a ready revision pack in Practice. Choose 10, 20 or 50 questions, difficulty and a server-enforced time limit. A shortfall is shown if the source supports fewer questions. The default local provider produces extractive true/false questions. Configure the OpenAI provider to generate MCQ, true/false, fill-in and written questions with rubrics. Written feedback from the local provider uses literal rubric matching and is an approximate aid. Review model-graded answers against the cited evidence. Due cards can be rated difficult, medium or easy. Topic accuracy, weak topics, attempts and review history appear in Practice, and generated questions appear in the pack exports.

## Research and exam intelligence

Research compares selected documents using separately retrieved evidence, maintains editable reference metadata, and supports version uploads and passage diffs. Add topics and past papers to a collection before extracting questions; the local extractor recognizes numbered or question-mark lines that contain exactly one topic name. Inspect extracted records before relying on frequency counts. Syllabus assessment uses reranker scores and allows a manual override. Chat offers learning modes and actions for a selected source passage. Notes, bookmarks, action items and source snapshots are private to the account.

Configure the OpenAI provider to generate structured comparison interpretations, extract questions from less regular papers, generate similar exam questions, and extract action items. The default extractive provider leaves comparison relations as not comparable rather than asserting a relationship. Priorities in newly generated collection packs use recorded paper counts when a topic matches a chapter title; otherwise the source-structure heuristic is used. Generated summaries, comparisons, classifications and dates require human review.

## OCR and visual tools

Upload a PNG, JPEG, or scanned PDF in Library. Pages with recognized OCR words wait for review before indexing. Review the highlighted uncertain words, edit as needed, then confirm or skip corrections. Pages with no recognized words allow manual transcription. Graph tools are in Research under Diagrams and knowledge graph. Select a collection and source documents, choose a diagram type, and optionally attach it to a ready collection revision pack for offline export. Nodes can be expanded or collapsed, and edges open the cited passage. Concept merges preserve aliases and can be undone while the graph remains unchanged.

Tesseract runs locally in the worker. OCR confidence is an estimate and handwriting can be inaccurate, so review the transcription. With the default local provider, diagrams show document-to-passage and shared-word links. Configure the OpenAI provider for model-generated relationships and diagrams. The model-generated graph is validated for source IDs and endpoints, but the cited passages still need human review for support.

## Voice tutor and research audio

In Chat, select your documents and click **Ask by voice**. Stop recording, review the transcript in the question field, then press **Send**. Use **Read aloud** on a reply to hear it while inspecting its citations. Microphone access requires localhost or HTTPS.

In **Audio**, select a paper for a host-and-analyst podcast or a ready revision pack for a spoken chapter summary. Each transcript line opens its source passage. The player highlights the current line and offers a WAV download. Cancel a running job or retry a failed or cancelled job to reuse completed segments.

For an existing installation, set `STT_PROVIDER=pocketsphinx` and `TTS_PROVIDER=espeak` in `.env` and run `docker compose up --build -d`. These English speech providers run locally. The fake providers return a fixed transcript and silent audio for testing. The default podcast script pairs questions with paper excerpts. The configured OpenAI chat provider can generate a dialogue from those excerpts.

`DAILY_TTS_CHARS` defaults to 50,000 per account per UTC day. Cached segments cost no additional characters. `AUDIO_MAX_SEGMENTS` defaults to 60 and `AUDIO_MAX_SECONDS` to 600 per recording. Microphone input is limited to two minutes and 12 MB.

## Updating revision packs

In **Revision**, choose **Review source updates** on the currently published pack. Open a chapter to inspect added passages, deletions and replacements, then choose **Approve update**. The worker checkpoints each chapter, reuses source-independent sections by reference, and switches the published revision only after a successful build. Historical packs and downloads stay available. A saved answer whose evidence was removed remains in the historical pack. Packs created before migration 0010 undergo one full regeneration because their generation model was not recorded.

Research stores whole-document comparisons with their source version IDs. Open **Saved comparison** to inspect the results. **Out of date** means a source has been replaced or deleted.

## Production and recovery

The [deployment runbook](ops/deployment.md) covers configuration, HTTPS, quotas, monitoring, backups and scratch restores. The production rehearsal runs in an isolated GitHub Actions runner. Portfolio recordings from the Workspace and library run show upload, cited chat, cited notes, a diagram, a study website and the offline revision pack. The retrieval evaluation publishes the measured JSON and the fixture and real-material results recordings.

## Gemini

Set `LLM_PROVIDER=gemini`, `LLM_MODEL=gemini-flash-latest` and `LLM_API_KEY` in the private backend environment file. Recreate the API and worker after changing providers. Gemini receives the prompts and selected document excerpts used for chat and study generation. The browser uses the workspace API. Public example files contain configuration names only. The test suite covers the OpenAI-compatible stream, notes, diagram and study-site paths with a stubbed provider. A live check still requires your own provider key and model name.

## Study websites and chat diagrams

Choose **Diagram this** on a cited chat answer to draw a graph from its source passages. The diagram has a text outline and links back to the evidence.

In **Studio**, select an indexed document, a style and the revision sections to include. The builder uses up to the first 12 indexed passages. A configured model supplies structured content, while fixed templates control the layout. The local extractive mode uses source sentences. Download the single HTML file for offline study. Cards and quiz answers open without JavaScript.

Each account can start 10 site builds per UTC day by default. Configure `DAILY_SITE_BUILDS` to change that limit. Model-backed builds also use the existing LLM token budget. Studio keeps the result or failure for each accepted build.
