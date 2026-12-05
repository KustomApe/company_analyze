// 企業を比べる（2〜4社を並べる）と、企業ページの「同業他社」
import { esc, fmtInt, fmtDate, fmtYen, api, navigate } from "./util.js";

const MAX = 4;
const COLORS = ["#3b78d8", "#d9822b", "#2e9e6a", "#a55bc4"];
const pct = (v) => v == null ? "—" : `${(v * 100).toFixed(1)}%`;
const signed = (v) => v == null ? "—" : `${v > 0 ? "+" : ""}${(v * 100).toFixed(1)}%`;
const yen = (v) => v == null ? "—" : fmtYen(v);
// 軸の目盛り用の短い金額表記
const short = (v) => { const a = Math.abs(v); return a >= 1e12 ? `${(v / 1e12).toFixed(a >= 1e13 ? 0 : 1)}兆円` : a >= 1e8 ? `${Math.round(v / 1e8).toLocaleString()}億円` : a >= 1e4 ? `${Math.round(v / 1e4).toLocaleString()}万円` : `${Math.round(v)}円`; };

// [ラベル, 値を取る関数, 表示, 大きいほど良いか（null は比べない）, 棒を描くか]
const ROWS = [
  ["基本", [
    ["業種", (c) => c.industry, esc],
    ["所在地", (c) => c.prefecture_name, esc],
    ["設立", (c) => c.established_date || (c.founding_year && `${c.founding_year}年`), (v) => v ? esc(String(v).includes("-") ? fmtDate(v) : v) : "—"],
    ["上場", (c) => c.is_listed ? `上場 ${(c.securities_code || "").slice(0, 4)}` : "非上場", esc],
    ["従業員数", (c) => c.employees, (v, c) => v == null ? "—" : `${fmtInt(v)}人<small>${esc(c.employees_source || "")}</small>`, null, true],
    ["資本金", (c) => c.capital, yen, null, true],
  ]],
  ["業績（最新期）", [
    ["売上高", (c) => c.fin.net_sales, yen, true, true],
    ["売上高 前期比", (c) => c.fin.sales_growth, signed, true],
    ["経常利益", (c) => c.fin.ordinary_income, yen, true],
    ["経常利益率", (c) => c.fin.ordinary_margin, pct, true],
    ["当期純利益", (c) => c.fin.net_income, yen, true],
    ["純利益率", (c) => c.fin.net_margin, pct, true],
    ["総資産", (c) => c.fin.total_assets, yen, null, true],
    ["純資産", (c) => c.fin.net_assets, yen, null, true],
    ["自己資本比率", (c) => c.fin.equity_ratio, pct, true],
    ["ROE", (c) => c.fin.roe, pct, true],
    ["営業キャッシュフロー", (c) => c.fin.operating_cf, yen, true],
    ["従業員1人あたり売上高", (c) => c.fin.sales_per_employee, yen, true],
  ]],
  ["活動", [
    ["特許・意匠・商標", (c) => c.patents, (v) => `${fmtInt(v)}件`, true],
    ["届出・認定", (c) => c.certifications, (v) => `${fmtInt(v)}件`, true],
    ["補助金の交付", (c) => c.subsidies, (v) => `${fmtInt(v)}件`, true],
    ["官公需の落札", (c) => c.awards, (v, c) => `${fmtInt(v)}件${c.awards_total ? `<small>${fmtYen(c.awards_total)}</small>` : ""}`, true],
  ]],
];

const finNote = (c) => !c.fin_source ? "財務データなし" :
  `${c.fin_source.name}${c.fin_source.consolidated ? "（連結）" : ""} ${esc(String(c.fin_source.period_end || "").slice(0, 7).replace("-", "/"))}期` +
  (c.fin_source.irregular_months ? `<b class="ng">（${c.fin_source.irregular_months}か月の変則決算）</b>` : "");

export async function renderCompare(app, params) {
  document.title = "企業を比べる - 企業データベース";
  const cns = (params.get("cn") || "").split(",").filter((x) => /^\d{13}$/.test(x)).slice(0, MAX);
  const setCns = (list) => navigate(list.length ? `/compare?cn=${list.join(",")}` : "/compare", true);
  app.innerHTML = `<div class="loading">読み込み中…</div>`;
  let items = [];
  if (cns.length) {
    try { items = (await api(`/api/compare?cn=${cns.join(",")}`)).items; }
    catch (err) { app.innerHTML = `<div class="empty">${esc(err.message)}</div>`; return; }
  }

  const chips = items.map((c, i) => `<span class="cmp-chip" style="--c:${COLORS[i]}"><a href="/c/${c.corporate_number}" data-link>${esc(c.name)}</a><button data-rm="${c.corporate_number}" aria-label="${esc(c.name)} を外す">×</button></span>`).join("");
  app.innerHTML = `
    <h1 class="page-title">企業を比べる</h1>
    <p class="w-summary">最大${MAX}社を並べて、規模・業績・活動を比べます。各行で最も良い値を太字にしています。</p>
    <div class="cmp-bar">${chips}
      ${items.length < MAX ? `<div class="picker cmp-picker"><input id="cmp-q" placeholder="会社を追加（社名・証券コード）" autocomplete="off"><ul id="cmp-res" hidden></ul></div>` : ""}
      ${items.length ? `<button id="cmp-csv">CSV で保存</button>` : ""}
    </div>
    ${items.length ? `${trendHtml(items)}<section class="card"><div class="table-wrap">${tableHtml(items)}</div>
      <p class="src">出典: 国税庁法人番号公表サイト、EDINET（金融庁）、gBizINFO（経済産業省）、調達ポータル（デジタル庁）。財務は最新の有価証券報告書（連結があれば連結）、無ければ gBizINFO の財務情報。</p></section>
      <section class="card" id="cmp-peers"><h2>候補: ${esc(items[0].name)} の同業他社</h2><div id="cmp-peers-body" class="hint">読み込み中…</div></section>`
      : `<section class="card"><p>上の欄で会社を検索して追加してください。企業ページの「同業他社」からも比較を始められます。</p></section>`}`;

  app.querySelectorAll("[data-rm]").forEach((b) => b.onclick = () => setCns(cns.filter((x) => x !== b.dataset.rm)));
  const csv = document.getElementById("cmp-csv");
  if (csv) csv.onclick = () => downloadCsv(items);
  wirePicker(cns, setCns);
  wireTrend(items);
  if (items.length) {
    const el = document.getElementById("cmp-peers-body");
    api(`/api/company/${items[0].corporate_number}/peers?limit=8`).then((d) => {
      const rest = d.items.filter((p) => !cns.includes(p.corporate_number));
      el.className = "";
      el.innerHTML = rest.length ? `<p class="hint">${esc(d.basis)}</p>${peerTable(rest, (p) =>
        cns.length < MAX ? `<button data-add="${p.corporate_number}">比較に追加</button>` : "")}` : `<p class="hint">候補が見つかりませんでした。</p>`;
      el.querySelectorAll("[data-add]").forEach((b) => b.onclick = () => setCns([...cns, b.dataset.add]));
    }).catch(() => { el.textContent = "読み込めませんでした"; });
  }
}

function tableHtml(items) {
  let h = `<table class="cmp-table"><colgroup><col class="lbl">${items.map(() => "<col>").join("")}</colgroup><thead><tr><th></th>${items.map((c, i) =>
    `<th style="--c:${COLORS[i]}"><a href="/c/${c.corporate_number}" data-link>${esc(c.name)}</a><small>${finNote(c)}</small></th>`).join("")}</tr></thead><tbody>`;
  for (const [group, rows] of ROWS) {
    h += `<tr class="cmp-group"><th colspan="${items.length + 1}">${group}</th></tr>`;
    for (const [label, get, fmt, higher, bar] of rows) {
      const vals = items.map(get);
      const nums = vals.filter((v) => typeof v === "number");
      const best = higher != null && nums.length > 1 && new Set(nums).size > 1 ? (higher ? Math.max(...nums) : Math.min(...nums)) : null;
      const maxAbs = bar ? Math.max(...nums.map(Math.abs), 0) : 0;
      h += `<tr><th>${label}</th>${vals.map((v, i) => {
        const w = bar && typeof v === "number" && maxAbs ? Math.max(1, Math.abs(v) / maxAbs * 100) : 0;
        return `<td class="${v === best ? "best" : ""} ${typeof v === "number" && v < 0 ? "neg" : ""}">${v == null || v === "" ? "—" : fmt(v, items[i])}${w ? `<i class="cmp-barline" style="width:${w}%;background:${COLORS[i]}"></i>` : ""}</td>`;
      }).join("")}</tr>`;
    }
  }
  return h + "</tbody></table>";
}

// 売上高の推移（実額か、最も古い期を100とした指数）
function trendHtml(items) {
  if (!items.some((c) => c.sales_history.filter((s) => s.net_sales != null).length >= 2)) return "";
  return `<section class="card"><h2>売上高の推移<small>最新の有価証券報告書（または gBizINFO）の過去5期</small></h2>
    <div class="seg" id="cmp-mode"><button data-m="abs">実額</button><button data-m="idx">伸び率（5期前＝100）</button></div>
    <div class="cmp-legend">${items.map((c, i) => `<span><i style="background:${COLORS[i]}"></i>${esc(c.name)}</span>`).join("")}</div>
    <div class="cmp-fig"><svg id="cmp-svg" role="img" aria-label="売上高の推移"></svg></div></section>`;
}

function wireTrend(items) {
  const svg = document.getElementById("cmp-svg");
  if (!svg) return;
  const all = items.flatMap((c) => c.sales_history.map((s) => s.net_sales).filter((v) => v > 0));
  let mode = Math.max(...all) / Math.min(...all) > 20 ? "idx" : "abs";  // 規模が大きく違うときは指数で
  const draw = () => {
    document.querySelectorAll("#cmp-mode button").forEach((b) => b.setAttribute("aria-pressed", b.dataset.m === mode));
    const W = svg.clientWidth || 900, H = svg.clientHeight || 260, pad = { l: 72, r: 40, t: 12, b: 28 };
    const years = Math.max(...items.map((c) => Math.max(0, ...c.sales_history.map((s) => s.years_back))));
    const lines = items.map((c) => {
      const pts = c.sales_history.filter((s) => s.net_sales != null).sort((a, b) => b.years_back - a.years_back);
      const base = pts[0]?.net_sales;
      return pts.map((s) => ({ x: s.years_back, v: mode === "idx" ? (base ? s.net_sales / base * 100 : null) : s.net_sales })).filter((p) => p.v != null);
    });
    const vs = lines.flat().map((p) => p.v);
    if (!vs.length) { svg.innerHTML = ""; return; }
    let lo = Math.min(...vs), hi = Math.max(...vs);
    if (mode === "abs") lo = Math.min(0, lo);
    const span = hi - lo || 1;
    lo = mode === "abs" && lo >= 0 ? 0 : lo - span * 0.05; hi += span * 0.05;
    const X = (yb) => pad.l + (years ? (years - yb) / years : 0.5) * (W - pad.l - pad.r);
    const Y = (v) => pad.t + (hi - v) / (hi - lo) * (H - pad.t - pad.b);
    const tick = (v) => mode === "idx" ? Math.round(v) : short(v);
    let g = [0, 0.5, 1].map((t) => { const v = lo + (hi - lo) * t; return `<line x1="${pad.l}" x2="${W - pad.r}" y1="${Y(v)}" y2="${Y(v)}" stroke="var(--line)"/><text x="${pad.l - 6}" y="${Y(v) + 4}" text-anchor="end">${tick(v)}</text>`; }).join("");
    if (mode === "idx") g += `<line x1="${pad.l}" x2="${W - pad.r}" y1="${Y(100)}" y2="${Y(100)}" stroke="var(--faint)" stroke-dasharray="3 3"/>`;
    for (let yb = years; yb >= 0; yb--) g += `<text x="${X(yb)}" y="${H - 8}" text-anchor="middle">${yb === 0 ? "最新期" : `${yb}期前`}</text>`;
    lines.forEach((pts, i) => {
      if (!pts.length) return;
      g += `<polyline fill="none" stroke="${COLORS[i]}" stroke-width="2.5" points="${pts.map((p) => `${X(p.x)},${Y(p.v)}`).join(" ")}"/>`;
      g += pts.map((p) => `<circle cx="${X(p.x)}" cy="${Y(p.v)}" r="3.5" fill="${COLORS[i]}"><title>${esc(items[i].name)} ${p.x ? p.x + "期前" : "最新期"}: ${mode === "idx" ? p.v.toFixed(1) : fmtYen(p.v)}</title></circle>`).join("");
    });
    svg.innerHTML = g;
  };
  document.getElementById("cmp-mode").onclick = (e) => { const b = e.target.closest("button"); if (b) { mode = b.dataset.m; draw(); } };
  new ResizeObserver(draw).observe(svg);
}

function wirePicker(cns, setCns) {
  const input = document.getElementById("cmp-q"), list = document.getElementById("cmp-res");
  if (!input) return;
  let timer;
  input.oninput = () => {
    clearTimeout(timer);
    const q = input.value.trim();
    if (!q) { list.hidden = true; return; }
    timer = setTimeout(async () => {
      const d = await api(`/api/search?q=${encodeURIComponent(q)}&limit=8`).catch(() => ({ items: [] }));
      const rows = d.items.filter((r) => !cns.includes(r.corporate_number));
      list.innerHTML = rows.length ? rows.map((r) => `<li><button data-cn="${r.corporate_number}">${esc(r.name)}<small>${esc(r.address || "")}${r.securities_code ? ` ／ ${esc(r.securities_code.slice(0, 4))}` : ""}</small></button></li>`).join("") : `<li class="none">見つかりません</li>`;
      list.hidden = false;
      list.querySelectorAll("button").forEach((b) => b.onclick = () => setCns([...cns, b.dataset.cn]));
    }, 250);
  };
}

function downloadCsv(items) {
  const cell = (v) => { const s = v == null ? "" : String(v); return /[",\n]/.test(s) ? `"${s.replaceAll('"', '""')}"` : s; };
  const lines = [["項目", ...items.map((c) => c.name)], ["法人番号", ...items.map((c) => c.corporate_number)],
    ["財務の出典", ...items.map((c) => c.fin_source ? `${c.fin_source.name} ${c.fin_source.period_end}` : "")]];
  for (const [group, rows] of ROWS) for (const [label, get] of rows) lines.push([`${group}: ${label}`, ...items.map(get)]);
  const blob = new Blob(["﻿" + lines.map((l) => l.map(cell).join(",")).join("\r\n")], { type: "text/csv" });
  const a = Object.assign(document.createElement("a"), { href: URL.createObjectURL(blob), download: `企業比較_${new Date().toLocaleDateString("sv")}.csv` });
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 1000);
}

function peerTable(rows, action) {
  const listed = rows.some((p) => p.is_listed);
  return `<div class="table-wrap"><table><thead><tr><th>会社</th><th class="num">${listed ? "売上高" : "従業員数"}</th><th>${listed ? "証券コード" : "所在地"}</th><th></th></tr></thead><tbody>
    ${rows.map((p) => `<tr><td><a href="/c/${p.corporate_number}" data-link>${esc(p.name)}</a></td>
      <td class="num">${listed ? yen(p.net_sales) : p.employees != null ? fmtInt(p.employees) + "人" : "—"}</td>
      <td>${listed ? esc((p.securities_code || "").slice(0, 4)) : esc(p.prefecture_name || "")}</td><td>${action(p)}</td></tr>`).join("")}
  </tbody></table></div>`;
}

// 企業ページの「同業他社」セクション
export async function renderPeers(el, cn) {
  let d;
  try { d = await api(`/api/company/${cn}/peers?limit=8`); }
  catch { el.textContent = "読み込めませんでした"; return; }
  el.className = "";
  if (!d.items.length) { el.innerHTML = `<p class="hint">業種や規模のデータが足りず、同業他社を探せませんでした。<a href="/compare?cn=${cn}" data-link>会社を選んで比べる →</a></p>`; return; }
  const top = d.items.slice(0, 3).map((p) => p.corporate_number);
  el.innerHTML = `<p class="hint">${esc(d.basis)}</p>${peerTable(d.items, (p) => `<a href="/compare?cn=${cn},${p.corporate_number}" data-link>比べる</a>`)}
    <p><a class="btn" href="/compare?cn=${[cn, ...top].join(",")}" data-link>上位3社とまとめて比べる →</a></p>`;
}
