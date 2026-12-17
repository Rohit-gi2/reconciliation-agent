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

Copy `.env.example` to `.env` if you don't already have one. Set `POSTGRES_PASSWORD`
and `RABBITMQ_PASSWORD` to two different hex passwords. Run `openssl rand -hex 24`
once for each password.

```sh
docker compose up --build -d
docker compose run --rm api python -m app.generate_data
docker compose cp api:/data/bank_transactions.csv .
```

Open http://localhost:8080 and upload `bank_transactions.csv`. The demo uses fake data and runs without an API key. Running the generator again resets the demo database.

Use **Download sample CSV** next to the upload button to see the expected format. Keep the
header row and replace the example rows with your payments. Use `YYYY-MM-DD` dates and plain
decimal amounts. The invoice reference can be blank. For a batch that matches the seeded
demo invoices, use the generated `bank_transactions.csv`.

If you ran the older Compose setup, its existing volumes can still have the old credentials.
For a fresh demo, stop the old stack with `docker compose stop`, then run the commands above
with `docker compose -p reconciliation-secure` in place of `docker compose`. This uses fresh
volumes and keeps the old data intact.

## Security

Run this demo locally with generated data. The UI and API listen on localhost, and the database and queue have no published ports. Keep your service passwords in the ignored `.env` file. The app has no login or HTTPS for public hosting.

To try Gemini, set `ENABLE_LLM=true` and add your key as `GEMINI_API_KEY` in `.env`. Rebuild the worker with `docker compose up -d --build worker` and upload a fresh demo CSV.

Compose passes the key only to the worker. Gemini receives match scores, amount ratios, date offsets, temporary candidate numbers, and relevant demo policy excerpts. Keep `.env` private.

## Policy retrieval (RAG)

For payments sent to Gemini, the worker looks up the relevant Markdown policy for each candidate. Gemini gets that guidance along with the match evidence. When Gemini suggests a match, the review queue shows its explanation and the policy title. The reviewer still makes the decision.

To see it, enable Gemini and process a fresh synthetic batch. Look for an AI suggestion on a partial payment and read the policy reference under the comparison table.

## MCP summary tool

The local MCP server exposes one read-only tool, `get_reconciliation_summary`. It returns the same status counts as the Summary tab. It runs over stdio and needs no Gemini key.

```sh
docker compose up -d --build api worker
docker compose exec -T api python -m app.mcp_server --check
```

The check starts the server and calls the tool over MCP. To connect a local MCP host, use `docker compose exec -T api python -m app.mcp_server` as its stdio command and set its working directory to this repository.
