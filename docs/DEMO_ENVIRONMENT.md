# Demo environment (schema-based)

The **demo** environment does NOT use new databases. It reuses the existing
**dev** Supabase databases and puts a second copy of every table inside a
`demo` schema (a "folder" in the same database).

```
dev database (e.g. employees / postgres)
├── public schema   →  DEV data    (prod/beta/dev all use "public")
└── demo schema      →  DEMO data   (the demo environment)
```

One env var, **`DB_SCHEMA`**, selects which schema a process uses:

| Environment | `ENV`         | `.env` file        | `DB_SCHEMA` | Schema used |
|-------------|---------------|--------------------|-------------|-------------|
| dev         | `development` | `.env.development` | `public`    | `public`    |
| demo        | `demo`        | `.env.demo`        | `demo`      | `demo`      |

The same code runs as two processes; only the env file differs. **No query or
router code changes** — `db.query(Employee)` resolves to the right schema
automatically because each connection's `search_path` is pinned to `DB_SCHEMA`.

---

## How the schema is selected (the mechanism)

Supabase is reached two ways, and each needs a different (deliberate) approach:

- **App runtime → transaction pooler (port 6543).** This pooler shares one
  physical server connection across many clients and never resets session
  state, so a plain `SET search_path` *leaks* between processes (demo could
  poison dev). We therefore issue **`SET LOCAL search_path`** at the start of
  every transaction (a SQLAlchemy `begin` event in
  `app/database/sqlalchemy_models.py` → `register_search_path`). `SET LOCAL` is
  transaction-scoped, overrides any leaked value, and auto-resets on commit.

- **Alembic migrations → session pooler (port 5432).** DDL belongs on a
  dedicated connection. Session mode gives one, reset on close, so a normal
  connect-time `SET search_path` is safe and isolated. Each `alembic_*/env.py`
  forces `MIGRATION_DB_PORT = "5432"` and sets `version_table_schema=DB_SCHEMA`
  so dev and demo track **separate** `alembic_version` tables in the same DB.

---

## Code wiring — already DONE for all 7 databases

No more code changes are needed. The following is already in place:
- **All 7 `alembic_*/env.py`** read `DB_SCHEMA`, connect via the session-mode
  port (5432), set `search_path` on connect, set `version_table_schema=DB_SCHEMA`,
  and **auto-create the `demo` schema** (`CREATE SCHEMA IF NOT EXISTS`) so
  `upgrade head` is self-contained.
- **All 7 engines** in `app/database/sqlalchemy_models.py` call
  `register_search_path(<db>_engine)` (`SET LOCAL search_path` per transaction).
- `app/config.py` has the `elif env == "demo": load_dotenv(".env.demo")` branch.
- `.env.demo` exists (copy of `.env.development` with `ENV=demo` +
  `DB_SCHEMA=demo`, gitignored).

The EMPLOYEES demo schema is already migrated. The other 6 still need their
`demo` tables built — that's the single command below.

---

## To populate the demo schema for a database — ONE command

Replace `<db>` with: `roles`, `projects`, `attendance`, `reimbursement`,
`geo_tracking`, or `salary`. The schema is created automatically.
```bash
DB_SCHEMA=demo ./env/bin/alembic -c alembic_<db>/alembic.ini upgrade head
```

### (Optional) verify it landed in demo
```bash
ENV=demo ./env/bin/python -c "import app.config; from app.database.sqlalchemy_models import <Db>SessionLocal; from sqlalchemy import text; db=<Db>SessionLocal(); print(db.execute(text('select current_schema()')).scalar()); db.close()"
```
Expect `demo`. (Use `<Db>` = `Roles`, `Projects`, `Attendance`,
`Reimbursement`, `GeoTracking`, `Salary`.)

---

## Ongoing rule: every future migration runs TWICE

A migration is one set of files but two targets:
```bash
ENV=development ./env/bin/alembic -c alembic_<db>/alembic.ini upgrade head   # public
ENV=demo        ./env/bin/alembic -c alembic_<db>/alembic.ini upgrade head   # demo
```
Skipping the demo run leaves the demo schema missing the new column/table.

## Deployment (server)

The app is deployed with Docker / docker-compose. The demo environment is just
a **second container** of the same image, run with the demo env file. Nothing
about the dev/beta/prod containers changes.

### Key facts before you start
- **Demo connects to the DEV database**, not prod/beta. So `.env.demo` on the
  server must hold the **dev** DB credentials + `ENV=demo` + `DB_SCHEMA=demo`.
- `.env.demo` is **gitignored** — it is NOT in the repo or the image. Create it
  on the server by hand, the same way `.env.development` / `.env.beta` are
  created there.
- The `demo` schema lives inside the shared dev database, so once it has been
  migrated (from your local machine or anywhere with access), **every** server
  pointing at that dev DB already sees the demo tables. You do not migrate
  "per server".

### Step 1 — Put `.env.demo` on the server
Copy the server's dev env file and add the two demo lines:
```bash
cp .env.development .env.demo
# then edit .env.demo:  set  ENV=demo  and add  DB_SCHEMA=demo
```
(Keep all the DB host/user/password values identical to dev.)

### Step 2 — Run the demo container alongside the existing one
The current `docker-compose.yml` hardcodes `container_name: wfms_backend` and
host port `8000` (and `wfms_redis` / `6379`). A second stack must use a
different project name, container names, and host ports so they don't collide.
Easiest: a small override file `docker-compose.demo.yml`:
```yaml
services:
  backend:
    container_name: wfms_backend_demo
    ports:
      - "8001:8000"        # demo on host port 8001
  redis:
    container_name: wfms_redis_demo
    ports:
      - "6380:6379"        # separate redis cache for demo
```
Then bring it up as its own project, pointing `ENV_FILE` at the demo file:
```bash
ENV_FILE=.env.demo docker compose -p wfms_demo \
  -f docker-compose.yml -f docker-compose.demo.yml up -d --build
```
- `ENV_FILE=.env.demo` → compose injects `ENV=demo` + `DB_SCHEMA=demo` into the
  container, so it serves the `demo` schema.
- `-p wfms_demo` → separate project, so it runs next to the dev/beta stack.
- Demo gets its own Redis container, so cached data isn't mixed with dev.

### Step 3 — Point the demo domain at the demo container
Add a reverse-proxy (nginx) server block for the demo subdomain → demo port:
```nginx
server {
    server_name demo.onaqt.com;
    location / {
        proxy_pass http://127.0.0.1:8001;   # the demo container's host port
        proxy_set_header Host $host;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
    }
}
```
Then issue a TLS cert for `demo.onaqt.com` (e.g. `certbot --nginx`) and reload
nginx. The existing dev/beta/prod server blocks are untouched.

### Step 4 — Migrations on deploy
Because demo and dev share one database, **every schema change must be applied
to both schemas**. In your deploy/migration step run, per database:
```bash
ENV=development ./env/bin/alembic -c alembic_<db>/alembic.ini upgrade head   # public
DB_SCHEMA=demo  ./env/bin/alembic -c alembic_<db>/alembic.ini upgrade head   # demo
```
(Run from a checkout that has the dev env file. You can also `docker exec` into
a container that has the code + alembic available.) Skipping the demo run
leaves the demo schema missing the new column/table.

### What does NOT change on the server
- No new database / Supabase project.
- The dev/beta/prod containers, their env files, and their domains stay exactly
  as they are.
- No application/router/query code changes — only `ENV` differs per container.

## Notes / gotchas
- The libpq `options=-csearch_path=...` startup param is **stripped** by
  Supabase's pooler on both ports — that's why we use `SET` / `SET LOCAL`
  instead. Don't reintroduce `connect_args={"options": ...}`.
- Tables in `demo` start **empty**. Seed demo data separately if needed.
- Demo shares CPU/RAM/connection limits with dev (same physical DB).
- If a Supabase API client (PostgREST) needs the demo schema, add `demo` under
  Project Settings → API → Exposed schemas.
