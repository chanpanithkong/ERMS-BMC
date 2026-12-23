# Rental Management System (ERMS)

Built from `docs/Rental_Management_System_SRS.docx` (RMS-RENT-SRS-001). **Phase 1 (Foundation) is built**; see
[docs/BUILD_PLAN.md](docs/BUILD_PLAN.md) for the phases and [docs/TRACEABILITY.md](docs/TRACEABILITY.md) for each requirement.

| Part | Technology |
|---|---|
| `frontend/` | Next.js 15, React 19, TypeScript, Tailwind CSS, English and Khmer |
| `backend/` | FastAPI, SQLAlchemy 2 (async), Pydantic 2, Argon2id, JWT |
| Database | PostgreSQL 16 in Docker; SQLite for local development and tests |
| Files | MinIO, or the local disk when MinIO is not configured. Files are encrypted before they are stored |
| `nginx/` | Reverse proxy with rate limits |

## Quick start with Docker

```bash
cp .env.example .env
docker compose up --build -d
```

Open http://localhost:8080. If another application uses port 8080, 5432, 9000 or 9001, change `HTTP_PORT`, `DB_PORT`,
`MINIO_PORT` or `MINIO_CONSOLE_PORT` in `.env` (and `PUBLIC_APP_URL` with `HTTP_PORT`).

## Demo accounts

Password for all: `Rental@Demo2026`

| Username | Role | Access |
|---|---|---|
| `sysadmin` | System Administrator | Company |
| `owner` | Business Owner | Company |
| `gm` | General Manager | Company |
| `propmgr` | Property Manager | Phnom Penh Branch |
| `rentoff` | Rental Officer | Phnom Penh Branch |
| `accountant` | Accountant | Company |
| `cashier` | Cashier | Phnom Penh Branch |
| `maint` | Maintenance Officer | Phnom Penh Branch |
| `inspector` | Property Inspector | Phnom Penh Branch |
| `auditor` | Auditor | Company |
| `viewer` | Read-only User | Phnom Penh Branch |

The demo exchange rate (4,100) and approval limits are examples. No tax rate is preset.

## Production

1. In `.env`, change every `change_me` value and set:

   ```
   ENVIRONMENT=production
   SEED_DEMO_DATA=false
   NEXT_PUBLIC_SHOW_DEMO=false
   COOKIE_SECURE=true
   PUBLIC_APP_URL=https://your-address
   ```

   In production the backend refuses to start with weak secrets. `COOKIE_SECURE=true` needs HTTPS: put a TLS
   certificate on nginx or on a proxy in front of it. **Behind another proxy, change `nginx/nginx.conf`**, which
   passes on the address of whoever connects to it.
2. Keep a copy of `FIELD_ENCRYPTION_KEY` away from the server. ID numbers and files cannot be read without it.
3. Create the first two accounts. The command asks for a password:

   ```bash
   docker compose exec backend python -m app.cli create-first --role SYSADMIN --username admin --email admin@company.com --name "Full Name"
   docker compose exec backend python -m app.cli create-first --role OWNER --username owner --email owner@company.com --name "Full Name"
   ```

4. Sign in as the administrator and add the company and branches under **Settings**, then staff under **Users & Roles**.
   Roles with financial permissions take effect after the Owner or General Manager approves them.
5. Set `SMTP_HOST` for e-mail. Without it, invitation and reset messages are only written to `/data/outbox` in the backend container.
6. Optional: set `CLAMAV_HOST` to scan uploads for malware.

### Backups

`pg_backup` writes a database backup every day to the `pg_backups` volume and keeps 14 days. It does not copy MinIO
files, and it is on the same computer: copy the `pg_backups` and `minio_data` volumes to another place.

```bash
docker compose exec pg_backup ls -l /backups
docker compose exec pg_backup pg_restore --clean --if-exists -d erms_prod /backups/<file>.dump
```

## Local development

Backend (Windows; on macOS or Linux use `.venv/bin/`):

```bash
cd backend
python -m venv .venv
.venv\Scripts\pip install -r requirements.txt
.venv\Scripts\python -m uvicorn app.main:app --reload --port 8000
```

Frontend:

```bash
cd frontend
npm install
npm run dev
```

Open http://localhost:3000. If the backend is on another port, set `BACKEND_INTERNAL_URL`, for example `http://127.0.0.1:8011`.
Messages (invitation and reset links) are written to `backend/outbox/`.

## Checks

```bash
cd backend && .venv\Scripts\python -m pytest -q      # SQLite; two tests need PostgreSQL
cd frontend && npx tsc --noEmit
cd frontend && node scripts/check-i18n.mjs           # texts without a Khmer translation
cd frontend && npx next build
```

To run the tests on PostgreSQL, set `TEST_DATABASE_URL` to an **empty** database
(`postgresql+asyncpg://user:password@127.0.0.1:5432/name`). The tests write to it.
