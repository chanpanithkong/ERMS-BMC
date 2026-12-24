# Rental Management System (ERMS)

Built from `docs/Rental_Management_System_SRS.docx` (RMS-RENT-SRS-001). **All six phases are built**; see
[docs/BUILD_PLAN.md](docs/BUILD_PLAN.md) for the phases and what is open before the first real use, and [docs/TRACEABILITY.md](docs/TRACEABILITY.md) for each requirement.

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

## From an empty unit to a tenant with the keys

1. **Units** → New Unit (or Import), then *Release for letting*.
2. **Agreements** → New Agreement: tenants, units, dates, charges, texts. *Submit for approval* holds the units.
3. The Property Manager approves; discounts, waivers and long terms go to the General Manager or Owner.
4. *Prepare the document* (English, Khmer or both), then *Record the signature*.
5. The system makes invoices for the deposit and advance rent. Record the payment under **Payments**. The agreement becomes
   active on its start date.
6. **Inspections** (move-in) → condition, meters, keys, signature of the tenant. Then the unit is Occupied.

## Every month

1. **Meter readings**: enter or import. **Utilities**: approve the prices, divide shared costs.
2. **Billing runs**: look at the preview, confirm, issue the invoices.
3. **Payments**: cashiers open a session, record payments and count the cash at the end. Receipts are printed as A4 or 80 mm.
4. **Expenses**: record, get approval, pay.
5. **Accounting**: reconcile the bank, then close the month. **Reports** has 48 reports as PDF, Excel and CSV.

## When a tenant leaves

**Renewals** lists agreements that end soon. Renew, extend, or record the notice; then plan the move-out inspection. The final
readings, damage and unpaid invoices go into the deposit settlement, which needs approval before the refund is paid.

A daily job creates reminders, late fees and status changes and compares the ledger with the invoices and deposits. It runs
inside the backend.

## Optional parts

Switch them on under **Settings**, section *Working rules*.

| Part | What to do |
|---|---|
| Tenant portal (`/portal`) | Open a tenant → *Portal access* → invite. Only an e-mail address that is on file can be invited |
| Vehicles and equipment | Add a type and units, then book under **Vehicles and equipment** |
| Online payment | Set `ONLINE_PAYMENT_PROVIDER=HOSTED` with the address, key and secret of the provider, and choose the bank account in Settings. `SANDBOX` simulates a provider and is refused in production |
| SMS and Telegram | Set `SMS_GATEWAY_URL`, `SMS_GATEWAY_TOKEN` or `TELEGRAM_BOT_TOKEN`, then choose the channels under **Notifications → Message rules** |

The adapters for online payment, SMS and Telegram were tested with simulated answers only. Each provider has its own format, so
test with the provider's test account first. The provider reports payments to `/api/v1/payments/online/webhook`, signed with
`ONLINE_PAYMENT_WEBHOOK_SECRET` (HMAC-SHA256 of the body in `X-Signature`).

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

### Update

Make a backup first. New tables are created when the new version starts. Phases 2 to 6 only add tables, so an older database
works after the update:

```bash
docker compose up --build -d
```

If you manage the database with Alembic, use `alembic upgrade head` in the backend (once `alembic stamp 0001_baseline` for a
database that was created by the application in Phase 1).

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
cd backend && .venv\Scripts\python -m pytest -q      # SQLite, about 10 minutes; three tests need PostgreSQL
cd frontend && npx tsc --noEmit
cd frontend && node scripts/check-i18n.mjs           # texts without a Khmer translation
cd frontend && npx next build
```

To run the tests on PostgreSQL, set `TEST_DATABASE_URL` to an **empty** database
(`postgresql+asyncpg://user:password@127.0.0.1:5432/name`). The tests write to it.
