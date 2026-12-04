// 画面共通のユーティリティ
export const PREFS = ["北海道","青森県","岩手県","宮城県","秋田県","山形県","福島県","茨城県","栃木県","群馬県","埼玉県","千葉県","東京都","神奈川県","新潟県","富山県","石川県","福井県","山梨県","長野県","岐阜県","静岡県","愛知県","三重県","滋賀県","京都府","大阪府","兵庫県","奈良県","和歌山県","鳥取県","島根県","岡山県","広島県","山口県","徳島県","香川県","愛媛県","高知県","福岡県","佐賀県","長崎県","熊本県","大分県","宮崎県","鹿児島県","沖縄県"];

// ---------- ユーティリティ ----------
export const esc = (v) => v == null ? "" : String(v).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
export const num = (v) => v == null || v === "" ? null : Number(v);
export const fmtInt = (v) => (v = num(v)) == null ? "—" : v.toLocaleString("ja-JP");
export const fmtDate = (v) => v ? String(v).slice(0, 10).replaceAll("-", "/") : "—";
export const safeUrl = (u) => /^https?:\/\//i.test(u || "") ? u : null;

export function fmtYen(v) {
  v = num(v);
  if (v == null) return "—";
  const sign = v < 0 ? "-" : "";
  let a = Math.abs(v);
  if (a >= 1e12) {
    const cho = Math.floor(a / 1e12), oku = Math.round((a % 1e12) / 1e8);
    return `${sign}${cho.toLocaleString()}兆${oku ? oku.toLocaleString() + "億" : ""}円`;
  }
  if (a >= 1e8) return `${sign}${(a / 1e8).toLocaleString("ja-JP", { maximumFractionDigits: a >= 1e10 ? 0 : 1 })}億円`;
  if (a >= 1e4) return `${sign}${Math.round(a / 1e4).toLocaleString()}万円`;
  return `${sign}${a.toLocaleString()}円`;
}
export const fmtMillion = (v) => {
  v = num(v);
  if (v == null) return "—";
  const s = Math.round(v / 1e6).toLocaleString("ja-JP");
  return v < 0 ? `<span class="neg">${s}</span>` : s;
};
export const fmtPct = (v) => (v = num(v)) == null ? "—" : `${(Math.abs(v) <= 1.5 ? v * 100 : v).toFixed(1)}%`;

export async function api(path) {
  const res = await fetch(path);
  if (!res.ok) throw new Error((await res.json().catch(() => ({}))).detail || res.statusText);
  return res.json();
}

export function navigate(url, replace = false) {
  history[replace ? "replaceState" : "pushState"]({}, "", url);
  window.dispatchEvent(new Event("app:navigate"));
}
