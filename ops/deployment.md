# Production deployment

The production Compose project runs Caddy, a static web frontend, FastAPI, Celery worker and beat, PostgreSQL with pgvector, Redis and Prometheus. The public listener is Caddy on ports 80 and 443. PostgreSQL, model caches, private uploads, metrics and Caddy state use named volumes. Dependency constraints come from the tested Linux Python 3.12 environment. Frontend builds use npm ci.

## Host configuration

The placeholders are SSH alias `rw-prod`, domain `your-domain.example` and rclone remote `rw-backup:research-workspace`. They do not designate an existing server. For a later rollout, use a Linux host with Docker Compose v2, Git, bash, rclone and systemd. Point the chosen DNS name at the host and allow inbound HTTP and HTTPS. Place the checkout at `/opt/research-workspace`. Copy `.env.prod.example` to `.env.prod` with mode 600. Set the domain, a fresh JWT secret of at least 32 characters and a URL-safe PostgreSQL password. Configure provider and quota values in the same file. Keep rclone credentials in the backup service account's rclone configuration.

From the checkout, the launch command is:

```sh
docker compose --env-file .env.prod -f docker-compose.prod.yml up -d --build
```

Migration 0010 must finish before the API, worker and beat start. The gateway waits for database-backed API health. Caddy obtains a public certificate for the configured domain. The CI rehearsal sets `TLS_DIRECTIVE=tls internal` and validates the certificate with the disposable Caddy root. Model files populate the shared models volume on first use. The worker enforces a 600-second soft limit and 660-second hard limit.

Use `/health` for external checks. Prometheus scrapes the private API `/metrics` endpoint. Inspect alerts on the private Prometheus service, including background failures and sustained p95 request or retrieval latency. Connecting notifications to an external paging destination requires an Alertmanager receiver for that host. Upload quotas count successful submissions, including replacements. LLM calls reserve input and bounded completion tokens before contacting the provider and reconcile against returned usage. Ambiguous network failures retain the reservation. Quotas use UTC days. Cached audio segments retain the Phase 8 character accounting.

## Backup and scratch restore

Configure the rclone remote on storage outside the application host. The backup service account needs Docker access and permission to write and prune that remote. Install the timer on the host:

```sh
sudo install -m 644 ops/workspace-backup.{service,timer} /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now workspace-backup.timer
```

The daily job takes a PostgreSQL custom-format dump and a private-file archive, uploads both, and publishes checksums last. It retains seven daily snapshots and four Sunday snapshots. The database and live files are read while source-file deletion and publication are coordinated with a PostgreSQL advisory lock. Use the same remote and environment for a restore check:

```sh
bash ops/backup.sh
bash ops/restore_check.sh YYYY-MM-DD
```

The restore check verifies archive hashes, creates a uniquely named scratch database, runs pg_restore with fail-fast checking, extracts the files to a temporary directory and checks the hashes of source versions for live documents. It removes its scratch database and temporary files. CI performs this exercise against a disposable local rclone destination. Real off-server transport, DNS and publicly trusted certificate issuance require the future host.

## Portfolio artifacts

The workspace CI run publishes `portfolio-demo` with Chromium recordings of cited comparisons and the offline revision pack. The retrieval workflow publishes `retrieval-results` with the commit ID, held-out and development metrics, per-question evidence and a short results video. The benchmark uses the Phase 3 fixture corpus. Its human citation-review worksheet remains separate from the automated measurements.
