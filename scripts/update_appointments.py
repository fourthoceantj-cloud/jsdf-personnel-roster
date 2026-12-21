#!/usr/bin/env python3
"""防衛省・自衛隊 人事名簿（非公式）自動取込スクリプト。

防衛省人事発令ページ（https://www.mod.go.jp/j/press/jinji/index.html）で
公開された発令PDFのうち、data/appointments.json に未収録のものを検出し、
PDFから発令データを抽出して追記・マージする。

- 一覧ページが取得できればリンクと発令区分（１佐人事 等）をそのまま使う。
- 一覧ページが取得できない場合（アクセス制限等）は、既知の命名規則
  （/jinji/<年>/<月日><英字>.pdf）で直近分を探索し、区分は内容から推定する
  （推定した場合はログに明記する）。
- 抽出に自信が持てないPDF（文字化け・私用領域文字を含む氏名、構造が
  読み取れない等）は取り込まず、ログ／サマリに残して次回に再試行する。
- 既存レコードは変更しない（追記のみ）。出典PDF URLで重複を判定する。

使い方:
  python3 scripts/update_appointments.py [--dry-run] [--url PDF_URL ...]
"""
import argparse
import datetime
import io
import json
import os
import re
import sys
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor

BASE = "https://www.mod.go.jp/j/press/jinji"
INDEX_URL = BASE + "/index.html"
DATA_PATH = os.path.join(os.path.dirname(__file__), "..", "data", "appointments.json")
UA = {"User-Agent": "Mozilla/5.0 (compatible; jsdf-personnel-roster-updater)"}
JST = datetime.timezone(datetime.timedelta(hours=9))

RANKS = [
    "内閣事務官兼海将補", "内閣事務官兼陸将補", "内閣事務官兼空将補",
    "1等陸佐", "1等海佐", "1等空佐", "2等陸佐", "2等海佐", "2等空佐",
    "3等陸佐", "3等海佐", "3等空佐",
    "陸将補", "海将補", "空将補", "陸将", "海将", "空将",
    "防衛書記官", "防衛事務官", "防衛技官", "防衛教官", "防衛部員",
    "内閣府事務官", "内閣事務官", "外務事務官", "厚生労働技官", "警視長",
]
# (併)防衛書記官 のような併任表記も階級として拾う
RANK_RE = re.compile(r"(\(併\)|（併）)?(" + "|".join(RANKS) + r")")
DIRECTIVE_END = (
    "を命ずる", "に昇任させる", "に転任させる", "退職を承認する", "を解く",
    "を解除する", "へ出向させる", "に併任する", "に採用する", "に任命する",
    "を取り消す", "退職する", "に任ずる", "を免ずる", "兼務を解く", "（併任）",
)
FW_DIGITS = str.maketrans("０１２３４５６７８９", "0123456789")


def log(msg):
    print(msg, flush=True)
    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary:
        with open(summary, "a", encoding="utf-8") as f:
            f.write(msg + "\n")


def fetch(url, method="GET"):
    req = urllib.request.Request(url, headers=UA, method=method)
    with urllib.request.urlopen(req, timeout=30) as r:
        return r.status, r.read()


def normalize(line):
    line = line.translate(FW_DIGITS)
    return re.sub(r"[\s　]+", "", line).strip()


def reiwa_to_date(y, m, d):
    return datetime.date(2018 + int(y), int(m), int(d))


# ---------------------------------------------------------------- discovery
def discover_from_index(known):
    """一覧ページから未収録PDFと区分を取得。失敗したら None。"""
    try:
        _, body = fetch(INDEX_URL)
        html = body.decode("utf-8", "replace")
    except Exception as e:
        log(f"- 一覧ページを取得できませんでした（{e}）。命名規則で探索します。")
        return None
    found = []
    for href, text in re.findall(r'href="([^"]+\.pdf)"[^>]*>(.*?)</a>', html, re.S):
        url = urllib.request.urljoin(INDEX_URL, href)
        if url in known:
            continue
        cat = re.sub(r"<[^>]+>", "", text).translate(FW_DIGITS)
        m = re.search(r"（(.+?人事)）", cat)
        found.append((url, m.group(1) if m else None))
    if not found and ".pdf" not in html:
        log("- 一覧ページにPDFリンクがありませんでした。命名規則で探索します。")
        return None
    return found


def discover_by_probing(known, today):
    """命名規則 /jinji/<年>/<MMDD><a-f>.pdf で直近分を探索する。"""
    dates = []
    for u in known:
        m = re.search(r"/jinji/(\d{4})/(\d{2})(\d{2})[a-z]\.pdf", u)
        if m:
            dates.append(datetime.date(int(m.group(1)), int(m.group(2)), int(m.group(3))))
    start = (max(dates) - datetime.timedelta(days=21)) if dates else today - datetime.timedelta(days=30)
    end = today + datetime.timedelta(days=3)
    candidates = []
    day = start
    while day <= end:
        for letter in "abcdef":
            url = f"{BASE}/{day.year}/{day:%m%d}{letter}.pdf"
            if url not in known:
                candidates.append(url)
        day += datetime.timedelta(days=1)

    def probe(url):
        try:
            status, _ = fetch(url, method="HEAD")
            return url if status == 200 else None
        except urllib.error.HTTPError as e:
            if e.code != 404:
                log(f"- 探索エラー {url}: HTTP {e.code}")
        except Exception as e:
            log(f"- 探索エラー {url}: {e}")
        return None

    with ThreadPoolExecutor(max_workers=8) as ex:
        return [(u, None) for u in ex.map(probe, candidates) if u]


# ------------------------------------------------------------------- parsing
def parse_pdf(data, url):
    """PDFから発令レコードを抽出する。自信が持てなければ ValueError。"""
    from pypdf import PdfReader

    reader = PdfReader(io.BytesIO(data))
    lines = []
    for page in reader.pages:
        text = page.extract_text(extraction_mode="layout") or ""
        lines.extend(text.splitlines())

    m = re.search(r"/jinji/(\d{4})/", url)
    file_year = int(m.group(1)) if m else datetime.date.today().year

    records = []          # dict(date, name, rank, newPos, prev)
    pending = []          # date未確定のレコード
    directives = []       # 現在の発令文（複数行可）
    directives_used = False  # 直前の人物に適用済みか
    prev_lines = []       # 前職の継続行
    pub_date = None       # ヘッダの日付（発令日が別記ない場合の既定）
    unknown = []

    def flush_date(d):
        for r in pending:
            r["date"] = d.isoformat()
        records.extend(pending)
        pending.clear()

    for raw in lines:
        line = normalize(raw)
        if not line or line == "防衛省発令":
            continue
        # 令和X年M月D日付 … 直前までの発令の発令日
        m = re.fullmatch(r"令和(\d+)年(\d+)月(\d+)日付", line)
        if m:
            flush_date(reiwa_to_date(*m.groups()))
            directives, prev_lines, directives_used = [], [], False
            continue
        # （M月D日） … 文官PDFの末尾日付
        m = re.fullmatch(r"[（(](\d+)月(\d+)日[）)]", line)
        if m:
            flush_date(datetime.date(file_year, int(m.group(1)), int(m.group(2))))
            directives, prev_lines, directives_used = [], [], False
            continue
        # 令和X年M月D日 … ヘッダ（公表日）
        m = re.fullmatch(r"令和(\d+)年(\d+)月(\d+)日", line)
        if m:
            pub_date = reiwa_to_date(*m.groups())
            continue

        rank_m = RANK_RE.search(line)
        is_directive = line.endswith(DIRECTIVE_END) or line.endswith("退職を承認する（各通）")
        if is_directive and (not rank_m or rank_m.start() == 0):
            if directives_used:
                directives = []  # 次の人物の発令文が始まる
                directives_used = False
            directives.append(line.replace("（各通）", ""))
            prev_lines = []
            continue
        if rank_m and rank_m.end() == len(line):
            # 階級で終わる行は前職・併任表記の継続行（氏名は次行）
            if directives:
                prev_lines.append(line.strip("（()）"))
            else:
                unknown.append(line)
            continue
        if rank_m:
            rank = rank_m.group(2)
            name = line[rank_m.end():]
            prev_part = line[:rank_m.start()]
            prev = "".join(prev_lines) + prev_part
            prev = prev.strip("（()）")
            prev_lines = []
            if not directives:
                raise ValueError(f"発令文のない人物行: {line}")
            pending.append({
                "date": None, "name": name, "rank": rank,
                "newPos": " ".join(directives), "prev": prev,
            })
            directives_used = True
            continue
        # 階級のない人物行（文官の任命等）: 発令文の直後で短い氏名のみ
        if directives and not prev_lines and re.fullmatch(r"[一-龥ぁ-んァ-ヶー]{2,6}", line) \
                and not line.endswith(("長", "官", "課", "部", "局", "隊", "団", "監", "校", "所", "室", "班", "院", "庁")):
            pending.append({
                "date": None, "name": line, "rank": "",
                "newPos": " ".join(directives), "prev": "",
            })
            directives_used = True
            continue
        # それ以外は前職の継続行とみなす
        if directives:
            prev_lines.append(line.strip("（()）"))
        else:
            unknown.append(line)

    if pending:
        if pub_date is None:
            raise ValueError("発令日を特定できません")
        flush_date(pub_date)
    if not records:
        raise ValueError("発令レコードを抽出できませんでした")
    for r in records:
        # 氏名末尾の私用領域文字（異体字グリフの付加）は除去してよい
        r["name"] = name = re.sub(r"[\ue000-\uf8ff\U000f0000-\U0010fffd]+$", "", r["name"])
        if not (2 <= len(name) <= 7) or re.search(r"[\ufffd\ue000-\uf8ff\U000f0000-\U0010fffd]", name) \
                or not re.fullmatch(r"[^\W\d_]+", name):
            raise ValueError(f"氏名を確実に抽出できません: {name!r}")
        if re.search(r"[\ufffd\ue000-\uf8ff\U000f0000-\U0010fffd]", r["newPos"] + r["prev"]):
            raise ValueError(f"文字化けを含む行があります: {r['newPos']}")
    if unknown:
        log(f"  - 未解釈の行 {len(unknown)}件: {unknown[:3]}")
    return records


def kind_of(new_pos, prev):
    if "退職を承認する" in new_pos or new_pos.endswith("退職する") or "任期の満了" in new_pos:
        return "退職"
    if "に昇任させる" in new_pos:
        return "昇任"
    pos = position_key(new_pos, prev, "就任")
    if pos.endswith("付") or pos.endswith("勤務"):
        return "付・勤務"
    return "就任"


def position_key(new_pos, prev, kind):
    if kind == "退職":
        return prev
    first = new_pos.split(" ")[0]
    for suf in ("を命ずる", "に転任させる", "に任命する", "に採用する",
                "へ出向させる", "に併任する", "を解く", "を解除する"):
        if first.endswith(suf):
            return first[: -len(suf)]
    return first


def branch_of(rank):
    if "陸" in rank:
        return "陸上"
    if "海" in rank:
        return "海上"
    if "空" in rank:
        return "航空"
    return "内局"


def rank_group_of(rank):
    if re.search(r"[陸海空]将$", rank):
        return "将"
    if rank.endswith("将補"):
        return "将補"
    if rank.startswith("1等"):
        return "1佐"
    if rank.startswith(("2等", "3等")):
        return "2佐・3佐"
    if rank in ("防衛書記官", "防衛事務官", "防衛技官", "防衛部員"):
        return "書記官・指定職"
    return "その他"


def infer_category(records):
    """一覧ページから区分が取れない場合の推定（既存546文書の傾向に基づく）。"""
    ranks = [r["rank"] for r in records]
    new_poses = " ".join(r["newPos"] for r in records)
    if "1等" in new_poses and "に昇任させる" in new_poses and \
            all(r.startswith("2等") or r.startswith("1等") for r in ranks) and \
            sum("に昇任させる" in r["newPos"] for r in records) == len(records):
        return "昇任1佐人事"
    if any(r["rank"].endswith("将補") or "将補に昇任させる" in r["newPos"] for r in records) and \
            not any(re.search(r"[陸海空]将$", r) for r in ranks):
        return "将補人事"
    if any(re.search(r"[陸海空]将$", r["rank"]) or re.search(r"[陸海空]将に昇任させる", r["newPos"])
           for r in records):
        return "将人事"
    if any(r.startswith(("1等", "2等", "3等")) for r in ranks):
        if any(r.startswith(("2等", "3等")) for r in ranks):
            return "1佐職人事"
        # 全員1佐: 小規模は1佐人事が大半（既存実績 237対1）、大規模は1佐職寄り
        return "1佐人事" if len(records) <= 12 else "1佐職人事"
    # 文官系: 課長・参事官中心は書記官、審議官・局長級中心は指定職
    if re.search(r"課長|参事官|室長|部員", new_poses) and \
            not re.search(r"審議官|局長|防衛技監|装備官|研究所長", new_poses):
        return "書記官人事"
    return "指定職人事"


# --------------------------------------------------------------------- merge
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--url", action="append", default=[], help="対象PDFを明示指定（テスト用）")
    args = ap.parse_args()

    with open(DATA_PATH, encoding="utf-8") as f:
        data = json.load(f)
    known = {u.split("#")[0] for u in data["dict"]["source"]}
    today = datetime.datetime.now(JST).date()

    if args.url:
        targets = [(u, None) for u in args.url]
    else:
        targets = discover_from_index(known)
        if targets is None:
            targets = discover_by_probing(known, today)
    targets = [(u, c) for u, c in targets if u.split("#")[0] not in known]
    log(f"## 人事発令の確認・更新（{today}）")
    log(f"- 未収録PDF候補: {len(targets)}件")

    new_rows = []
    imported, skipped = [], []
    for url, category in targets:
        try:
            _, body = fetch(url)
            if not body.startswith(b"%PDF"):
                raise ValueError("PDFではありません")
            records = parse_pdf(body, url)
        except Exception as e:
            skipped.append((url, str(e)))
            log(f"- スキップ（要手動確認）: {url} — {e}")
            continue
        if category is None:
            category = infer_category(records)
            log(f"- 取込: {url} — {len(records)}件（区分は推定: {category}）")
        else:
            log(f"- 取込: {url} — {len(records)}件（{category}）")
        imported.append(url)
        for r in records:
            kind = kind_of(r["newPos"], r["prev"])
            new_rows.append({
                "date": r["date"], "name": r["name"], "rank": r["rank"],
                "branch": branch_of(r["rank"]), "category": category,
                "kind": kind, "pos": position_key(r["newPos"], r["prev"], kind),
                "newPos": r["newPos"], "prev": r["prev"], "source": url,
                "rankGroup": rank_group_of(r["rank"]),
            })

    if not new_rows:
        log("- 新規取込はありませんでした。既存データは変更していません。")
        return 0

    dicts = data["dict"]
    def idx(key, value):
        if value not in dicts[key]:
            dicts[key].append(value)
        return dicts[key].index(value)

    encoded = [[
        r["date"], r["name"], idx("rank", r["rank"]), idx("branch", r["branch"]),
        idx("category", r["category"]), idx("kind", r["kind"]), r["pos"],
        r["newPos"], r["prev"], idx("source", r["source"]),
        idx("rankGroup", r["rankGroup"]),
    ] for r in new_rows]
    combined = encoded + data["rows"]
    combined.sort(key=lambda r: r[0], reverse=True)  # 安定ソート: 既存の並びは保持
    data["rows"] = combined
    data["meta"] = {
        "total": len(combined),
        "earliest": min(r[0] for r in combined),
        "latest": max(r[0] for r in combined),
        "persons": len({r[1] for r in combined}),
        "positions": len({r[6] for r in combined}),
        "documents": len(dicts["source"]),
        "updatedAt": today.isoformat(),
    }
    log(f"- 合計 {data['meta']['total']:,}件 / {data['meta']['persons']:,}名 / "
        f"発令PDF {data['meta']['documents']}文書 / "
        f"{data['meta']['earliest']}〜{data['meta']['latest']}付")
    if skipped:
        log(f"- スキップ {len(skipped)}件は次回再試行します（手動確認推奨）。")
    if args.dry_run:
        log("- dry-run のためファイルは書き換えていません。")
        return 0
    with open(DATA_PATH, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, separators=(",", ":"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
