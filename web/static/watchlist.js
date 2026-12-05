// ウォッチリスト: 登録した会社の変化（法人情報の変更・開示書類・業績の悪化）を追う
import { esc, fmtDate, api } from "./util.js";

const KINDS = { all: "すべて", nta: "法人情報の変更", edinet: "開示書類", warn: "要注意のみ" };
const send = async (method, path, body) => {
  const res = await fetch(path, { method, headers: { "content-type": "application/json" }, body: body ? JSON.stringify(body) : undefined });
  if (!res.ok) throw new Error((await res.json().catch(() => ({}))).detail || res.statusText);
  return res.json();
};

export async function updateWatchBadge() {
  const el = document.getElementById("watch-badge");
  if (!el) return;
  try {
    const d = await api("/api/watchlist/count");
    el.textContent = d.new > 99 ? "99+" : d.new;
    el.hidden = !d.new;
  } catch { el.hidden = true; }
}

// 企業ページの「ウォッチリストに追加」ボタン
export async function wireWatchButton(btn, cn) {
  const paint = (on) => {
    btn.dataset.on = on ? "1" : "";
    btn.textContent = on ? "ウォッチ中 ✓" : "＋ ウォッチリストに追加";
    btn.title = on ? "クリックでウォッチリストから外す" : "名称・所在地の変更、閉鎖、開示書類、業績の悪化を追います";
  };
  try { paint((await api(`/api/watchlist/${cn}`)).watched); } catch { paint(false); }
  btn.onclick = async () => {
    btn.disabled = true;
    try { paint((await send(btn.dataset.on ? "DELETE" : "PUT", `/api/watchlist/${cn}`, btn.dataset.on ? null : {})).watched); }
    catch (err) { btn.textContent = `失敗: ${err.message}`; }
    finally { btn.disabled = false; updateWatchBadge(); }
  };
}

function eventText(e) {
  if (e.source === "nta") {
    if (e.code === "11") return `${esc(e.label)} → <b>${esc(e.name)}</b>`;
    if (e.code === "12" || e.code === "13") return `${esc(e.label)} → ${esc(e.address)}`;
    if (e.successor) return `${esc(e.label)}（承継先: <a href="/c/${esc(e.successor)}" data-link>${esc(e.successor)}</a>）`;
    return esc(e.label);
  }
  const link = `<a href="https://disclosure2.edinet-fsa.go.jp/WZEK0040.aspx?${encodeURIComponent(e.doc_id)},," target="_blank" rel="noopener noreferrer">${esc(e.description || e.label)}</a>`;
  if (e.about_company) return `${link}<span class="w-meta">提出: ${esc(e.filer_name)}</span>`;
  if (e.target_name) return `${link}<span class="w-meta">対象: ${esc(e.target_name)}</span>`;
  return link;
}

export async function renderWatchlist(app) {
  document.title = "ウォッチリスト - 企業データベース";
  app.innerHTML = `<div class="loading">読み込み中…</div>`;
  const params = new URLSearchParams(location.search);
  const days = Number(params.get("days")) || 90;
  let d;
  try { d = await api(`/api/watchlist?days=${days}`); }
  catch (err) { app.innerHTML = `<div class="empty">${esc(err.message)}</div>`; return; }
  // 開いたら既読にする（この画面では NEW 印を残す）
  if (d.new_total) send("POST", "/api/watchlist/seen").then(updateWatchBadge);

  if (!d.items.length) {
    app.innerHTML = `<h1 class="page-title">ウォッチリスト</h1>
      <section class="card"><p>まだ会社が登録されていません。</p>
      <p>取引先や気になる会社の企業ページで「＋ ウォッチリストに追加」を押すと、次のような変化をここでまとめて確認できます。</p>
      <ul class="plain"><li>商号・所在地の変更、閉鎖・合併（国税庁）</li><li>有価証券報告書・臨時報告書などの提出、他社による大量保有報告・公開買付（EDINET）</li><li>減収・赤字転落・債務超過など業績悪化の兆し（最新の有価証券報告書）</li></ul>
      <p><a href="/" data-link>会社を検索する →</a></p></section>`;
    return;
  }

  let kind = "all";
  const flagged = d.items.filter((i) => i.flags.length).length;
  const draw = () => {
    const evs = d.events.filter((e) => kind === "all" || (kind === "warn" ? e.level !== "info" : e.source === kind));
    let lastDay = "";
    const rows = evs.map((e) => {
      const day = fmtDate(e.at);
      const head = day !== lastDay ? `<li class="w-day">${day}</li>` : "";
      lastDay = day;
      return `${head}<li class="w-ev ${e.level}">
        <a class="w-co" href="/c/${e.corporate_number}" data-link>${esc(e.company)}</a>
        <span class="w-what">${e.is_new ? '<span class="w-new">NEW</span>' : ""}${eventText(e)}</span></li>`;
    }).join("");
    document.getElementById("w-feed").innerHTML = rows || `<li class="empty">この期間の出来事はありません</li>`;
    document.querySelectorAll("#w-kinds button").forEach((b) => b.setAttribute("aria-pressed", b.dataset.k === kind));
  };

  app.innerHTML = `
    <h1 class="page-title">ウォッチリスト</h1>
    <p class="w-summary">${d.items.length} 社を追跡中 ／ 直近 ${days} 日の出来事 ${d.events.length} 件${d.new_total ? `（新着 <b>${d.new_total}</b> 件）` : ""}${flagged ? ` ／ 業績に注意 <b class="ng">${flagged}</b> 社` : ""}</p>
    <div class="w-layout">
      <section class="card">
        <h2>出来事<small>国税庁の法人番号データ・EDINET</small></h2>
        <div class="w-tools">
          <div class="seg" id="w-kinds">${Object.entries(KINDS).map(([k, v]) => `<button data-k="${k}">${v}</button>`).join("")}</div>
          <select id="w-days" aria-label="期間">${[30, 90, 180, 365].map((n) => `<option value="${n}" ${n === days ? "selected" : ""}>直近 ${n} 日</option>`).join("")}</select>
        </div>
        <ul class="w-feed" id="w-feed"></ul>
      </section>
      <section class="card">
        <h2>登録している会社</h2>
        <ul class="w-list">${d.items.map((i) => `
          <li data-cn="${i.corporate_number}">
            <div class="w-row"><a href="/c/${i.corporate_number}" data-link><b>${esc(i.name)}</b></a>
              ${i.is_listed ? `<span class="badge">上場 ${esc((i.securities_code || "").slice(0, 4))}</span>` : ""}
              ${i.close_date ? `<span class="badge closed">閉鎖</span>` : ""}
              ${i.new_count ? `<span class="w-new">NEW ${i.new_count}</span>` : ""}
              <button class="w-rm" title="ウォッチリストから外す">外す</button></div>
            <div class="w-meta">${esc(i.address || "")}${i.latest_at ? ` ／ 最新の出来事 ${fmtDate(i.latest_at)}` : ""}</div>
            ${i.flags.map((f) => `<div class="w-flag ${f.level}">${esc(f.text)}<span class="w-meta">${esc(f.basis)}</span></div>`).join("")}
            <input class="w-note" value="${esc(i.note || "")}" placeholder="メモ（例: 主要仕入先、与信枠 500万円）" aria-label="${esc(i.name)} のメモ">
          </li>`).join("")}</ul>
        <p class="src">業績の印は最新の有価証券報告書（前期比）から自動で付けています。上場企業など EDINET に提出している会社のみ。</p>
      </section>
    </div>`;
  document.getElementById("w-kinds").onclick = (e) => { const b = e.target.closest("button"); if (b) { kind = b.dataset.k; draw(); } };
  document.getElementById("w-days").onchange = (e) => {
    history.replaceState({}, "", `/watchlist?days=${e.target.value}`);
    renderWatchlist(app);
  };
  app.querySelectorAll(".w-list li").forEach((li) => {
    const cn = li.dataset.cn;
    li.querySelector(".w-rm").onclick = async () => { await send("DELETE", `/api/watchlist/${cn}`); li.remove(); updateWatchBadge(); };
    const note = li.querySelector(".w-note");
    note.onchange = () => send("PATCH", `/api/watchlist/${cn}`, { note: note.value }).then(() => { note.classList.add("saved"); setTimeout(() => note.classList.remove("saved"), 1200); });
  });
  draw();
}
