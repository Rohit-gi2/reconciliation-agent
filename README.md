# Bank Reconciliation

A React and Python app that matches bank transactions from a CSV to invoices. It checks the invoice number and amount first, then looks for similar matches. An optional Gemini step reviews cases the rules miss. A reviewer can approve, reject, or flag each suggestion, and decisions are saved in PostgreSQL.

## Screenshots

**Review queue** — Compare a bank transaction with its suggested invoice and approve, reject, or flag the match.

![Review queue showing a possible duplicate payment](frontend/img/review.png)

**Summary** — See transaction and suggestion counts by status.

![Summary showing counts for bank transactions and suggestions](frontend/img/summary.png)

**Audit log** — See how the app matched payments and what reviewers decided.

![Audit log showing match suggestions and unresolved transactions](frontend/img/audit.png)

## Run locally

```sh
docker compose up --build -d
docker compose run --rm api python -m app.generate_data
docker compose cp api:/data/bank_transactions.csv .
```

Open http://localhost:8080 and upload `bank_transactions.csv`. The demo uses fake data and runs without an API key. Running the generator again resets the demo database.

## Security

Run this demo locally with generated data. The UI and API listen on localhost, and the database and queue stay inside Docker. Their default credentials are for local development. The app has no login or HTTPS for public hosting.

To try Gemini, copy `.env.example` to `.env` if you don't already have one. Set `ENABLE_LLM=true` and add your key as `GEMINI_API_KEY`. Rebuild the worker with `docker compose up -d --build worker` and upload a fresh demo CSV.

Compose passes the key only to the worker. Gemini receives match scores, amount ratios, date offsets, and temporary candidate numbers. Keep `.env` private.
