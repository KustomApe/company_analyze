// 補助金を探す（jGrants の補助金情報 + gBizINFO の交付実績）
import { PREFS, esc, fmtInt, fmtDate, fmtYen, api, navigate } from "./util.js";

const MY_KEY = "myCompany";
const getMine = () => { try { return JSON.parse(localStorage.getItem(MY_KEY)); } catch { return null; } };
const setMine = (c) => c ? localStorage.setItem(MY_KEY, JSON.stringify(c)) : localStorage.removeItem(MY_KEY);

const DAY = 86400000;
function deadline(end, start) {
  if (!end) return { label: "締切未定", cls: "" };
  const now = Date.now(), e = new Date(end).getTime(), s = start ? new Date(start).getTime() : null;
  if (s && s > now) return { label: `${fmtDate(start)} 受付開始`, cls: "soon" };
  if (e < now) return { label: `受付終了（${fmtDate(end)}）`, cls: "closed" };
  const days = Math.ceil((e - now) / DAY);
  return { label: days <= 1 ? "本日締切" : `締切まで${days}日（${fmtDate(end)}）`, cls: days <= 14 ? "urgent" : "open" };
}
const mark = (ok) => ok === true ? `<span class="ok">✓</span>` : ok === false ? `<span class="ng">✗</span>` : `<span class="unk">?</span>`;
const limitText = (v) => v ? `上限 ${fmtYen(v)}` : "";

// ---------------------------------------------------------------
// 一覧
// ---------------------------------------------------------------
export async function renderSubsidies(app, params) {
  document.title = "補助金を探す - 企業データベース";
  // 自社: URL の cn を優先し、無ければ保存済みの自社
  let cn = params.get("cn");
  const mine = getMine();
  if (!cn && mine && !params.has("nocn")) cn = mine.cn;
  const meta = await api("/api/subsidies/meta").catch(() => ({ purposes: [], industries: [], counts: {} }));
  const v = (k, d = "") => params.get(k) ?? d;

  app.innerHTML = `
    <div class="page-head">
      <h1>補助金を探す</h1>
      <p>jGrants に掲載中の補助金・助成金から、自社の所在地・従業員数・業種に合うものを絞り込みます。受付中 ${fmtInt(meta.counts.open)}件 ／ 受付予定 ${fmtInt(meta.counts.upcoming)}件。<a href="/subsidies/guide" data-link>申請の流れと採択のコツ</a></p>
    </div>
    <div class="sub-layout">
      <aside class="sub-filters card-like">
        <div class="field">
          <label>自社</label>
          <div id="mine"></div>
        </div>
        <form id="sf">
          <div class="field"><label for="s-q">キーワード</label><input id="s-q" name="q" type="search" value="${esc(v("q"))}" placeholder="例: 設備投資 省エネ DX"></div>
          <div class="field"><label for="s-status">受付状況</label>
            <select id="s-status" name="status">
              <option value="open" ${v("status", "open") === "open" ? "selected" : ""}>受付中</option>
              <option value="upcoming" ${v("status") === "upcoming" ? "selected" : ""}>受付中＋受付予定</option>
              <option value="all" ${v("status") === "all" ? "selected" : ""}>すべて（終了分を含む）</option>
            </select></div>
          <div class="field"><label for="s-purpose">利用目的</label>
            <select id="s-purpose" name="purpose"><option value="">指定しない</option>
              ${meta.purposes.map((p) => `<option ${p.value === v("purpose") ? "selected" : ""}>${esc(p.value)}</option>`).join("")}
            </select></div>
          <fieldset class="field"><legend>自社の条件 <small>（自社を選ぶと自動で入ります）</small></legend>
            <label for="s-pref" class="sub">所在地</label>
            <select id="s-pref" name="pref"><option value="">指定しない</option>${PREFS.map((p) => `<option ${p === v("pref") ? "selected" : ""}>${p}</option>`).join("")}</select>
            <label for="s-emp" class="sub">従業員数</label>
            <input id="s-emp" name="employees" type="number" min="0" value="${esc(v("employees"))}" placeholder="例: 25">
            <label for="s-ind" class="sub">業種</label>
            <select id="s-ind" name="industry"><option value="">指定しない</option>${meta.industries.map((i) => `<option ${i === v("industry") ? "selected" : ""}>${esc(i)}</option>`).join("")}</select>
            <label class="check"><input type="checkbox" name="strict" ${v("strict", "1") === "1" ? "checked" : ""}> 条件に合うものだけ表示</label>
          </fieldset>
          <div class="field"><label for="s-sort">並び順</label>
            <select id="s-sort" name="sort">
              <option value="deadline" ${v("sort", "deadline") === "deadline" ? "selected" : ""}>締切が近い順</option>
              <option value="new" ${v("sort") === "new" ? "selected" : ""}>新しい順</option>
              <option value="amount" ${v("sort") === "amount" ? "selected" : ""}>上限額が大きい順</option>
            </select></div>
          <button type="submit" class="primary">この条件で探す</button>
        </form>
      </aside>
      <div class="sub-results">
        <div id="sub-profile"></div>
        <div class="result-head" id="sub-head">検索中…</div>
        <ul class="sub-list" id="sub-list"></ul>
        <div id="sub-more"></div>
      </div>
    </div>`;

  renderMinePicker(document.getElementById("mine"), cn, (picked) => {
    const p = new URLSearchParams(location.search);
    ["pref", "employees", "industry"].forEach((k) => p.delete(k));
    if (picked) { p.set("cn", picked.cn); p.delete("nocn"); } else { p.delete("cn"); p.set("nocn", "1"); }
    navigate(`/subsidies?${p}`, true);
  });

  document.getElementById("sf").addEventListener("submit", (e) => {
    e.preventDefault();
    const fd = new FormData(e.target);
    const p = new URLSearchParams();
    for (const [k, val] of fd) if (val && k !== "strict") p.set(k, val);
    p.set("strict", fd.get("strict") ? "1" : "0");
    if (cn) p.set("cn", cn); else if (params.has("nocn")) p.set("nocn", "1");
    navigate(`/subsidies?${p}`, true);
  });

  let offset = 0;
  const list = document.getElementById("sub-list");
  const load = async () => {
    const p = new URLSearchParams({ status: v("status", "open"), sort: v("sort", "deadline"), strict: v("strict", "1") === "1", offset, limit: 30 });
    for (const k of ["q", "purpose", "pref", "employees", "industry"]) if (v(k)) p.set(k, v(k));
    if (cn) p.set("cn", cn);
    let d;
    try { d = await api(`/api/subsidies?${p}`); }
    catch (err) { document.getElementById("sub-head").textContent = `エラー: ${err.message}`; return; }
    if (offset === 0) {
      const a = d.applied;
      // 自社を選んだときは、フォームに自社の値を反映して見せる
      if (d.profile) {
        if (a.pref) document.getElementById("s-pref").value = a.pref;
        if (a.employees != null) document.getElementById("s-emp").value = a.employees;
        if (a.industry) document.getElementById("s-ind").value = a.industry;
      }
      document.getElementById("sub-profile").innerHTML = d.profile ? `<div class="profile-note">
        <b>${esc(d.profile.name)}</b> の条件で照合しています:
        所在地 ${esc(a.pref || "不明")} ／ 従業員 ${a.employees != null ? fmtInt(a.employees) + "人" : "不明"}${d.profile.employees_source && v("employees") === "" ? `（${esc(d.profile.employees_source)}）` : ""} ／ 業種 ${esc(a.industry || "不明（gBizINFO に事業種目なし）")}
      </div>` : "";
      document.getElementById("sub-head").textContent = `${fmtInt(d.total)}件`;
    }
    list.insertAdjacentHTML("beforeend", d.items.map((s) => subsidyItem(s, !!d.profile || v("pref") || v("employees") || v("industry"))).join(""));
    if (!d.total) list.innerHTML = `<li class="empty">条件に合う補助金は見つかりませんでした。受付状況を「受付中＋受付予定」にするか、キーワードを減らしてみてください。</li>`;
    const more = document.getElementById("sub-more");
    more.innerHTML = d.has_more ? `<button class="more" id="sub-more-btn">さらに表示</button>` : "";
    if (d.has_more) document.getElementById("sub-more-btn").onclick = () => { offset += 30; load(); };
  };
  load();
}

function subsidyItem(s, showMatch) {
  const dl = deadline(s.acceptance_end, s.acceptance_start);
  const href = `/subsidies/${s.id}${location.search}`;
  return `<li><a href="${esc(href)}" data-link>
    <div class="sub-top"><span class="dl ${dl.cls}">${esc(dl.label)}</span>${s.request_reception_presence === "有" ? `<span class="tag">電子申請</span>` : ""}</div>
    <div class="sub-title">${esc(s.title)}</div>
    ${s.catch_phrase ? `<div class="sub-catch">${esc(s.catch_phrase)}</div>` : ""}
    <div class="sub-meta">
      ${s.subsidy_max_limit ? `<span class="amount">${limitText(s.subsidy_max_limit)}</span>` : ""}
      ${s.subsidy_rate ? `<span>補助率 ${esc(s.subsidy_rate.length > 30 ? s.subsidy_rate.slice(0, 30) + "…" : s.subsidy_rate)}</span>` : ""}
      <span>${esc(s.target_area_search || "地域指定なし")}</span>
      <span>${esc(s.target_number_of_employees || "")}</span>
      ${s.institution_name ? `<span>${esc(s.institution_name)}</span>` : ""}
    </div>
    ${showMatch ? `<div class="match">${mark(s.area_ok)} 地域 ${mark(s.emp_ok)} 従業員数 ${mark(s.industry_ok)} 業種</div>` : ""}
  </a></li>`;
}

// 自社の選択（会社名で検索して選ぶ。ブラウザに保存）
function renderMinePicker(el, cn, onPick) {
  const mine = getMine();
  const current = cn && mine?.cn === cn ? mine : cn ? { cn, name: cn } : null;
  if (current) {
    el.innerHTML = `<div class="mine-chip"><a href="/c/${current.cn}" data-link>${esc(current.name)}</a><button type="button" id="mine-clear" title="自社の選択を外す">×</button></div>`;
    document.getElementById("mine-clear").onclick = () => { setMine(null); onPick(null); };
    if (current.name === current.cn) {  // 名前を補う
      api(`/api/search?q=${cn}&include_closed=true`).then((d) => {
        const r = d.items[0];
        if (r) { el.querySelector("a").textContent = r.name; }
      }).catch(() => {});
    }
    return;
  }
  el.innerHTML = `<div class="picker"><input type="search" id="mine-q" placeholder="会社名・法人番号で選ぶ" autocomplete="off"><ul id="mine-list" hidden></ul></div>`;
  const input = document.getElementById("mine-q"), ul = document.getElementById("mine-list");
  let timer;
  input.addEventListener("input", () => {
    clearTimeout(timer);
    const q = input.value.trim();
    if (q.length < 2) { ul.hidden = true; return; }
    timer = setTimeout(async () => {
      const d = await api(`/api/search?q=${encodeURIComponent(q)}&limit=8`).catch(() => ({ items: [] }));
      ul.innerHTML = d.items.map((r) => `<li><button type="button" data-cn="${r.corporate_number}" data-name="${esc(r.name)}">${esc(r.name)}<small>${esc(r.address || "")}</small></button></li>`).join("") || `<li class="none">見つかりません</li>`;
      ul.hidden = false;
    }, 250);
  });
  ul.addEventListener("click", (e) => {
    const b = e.target.closest("button[data-cn]");
    if (!b) return;
    const picked = { cn: b.dataset.cn, name: b.dataset.name };
    setMine(picked);
    onPick(picked);
  });
}

// ---------------------------------------------------------------
// 詳細
// ---------------------------------------------------------------
export async function renderSubsidy(app, id, params) {
  app.innerHTML = `<div class="loading">読み込み中…</div>`;
  const cn = params.get("cn") || (!params.has("nocn") && getMine()?.cn) || "";
  let d;
  try { d = await api(`/api/subsidies/${encodeURIComponent(id)}${cn ? `?cn=${cn}` : ""}`); }
  catch (err) { app.innerHTML = `<div class="empty">${esc(err.message)}</div>`; return; }
  const s = d.subsidy, p = d.profile;
  document.title = `${s.title} - 補助金 - 企業データベース`;
  const dl = deadline(s.acceptance_end, s.acceptance_start);
  const back = `/subsidies${location.search}`;

  // 自社との照合
  let matchHtml = "";
  if (p) {
    const areaOk = !s.areas ? null : s.areas.includes("全国") || s.areas.includes(p.prefecture_name);
    const empOk = p.employees == null ? null : (s.employees_max == null || p.employees <= s.employees_max) && (s.employees_min == null || p.employees >= s.employees_min);
    const indOk = !s.industries ? null : p.industry ? s.industries.includes(p.industry) : null;
    matchHtml = `<section class="card"><h2>${esc(p.name)} との照合<small>jGrants の掲載条件による目安。最終的な要件は公募要領で確認してください</small></h2>
      <table class="checks"><tbody>
        <tr><td>${mark(areaOk)}</td><th>対象地域</th><td>${esc(s.target_area_detail || s.target_area_search || "指定なし")}</td><td class="mine">自社: ${esc(p.prefecture_name || "不明")}</td></tr>
        <tr><td>${mark(empOk)}</td><th>従業員数</th><td>${esc(s.target_number_of_employees || "指定なし")}</td><td class="mine">自社: ${p.employees != null ? fmtInt(p.employees) + "人" : "不明"}</td></tr>
        <tr><td>${mark(indOk)}</td><th>業種</th><td>${esc(industryText(s.industries))}</td><td class="mine">自社: ${esc(p.industry || "不明")}</td></tr>
      </tbody></table>
      ${d.segment_corps ? `<p class="hint">gBizINFO によると、${esc(p.prefecture_name)}の同業種（${esc(p.industry)}）で「${esc(d.similar_programs[0].program)}」の交付を受けた法人は ${fmtInt(d.segment_corps)}社あります。</p>` : ""}
    </section>`;
  }

  const files = s.files.length ? `<ul class="files">${s.files.map((f) =>
    `<li><a href="/api/subsidies/${encodeURIComponent(s.id)}/files/${f.index}" target="_blank" rel="noopener">${esc(f.name)}</a> <span class="tag">${esc(f.kind)}</span> <small>${(f.size / 1024 / 1024).toFixed(1)}MB</small></li>`).join("")}</ul>` : `<p class="hint">添付ファイルはありません。jGrants の掲載ページや実施機関のサイトで公募要領を確認してください。</p>`;

  app.innerHTML = `
    <p class="crumb"><a href="${esc(back)}" data-link>← 補助金一覧へ</a></p>
    <div class="c-head">
      <div class="sub-top"><span class="dl ${dl.cls}">${esc(dl.label)}</span>${s.request_reception_presence === "有" ? `<span class="tag">jGrants で電子申請</span>` : ""}</div>
      <h1>${esc(s.title)}</h1>
      ${s.catch_phrase ? `<p class="sub-catch">${esc(s.catch_phrase)}</p>` : ""}
    </div>
    <section class="card"><h2>概要</h2>
      <dl class="facts">
        ${fact("補助上限額", s.subsidy_max_limit ? fmtYen(s.subsidy_max_limit) : "記載なし（公募要領を参照）", true)}
        ${fact("補助率", esc(s.subsidy_rate || "記載なし（公募要領を参照）"))}
        ${fact("受付期間", `${fmtDate(s.acceptance_start)} 〜 ${fmtDate(s.acceptance_end)}${s.acceptance_end ? " " + new Date(s.acceptance_end).toLocaleTimeString("ja-JP", { hour: "2-digit", minute: "2-digit" }) : ""}`)}
        ${fact("事業の完了期限", s.project_end_deadline ? fmtDate(s.project_end_deadline) : "")}
        ${fact("対象地域", esc(s.target_area_detail || s.target_area_search))}
        ${fact("従業員数", esc(s.target_number_of_employees))}
        ${fact("対象業種", esc(industryText(s.industries)))}
        ${fact("利用目的", esc((s.purposes || []).join("、")))}
        ${fact("実施機関", esc(s.institution_name))}
        ${fact("複数回の申請", s.is_enable_multiple_request == null ? "" : s.is_enable_multiple_request ? "可" : "不可")}
      </dl>
      <p class="src">出典: jGrants（デジタル庁） ${s.front_url ? `／ <a href="${esc(s.front_url)}" target="_blank" rel="noopener noreferrer">jGrants の掲載ページを開く</a>` : ""}${s.detail_fetched_at ? ` ／ ${fmtDate(s.detail_fetched_at)} 取得` : ""}</p>
    </section>
    ${matchHtml}
    <section class="card" id="ai"><h2>公募要領の要点（AI 要約）<small>Claude が公募要領を読んでまとめたもの</small></h2><div id="ai-body" class="hint">読み込み中…</div></section>
    <section class="card"><h2>申請までのチェックリスト<small>この補助金の掲載情報から作成</small></h2>${checklist(s)}</section>
    <section class="card"><h2>公募要領・様式</h2>${files}</section>
    ${s.detail_html ? `<section class="card"><h2>掲載内容（jGrants）</h2><div class="rich">${s.detail_html}</div></section>` : ""}
    ${d.similar_programs.length ? `<section class="card"><h2>過去の交付実績<small>gBizINFO の補助金交付情報から、名前の近い制度を表示</small></h2>
      ${`<div class="table-wrap"><table><thead><tr><th>制度名</th><th class="num">交付先の法人数</th><th class="num">交付額合計</th><th>最新の交付日</th></tr></thead><tbody>
        ${d.similar_programs.map((r) => `<tr><td>${esc(r.program)}</td><td class="num">${fmtInt(r.corps)}</td><td class="num">${r.amount_total ? fmtYen(r.amount_total) : "—"}</td><td>${fmtDate(r.last_date)}</td></tr>`).join("")}
      </tbody></table></div>`}
      <p class="hint">交付実績は採択の難しさの目安になります（応募数は含まれません）。gBizINFO に載っていない交付分もあります。</p></section>` : ""}
    <section class="card"><h2>採択に向けた一般的なコツ<small>多くの補助金に共通</small></h2>${tipsHtml(true)}<p><a href="/subsidies/guide" data-link>申請の流れと準備をくわしく見る →</a></p></section>`;
  renderAi(document.getElementById("ai-body"), s.id);
}

function industryText(list) {
  if (!list || !list.length) return "指定なし";
  return list.length >= 18 ? `ほぼ全業種（${list.length}業種）` : list.join(" / ");
}

// ---------------------------------------------------------------
// 公募要領の AI 要約
// ---------------------------------------------------------------
async function renderAi(el, id) {
  let d;
  try { d = await api(`/api/subsidies/${encodeURIComponent(id)}/ai`); }
  catch (err) { el.textContent = `読み込めませんでした: ${err.message}`; return; }
  if (d.summary) { el.className = ""; el.innerHTML = aiHtml(d.summary); wireAiButton(el, id, true); return; }
  const src = d.pdfs.length ? `読み込む資料: ${d.pdfs.map((f) => `${esc(f.name)}（${(f.size / 1024 / 1024).toFixed(1)}MB）`).join("、")}` : "公募要領 PDF が無いため、jGrants の掲載本文だけを読み込みます。";
  el.className = "";
  el.innerHTML = `
    <p>公募要領を Claude（Opus 5.5）が読み、対象者・対象経費・審査項目・加点項目・必要書類と、この補助金で採択されるためのポイントをまとめます。1回あたり数十〜百数十円程度の API 利用料がかかり、1〜3分ほどかかります。作った要約は保存され、次回からはすぐ表示されます。</p>
    <p class="hint">${src}</p>
    ${d.credentials ? `<button class="primary ai-btn" id="ai-run" style="width:auto">公募要領を AI で要約する</button>` :
      `<p class="hint warn">Anthropic API の認証情報が設定されていません。<code>.env</code> に <code>ANTHROPIC_API_KEY</code> を設定してサーバーを再起動するか、<code>ant auth login</code> を実行してください。</p>`}
    <div id="ai-status" class="hint"></div>`;
  wireAiButton(el, id, false);
}

function wireAiButton(el, id, regenerate) {
  const btn = el.querySelector("#ai-run");
  if (!btn) return;
  btn.onclick = async () => {
    if (regenerate && !confirm("要約を作り直しますか？（API 利用料がかかります）")) return;
    btn.disabled = true;
    const status = el.querySelector("#ai-status") || btn.insertAdjacentElement("afterend", document.createElement("div"));
    status.className = "hint";
    const t0 = Date.now();
    const timer = setInterval(() => { status.textContent = `公募要領を読み込んでいます…（${Math.round((Date.now() - t0) / 1000)}秒）`; }, 1000);
    try {
      const res = await fetch(`/api/subsidies/${encodeURIComponent(id)}/ai`, { method: "POST" });
      const body = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(body.detail || res.statusText);
      el.innerHTML = aiHtml(body.summary);
      wireAiButton(el, id, true);
    } catch (err) {
      status.className = "hint warn";
      status.textContent = `要約できませんでした: ${err.message}`;
      btn.disabled = false;
    } finally { clearInterval(timer); }
  };
}

function aiHtml(a) {
  const c = a.content;
  const list = (items) => items && items.length ? `<ul class="plain">${items.map((x) => `<li>${esc(x)}</li>`).join("")}</ul>` : `<p class="hint">資料に記載がありません</p>`;
  const block = (title, html) => `<div class="ai-block"><h3 class="h3">${title}</h3>${html}</div>`;
  return `
    <p class="ai-overview">${esc(c.overview)}</p>
    ${c.tips.length ? `<div class="ai-tips"><h3 class="h3">この補助金で採択されるためのポイント</h3><ol class="tips">${c.tips.map((t) => `<li><b>${esc(t.title)}</b><p>${esc(t.detail)}</p></li>`).join("")}</ol></div>` : ""}
    <div class="ai-grid">
      ${block("補助率・上限額", `<p>${esc(c.amount) || "資料に記載がありません"}</p>`)}
      ${block("日程", c.schedule.length ? `<table><tbody>${c.schedule.map((r) => `<tr><th>${esc(r.item)}</th><td>${esc(r.date)}</td></tr>`).join("")}</tbody></table>` : `<p class="hint">資料に記載がありません</p>`)}
      ${block("申請できる者", list(c.target_applicants))}
      ${block("申請できない者", list(c.ineligible_applicants))}
      ${block("補助対象経費", list(c.eligible_expenses))}
      ${block("補助対象外の経費", list(c.ineligible_expenses))}
      ${block("審査項目", list(c.review_criteria))}
      ${block("加点項目", list(c.bonus_points))}
      ${block("申請の手順", c.application_steps.length ? `<ol class="plain">${c.application_steps.map((x) => `<li>${esc(x)}</li>`).join("")}</ol>` : `<p class="hint">資料に記載がありません</p>`)}
      ${block("必要書類", list(c.required_documents))}
    </div>
    ${c.pitfalls.length ? block("注意点（不採択・減額につながること）", `<ul class="plain warn-list">${c.pitfalls.map((x) => `<li>${esc(x)}</li>`).join("")}</ul>`) : ""}
    ${c.contact ? block("問い合わせ先", `<p>${esc(c.contact)}</p>`) : ""}
    ${c.missing_info.length ? `<p class="hint">資料で確認できなかった項目: ${c.missing_info.map(esc).join("、")}</p>` : ""}
    <p class="src">AI（${esc(a.model)}）による要約。誤りを含むことがあるため、申請前に必ず公募要領の原文で確認してください。
      ／ 読み込んだ資料: ${a.source_files.length ? a.source_files.map((f) => esc(f.name)).join("、") : "jGrants の掲載本文のみ"}
      ／ ${fmtDate(a.created_at)} 作成 ／ 利用料 約 $${a.cost_usd}
      ${a.outdated ? ` ／ <b class="ng">jGrants の掲載内容が更新されています</b>` : ""}
      <button id="ai-run" style="padding:0 8px;font-size:12px">作り直す</button></p>`;
}

function fact(label, value, big = false) {
  return value ? `<div><dt>${label}</dt><dd class="${big ? "big" : ""}">${value}</dd></div>` : "";
}

function checklist(s) {
  const items = [];
  const now = Date.now();
  const end = s.acceptance_end ? new Date(s.acceptance_end).getTime() : null;
  if (end && end > now) {
    const days = Math.ceil((end - now) / DAY);
    items.push([days <= 14 ? "warn" : "", `締切は <b>${fmtDate(s.acceptance_end)} ${new Date(s.acceptance_end).toLocaleTimeString("ja-JP", { hour: "2-digit", minute: "2-digit" })}</b>（あと${days}日）。締切直前は電子申請が混み合うため、数日前の提出を目標にする`]);
  }
  if (s.request_reception_presence === "有") {
    items.push(["", `jGrants での電子申請には <b>GビズIDプライム</b> が必要。未取得なら今すぐ申し込む（書類郵送だと発行まで2週間程度かかることがある。マイナンバーカードを使うオンライン申請なら早い）`]);
  } else {
    items.push(["", "jGrants では申請を受け付けていない制度です。申請方法・提出先は公募要領や実施機関のページで確認する"]);
  }
  items.push(["", "公募要領を最初から最後まで読み、<b>対象者・対象経費・補助率・上限額・審査項目・加点項目</b> に印を付ける"]);
  if (s.target_number_of_employees && s.target_number_of_employees !== "従業員数の制約なし")
    items.push(["", `従業員数の要件（${esc(s.target_number_of_employees)}）を満たすか確認する。数え方（常時使用する従業員、役員・パートの扱い）は公募要領の定義に従う`]);
  if (s.target_area_detail || (s.target_area_search && s.target_area_search !== "全国"))
    items.push(["", `対象地域（${esc(s.target_area_detail || s.target_area_search)}）に、本社・事業所・補助事業の実施場所のどれが入っている必要があるかを確認する`]);
  if (s.project_end_deadline)
    items.push(["warn", `補助事業は <b>${fmtDate(s.project_end_deadline)}</b> までに完了（発注・納品・支払い）させる必要がある。設備の納期に余裕があるか確認する`]);
  items.push(["", "必要書類をそろえる（一般に、決算書2期分、履歴事項全部証明書、納税証明書、見積書など。制度ごとに異なる）"]);
  items.push(["", "交付決定より前に発注・契約・支払いをした経費は、原則として補助の対象外。採択後も交付決定を待ってから動く"]);
  items.push(["", "補助金は原則として事業完了後の精算払い。それまでの資金（つなぎ融資を含む）を確保しておく"]);
  if (s.is_enable_multiple_request === false) items.push(["", "この補助金は同一事業者からの複数回の申請ができない設定になっている"]);
  return `<ul class="checklist">${items.map(([cls, t]) => `<li class="${cls}"><input type="checkbox" aria-label="確認済み"><span>${t}</span></li>`).join("")}</ul>`;
}

// ---------------------------------------------------------------
// 申請ガイド（一般的な流れと採択のコツ）
// ---------------------------------------------------------------
function tipsHtml(short = false) {
  const tips = [
    ["審査項目に沿って書く", "公募要領の「審査項目」「加点項目」を抜き出し、事業計画書の見出しをそれに対応させる。審査員は項目ごとに採点するので、どこに何が書いてあるか一目で分かるようにする。"],
    ["課題 → 取り組み → 効果を一本の筋にする", "現状の課題、補助事業で何をするか、その結果どうなるか（売上・付加価値額・生産性・賃上げなど）を数字でつなぐ。数字には根拠（見積、受注見込み、市場データ、実績）を添える。"],
    ["自社ならではの強みを具体的に", "「品質が高い」ではなく、取引先数、特許、リピート率、他社にない設備や技術など、確かめられる事実で示す。"],
    ["取れる加点は取る", "制度によっては、賃上げの表明、経営革新計画や事業継続力強化計画の認定、パートナーシップ構築宣言などが加点になる。取得に時間がかかるものもあるので早めに確認する。"],
    ["対象経費のルールを守る", "対象外の経費を含めない。相見積もりが必要な金額か、汎用品（パソコン・車両など）が対象外でないかを確認する。"],
    ["第三者が読んで分かる文章にする", "業界の専門用語や社内用語を避け、図や表で整理する。社外の人に読んでもらい、分かりにくい所を直す。"],
    ["支援機関を使う", "商工会議所・商工会、よろず支援拠点、認定経営革新等支援機関などに相談できる。制度によっては支援機関の確認書が必須。"],
    ["過去の採択事例を読む", "多くの事務局が採択結果や事例集を公開している。同業・同規模の採択事例から、評価される書き方をつかむ。"],
  ];
  const warn = `<p class="hint warn">注意: 虚偽の申請や目的外の使用は、補助金の返還（加算金つき）や事業者名の公表の対象になります。「必ず採択される」とうたって高額な成功報酬を求める業者にも注意してください。</p>`;
  return `<ol class="tips">${(short ? tips.slice(0, 5) : tips).map(([h, b]) => `<li><b>${h}</b><p>${b}</p></li>`).join("")}</ol>${short ? "" : warn}`;
}

export function renderGuide(app) {
  document.title = "申請ガイド - 企業データベース";
  const steps = [
    ["探す", "目的（設備投資、IT導入、販路開拓、人材育成、省エネなど）に合う制度を探す。国の制度のほか、都道府県・市区町村の独自制度もある。", `<a href="/subsidies" data-link>補助金を探す</a>`],
    ["公募要領を読む", "対象者、対象経費、補助率・上限額、スケジュール、審査項目、加点項目、必要書類を確認する。", ""],
    ["準備する", "GビズIDプライムの取得、決算書・登記事項証明書・納税証明書などの書類、設備やサービスの見積書をそろえる。", ""],
    ["事業計画書を書く", "審査項目に沿って、課題・取り組み・効果・資金計画を書く。支援機関の確認書が必要な制度もある。", ""],
    ["申請する", "jGrants などで電子申請する。締切直前は混み合うので余裕をもって提出する。不備があると審査されないことがある。", ""],
    ["採択・交付決定", "採択の発表後に交付申請を行い、交付決定を受ける。原則として交付決定前の発注・契約は補助の対象外。", ""],
    ["事業を実施する", "計画どおりに発注・納品・支払いを行う。見積書、発注書、納品書、請求書、振込記録、写真などの証拠を保管する。", ""],
    ["実績報告・受け取り", "事業完了後に実績報告を出し、確定検査を経て補助金が支払われる（原則後払い）。", ""],
    ["事業化状況の報告", "制度によっては、完了後も数年間、成果の報告が求められる。補助金で取得した財産の処分には制限がある。", ""],
  ];
  app.innerHTML = `
    <p class="crumb"><a href="/subsidies" data-link>← 補助金を探す</a></p>
    <div class="page-head"><h1>補助金 申請ガイド</h1>
      <p>多くの補助金に共通する流れと、採択されやすい申請書の書き方のポイントです。制度ごとに細かな要件が違うので、必ずその補助金の公募要領で確認してください。</p></div>
    <section class="card"><h2>申請から受け取りまでの流れ</h2>
      <ol class="steps">${steps.map(([h, b, link], i) => `<li><span class="n">${i + 1}</span><div><b>${h}</b><p>${b} ${link}</p></div></li>`).join("")}</ol>
    </section>
    <section class="card"><h2>採択されるためのコツ</h2>${tipsHtml(false)}</section>
    <section class="card"><h2>よくあるつまずき</h2>
      <ul class="plain">
        <li>GビズIDプライムの取得が締切に間に合わない</li>
        <li>交付決定の前に発注してしまい、その経費が対象外になる</li>
        <li>設備の納期が遅れ、事業の完了期限に間に合わない</li>
        <li>補助金が入るまでの資金が足りない（精算払いのため）</li>
        <li>対象経費の区分を誤り、経費が認められない</li>
        <li>証拠書類（見積・発注・納品・請求・支払いの一連の書類）がそろっていない</li>
      </ul>
    </section>
    <section class="card"><h2>相談先</h2>
      <ul class="plain">
        <li>商工会議所・商工会（小規模事業者向けの制度では計画づくりの支援を受けられることが多い）</li>
        <li>よろず支援拠点（国が各都道府県に設置している無料の経営相談所）</li>
        <li>認定経営革新等支援機関（金融機関、税理士、中小企業診断士など）</li>
        <li>各補助金の事務局（要件の解釈は事務局の FAQ や問い合わせ窓口が確実）</li>
      </ul>
      <p class="hint">この内容は一般的な傾向をまとめたものです。各制度の要件・審査基準は公募要領が優先します。</p>
    </section>`;
}

// ---------------------------------------------------------------
// 企業ページの「補助金を探す」欄
// ---------------------------------------------------------------
export async function renderCompanySubsidies(el, corp) {
  if (!el) return;
  const cn = corp.corporate_number;
  let open, peers;
  try {
    [open, peers] = await Promise.all([
      api(`/api/subsidies?cn=${cn}&status=open&limit=5`),
      api(`/api/company/${cn}/subsidy-peers`),
    ]);
  } catch (err) { el.textContent = `読み込めませんでした: ${err.message}`; return; }
  el.classList.remove("loading");
  const pf = open.profile;
  el.innerHTML = `
    <p class="hint" style="margin-top:0">所在地 ${esc(pf.prefecture_name || "不明")} ／ 従業員 ${pf.employees != null ? fmtInt(pf.employees) + "人" : "不明"} ／ 業種 ${esc(pf.industry || "不明")} で照合</p>
    <h3 class="h3">いま申請できそうな補助金 <small>${fmtInt(open.total)}件</small></h3>
    ${open.items.length ? `<ul class="mini-list">${open.items.map((s) => {
      const dl = deadline(s.acceptance_end, s.acceptance_start);
      return `<li><a href="/subsidies/${s.id}?cn=${cn}" data-link>${esc(s.title)}</a> <span class="dl ${dl.cls}">${esc(dl.label)}</span>${s.subsidy_max_limit ? ` <small>${limitText(s.subsidy_max_limit)}</small>` : ""}</li>`;
    }).join("")}</ul>` : `<p class="hint">条件に合う受付中の補助金は見つかりませんでした。</p>`}
    <p><a class="btn" href="/subsidies?cn=${cn}" data-link>この会社の条件で補助金を探す →</a></p>
    ${peers.items.length ? `<h3 class="h3">${peers.scope === "same_pref" ? `${esc(pf.prefecture_name)}の同業種` : "全国の同業種"}の法人がよく受けている補助金 <small>gBizINFO の交付実績</small></h3>
      <div class="table-wrap"><table><thead><tr><th>制度名</th><th class="num">交付先の法人数</th><th>最新の交付日</th></tr></thead><tbody>
      ${peers.items.slice(0, 10).map((r) => `<tr><td><a href="/subsidies?q=${encodeURIComponent(r.program.slice(0, 20))}&status=upcoming&cn=${cn}" data-link>${esc(r.program)}</a></td><td class="num">${fmtInt(r.corps)}</td><td>${fmtDate(r.last_date)}</td></tr>`).join("")}
      </tbody></table></div>` : ""}`;
}
