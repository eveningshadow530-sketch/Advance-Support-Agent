const $ = id => document.getElementById(id);
const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
const opts = (list, sel) => list.map(v => `<option value="${esc(v)}"${v === sel ? " selected" : ""}>${esc(v)}</option>`).join("");
const DEPTS = ["IT/Network", "HR", "Facilities", "Finance", "Admin"];
const STATUSES = ["open", "in_progress", "resolved"];
const label = s => String(s).replace("_", " ");
const deptBadge = d => `<span class="badge d-${esc(d)}">${esc(d)}</span>`;
const statusBadge = s => `<span class="badge s-${esc(s)}">${esc(label(s))}</span>`;
const byBadge = b => b === "llm" ? `<span class="badge by-llm">AI</span>` : `<span class="badge by-fallback">Rules</span>`;
const prioClass = p => p >= 100 ? "p-crit" : p >= 60 ? "p-high" : p >= 30 ? "p-med" : "p-low";
const prioBadge = p => `<span class="badge ${prioClass(p)}">${p}</span>`;
function ago(iso) {
  const s = Math.max(0, (Date.now() - new Date(iso).getTime()) / 1000);
  if (s < 60) return "just now";
  if (s < 3600) return Math.floor(s / 60) + " min ago";
  if (s < 86400) return Math.floor(s / 3600) + " h ago";
  return Math.floor(s / 86400) + " d ago";
}
async function loadAiPill() {
  try {
    const st = await (await fetch("/api/ai/status")).json();
    const el = $("aiPill");
    el.className = "pill " + (st.enabled ? "on" : "off");
    el.textContent = st.enabled ? "AI: Gemini online" : "AI: rules fallback";
    el.title = "Model: " + st.model;
  } catch (e) {}
}
loadAiPill();
setInterval(loadAiPill, 30000);
