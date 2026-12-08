# SpendWise

SpendWise is a student expense tracker built with Flask, SQLite, server-rendered Jinja templates, and Chart.js. Amounts are stored as integer paise. Every account's transactions, budgets, goals, recurring rules, splits, and quick-add presets are scoped to that user.

## Features

- Signup/login with password hashing, CSRF protection, per-user data isolation, custom categories, and transaction validation.
- Monthly budgets, live over-limit warnings, month filters, and allowance-cycle days remaining / safe-to-spend guidance.
- Recurring income and expenses, with automatic monthly generation and duplicate protection.
- Savings goals with contributions and dashboard progress bars.
- Expense splits with friend balances and settle-up tracking.
- Editable quick-add presets for common student purchases.
- Filtered CSV transaction exports, light/dark/system themes saved to the account, and responsive layouts.

## Run on Windows PowerShell

From the project directory:

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
Copy-Item .env.example .env
```

Set a private `SECRET_KEY` in `.env`, then start the server:

```powershell
.\.venv\Scripts\python.exe app.py
```

Open http://127.0.0.1:5000. The default local database is `instance/spendwise.db`. If PowerShell blocks script activation, the commands above work without activating the environment.

To select another local SQLite file, set `DATABASE_URL` in `.env`, for example `sqlite:///instance/spendwise.db`. Relative SQLite paths are resolved from this project directory. `SPENDWISE_DB` remains supported for direct filesystem paths. PostgreSQL URLs are not supported by this SQLite implementation.

## Tests

```powershell
.\.venv\Scripts\python.exe -m pytest -q
```

The tests create isolated temporary SQLite databases and do not use the local `instance/spendwise.db`.

## Render deployment

`render.yaml` and `Procfile` provide the Gunicorn start command. The Render blueprint configures `SECRET_KEY`, a SQLite `DATABASE_URL`, and a persistent disk mounted at `/var/data`. Persistent disks require a Render service plan that supports disks; Render's free filesystem is ephemeral and will lose SQLite data on redeploy/restart.

For a persistent-disk deployment, use:

```text
Build command: pip install -r requirements.txt
Start command: gunicorn --bind 0.0.0.0:$PORT app:app
DATABASE_URL=sqlite:////var/data/spendwise.db
SECRET_KEY=<a long randomly generated secret>
```

Do not use a PostgreSQL `DATABASE_URL` with this version: the app currently accepts SQLite URLs only. A PostgreSQL deployment requires a database adapter and schema migration that are not included here.

## Project structure

```text
app.py             Flask routes, validation, SQLite schema and migrations
templates/         Jinja pages and shared dialogs/macros
static/css/app.css Theme variables, accessibility states and responsive layout
static/js/app.js   Charts, UI interactions and JSON API calls
tests/             Isolated pytest coverage for core flows
```
