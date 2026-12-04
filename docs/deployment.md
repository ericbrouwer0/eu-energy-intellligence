# Deployment

## Local Docker

```bash
docker compose up --build -d
docker compose ps
docker compose logs --tail=40 gridlens
curl http://localhost:8000/ready
```

A named volume persists snapshots. Stopping containers does not remove that volume. The app binds to all interfaces inside the container, while Compose publishes only on the host's loopback interface. The demo starts without an MCP token; add `GRIDLENS_TOKEN` in `.env` to enable authenticated HTTP MCP.

For live mode, use a separate Compose project and volume. Never switch an existing synthetic volume to live mode:

```bash
GRIDLENS_DATA_MODE=live docker compose -p gridlens-live run --rm gridlens \
  /app/.venv/bin/gridlens backfill --start 2025-01-01 --end 2025-01-01
GRIDLENS_DATA_MODE=live docker compose -p gridlens-live up -d
```

Only one deployment can bind host port 8000 at a time. Stop the demo first or change the live deployment's host port. Use the same `-p` project name for subsequent commands.

For a scheduled writer on the same live volume, run `gridlens schedule` under systemd or a separate container. Example:

```bash
GRIDLENS_DATA_MODE=live docker compose -p gridlens-live run --rm \
  -e GRIDLENS_SYNC_FREQUENCY_SECONDS=21600 gridlens /app/.venv/bin/gridlens schedule
```

The writer lock is non-blocking and prevents overlap. The schedule waits after each complete run. Failed runs log a sanitized error and preserve the previous published snapshot.

## Small Linux VPS

1. Install Docker Engine and Compose, then clone the repository.
2. Put a random bearer token in `.env`. Add the public hostname to `GRIDLENS_ALLOWED_HOSTS`, and the HTTPS origin to `GRIDLENS_ALLOWED_ORIGINS`. JSON lists are required.
3. Run Compose. Keep the port mapping on `127.0.0.1:8000`.
4. Install a TLS reverse proxy such as Caddy. Point your DNS A/AAAA records to the VPS and allow ports 80/443.

Example Caddy configuration:

```caddyfile
energy.example.com {
    reverse_proxy 127.0.0.1:8000
}
```

Example environment values:

```dotenv
GRIDLENS_ALLOWED_HOSTS=["localhost","127.0.0.1","energy.example.com"]
GRIDLENS_ALLOWED_ORIGINS=["https://energy.example.com"]
```

Configure the proxy to preserve Host and Authorization, support streaming responses, and apply a sensible connection/rate limit for a public demonstration. Health paths do not reveal credentials. MCP requires a bearer token even in synthetic mode; a missing token fails closed. Static bearer authentication does not implement OAuth discovery.

## Snapshot lifecycle

Use one host and a local filesystem supporting POSIX flock and atomic rename. Do not use shared network filesystems. Ingestion uses one writer lock across all processes. After validation, the writer checkpoints and closes its database, fsyncs the new snapshot and manifest, and atomically replaces the manifest. Each analytical operation pins its chosen snapshot.

Readers never write to a published snapshot. A separate reader container can mount an already-seeded data volume read-only; run initial seeding and ingestion with a writer that has write access. The bundled Compose service has write access to its data volume to support first-launch seeding.

Old snapshots are deliberately retained. To reclaim disk safely, stop **every** dashboard, MCP reader, writer and scheduler sharing the volume. Read `manifest.json`, preserve its named file, then remove only obsolete snapshot files. Restart services. Never clean snapshots while independent processes might still use them.

Back up the active snapshot and manifest together during a maintenance window. Raw source responses are inside snapshots and keep their original license obligations. Do not publish database files as portfolio assets.

## Known operational constraints

- One app worker is the documented configuration; the four-query concurrency limit is per process.
- Query interrupt bounds DuckDB execution. Queue waits are also bounded. Window enumeration has a fixed 32-day maximum.
- Large backfills publish only at completion. Run shorter date ranges to create restartable operational checkpoints.
- Failure events are recorded in `failures.jsonl`; successful run records are inside snapshots. Monitor both.
- The readiness endpoint performs a real read. If a live deployment has no snapshot yet, readiness returns 503 until a successful backfill.
