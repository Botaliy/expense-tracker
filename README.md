# Expense Tracker

Take a photo of a receipt, and Claude reads every line and puts it into a category. The rest of the app answers
the questions that follow: where the money went, what got more expensive, and whether the goals still fit.

A personal project in daily use. The interface is in Russian.

![Dashboard, expenses, monthly recap and goals, with made-up data](docs/screens.jpg)

## What it does

- **Receipts from photos**: line items, categories and a generic product name, so prices compare across shops.
  The same photo is never read twice, and look-alike receipts are marked as possible duplicates.
- **Bank statement import** (Revolut, Bank of Cyprus): rows are matched with photographed receipts instead of doubling them.
- **Month forecast, budgets, goals, challenges**, and a "what if I spent less on this" calculator.
- **Questions in plain words**: "how much did cafés cost this summer?"
- **Installable PWA**: on Android a receipt can be shared straight from the gallery.

The full list is in [docs/features.md](docs/features.md) (in Russian).

## Try it

No API key needed. This starts the app with made-up data in a separate database:

```bash
uv sync
uv run python -m scripts.demo      # http://127.0.0.1:8000, login demo / demo
```

## Worth a look in the code

- **The model writes SQL, but can't change anything** ([app/ask.py](app/ask.py)). It gets the schema and one tool.
  The tool opens a read-only connection, accepts a single `SELECT`, caps the rows and stops slow queries.
- **Importing the same statement twice changes nothing** ([app/bank_import.py](app/bank_import.py)). Every row has a stable
  fingerprint; matching to receipts goes by amount and nearby date.
- **Corrections stick** ([app/rules.py](app/rules.py)). Fix a category once, and the same line in the same shop gets it next time.
- **Every model call is logged with its cost** ([app/usage.py](app/usage.py)).

## Stack

FastAPI, SQLAlchemy, SQLite, Jinja2 with HTMX, Anthropic API. No separate frontend and no build step.
Runs in Docker behind nginx on a small VPS.

## Development

```bash
cp .env.example .env               # ANTHROPIC_API_KEY, login, password hash, SECRET_KEY
uv run uvicorn app.main:app --reload
uv run pytest
```

Deployment: [docs/deploy.md](docs/deploy.md) (in Russian).
