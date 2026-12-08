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

## Run on Windows

The easiest option is to run `run.bat` from File Explorer or invoke `run.ps1` by its full path from any PowerShell folder. The script changes to the project directory, creates `.venv` and installs requirements when its virtual environment is missing, sets a development-only `SECRET_KEY` if needed, starts the app, and opens http://127.0.0.1:5000.

From PowerShell in the project directory, either run:

```powershell
.\run.ps1
```

or use the manual commands:

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
$env:SECRET_KEY = "local-development-only"
.\.venv\Scripts\python.exe app.py
```

Open http://127.0.0.1:5000. The default local database is `instance/spendwise.db`. To choose another SQLite file, set `DATABASE_URL`, for example `$env:DATABASE_URL = "sqlite:///instance/spendwise.db"`; relative paths resolve from the project directory. `SPENDWISE_DB` remains supported for direct filesystem paths. PostgreSQL URLs are not supported by this SQLite implementation.

## Tests

```powershell
.\.venv\Scripts\python.exe -m pytest -q
```

The tests create isolated temporary SQLite databases and do not use the local `instance/spendwise.db`.

## Render free-tier deployment

Connect the GitHub repository to Render and create a free web service (or use the included `render.yaml` blueprint):

```text
Root Directory: leave blank (the repository root contains app.py)
Build command: pip install -r requirements.txt
Start command: gunicorn --workers 1 --bind 0.0.0.0:$PORT app:app
SECRET_KEY: generate a long random secret in Render
DATABASE_URL: sqlite:////tmp/spendwise.db
```

The free service filesystem is ephemeral. Demo data in `/tmp/spendwise.db` can reset when the service restarts or is redeployed; this setup does not attach a persistent disk.

Do not use a PostgreSQL `DATABASE_URL` with this version: the app currently accepts SQLite URLs only. A PostgreSQL deployment requires a database adapter and schema migration that are not included here.

## Project structure

```text
app.py             Flask routes, validation, SQLite schema and migrations
templates/         Jinja pages and shared dialogs/macros
static/css/app.css Theme variables, accessibility states and responsive layout
static/js/app.js   Charts, UI interactions and JSON API calls
tests/             Isolated pytest coverage for core flows
```
