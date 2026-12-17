import { useCallback, useEffect, useRef, useState } from "react";
import { api } from "./api";

const money = (n) => Number(n).toLocaleString("en-US", { style: "currency", currency: "USD" });
const norm = (s) => (s || "").trim().toLowerCase();
const daysBetween = (a, b) => Math.round((new Date(a) - new Date(b)) / 86400000);
const METHODS = { exact: "Exact match", fuzzy: "Fuzzy match", llm: "AI suggestion", duplicate: "Possible duplicate" };
const PAST = { approved: "Approved", rejected: "Rejected", flagged: "Flagged" };

// One row per field: what the bank says, what the invoice says, and whether they agree.
function fieldChecks(s) {
  const diff = Number(s.tx_amount) - Number(s.inv_amount);
  const days = daysBetween(s.tx_date, s.due_date);
  return [
    { label: "Payer", left: s.payer, right: s.customer, ok: norm(s.payer) === norm(s.customer), text: "Names differ" },
    { label: "Reference", left: s.reference || "None given", right: s.invoice_no,
      ok: norm(s.reference) === norm(s.invoice_no), text: s.reference ? "Reference differs" : "No reference" },
    { label: "Amount", left: money(s.tx_amount), right: money(s.inv_amount), ok: Math.abs(diff) < 0.005,
      text: `${diff < 0 ? "Short by" : "Over by"} ${money(Math.abs(diff))}` },
    { label: "Date", left: s.tx_date, right: `Due ${s.due_date}`, ok: Math.abs(days) <= 14,
      text: `${Math.abs(days)} days ${days > 0 ? "after" : "before"} due date`, okText: "Close to due date" },
  ];
}

function Suggestion({ s, onDecide }) {
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const act = async (decision) => {
    setBusy(true);
    await onDecide(s, decision, note);
    setBusy(false);
  };
  return (
    <article className="item">
      <div className="item-head">
        <strong>{METHODS[s.method] || s.method}</strong>
        <span className="confidence">{Math.round(s.confidence * 100)}% confidence</span>
      </div>
      <div className="scroll">
        <table className="ledger">
          <thead>
            <tr><th></th><th>Bank transaction</th><th>Invoice</th><th>Check</th></tr>
          </thead>
          <tbody>
            {fieldChecks(s).map((r) => (
              <tr key={r.label} className={r.ok ? "same" : "differs"}>
                <th scope="row">{r.label}</th>
                <td>{r.left}</td>
                <td>{r.right}</td>
                <td className="check">{r.ok ? r.okText || "Matches" : r.text}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <p className="reason">{s.reason}</p>
      <div className="decide">
        <input aria-label="Note (optional)" placeholder="Add a note (optional)" value={note}
               onChange={(e) => setNote(e.target.value)} />
        <button className="approve" disabled={busy} onClick={() => act("approved")}>Approve</button>
        <button className="reject" disabled={busy} onClick={() => act("rejected")}>Reject</button>
        <button className="flag" disabled={busy} onClick={() => act("flagged")}>Flag</button>
      </div>
    </article>
  );
}

function Review({ notify }) {
  const [items, setItems] = useState(null);
  const [error, setError] = useState("");

  const load = useCallback(() => {
    api.suggestions().then((d) => { setItems(d); setError(""); })
      .catch(() => setError("Couldn't reach the server. Check that the api container is running, then refresh."));
  }, []);
  useEffect(load, [load]);

  const onDecide = async (s, decision, note) => {
    try {
      await api.decide(s.id, decision, note);
      setItems((list) => list.filter((x) => x.id !== s.id));
      notify(`${PAST[decision]}: ${s.payer}, ${money(s.tx_amount)}.`);
    } catch (error) {
      notify(`Decision wasn't saved. ${error.message}`);
    }
  };

  return (
    <section>
      <div className="toolbar">
        <h2>{items ? `${items.length} waiting for review` : "Review queue"}</h2>
        <button onClick={load}>Refresh</button>
      </div>
      {error && <p className="error" role="alert">{error}</p>}
      {items && items.length === 0 && (
        <p className="empty">Nothing to review. Upload a bank file to start a reconciliation run.</p>
      )}
      {items && items.map((s) => <Suggestion key={s.id} s={s} onDecide={onDecide} />)}
    </section>
  );
}

function Summary() {
  const [data, setData] = useState(null);
  useEffect(() => { api.summary().then(setData).catch(() => setData({})); }, []);
  if (!data) return <p className="empty">Loading summary…</p>;
  const block = (title, obj, keys) => (
    <table className="plain">
      <caption>{title}</caption>
      <tbody>
        {keys.map((k) => (
          <tr key={k}><th scope="row">{k[0].toUpperCase() + k.slice(1)}</th><td>{(obj || {})[k] || 0}</td></tr>
        ))}
      </tbody>
    </table>
  );
  return (
    <section className="two-col">
      {block("Bank transactions", data.transactions, ["matched", "suggested", "flagged", "unmatched", "unresolved"])}
      {block("Suggestions", data.suggestions, ["pending", "approved", "rejected", "flagged"])}
    </section>
  );
}

function AuditLog() {
  const [rows, setRows] = useState(null);
  useEffect(() => { api.audit().then(setRows).catch(() => setRows([])); }, []);
  if (!rows) return <p className="empty">Loading audit log…</p>;
  if (!rows.length) return <p className="empty">No decisions recorded yet.</p>;
  return (
    <div className="scroll">
      <table className="plain wide">
        <thead><tr><th>Time</th><th>Who</th><th>Action</th><th>Detail</th></tr></thead>
        <tbody>
          {rows.map((r) => (
            <tr key={r.id}>
              <td>{new Date(r.ts).toLocaleString()}</td><td>{r.actor}</td><td>{r.action}</td><td>{r.detail}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export default function App() {
  const [tab, setTab] = useState("review");
  const [notice, setNotice] = useState("");
  const fileInput = useRef(null);

  const upload = async (e) => {
    const file = e.target.files[0];
    if (!file) return;
    try {
      await api.upload(file);
      setNotice(`Queued ${file.name}. Suggestions appear in the review queue once the worker finishes.`);
    } catch {
      setNotice("Upload failed. Check that the file is a CSV and the api container is running.");
    }
    e.target.value = "";
  };

  return (
    <div className="shell">
      <header>
        <div>
          <h1>Reconciliation review</h1>
          <p>Check each suggested match between bank transactions and invoices.</p>
        </div>
        <div className="upload-actions">
          <button type="button" onClick={() => fileInput.current?.click()}>Upload bank CSV</button>
          <a href={`${import.meta.env.BASE_URL}sample-bank-transactions.csv`} download>Download sample CSV</a>
          <input ref={fileInput} type="file" accept=".csv" onChange={upload} hidden />
        </div>
      </header>
      <nav aria-label="Sections">
        {[["review", "Review"], ["summary", "Summary"], ["audit", "Audit log"]].map(([id, label]) => (
          <button key={id} className={tab === id ? "tab on" : "tab"} aria-current={tab === id} onClick={() => setTab(id)}>
            {label}
          </button>
        ))}
      </nav>
      {notice && <p className="notice" role="status">{notice}</p>}
      {tab === "review" && <Review notify={setNotice} />}
      {tab === "summary" && <Summary />}
      {tab === "audit" && <AuditLog />}
    </div>
  );
}
