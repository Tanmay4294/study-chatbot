# Production deployment

The production Compose project runs Caddy, a static web frontend, FastAPI, Celery worker and beat, PostgreSQL with pgvector, Redis and Prometheus. The public listener is Caddy on ports 80 and 443. PostgreSQL, model caches, private uploads, metrics and Caddy state use named volumes. Dependency constraints come from the tested Linux Python 3.12 environment. Frontend builds use npm ci.

## Host configuration

The placeholders are SSH alias `rw-prod`, domain `your-domain.example` and rclone remote `rw-backup:research-workspace`. They do not designate an existing server. For a later rollout, use a Linux host with Docker Compose v2, Git, bash, rclone, restic, python3 and systemd. Point the chosen DNS name at the host and allow inbound HTTP and HTTPS. Place the checkout at `/opt/research-workspace`. Copy `.env.prod.example` to `.env.prod` with mode 600. Set the domain, a fresh JWT secret of at least 32 characters and a URL-safe PostgreSQL password. Configure provider and quota values in the same file. Keep rclone credentials in the backup service account's rclone configuration. Create the restic password file with mode 600:

```sh
sudo install -d -m 700 /etc/research-workspace
openssl rand -base64 32 | sudo tee /etc/research-workspace/restic-password >/dev/null
sudo chmod 600 /etc/research-workspace/restic-password
```

From the checkout, the launch command is:

```sh
docker compose --env-file .env.prod -f docker-compose.prod.yml up -d --build
```

Migration 0014 must finish before the API, worker and beat start. The gateway waits for database-backed API health. Caddy obtains a public certificate for the configured domain. The CI rehearsal sets `TLS_DIRECTIVE=tls internal` and validates the certificate with the disposable Caddy root. Caddy adds HSTS, `nosniff`, Referrer-Policy and a self-only Content-Security-Policy header. Model files populate the shared models volume on first use. The worker enforces a 600-second soft limit and 660-second hard limit.

Use `/health` for external checks. Prometheus scrapes the private API `/metrics` endpoint. Inspect alerts on the private Prometheus service, including background failures and sustained p95 request or retrieval latency. Connecting notifications to an external paging destination requires an Alertmanager receiver for that host. Upload quotas count successful submissions, including replacements. LLM calls reserve input and bounded completion tokens before contacting the provider and reconcile against returned usage. Ambiguous network failures retain the reservation. Quotas use UTC days. Cached audio segments retain the Phase 8 character accounting.

Login and registration use Redis rate limits. Login and registration also require the CSRF cookie and header from `GET /api/auth/csrf`. Sessions renew after half their lifetime and logout revokes the token ID. Production Uvicorn trusts the proxy headers from Caddy so rate limits use the client IP.

## Encrypted incremental backup and scratch restore

Configure the rclone remote on storage outside the application host. The backup service account needs Docker access, permission to read `/etc/research-workspace/restic-password` and permission to write and prune the remote. The script maps a remote such as `rw-backup:research-workspace` to the restic rclone backend. A local path is used directly for CI rehearsal. Install the timer on the host:

```sh
sudo install -m 644 ops/workspace-backup.{service,timer} /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now workspace-backup.timer
```

The daily job takes a PostgreSQL custom-format dump and a private-file archive while holding a PostgreSQL advisory lock. It computes SHA-256 checksums, initializes the restic repository on first use, and writes an encrypted, deduplicated snapshot tagged `workspace-YYYY-MM-DD` with the UTC date. Restic verifies encryption with the password file. Retention keeps seven daily snapshots and four weekly snapshots for the host, then prunes unused data. Run a backup or restore check with the same remote and password:

```sh
export RESTIC_PASSWORD_FILE=/etc/research-workspace/restic-password
bash ops/backup.sh
bash ops/restore_check.sh YYYY-MM-DD
```

Omit the date argument to restore the latest snapshot. The restore check selects the newest matching restic snapshot, restores it to a temporary directory, verifies archive hashes, creates a uniquely named scratch database, runs pg_restore with fail-fast checking, extracts the files to a temporary directory and checks the hashes of source versions for live documents. It removes its scratch database and temporary files. The deployment rehearsal sets `BACKUP_REMOTE` to a disposable local repository and `RESTIC_PASSWORD` to a test secret. It also checks that the repository contains no plaintext source text. Real off-server transport, DNS and publicly trusted certificate issuance require the future host.

## Portfolio artifacts

The workspace CI run publishes `portfolio-demo` with Chromium recordings of upload, cited chat and notes, a diagram, a study website, cited comparisons and the offline revision pack. The retrieval workflow publishes `retrieval-results` with the commit ID, fixture and real-material held-out and development metrics including the false-refusal rate, per-question evidence and two short results videos. Its human citation-review worksheet remains separate from the automated measurements.
