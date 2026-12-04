"""補助金の公募要領（PDF）を Claude で読み込み、申請に必要な要点と採択のコツを構造化して保存する。

- 入力: jGrants の掲載本文（HTML をテキスト化）＋ 公募要領 PDF（無ければ交付要綱 PDF）
- 出力: SCHEMA の JSON（構造化出力で形を保証）→ jgrants_ai_summaries
- 認証: ANTHROPIC_API_KEY（.env でも可）または `ant auth login` のプロファイル
"""

from __future__ import annotations

import base64
import json
import re
from html.parser import HTMLParser

import anthropic

from .config import DATA_DIR
from .db import connect

MODEL = "claude-opus-5-5"
MAX_PDF_BYTES = 24 * 1024 * 1024  # リクエスト上限 32MB（base64 で約 1.33 倍）に収める
MAX_PDFS = 3
PRICE_PER_MTOK = {"input": 4.0, "output": 20.0}  # Claude Opus 5.5（USD）

_list = {"type": "array", "items": {"type": "string"}}
SCHEMA = {
    "type": "object",
    "properties": {
        "overview": {"type": "string", "description": "この補助金の目的と内容を2〜3文で"},
        "target_applicants": {**_list, "description": "申請できる者の要件（規模・業種・地域・設立年数など）"},
        "ineligible_applicants": {**_list, "description": "申請できない者・対象外となる条件"},
        "amount": {"type": "string", "description": "補助率・補助上限額・下限額。枠や類型ごとに違えばすべて"},
        "eligible_expenses": {**_list, "description": "補助対象経費の区分と例"},
        "ineligible_expenses": {**_list, "description": "補助対象外の経費"},
        "schedule": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {"item": {"type": "string"}, "date": {"type": "string"}},
                "required": ["item", "date"],
                "additionalProperties": False,
            },
            "description": "公募開始・締切・採択発表・事業実施期間・実績報告期限などの日程",
        },
        "application_steps": {**_list, "description": "申請の手順（申請方法・提出先・必要なアカウントなど）を順に"},
        "required_documents": {**_list, "description": "申請時に必要な書類"},
        "review_criteria": {**_list, "description": "審査項目・審査の観点（公募要領に書かれているもの）"},
        "bonus_points": {**_list, "description": "加点項目と、加点を受けるための条件"},
        "tips": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {"title": {"type": "string"}, "detail": {"type": "string"}},
                "required": ["title", "detail"],
                "additionalProperties": False,
            },
            "description": "この補助金で採択されるための具体的なポイント。審査項目・加点項目・要件に基づくものだけ",
        },
        "pitfalls": {**_list, "description": "不採択・失格・補助金減額につながる注意点、よくある誤り"},
        "contact": {"type": "string", "description": "問い合わせ先（事務局名・電話・URL など）。記載が無ければ空文字"},
        "missing_info": {**_list, "description": "資料に記載が無く確認できなかった項目"},
    },
    "required": [
        "overview", "target_applicants", "ineligible_applicants", "amount", "eligible_expenses",
        "ineligible_expenses", "schedule", "application_steps", "required_documents", "review_criteria",
        "bonus_points", "tips", "pitfalls", "contact", "missing_info",
    ],
    "additionalProperties": False,
}

SYSTEM = """あなたは日本の補助金・助成金の申請支援の専門家です。
渡された公募要領などの資料を読み、事業者がこの補助金に申請するか判断し、採択される申請書を準備するために必要な情報を、指定された JSON の形でまとめてください。

守ること:
- 資料に書かれていることだけを書く。資料に無い金額・日付・要件を推測で補わない。確認できなかった項目は missing_info に挙げ、該当欄は空にする。
- 金額・率・日付・件数は資料の表記どおりに書く（例: 「補助率 1/2（小規模事業者は 2/3）」）。
- tips は一般論ではなく、この補助金の審査項目・加点項目・要件から導いた具体的な助言にする（例: 「審査項目の『〇〇』に対応して、△△を数値で示す」）。最大8件。
- pitfalls には、交付決定前の発注、対象外経費、期限、必須書類の漏れなど、この資料から読み取れる失敗につながる点を書く。
- 読み手は中小企業の経営者。専門用語は必要最小限にし、短い文で書く。"""


class _Text(HTMLParser):
    BLOCK = {"p", "br", "li", "tr", "h1", "h2", "h3", "h4", "h5", "h6", "div"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []

    def handle_starttag(self, tag, attrs):
        if tag in self.BLOCK:
            self.parts.append("\n")

    def handle_data(self, data):
        self.parts.append(data)


def html_to_text(html: str | None) -> str:
    if not html:
        return ""
    p = _Text()
    p.feed(html)
    return re.sub(r"\n{3,}", "\n\n", "".join(p.parts)).strip()


def credentials_available() -> bool:
    """API キー（.env を含む）か `ant auth login` のプロファイルがあるか。"""
    import os
    from pathlib import Path

    if os.environ.get("ANTHROPIC_API_KEY") or os.environ.get("ANTHROPIC_AUTH_TOKEN"):
        return True
    cfg = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config")) / "anthropic"
    return cfg.exists() and any(cfg.rglob("*"))


def _pick_pdfs(files: list[dict]) -> list[dict]:
    pdfs = [f for f in files if f["name"].lower().endswith(".pdf")]
    for kinds in (["公募要領"], ["交付要綱"], ["申請様式"]):
        chosen = [f for f in pdfs if f["kind"] in kinds]
        if chosen:
            break
    else:
        chosen = []
    out, total = [], 0
    for f in sorted(chosen, key=lambda f: f["size"]):
        if len(out) >= MAX_PDFS or total + f["size"] > MAX_PDF_BYTES:
            break
        out.append(f)
        total += f["size"]
    return out


def summarize(subsidy_id: str, client: anthropic.Anthropic | None = None) -> dict:
    """1件の補助金を要約して保存し、保存した行を返す。"""
    with connect() as conn:
        row = conn.execute(
            """select id, title, institution_name, detail_html, subsidy_rate, subsidy_max_limit,
                      acceptance_start, acceptance_end, files, detail_fetched_at
               from jgrants_subsidies where id = %s""",
            (subsidy_id,),
        ).fetchone()
    if row is None:
        raise ValueError(f"補助金が見つかりません: {subsidy_id}")
    sid, title, institution, detail_html, rate, max_limit, start, end, files, fetched_at = row
    pdfs = _pick_pdfs(files or [])
    body = html_to_text(detail_html)
    if not pdfs and len(body) < 200:
        raise ValueError("要約できる資料がありません（公募要領 PDF も掲載本文もほとんど無い）")

    content: list[dict] = []
    for f in pdfs:
        data = (DATA_DIR / f["path"]).read_bytes()
        content.append({
            "type": "document",
            "title": f["name"],
            "source": {"type": "base64", "media_type": "application/pdf", "data": base64.standard_b64encode(data).decode()},
        })
    header = (
        f"補助金名: {title}\n実施機関: {institution or '不明'}\n"
        f"jGrants 掲載の補助率: {rate or '記載なし'} ／ 補助上限額: {max_limit or '記載なし'}\n"
        f"受付期間: {start or '不明'} 〜 {end or '不明'}\n"
        f"添付資料: {', '.join(f['name'] for f in pdfs) or 'なし（掲載本文のみ）'}\n\n"
        f"--- jGrants 掲載本文 ---\n{body[:30000]}"
    )
    content.append({"type": "text", "text": header + "\n\n上の資料を読み、指定の形でまとめてください。"})

    client = client or anthropic.Anthropic()
    response = client.beta.messages.create(
        model=MODEL,
        max_tokens=16000,
        system=SYSTEM,
        messages=[{"role": "user", "content": content}],
        output_config={"effort": "medium", "format": {"type": "json_schema", "schema": SCHEMA}},
        betas=["server-side-fallback-2026-07-01"],
        fallbacks="default",
    )
    if response.stop_reason == "refusal":
        raise RuntimeError("モデルが要約を断りました")
    if response.stop_reason == "max_tokens":
        raise RuntimeError("出力が上限に達して途中で切れました")
    text = next((b.text for b in response.content if b.type == "text"), None)
    if not text:
        raise RuntimeError("応答に本文がありません")
    summary = json.loads(text)

    usage = response.usage
    source = [{"name": f["name"], "kind": f["kind"], "size": f["size"]} for f in pdfs]
    with connect() as conn:
        conn.execute(
            """
            insert into jgrants_ai_summaries (subsidy_id, model, source_files, content, input_tokens,
                                              output_tokens, source_fetched_at, created_at)
            values (%s, %s, %s, %s, %s, %s, %s, now())
            on conflict (subsidy_id) do update set
                model = excluded.model, source_files = excluded.source_files, content = excluded.content,
                input_tokens = excluded.input_tokens, output_tokens = excluded.output_tokens,
                source_fetched_at = excluded.source_fetched_at, created_at = now()
            """,
            (sid, response.model, json.dumps(source, ensure_ascii=False), json.dumps(summary, ensure_ascii=False),
             usage.input_tokens, usage.output_tokens, fetched_at),
        )
        conn.commit()
    return {"model": response.model, "source_files": source, "content": summary,
            "input_tokens": usage.input_tokens, "output_tokens": usage.output_tokens}


def cost_usd(input_tokens: int | None, output_tokens: int | None) -> float:
    return ((input_tokens or 0) * PRICE_PER_MTOK["input"] + (output_tokens or 0) * PRICE_PER_MTOK["output"]) / 1e6


def summarize_many(ids: list[str] | None = None, limit: int = 10, open_only: bool = True) -> None:
    """未要約の補助金をまとめて要約する（費用がかかるので limit で件数を絞る）。"""
    with connect() as conn:
        if not ids:
            ids = [r[0] for r in conn.execute(
                """select s.id from jgrants_subsidies s
                   left join jgrants_ai_summaries a on a.subsidy_id = s.id
                   where s.detail_fetched_at is not null
                     and (a.subsidy_id is null or a.source_fetched_at < s.detail_fetched_at)
                     and (not %s or s.acceptance_end >= now())
                   order by s.acceptance_end nulls last limit %s""",
                (open_only, limit),
            ).fetchall()]
    client = anthropic.Anthropic()
    total = 0.0
    for i, sid in enumerate(ids, 1):
        try:
            r = summarize(sid, client)
            c = cost_usd(r["input_tokens"], r["output_tokens"])
            total += c
            print(f"  {i}/{len(ids)} {sid}: 入力 {r['input_tokens']:,} / 出力 {r['output_tokens']:,} トークン（約 ${c:.2f}）")
        except Exception as e:  # 1件の失敗で全体を止めない
            print(f"  {i}/{len(ids)} {sid}: 失敗 {str(e)[:200]}")
    print(f"合計 約 ${total:.2f}")
