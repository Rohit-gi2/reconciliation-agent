CREATE TABLE invoices (
  id         SERIAL PRIMARY KEY,
  invoice_no TEXT UNIQUE NOT NULL,
  customer   TEXT NOT NULL,
  amount     NUMERIC(12,2) NOT NULL,
  issue_date DATE NOT NULL,
  due_date   DATE NOT NULL,
  status     TEXT NOT NULL DEFAULT 'open'          -- open | paid
);

CREATE TABLE transactions (
  id          SERIAL PRIMARY KEY,
  tx_date     DATE NOT NULL,
  payer       TEXT NOT NULL,
  amount      NUMERIC(12,2) NOT NULL,
  reference   TEXT,
  source_file TEXT NOT NULL,
  row_no      INT  NOT NULL,
  status      TEXT NOT NULL DEFAULT 'unmatched',   -- unmatched | suggested | matched | flagged | unresolved
  UNIQUE (source_file, row_no)                     -- makes re-ingesting the same file a no-op
);

CREATE TABLE suggestions (
  id             SERIAL PRIMARY KEY,
  transaction_id INT NOT NULL REFERENCES transactions(id),
  invoice_id     INT NOT NULL REFERENCES invoices(id),
  method         TEXT NOT NULL,                    -- exact | fuzzy | llm | duplicate
  confidence     NUMERIC(4,2) NOT NULL,
  reason         TEXT NOT NULL,
  status         TEXT NOT NULL DEFAULT 'pending',  -- pending | approved | rejected | flagged
  note           TEXT,
  created_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
  decided_at     TIMESTAMPTZ,
  UNIQUE (transaction_id, invoice_id)
);

CREATE TABLE audit_log (
  id        SERIAL PRIMARY KEY,
  ts        TIMESTAMPTZ NOT NULL DEFAULT now(),
  actor     TEXT NOT NULL,                         -- system | exact | fuzzy | llm | reviewer
  action    TEXT NOT NULL,
  entity    TEXT NOT NULL,
  entity_id INT  NOT NULL,
  detail    TEXT
);
