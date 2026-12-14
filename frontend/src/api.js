const BASE = "/api";

async function req(path, opts) {
  const res = await fetch(BASE + path, opts);
  if (!res.ok) {
    const body = await res.json().catch(() => null);
    const detail = typeof body?.detail === "string" ? body.detail : "Request failed.";
    throw new Error(detail);
  }
  return res.json();
}

export const api = {
  suggestions: (status = "pending") => req(`/suggestions?status=${status}`),
  decide: (id, decision, note) =>
    req(`/suggestions/${id}/decision`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ decision, note: note || null }),
    }),
  summary: () => req("/summary"),
  audit: () => req("/audit-log"),
  upload: (file) => {
    const fd = new FormData();
    fd.append("file", file);
    return req("/webhook/bank-file", { method: "POST", body: fd });
  },
};
