const $ = id => document.getElementById(id);
let datasetId = null, analysis = null;
const fmt = n => (n === null || n === undefined) ? "—" : Number(n).toLocaleString("ar-EG", {maximumFractionDigits: 2});
const esc = s => String(s ?? "").replace(/[&<>"]/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;"}[c]));

async function load(url, options) {
  $("status").textContent = "⏳ عم نحلّل البيانات…";
  const res = await fetch(url, options);
  const data = await res.json().catch(() => ({}));
  if (!res.ok) { $("status").textContent = "⚠️ " + (data.detail || "صار خطأ"); return; }
  datasetId = data.dataset_id; analysis = data.analysis;
  $("status").textContent = "✅ تم تحليل: " + data.name;
  render();
}

$("sampleBtn").onclick = () => load("/api/sample");
$("file").onchange = e => upload(e.target.files[0]);
function upload(file) {
  if (!file) return;
  const fd = new FormData(); fd.append("file", file);
  load("/api/analyze", {method: "POST", body: fd});
}
["dragover", "dragleave", "drop"].forEach(ev =>
  document.addEventListener(ev, e => {
    e.preventDefault();
    document.body.classList.toggle("drag", ev === "dragover");
    if (ev === "drop") upload(e.dataTransfer.files[0]);
  }));

function render() {
  const a = analysis;
  $("results").hidden = false;
  $("reportMd").href = `/api/report/${datasetId}?format=md`;
  $("reportHtml").href = `/api/report/${datasetId}?format=html`;
  const numeric = a.profiles.filter(p => p.type === "numeric").length;
  $("kpis").innerHTML = [
    [fmt(a.rows), "صف بيانات"], [fmt(a.columns.length), "عمود"],
    [a.quality.score + "/100", "جودة البيانات"],
    [fmt(a.quality.missing_cells), "خلية مفقودة"],
    [fmt(a.anomalies.length), "قيمة شاذة"], [fmt(numeric), "عمود رقمي"],
  ].map(([v, l]) => `<div class="kpi"><b>${v}</b><span>${l}</span></div>`).join("");
  $("insights").innerHTML = a.insights.map(i => `<li>${esc(i)}</li>`).join("");
  $("chips").innerHTML = ["شو أعلى فئة؟", "ما متوسط أول عمود رقمي؟", "في قيم شاذة؟",
    "شو أقوى ارتباط؟", "توقع الشهر القادم", "كم عدد الصفوف؟"]
    .map(q => `<button class="chip">${q}</button>`).join("");
  document.querySelectorAll(".chip").forEach(c =>
    c.onclick = () => { $("question").value = c.textContent; ask(); });
  drawBar(); drawHist(); drawTime(); drawScatter(); drawProfiles(); drawHeat(); drawAnomalies(); drawPreview();
  $("results").scrollIntoView({behavior: "smooth"});
}

async function ask() {
  const q = $("question").value.trim();
  if (!q || !datasetId) return;
  const box = $("answer"); box.hidden = false; box.textContent = "⏳ عم نفكّر…";
  const res = await fetch("/api/query", {method: "POST",
    headers: {"Content-Type": "application/json"},
    body: JSON.stringify({dataset_id: datasetId, question: q})});
  const data = await res.json();
  box.textContent = "🤖 " + (data.answer || data.detail || "ما عرفت أجاوب");
}
$("askBtn").onclick = ask;
$("question").addEventListener("keydown", e => { if (e.key === "Enter") ask(); });

function ctx(id) {
  const c = $(id), dpr = window.devicePixelRatio || 1;
  const w = c.clientWidth || 520, h = 260;
  c.width = w * dpr; c.height = h * dpr; c.style.height = h + "px";
  const g = c.getContext("2d"); g.scale(dpr, dpr);
  g.font = "12px system-ui"; return [g, w, h];
}
const COLORS = ["#38bdf8", "#22d3ee", "#34d399", "#a78bfa", "#fbbf24", "#fb7185", "#60a5fa", "#2dd4bf"];

function drawBar() {
  const bar = analysis.charts.bar; if (!bar) return;
  $("barTitle").textContent = `🏆 مجموع «${bar.value || "العدد"}» حسب «${bar.group}»`;
  const [g, w, h] = ctx("barChart"), data = bar.data.slice(0, 8);
  const max = Math.max(...data.map(d => d.value), 1), bw = (w - 40) / data.length;
  data.forEach((d, i) => {
    const bh = (h - 60) * d.value / max, x = 20 + i * bw;
    g.fillStyle = COLORS[i % COLORS.length];
    g.beginPath(); g.roundRect(x + 4, h - 34 - bh, bw - 8, bh, 6); g.fill();
    g.fillStyle = "#e8f1ff"; g.textAlign = "center";
    g.fillText(fmt(d.value), x + bw / 2, h - 40 - bh);
    g.fillStyle = "#9db4d4";
    g.fillText(String(d.label).slice(0, 12), x + bw / 2, h - 14);
  });
}
function drawHist() {
  const hist = analysis.charts.histogram; if (!hist) return;
  $("histTitle").textContent = `📈 توزيع «${hist.column}»`;
  const [g, w, h] = ctx("histChart"), bins = hist.bins;
  const max = Math.max(...bins.map(b => b.count), 1), bw = (w - 40) / bins.length;
  bins.forEach((b, i) => {
    const bh = (h - 60) * b.count / max;
    g.fillStyle = "rgba(56,189,248,.75)";
    g.fillRect(20 + i * bw + 1, h - 34 - bh, bw - 2, bh);
    g.fillStyle = "#9db4d4"; g.textAlign = "center";
    if (i % 2 === 0) g.fillText(fmt(b.from), 20 + i * bw + bw / 2, h - 14);
  });
}
function drawTime() {
  const ts = analysis.charts.timeseries; if (!ts) return;
  $("tsTitle").textContent = `🗓️ «${ts.value || "العدد"}» عبر الزمن + التوقع`;
  const [g, w, h] = ctx("tsChart");
  const actual = ts.data, fc = analysis.forecast ? analysis.forecast.forecast : [];
  const all = [...actual.map(p => p.value), ...fc.map(p => p.value)];
  const max = Math.max(...all, 1), min = Math.min(...all, 0);
  const X = i => 30 + i * (w - 60) / Math.max(all.length - 1, 1);
  const Y = v => h - 40 - (h - 70) * (v - min) / Math.max(max - min, 1);
  g.strokeStyle = "#38bdf8"; g.lineWidth = 2.5; g.beginPath();
  actual.forEach((p, i) => i ? g.lineTo(X(i), Y(p.value)) : g.moveTo(X(i), Y(p.value)));
  g.stroke();
  if (fc.length) {
    g.strokeStyle = "#fbbf24"; g.setLineDash([6, 5]); g.beginPath();
    g.moveTo(X(actual.length - 1), Y(actual[actual.length - 1].value));
    fc.forEach((p, i) => g.lineTo(X(actual.length + i), Y(p.value)));
    g.stroke(); g.setLineDash([]);
  }
  g.fillStyle = "#9db4d4"; g.textAlign = "center";
  actual.forEach((p, i) => { if (i % Math.ceil(actual.length / 6) === 0) g.fillText(p.label, X(i), h - 14); });
}
function drawScatter() {
  const s = analysis.charts.scatter; if (!s) return;
  $("scatterTitle").textContent = `🔗 «${s.x}» × «${s.y}» (r=${s.r})`;
  const [g, w, h] = ctx("scatterChart"), pts = s.points;
  const xs = pts.map(p => p[0]), ys = pts.map(p => p[1]);
  const [x0, x1, y0, y1] = [Math.min(...xs), Math.max(...xs), Math.min(...ys), Math.max(...ys)];
  g.fillStyle = "rgba(34,211,238,.65)";
  pts.forEach(([x, y]) => {
    g.beginPath();
    g.arc(30 + (w - 60) * (x - x0) / Math.max(x1 - x0, 1),
          h - 40 - (h - 70) * (y - y0) / Math.max(y1 - y0, 1), 3.2, 0, 7);
    g.fill();
  });
}
function drawProfiles() {
  const typeAr = {numeric: "رقمي", categorical: "فئوي", date: "تاريخ", empty: "فارغ"};
  $("profiles").innerHTML = "<tr><th>العمود</th><th>النوع</th><th>مفقود%</th><th>فريد</th>" +
    "<th>المتوسط</th><th>الوسيط</th><th>الأدنى</th><th>الأعلى</th><th>شواذ</th></tr>" +
    analysis.profiles.map(p => `<tr><td><b>${esc(p.name)}</b></td>
      <td><span class="badge">${typeAr[p.type] || p.type}</span></td>
      <td>${p.missing_pct}%</td><td>${fmt(p.unique)}</td><td>${fmt(p.mean)}</td>
      <td>${fmt(p.median)}</td><td>${esc(p.min ?? "—")}</td><td>${esc(p.max ?? "—")}</td>
      <td>${p.outliers ?? "—"}</td></tr>`).join("");
}
function drawHeat() {
  const {columns, matrix} = analysis.correlations, el = $("heatmap");
  if (!columns.length) { el.textContent = "لا أعمدة رقمية."; return; }
  el.style.gridTemplateColumns = `90px repeat(${columns.length},1fr)`;
  let html = "<div></div>" + columns.map(c => `<div style="text-align:center;color:#9db4d4">${esc(c)}</div>`).join("");
  columns.forEach(a => {
    html += `<div style="color:#9db4d4">${esc(a)}</div>`;
    columns.forEach(b => {
      const r = matrix[a][b] ?? 0, t = Math.abs(r);
      const bg = r >= 0 ? `rgba(56,189,248,${.15 + t * .85})` : `rgba(251,113,133,${.15 + t * .85})`;
      html += `<div class="heat-cell" style="background:${bg}">${r}</div>`;
    });
  });
  el.innerHTML = html;
}
function drawAnomalies() {
  const el = $("anomalies");
  el.innerHTML = analysis.anomalies.length
    ? analysis.anomalies.slice(0, 8).map(a =>
        `<div class="anomaly">🚨 صف ${a.row}: «${esc(a.column)}» = <b>${fmt(a.value)}</b>
         (z=${a.z_score}) — النطاق المتوقع ${fmt(a.expected_range[0])} … ${fmt(a.expected_range[1])}</div>`).join("")
    : "✅ ما في قيم شاذة واضحة.";
}
function drawPreview() {
  const cols = analysis.columns;
  $("preview").innerHTML = "<tr>" + cols.map(c => `<th>${esc(c)}</th>`).join("") + "</tr>" +
    analysis.preview.map(r => "<tr>" + cols.map(c => `<td>${esc(r[c])}</td>`).join("") + "</tr>").join("");
}
window.addEventListener("resize", () => { if (analysis) { drawBar(); drawHist(); drawTime(); drawScatter(); } });
