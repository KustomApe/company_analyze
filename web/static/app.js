// 企業データベース フロントエンド（ビルド不要の素の JS）
const app = document.getElementById("app");

import { PREFS, esc, num, fmtInt, fmtDate, safeUrl, fmtYen, fmtMillion, fmtPct, api, navigate } from "./util.js";
import { renderSubsidies, renderSubsidy, renderGuide, renderCompanySubsidies } from "./subsidies.js";
import { renderWatchlist, wireWatchButton, updateWatchBadge } from "./watchlist.js";
import { renderCompare, renderPeers } from "./compare.js";

document.addEventListener("click", (e) => {
  const a = e.target.closest("a[data-link]");
  if (a && !e.metaKey && !e.ctrlKey && !e.shiftKey && e.button === 0) {
    e.preventDefault();
    navigate(a.getAttribute("href"));
  }
});
window.addEventListener("popstate", route);
window.addEventListener("app:navigate", route);

document.getElementById("topsearch").addEventListener("submit", (e) => {
  e.preventDefault();
  const q = new FormData(e.target).get("q").trim();
  if (q) navigate(`/?q=${encodeURIComponent(q)}`);
});

// ---------- ルーティング ----------
function route() {
  const path = location.pathname;
  const m = path.match(/^\/c\/(\d{13})$/);
  const params = new URLSearchParams(location.search);
  document.body.classList.toggle("home", path === "/" && !params.get("q"));
  document.querySelectorAll(".nav a").forEach((a) => {
    const h = a.getAttribute("href");
    a.classList.toggle("active", h === "/subsidies" ? path.startsWith("/subsidies") && path !== "/subsidies/guide" : path === h);
  });
  window.scrollTo(0, 0);
  updateWatchBadge();
  if (path === "/watchlist") return renderWatchlist(app);
  if (path === "/compare") return renderCompare(app, params);
  if (m) return renderCompany(m[1]);
  if (path === "/subsidies/guide") return renderGuide(app);
  const sm = path.match(/^\/subsidies\/([A-Za-z0-9]+)$/);
  if (sm) return renderSubsidy(app, sm[1], params);
  if (path === "/subsidies") return renderSubsidies(app, params);
  if (params.get("q")) return renderSearch(params);
  return renderHome();
}

// ---------- ホーム ----------
async function renderHome() {
  document.title = "企業データベース";
  app.innerHTML = `
    <div class="hero">
      <h1>日本の法人を検索</h1>
      <p>国税庁の法人番号データに、gBizINFO・EDINET・調達ポータルの情報を結び付けて表示します</p>
      <form id="homesearch" role="search">
        <input type="search" name="q" placeholder="会社名・法人番号（13桁）・証券コード（4桁）" autofocus autocomplete="off" aria-label="検索">
      </form>
      <div class="examples">例: <a href="/?q=トヨタ自動車" data-link>トヨタ自動車</a><a href="/?q=7974" data-link>7974</a><a href="/?q=ソニーグループ" data-link>ソニーグループ</a><a href="/?q=キーエンス" data-link>キーエンス</a></div>
      <div class="stats" id="stats"></div>
    </div>`;
  document.getElementById("homesearch").addEventListener("submit", (e) => {
    e.preventDefault();
    const q = new FormData(e.target).get("q").trim();
    if (q) navigate(`/?q=${encodeURIComponent(q)}`);
  });
  try {
    const s = await api("/api/stats");
    document.getElementById("stats").innerHTML = [
      ["法人", s.corporations], ["EDINET 書類", s.edinet_documents], ["落札実績", s.procurement_awards],
      ["特許・意匠・商標", s.gbiz_patents], ["補助金", s.gbiz_subsidies],
    ].map(([l, n]) => `<div><b>${fmtInt(n)}</b>${l}</div>`).join("");
  } catch { /* 統計は無くてもよい */ }
}

// ---------- 検索 ----------
async function renderSearch(params) {
  const q = params.get("q");
  document.title = `${q} - 検索 - 企業データベース`;
  document.querySelector("#topsearch input").value = q;
  const pref = params.get("pref") || "";
  const listed = params.get("listed") === "1";
  const closed = params.get("closed") === "1";
  app.innerHTML = `
    <div class="filters">
      <select id="f-pref" aria-label="都道府県"><option value="">すべての都道府県</option>
        ${PREFS.map((p, i) => { const c = String(i + 1).padStart(2, "0"); return `<option value="${c}" ${c === pref ? "selected" : ""}>${p}</option>`; }).join("")}
      </select>
      <label><input type="checkbox" id="f-listed" ${listed ? "checked" : ""}> 上場企業のみ</label>
      <label><input type="checkbox" id="f-closed" ${closed ? "checked" : ""}> 閉鎖した法人も含む</label>
    </div>
    <div class="result-head" id="rhead">検索中…</div>
    <ul class="results" id="results" hidden></ul>
    <div id="morebox"></div>`;
  const update = () => {
    const p = new URLSearchParams({ q });
    const v = document.getElementById("f-pref").value;
    if (v) p.set("pref", v);
    if (document.getElementById("f-listed").checked) p.set("listed", "1");
    if (document.getElementById("f-closed").checked) p.set("closed", "1");
    navigate(`/?${p}`, true);
  };
  ["f-pref", "f-listed", "f-closed"].forEach((id) => document.getElementById(id).addEventListener("change", update));

  const list = document.getElementById("results");
  let offset = 0, shown = 0;
  const load = async () => {
    const p = new URLSearchParams({ q, offset, limit: 50 });
    if (pref) p.set("pref", pref);
    if (listed) p.set("listed", "true");
    if (closed) p.set("include_closed", "true");
    const t0 = performance.now();
    let data;
    try { data = await api(`/api/search?${p}`); }
    catch (err) { document.getElementById("rhead").textContent = `エラー: ${err.message}`; return; }
    const ms = Math.round(performance.now() - t0);
    shown += data.items.length;
    list.hidden = shown === 0;
    list.insertAdjacentHTML("beforeend", data.items.map(resultItem).join(""));
    document.getElementById("rhead").textContent = shown === 0
      ? "" : `${shown.toLocaleString()}${data.has_more ? "件以上" : "件"}（${ms}ms）`;
    if (shown === 0) app.insertAdjacentHTML("beforeend", `<div class="empty">「${esc(q)}」に一致する法人は見つかりませんでした。</div>`);
    const box = document.getElementById("morebox");
    box.innerHTML = data.has_more ? `<button class="more" id="more">さらに表示</button>` : "";
    if (data.has_more) document.getElementById("more").onclick = () => { offset += 50; load(); };
  };
  load();
}

function resultItem(r) {
  return `<li><a href="/c/${r.corporate_number}" data-link>
    <div class="r-name">${esc(r.name)}
      ${r.is_listed ? `<span class="badge">上場 ${esc((r.securities_code || "").slice(0, 4))}</span>` : ""}
      ${r.close_date ? `<span class="badge closed">閉鎖 ${fmtDate(r.close_date)}</span>` : ""}
    </div>
    <div class="r-meta"><span class="mono">${r.corporate_number}</span><span>${esc(r.kind_label || "")}</span><span>${esc(r.address || "")}</span>${r.industry ? `<span>${esc(r.industry)}</span>` : ""}</div>
  </a></li>`;
}

// ---------- 企業詳細 ----------
async function renderCompany(cn) {
  app.innerHTML = `<div class="loading">読み込み中…</div>`;
  let d;
  try { d = await api(`/api/company/${cn}`); }
  catch (err) { app.innerHTML = `<div class="empty">${esc(err.message)}</div>`; return; }
  const c = d.corporation, b = d.basic || {}, ed = d.edinet;
  const filer = ed.filers[0];
  document.title = `${c.name} - 企業データベース`;

  const sections = [];
  const add = (id, title, html, note = "") => { if (html) sections.push({ id, title, html: `<section class="card" id="${id}"><h2>${title}${note ? `<small>${note}</small>` : ""}</h2>${html}</section>` }); };

  // 基本情報
  const fact = (label, value, big = false) => value && value !== "—" ? `<div><dt>${label}</dt><dd class="${big ? "big" : ""}">${value}</dd></div>` : "";
  const latest = ed.metrics.find((m) => m.period_key === "CurrentYear");
  const url = safeUrl(b.website_url);
  add("basic", "基本情報", `
    <dl class="facts">
      ${fact("売上高（最新期）", latest?.net_sales != null ? fmtYen(latest.net_sales) : "", true)}
      ${fact("従業員数", latest?.employees != null ? fmtInt(latest.employees) + "人" : (b.employee_count ? fmtInt(b.employee_count) + "人" : ""), true)}
      ${fact("社会保険 被保険者数", d.insured?.insured_count != null ? `${fmtInt(d.insured.insured_count)}人` : "", true)}
      ${fact("資本金", b.capital != null ? fmtYen(b.capital) : (filer?.capital_million_yen != null ? fmtYen(filer.capital_million_yen * 1e6) : ""), true)}
      ${fact("所在地", esc(c.address || c.address_outside) + (c.post_code ? `<br><span class="mono" style="color:var(--muted)">〒${c.post_code.slice(0, 3)}-${c.post_code.slice(3)}</span>` : ""))}
      ${fact("代表者", esc(b.representative_name))}
      ${fact("設立", b.established_date ? fmtDate(b.established_date) : (b.founding_year ? `${b.founding_year}年（創業）` : ""))}
      ${fact("業種（EDINET）", esc(filer?.industry))}
      ${fact("決算期", esc(filer?.fiscal_year_end))}
      ${fact("ウェブサイト", url ? `<a href="${esc(url)}" target="_blank" rel="noopener noreferrer">${esc(url.replace(/^https?:\/\//, "").replace(/\/$/, ""))}</a>` : "")}
      ${fact("英語名", esc(c.name_en))}
      ${fact("法人番号指定日", fmtDate(c.assignment_date))}
      ${fact("法人番号情報 更新日", fmtDate(c.update_date))}
    </dl>
    ${b.business_summary ? `<p class="summary">${esc(b.business_summary)}</p>` : ""}
    ${b.business_items ? `<p class="summary" style="color:var(--muted)">事業種目: ${esc(b.business_items)}</p>` : ""}
    <div class="src">出典: 国税庁法人番号公表サイト${d.basic ? "、gBizINFO" : ""}${ed.report ? "、EDINET" : ""}</div>`);

  // 財務
  if (ed.metrics.length) add("financials", "業績推移", financialsHtml(ed.metrics), `${esc(ed.report.description || "")} ／ 単位: 百万円`);
  else if (d.gbiz_financials.length) add("financials", "業績推移", gbizFinancialsHtml(d.gbiz_financials), "gBizINFO 財務情報 ／ 単位: 百万円");

  add("peers", "同業他社", `<div id="peers-body" class="hint">読み込み中…</div>`, "規模の近い同業の会社と比べる");
  add("subsidy-match", "補助金を探す", `<div id="subsidy-match-body" class="loading" style="padding:8px;text-align:left">読み込み中…</div>`);

  // 役員
  if (ed.officers.length) add("officers", "役員", `<div class="table-wrap"><table>
    <thead><tr><th>役職</th><th>氏名</th><th>生年月日</th><th>任期</th><th class="num">所有株式数</th><th>略歴</th></tr></thead>
    <tbody>${ed.officers.map((o) => `<tr><td>${esc(o.title)}</td><td style="white-space:nowrap">${esc((o.name || "").replace(/\s{2,}/g, " "))}</td>
      <td style="white-space:nowrap">${fmtDate(o.date_of_birth)}</td><td>${esc(o.term_of_office)}</td><td class="num">${fmtInt(o.shares_held)}</td>
      <td>${o.career ? `<details><summary>表示</summary><div class="career">${esc(o.career)}</div></details>` : ""}</td></tr>`).join("")}</tbody></table></div>`,
    `${ed.officers.length}名 ／ 有価証券報告書`);

  // 有報の本文
  if (ed.texts.length) add("texts", "有価証券報告書の記載", ed.texts.map((t, i) =>
    `<details ${i === 0 ? "open" : ""}><summary>${esc(t.label)}</summary><div class="text">${esc(t.content)}</div></details>`).join(""),
    "表は文字に展開されています");

  // 調達
  const ps = d.procurement.summary;
  if (ps.count > 0) add("procurement", "官公需の落札実績", `
    <div class="pill-row"><span class="pill">${fmtInt(ps.count)}件</span><span class="pill">合計 ${fmtYen(ps.total)}</span><span class="pill">${fmtDate(ps.first)} 〜 ${fmtDate(ps.last)}</span></div>
    ${table(["落札日", "件名", "落札価格"], d.procurement.items, (r) => [fmtDate(r.award_date), esc(r.title), [fmtYen(r.award_amount), "num"]])}`,
    ps.count > 30 ? "直近30件 ／ 調達ポータル" : "調達ポータル");
  else if (d.procurement.gbiz.total > 0) add("procurement", "官公需の受注実績", eventsTable(d.procurement.gbiz, ["受注日", "件名", "金額", "発注機関"],
    (r) => [fmtDate(r.order_date), esc(r.title), [fmtYen(r.amount), "num"], esc(r.ordering_org)]), "gBizINFO");

  if (d.subsidies.total) add("subsidies", "補助金", eventsTable(d.subsidies, ["交付日", "名称", "金額", "交付元"],
    (r) => [fmtDate(r.certified_date), esc(r.title) + (r.target ? `<div class="career">${esc(r.target)}</div>` : ""), [fmtYen(r.amount), "num"], esc(r.issuer)]), "gBizINFO");
  if (d.certifications.total) add("certifications", "届出・認定", eventsTable(d.certifications, ["日付", "名称", "部門", "発行元"],
    (r) => [fmtDate(r.certified_date), esc(r.title) + (r.target ? `<div class="career">${esc(r.target)}</div>` : ""), esc(r.category), esc(r.issuer)]), "gBizINFO");
  if (d.commendations.total) add("commendations", "表彰", eventsTable(d.commendations, ["日付", "名称", "部門", "発行元"],
    (r) => [fmtDate(r.certified_date), esc(r.title) + (r.target ? `<div class="career">${esc(r.target)}</div>` : ""), esc(r.category), esc(r.issuer)]), "gBizINFO");

  if (d.patents.by_type.length) add("patents", "特許・意匠・商標", `
    <div class="pill-row">${d.patents.by_type.map((p) => `<span class="pill">${esc(p.right_type)} ${fmtInt(p.n)}件</span>`).join("")}</div>
    ${table(["出願日", "種別", "名称", "登録番号"], d.patents.items, (r) => {
      const u = safeUrl(r.document_url);
      return [fmtDate(r.application_date), esc(r.right_type), esc(r.title), u ? `<a href="${esc(u)}" target="_blank" rel="noopener noreferrer" class="mono">${esc(r.registration_number)}</a>` : `<span class="mono">${esc(r.registration_number)}</span>`];
    })}`, "直近30件 ／ gBizINFO（特許庁）");

  if (d.workplace) add("workplace", "職場情報", workplaceHtml(d.workplace), "gBizINFO（厚生労働省）");

  if (d.offices.length) add("offices", "事業所（社会保険の適用事業所）", table(["事業所名", "所在地", "被保険者数"], d.offices,
    (r) => [esc(r.office_name) + (r.closed_date ? ` <span class="badge closed">全喪 ${fmtDate(r.closed_date)}</span>` : ""), esc(r.office_address), [fmtInt(r.insured_count), "num"]]),
    `gBizINFO（日本年金機構）${d.insured?.as_of ? " ／ " + fmtDate(d.insured.as_of) + " 時点" : ""}`);

  if (ed.documents.length) add("documents", "EDINET 提出書類", table(["提出日時", "種類", "書類"], ed.documents,
    (r) => [fmtDate(r.submitted_at) + " " + String(r.submitted_at || "").slice(11, 16), esc(r.doc_type_label),
      `<a href="https://disclosure2.edinet-fsa.go.jp/WZEK0040.aspx?${encodeURIComponent(r.doc_id)},," target="_blank" rel="noopener noreferrer">${esc(r.description)}</a>`]), "直近30件");

  if (d.changes.length) add("changes", "法人番号情報の変更履歴", table(["更新日", "変更日", "処理", "名称", "所在地"], d.changes,
    (r) => [fmtDate(r.update_date), fmtDate(r.change_date), esc(r.process_label), esc(r.name), esc(r.address)]), "国税庁（差分取り込み分）");

  const badges = [
    c.kind_label && `<span class="badge kind">${esc(c.kind_label)}</span>`,
    filer?.listing_status === "上場" && `<span class="badge">上場 ${esc((filer.securities_code || "").slice(0, 4))}</span>`,
    c.close_date && `<span class="badge closed">閉鎖 ${fmtDate(c.close_date)}</span>`,
  ].filter(Boolean).join("");

  app.innerHTML = `
    <div class="c-head">
      <h1>${esc(c.name)}${badges}</h1>
      <button id="watch" class="watch-btn">＋ ウォッチリストに追加</button>
      <div class="c-sub">
        <span>法人番号 <span class="mono">${c.corporate_number}</span> <button id="copy" style="padding:0 8px;font-size:12px">コピー</button></span>
        ${c.name_kana ? `<span>${esc(c.name_kana)}</span>` : ""}
        ${filer ? `<span>EDINET <span class="mono">${esc(filer.edinet_code)}</span></span>` : ""}
      </div>
    </div>
    ${c.close_date ? `<div class="notice">この法人は ${fmtDate(c.close_date)} に閉鎖されています${c.close_cause_label ? `（${esc(c.close_cause_label)}）` : ""}。${d.successor ? `承継先: <a href="/c/${d.successor.corporate_number}" data-link>${esc(d.successor.name)}</a>` : ""}</div>` : ""}
    <nav class="toc">${sections.map((s) => `<a href="#${s.id}">${s.title}</a>`).join("")}</nav>
    ${sections.map((s) => s.html).join("")}`;
  document.getElementById("copy").onclick = (e) => {
    navigator.clipboard.writeText(c.corporate_number);
    e.target.textContent = "コピーしました";
  };
  document.querySelectorAll(".toc a").forEach((a) => a.addEventListener("click", (e) => {
    e.preventDefault();
    document.querySelector(a.getAttribute("href")).scrollIntoView({ behavior: "smooth" });
  }));
  wireFinancials(ed.metrics);
  wireWatchButton(document.getElementById("watch"), c.corporate_number);
  renderPeers(document.getElementById("peers-body"), c.corporate_number);
  renderCompanySubsidies(document.getElementById("subsidy-match-body"), c);
}

function table(headers, rows, cells) {
  return `<div class="table-wrap"><table><thead><tr>${headers.map((h, i) => `<th>${h}</th>`).join("")}</tr></thead><tbody>${rows.map((r) =>
    `<tr>${cells(r).map((v) => Array.isArray(v) ? `<td class="${v[1]}">${v[0]}</td>` : `<td>${v ?? ""}</td>`).join("")}</tr>`).join("")}</tbody></table></div>`;
}
function eventsTable(ev, headers, cells) {
  return `<div class="pill-row"><span class="pill">${fmtInt(ev.total)}件</span>${ev.total > ev.items.length ? `<span class="pill">直近${ev.items.length}件を表示</span>` : ""}</div>${table(headers, ev.items, cells)}`;
}

// ---------- 業績 ----------
const PERIOD_LABEL = { Prior4Year: "4期前", Prior3Year: "3期前", Prior2Year: "2期前", Prior1Year: "前期", CurrentYear: "当期" };
const METRIC_ROWS = [
  ["net_sales", "売上高（営業収益）", "yen"], ["ordinary_income", "経常利益", "yen"], ["profit_before_tax", "税引前利益", "yen"],
  ["net_income", "当期純利益", "yen"], ["total_assets", "総資産", "yen"], ["net_assets", "純資産", "yen"],
  ["operating_cf", "営業キャッシュフロー", "yen"], ["capital_stock", "資本金", "yen"],
  ["equity_ratio", "自己資本比率", "pct"], ["roe", "ROE", "pct"], ["eps", "1株当たり利益（円）", "raw"], ["employees", "従業員数（人）", "int"],
];

function financialsHtml(metrics) {
  const hasCons = metrics.some((m) => m.consolidated), hasNon = metrics.some((m) => !m.consolidated);
  return `${hasCons && hasNon ? `<div class="seg" role="group"><button data-cons="1" aria-pressed="true">連結</button><button data-cons="0" aria-pressed="false">個別</button></div>` : ""}
    <div id="fin-body"></div>`;
}

function wireFinancials(metrics) {
  const body = document.getElementById("fin-body");
  if (!body) return;
  const draw = (cons) => {
    const rows = metrics.filter((m) => m.consolidated === cons);
    body.innerHTML = chartSvg(rows) + metricTable(rows);
  };
  const initial = metrics.some((m) => m.consolidated);
  draw(initial);
  document.querySelectorAll(".seg button").forEach((btn) => btn.onclick = () => {
    document.querySelectorAll(".seg button").forEach((x) => x.setAttribute("aria-pressed", x === btn));
    draw(btn.dataset.cons === "1");
  });
}

function metricTable(rows) {
  const used = METRIC_ROWS.filter(([k]) => rows.some((r) => r[k] != null));
  const fmt = (v, kind) => kind === "yen" ? fmtMillion(v) : kind === "pct" ? fmtPct(v) : kind === "int" ? fmtInt(v) : (num(v) == null ? "—" : Number(v).toLocaleString("ja-JP", { maximumFractionDigits: 2 }));
  return `<div class="table-wrap"><table><thead><tr><th></th>${rows.map((r) => `<th class="num">${PERIOD_LABEL[r.period_key] || r.period_key}</th>`).join("")}</tr></thead>
    <tbody>${used.map(([k, label, kind]) => `<tr><th>${label}</th>${rows.map((r) => `<td class="num">${fmt(r[k], kind)}</td>`).join("")}</tr>`).join("")}</tbody></table></div>`;
}

function chartSvg(rows) {
  const series = [["net_sales", "売上高", "var(--bar)"], ["net_income", "当期純利益", "var(--bar2)"]];
  const vals = rows.flatMap((r) => series.map(([k]) => num(r[k]))).filter((v) => v != null);
  if (!vals.length || rows.length < 2) return "";
  const W = 960, H = 220, pad = { l: 8, r: 8, t: 10, b: 24 };
  const max = Math.max(0, ...vals), min = Math.min(0, ...vals), span = max - min || 1;
  const y = (v) => pad.t + (max - v) / span * (H - pad.t - pad.b);
  const gw = (W - pad.l - pad.r) / rows.length, bw = Math.min(28, gw / 3);
  let svg = `<line x1="${pad.l}" x2="${W - pad.r}" y1="${y(0)}" y2="${y(0)}" stroke="var(--line)"/>`;
  rows.forEach((r, i) => {
    const cx = pad.l + gw * i + gw / 2;
    series.forEach(([k, label, color], j) => {
      const v = num(r[k]);
      if (v == null) return;
      const x = cx - bw + j * bw, top = Math.min(y(v), y(0)), h = Math.max(1, Math.abs(y(v) - y(0)));
      svg += `<rect x="${x + 1}" y="${top}" width="${bw - 2}" height="${h}" rx="2" fill="${color}"><title>${PERIOD_LABEL[r.period_key]} ${label}: ${fmtYen(v)}</title></rect>`;
    });
    svg += `<text x="${cx}" y="${H - 6}" text-anchor="middle">${PERIOD_LABEL[r.period_key] || ""}</text>`;
  });
  return `<div class="chart"><div class="legend">${series.map(([, l, c]) => `<span><i style="background:${c}"></i>${l}</span>`).join("")}</div>
    <svg viewBox="0 0 ${W} ${H}" role="img" aria-label="売上高と当期純利益の推移">${svg}</svg></div>`;
}

function gbizFinancialsHtml(rows) {
  rows = [...rows].sort((a, b) => (b.periods_ago ?? 0) - (a.periods_ago ?? 0));
  const defs = [["net_sales", "売上高"], ["operating_revenue", "営業収益"], ["ordinary_revenue", "経常収益"], ["ordinary_profit", "経常利益"],
    ["net_income", "当期純利益"], ["capital", "資本金"], ["net_assets", "純資産"], ["total_assets", "総資産"]];
  const used = defs.filter(([k]) => rows.some((r) => r[k] != null));
  const emp = rows.some((r) => r.employee_count != null);
  return `<div class="table-wrap"><table><thead><tr><th></th>${rows.map((r) => `<th class="num">${esc(r.fiscal_period || "")}</th>`).join("")}</tr></thead><tbody>
    ${used.map(([k, l]) => `<tr><th>${l}</th>${rows.map((r) => `<td class="num">${fmtMillion(r[k])}</td>`).join("")}</tr>`).join("")}
    ${emp ? `<tr><th>従業員数（人）</th>${rows.map((r) => `<td class="num">${fmtInt(r.employee_count)}</td>`).join("")}</tr>` : ""}
  </tbody></table></div>`;
}

function workplaceHtml(w) {
  const f = (label, v, unit = "") => v != null ? `<div><dt>${label}</dt><dd>${typeof v === "number" || /^[\d.]+$/.test(v) ? Number(v).toLocaleString("ja-JP", { maximumFractionDigits: 1 }) : esc(v)}${unit}</dd></div>` : "";
  const ratio = (a, b) => a != null && b ? `${a} / ${b}（${(a / b * 100).toFixed(1)}%）` : null;
  return `<dl class="facts">
    ${f("平均年齢", w.avg_age, "歳")}
    ${f("平均継続勤務年数（男性）", w.avg_tenure_male, "年")}
    ${f("平均継続勤務年数（女性）", w.avg_tenure_female, "年")}
    ${f("平均継続勤務年数（正社員）", w.avg_tenure_regular, "年")}
    ${f("月平均所定外労働時間", w.avg_overtime_hours, "時間")}
    ${f("女性労働者の割合", w.female_worker_ratio, "%")}
    ${ratio(w.female_managers, w.managers_total) ? `<div><dt>女性管理職</dt><dd>${ratio(w.female_managers, w.managers_total)}</dd></div>` : ""}
    ${ratio(w.female_officers, w.officers_total) ? `<div><dt>女性役員</dt><dd>${ratio(w.female_officers, w.officers_total)}</dd></div>` : ""}
    ${ratio(w.childcare_taken_male, w.childcare_eligible_male) ? `<div><dt>育休取得（男性）</dt><dd>${ratio(w.childcare_taken_male, w.childcare_eligible_male)}</dd></div>` : ""}
    ${ratio(w.childcare_taken_female, w.childcare_eligible_female) ? `<div><dt>育休取得（女性）</dt><dd>${ratio(w.childcare_taken_female, w.childcare_eligible_female)}</dd></div>` : ""}
  </dl>`;
}

route();
