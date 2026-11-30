#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""refs_check.py — 参考文献去重 + 正文—文末列表一致性 + GB/T 7714 字段检查。

纯 Python3 标准库实现，不联网、不臆造字段值。

输入：
    refs.json      条目数组，字段含 id / authors / year / title / source /
                   volume / issue / pages / doi / type 等，允许缺失。
    manuscript.md  正文，用 [n] 编号引用（支持 [1,2] / [1-3] / [1，2]）。

输出：
    references.merged.json  去重归并后的文献表（含合并依据与 GB/T 7714 试排样式）。
    consistency_report.json 正文编号连续性、与列表对应关系、缺失字段与编号重排建议。
    result.json             结构化结果（case_id / status / sources / uncertainty /
                            change_records，并合并 case.json 的 output_contract）。

用法：
    python refs_check.py --refs refs.json --manuscript manuscript.md \
        --workdir /app/work --outdir /app/output [--case /input/case.json]
"""

import argparse
import json
import os
import re
import sys
import unicodedata
from collections import OrderedDict

VERSION = "1.0.0"

# ---------------------------------------------------------------------------
# 字段别名：对外统一使用英文标准键，兼容常见中英文导出字段名。
# ---------------------------------------------------------------------------
FIELD_ALIASES = OrderedDict([
    ("authors", ["authors", "author", "creators", "作者", "著者", "责任者"]),
    ("year", ["year", "date", "pub_year", "publication_year", "year_published", "年", "年份", "出版年"]),
    ("title", ["title", "题名", "篇名", "标题", "文献题名"]),
    ("source", ["source", "journal", "booktitle", "container", "publisher", "publication", "刊名", "来源", "出处", "期刊名"]),
    ("volume", ["volume", "vol", "卷"]),
    ("issue", ["issue", "no", "number", "num", "期"]),
    ("pages", ["pages", "page", "pp", "页码", "页", "起止页"]),
    ("doi", ["doi", "DOI", "Doi"]),
    ("type", ["type", "entry_type", "reftype", "ref_type", "genre", "文献类型", "类型", "reference_type"]),
])

ID_KEYS = ["id", "ID", "key", "ref_id", "refid", "citation_key", "cite_key", "编号", "序号"]
DEDUP_KEY_KEYS = ["dedup_key", "dedupKey", "dedup", "merge_key", "等价键", "去重键"]

CORE_FIELDS = ["authors", "year", "title", "source"]
REQUIRED_CHECK_FIELDS = ["volume", "issue", "pages", "doi", "type"]

# 正文 [n] 引用：允许 [1] / [1,2] / [1-3] / [1，2] / [1, 2-4] 等。
CITE_RE = re.compile(r"\[(\d[\d\s,，、;；\-–——]*\d|\d)\]")

# 多作者分隔符：分号/竖线/换行/"&"/"and"；英文逗号可能是 "Surname, Given" 结构。
_AUTHOR_SEP = re.compile(r"\s*[;；|\n]+\s*|\s+&\s+|\s+and\s+", flags=re.IGNORECASE)

# GB/T 7714—2015 文献类型标识（顺序编码制常用）。
TYPE_MARKERS = [
    ("journal article", "[J]"),
    ("article", "[J]"),
    ("期刊论文", "[J]"),
    ("期刊", "[J]"),
    ("conference paper", "[C]"),
    ("proceedings", "[C]"),
    ("conference", "[C]"),
    ("会议论文", "[C]"),
    ("会议", "[C]"),
    ("book", "[M]"),
    ("monograph", "[M]"),
    ("专著", "[M]"),
    ("图书", "[M]"),
    ("dissertation", "[D]"),
    ("thesis", "[D]"),
    ("学位论文", "[D]"),
    ("patent", "[P]"),
    ("专利", "[P]"),
    ("standard", "[S]"),
    ("标准", "[S]"),
    ("report", "[R]"),
    ("报告", "[R]"),
    ("newspaper", "[N]"),
    ("报纸", "[N]"),
    ("preprint", "[Z]"),
    ("eprint", "[Z]"),
    ("预印本", "[Z]"),
    ("eb/ol", "[EB/OL]"),
    ("online", "[EB/OL]"),
    ("web", "[EB/OL]"),
    ("电子资源", "[EB/OL]"),
    ("电子文献", "[EB/OL]"),
    ("dataset", "[DS]"),
    ("数据集", "[DS]"),
    ("z", "[Z]"),
    ("其他", "[Z]"),
]


# ---------------------------------------------------------------------------
# 基础工具
# ---------------------------------------------------------------------------
def _as_text(v):
    """把任意 JSON 值转为文本，列表/字典转为紧凑 JSON。"""
    if v is None:
        return ""
    if isinstance(v, str):
        return v
    if isinstance(v, (int, float, bool)):
        return str(v)
    if isinstance(v, (list, dict)):
        try:
            return json.dumps(v, ensure_ascii=False)
        except (TypeError, ValueError):
            return str(v)
    return str(v)


def has_value(v):
    if v is None:
        return False
    if isinstance(v, str):
        return v.strip() != ""
    if isinstance(v, (list, dict)):
        return len(v) > 0
    return True


def _keymap(entry):
    m = {}
    for k in entry.keys():
        if isinstance(k, str):
            m.setdefault(k.lower(), k)
    return m


def get_field(entry, names):
    """按别名（大小写不敏感）取字段原始值；缺失返回 None。"""
    if not isinstance(entry, dict):
        return None
    km = _keymap(entry)
    for n in names:
        key = km.get(n.lower())
        if key is not None and has_value(entry.get(key)):
            return entry.get(key)
    return None


def entry_id(entry, fallback_index):
    v = get_field(entry, ID_KEYS)
    if v is None:
        return "ref-%d" % (fallback_index + 1)
    return _as_text(v).strip()


def normalize_doi(v):
    """规范化 DOI：小写、去前后缀、去空白，便于按 DOI 去重。"""
    if v is None:
        return ""
    s = unicodedata.normalize("NFKC", _as_text(v)).strip().lower()
    s = re.sub(r"\s+", "", s)
    for prefix in (
        "https://doi.org/", "http://doi.org/",
        "https://dx.doi.org/", "http://dx.doi.org/",
        "doi.org/", "dx.doi.org/", "doi:", "doi ",
    ):
        if s.startswith(prefix):
            s = s[len(prefix):]
            break
    return s.strip()


def normalize_title(v):
    """规范化题名：NFKC、小写、去标点空白，中英文统一（全半角统一）。"""
    if v is None:
        return ""
    s = unicodedata.normalize("NFKC", _as_text(v))
    s = s.lower()
    # 只保留 Unicode 字母、数字与下划线，去掉一切标点和空白。
    s = re.sub(r"[^\w]+", "", s, flags=re.UNICODE)
    return s


def norm_compare(v):
    """用于字段冲突比较的轻量规范化。"""
    s = unicodedata.normalize("NFKC", _as_text(v)).lower()
    s = re.sub(r"[^\w]+", " ", s, flags=re.UNICODE)
    s = re.sub(r"\s+", " ", s).strip()
    return s


def extract_year(entry):
    """从 year/date 字段中提取四位数年份，找不到返回 None。"""
    raw = get_field(entry, FIELD_ALIASES["year"])
    if raw is None:
        return None
    if isinstance(raw, (int, float)):
        y = int(raw)
        return str(y) if 1000 <= y <= 9999 else None
    s = _as_text(raw)
    m = re.search(r"(?:19|20)\d{2}", s)
    if m:
        return m.group(0)
    m = re.search(r"(\d{4})\s*年", s)
    if m:
        return m.group(1)
    return None


def _author_strings(authors):
    """把 authors（字符串/列表/字典列表）拆成作者姓名列表。

    注意：不按英文逗号切分，因为 "Surname, Given" 是单个作者；
    用分号/竖线/换行/“&”/“and”作为多作者分隔符。
    """
    if authors is None:
        return []
    if isinstance(authors, str):
        s = authors.strip()
        return [x.strip() for x in _AUTHOR_SEP.split(s) if x.strip()]
    if isinstance(authors, list):
        out = []
        for a in authors:
            if isinstance(a, str):
                out.append(a.strip())
            elif isinstance(a, dict):
                nm = (
                    a.get("name") or a.get("author") or a.get("fullname")
                    or a.get("creator") or ""
                )
                nm = _as_text(nm).strip()
                if not nm:
                    fam = _as_text(a.get("family") or a.get("surname") or a.get("last_name") or "").strip()
                    giv = _as_text(a.get("given") or a.get("given_name") or a.get("first_name") or "").strip()
                    nm = (fam + " " + giv).strip()
                out.append(nm)
        return [x for x in out if x]
    return []


def first_author_key(authors):
    lst = _author_strings(authors)
    if not lst:
        return ""
    a = unicodedata.normalize("NFKC", lst[0]).lower()
    a = re.sub(r"[^\w]+", "", a, flags=re.UNICODE)
    return a


def render_authors(authors):
    """GB/T 7714 风格作者列表（最多列前 3 位）。"""
    lst = _author_strings(authors)
    if not lst:
        return ""
    has_cjk = any(re.search(r"[\u4e00-\u9fff]", a) for a in lst)
    shown = lst[:3]
    if len(lst) > 3:
        suffix = " 等" if has_cjk else " et al."
    else:
        suffix = ""
    return ", ".join(shown) + suffix


def type_marker(typ):
    """解析文献类型标识；无法识别时返回 [?] 并标记。"""
    if typ is None:
        return "[?]", False
    t = _as_text(typ).strip().lower()
    t = re.sub(r"\s+", "", t)
    for key, marker in TYPE_MARKERS:
        kn = re.sub(r"\s+", "", key.lower())
        if t == kn or kn in t or (kn and t in kn):
            return marker, True
    return "[?]", False


def field_compare(field, value):
    """按字段语义做冲突比较，减少同一值的格式差异被误报为冲突。"""
    if value is None:
        return ""
    if field == "doi":
        return normalize_doi(value)
    if field == "type":
        marker, known = type_marker(value)
        return marker if known else norm_compare(value)
    if field == "authors":
        return first_author_key(value)
    if field == "year":
        return extract_year({"year": value}) or norm_compare(value)
    return norm_compare(value)


def completeness_score(entry):
    score = 0
    for f in list(FIELD_ALIASES.keys()):
        if has_value(get_field(entry, FIELD_ALIASES[f])):
            score += 1
    return score


def clean_entry(entry):
    """把条目字段统一到英文标准键，保留未知附加字段。"""
    out = OrderedDict()
    for f, aliases in FIELD_ALIASES.items():
        v = get_field(entry, aliases)
        if has_value(v):
            out[f] = v
    for k, v in entry.items():
        if not isinstance(k, str):
            continue
        if k.lower() in {a.lower() for a in ID_KEYS}:
            continue
        if k.lower() in {a.lower() for a in DEDUP_KEY_KEYS}:
            continue
        # 保留不在标准键中的附加字段（url/abstract/note 等）。
        std = {a.lower() for aliases in FIELD_ALIASES.values() for a in aliases}
        if k.lower() not in std and has_value(v):
            out.setdefault(k, v)
    return out


def render_gbt7714(entry):
    """用已有字段试排 GB/T 7714—2015 顺序编码制样式，缺什么标记什么。"""
    notes = []
    authors = render_authors(get_field(entry, FIELD_ALIASES["authors"]))
    title = _as_text(get_field(entry, FIELD_ALIASES["title"])).strip()
    source = _as_text(get_field(entry, FIELD_ALIASES["source"])).strip()
    year = extract_year(entry) or ""
    vol = _as_text(get_field(entry, FIELD_ALIASES["volume"])).strip()
    issue = _as_text(get_field(entry, FIELD_ALIASES["issue"])).strip()
    pages = _as_text(get_field(entry, FIELD_ALIASES["pages"])).strip()
    typ = get_field(entry, FIELD_ALIASES["type"])
    marker, known = type_marker(typ)

    if not known:
        marker = "[?]"
        notes.append("文献类型缺失或无法识别，类型标识以[?]占位，需人工补全")
    if not authors:
        notes.append("作者缺失")
    if not title:
        notes.append("题名缺失")
    if not source:
        notes.append("来源（刊名/出版社）缺失")
    if not year:
        notes.append("年份缺失")
    if not vol:
        notes.append("卷缺失")
    if not issue:
        notes.append("期缺失")
    if not pages:
        notes.append("页缺失")

    head = ""
    if authors and title:
        head = "%s. %s%s." % (authors, title, marker)
    elif authors:
        head = "%s. (题名缺失)%s." % (authors, marker)
    elif title:
        head = "(作者缺失). %s%s." % (title, marker)
    else:
        head = "(作者缺失). (题名缺失)%s." % marker

    vol_issue = ""
    if vol and issue:
        vol_issue = "%s(%s)" % (vol, issue)
    elif vol:
        vol_issue = vol
    elif issue:
        vol_issue = "(%s)" % issue

    loc_pieces = [x for x in (source, year, vol_issue) if x]
    loc = ", ".join(loc_pieces)
    if pages:
        loc = (loc + ": " if loc else "") + pages

    rendered = (head + " " + loc).strip()
    if loc:
        rendered += "."
    return rendered, notes


# ---------------------------------------------------------------------------
# 输入定位
# ---------------------------------------------------------------------------
def _read_json_file(path):
    with open(path, "r", encoding="utf-8") as fh:
        return json.load(fh)


def _read_text_file(path):
    with open(path, "r", encoding="utf-8") as fh:
        return fh.read()


def _resolve_path(value, base_dir):
    if not isinstance(value, str) or not value.strip():
        return None
    v = value.strip()
    candidates = [v]
    if base_dir:
        candidates.append(os.path.join(base_dir, v))
    for c in candidates:
        if os.path.isfile(c):
            return os.path.abspath(c)
    return None


def _looks_like_json(value):
    if not isinstance(value, str):
        return False
    s = value.strip()
    return s.startswith("[") or s.startswith("{")


def _coerce_refs_list(raw):
    """把各种形状的 refs 输入规整为列表。"""
    if raw is None:
        return None
    if isinstance(raw, list):
        return raw
    if isinstance(raw, dict):
        for key in ("items", "references", "refs", "data", "list"):
            if isinstance(raw.get(key), list):
                return raw[key]
        return None
    if isinstance(raw, str) and _looks_like_json(raw):
        try:
            parsed = json.loads(raw)
            return _coerce_refs_list(parsed)
        except (ValueError, TypeError):
            return None
    return None


def locate_and_load(case, case_dir, args):
    """定位并装载 refs 与 manuscript，返回 (refs_list, manuscript_text, origin, errors)。"""
    errors = []
    refs_list = None
    manuscript = None
    refs_origin = None
    manuscript_origin = None

    # 1) 显式命令行参数优先。
    if args.refs:
        p = _resolve_path(args.refs, case_dir or os.getcwd())
        if p:
            try:
                raw = _read_json_file(p)
                refs_list = _coerce_refs_list(raw)
                refs_origin = os.path.abspath(p)
            except (OSError, ValueError, TypeError) as e:
                errors.append("refs 文件读取失败: %s" % e)
        else:
            errors.append("refs 文件不存在: %s" % args.refs)
    if args.manuscript:
        p = _resolve_path(args.manuscript, case_dir or os.getcwd())
        if p:
            try:
                manuscript = _read_text_file(p)
                manuscript_origin = os.path.abspath(p)
            except (OSError, ValueError) as e:
                errors.append("manuscript 文件读取失败: %s" % e)
        else:
            errors.append("manuscript 文件不存在: %s" % args.manuscript)

    # 2) 从 case.json 内联字段或相对路径定位。
    if refs_list is None and isinstance(case, dict):
        inp = case.get("input") if isinstance(case.get("input"), dict) else {}
        for pool in (case, inp):
            for key in ("references", "reference_list", "refs", "bibliography", "literature"):
                raw = pool.get(key)
                lst = _coerce_refs_list(raw)
                if lst is not None:
                    refs_list = lst
                    refs_origin = "case.json[%s]" % key
                    break
                if isinstance(raw, str):
                    p = _resolve_path(raw, case_dir)
                    if p:
                        try:
                            refs_list = _coerce_refs_list(_read_json_file(p))
                            refs_origin = os.path.abspath(p)
                            break
                        except (OSError, ValueError, TypeError) as e:
                            errors.append("case.json[%s] 指向的 refs 读取失败: %s" % (key, e))
            if refs_list is not None:
                break

    if manuscript is None and isinstance(case, dict):
        inp = case.get("input") if isinstance(case.get("input"), dict) else {}
        for pool in (case, inp):
            for key in ("manuscript", "manuscript_text", "draft", "manuscript_file", "body"):
                raw = pool.get(key)
                if isinstance(raw, str):
                    p = _resolve_path(raw, case_dir)
                    if p:
                        try:
                            manuscript = _read_text_file(p)
                            manuscript_origin = os.path.abspath(p)
                            break
                        except (OSError, ValueError) as e:
                            errors.append("case.json[%s] 指向的 manuscript 读取失败: %s" % (key, e))
                    else:
                        manuscript = raw
                        manuscript_origin = "case.json[%s]" % key
                        break
            if manuscript is not None:
                break

    # 3) 默认路径兜底。
    if refs_list is None and not args.refs:
        for cand in ("/input/refs.json", "refs.json", "references.json"):
            if os.path.isfile(cand):
                try:
                    refs_list = _coerce_refs_list(_read_json_file(cand))
                    refs_origin = os.path.abspath(cand)
                    break
                except (OSError, ValueError, TypeError) as e:
                    errors.append("默认 refs 读取失败(%s): %s" % (cand, e))
    if manuscript is None and not args.manuscript:
        for cand in ("/input/manuscript.md", "manuscript.md"):
            if os.path.isfile(cand):
                try:
                    manuscript = _read_text_file(cand)
                    manuscript_origin = os.path.abspath(cand)
                    break
                except (OSError, ValueError) as e:
                    errors.append("默认 manuscript 读取失败(%s): %s" % (cand, e))

    return refs_list, manuscript, refs_origin, manuscript_origin, errors


# ---------------------------------------------------------------------------
# 去重归并（并查集）
# ---------------------------------------------------------------------------
class UnionFind:
    def __init__(self, n):
        self.parent = list(range(n))

    def find(self, x):
        while self.parent[x] != x:
            self.parent[x] = self.parent[self.parent[x]]
            x = self.parent[x]
        return x

    def union(self, a, b):
        ra, rb = self.find(a), self.find(b)
        if ra != rb:
            self.parent[rb] = ra
            return True
        return False


def deduplicate(refs):
    """按 DOI / dedup_key / 规范化题名归并，返回分组与可解释记录。"""
    n = len(refs)
    uf = UnionFind(n)
    records = []      # change_records 中的归并记录
    uncertainties = []
    kept_separate = []

    doi_index = {}
    key_index = {}
    title_index = {}
    for i, e in enumerate(refs):
        doi = normalize_doi(get_field(e, FIELD_ALIASES["doi"]))
        if doi:
            doi_index.setdefault(doi, []).append(i)
        dk = normalize_title(get_field(e, DEDUP_KEY_KEYS))
        if dk:
            key_index.setdefault(dk, []).append(i)
        tk = normalize_title(get_field(e, FIELD_ALIASES["title"]))
        if tk:
            title_index.setdefault(tk, []).append(i)

    # 1) DOI 一致：强依据，直接归并。
    for doi, idxs in doi_index.items():
        if len(idxs) < 2:
            continue
        seed = idxs[0]
        for i in idxs[1:]:
            if uf.find(i) != uf.find(seed):
                uf.union(seed, i)
                records.append({
                    "action": "merge",
                    "basis": "doi",
                    "confidence": "high",
                    "source_ids": [entry_id(refs[x], x) for x in (seed, i)],
                    "note": "DOI 一致：%s" % doi,
                })

    # 2) dedup_key 一致（Agent 预先确认的等价键，如中英文题名对应）。
    for dk, idxs in key_index.items():
        if len(idxs) < 2:
            continue
        seed = idxs[0]
        for i in idxs[1:]:
            if uf.find(i) != uf.find(seed):
                uf.union(seed, i)
                records.append({
                    "action": "merge",
                    "basis": "dedup_key",
                    "confidence": "medium",
                    "source_ids": [entry_id(refs[x], x) for x in (seed, i)],
                    "note": "人工/Agent 提供的等价键一致：%s" % dk,
                })

    # 3) 规范化题名一致：以第一作者作防误合并护栏，年份/作者差异仅降置信并记录。
    for tk, idxs in title_index.items():
        if len(idxs) < 2:
            continue
        idxs_sorted = sorted(idxs, key=lambda i: (-completeness_score(refs[i]), i))
        seed = idxs_sorted[0]
        seed_year = extract_year(refs[seed])
        seed_author = first_author_key(get_field(refs[seed], FIELD_ALIASES["authors"]))
        for i in idxs_sorted[1:]:
            if uf.find(i) == uf.find(seed):
                continue
            i_year = extract_year(refs[i])
            i_author = first_author_key(get_field(refs[i], FIELD_ALIASES["authors"]))
            author_conflict = bool(seed_author and i_author and seed_author != i_author)
            year_conflict = bool(seed_year and i_year and seed_year != i_year)
            sid = [entry_id(refs[seed], seed), entry_id(refs[i], i)]

            if author_conflict:
                kept_separate.append({
                    "source_ids": sid,
                    "reason": "规范化题名一致但第一作者不同，疑似同名不同文献，未自动归并",
                    "normalized_title": tk,
                })
                uncertainties.append({
                    "type": "possible_distinct_work_same_title",
                    "source_ids": sid,
                    "detail": "题名一致但第一作者不同（%s vs %s），需人工确认是否同一文献。" % (seed_author, i_author),
                })
                continue

            uf.union(seed, i)
            if year_conflict:
                confidence = "uncertain"
                note = "题名一致，但年份不同（%s vs %s），可能是预印本/正式版或不同版本，需人工确认。" % (seed_year, i_year)
                uncertainties.append({
                    "type": "title_match_year_conflict",
                    "source_ids": sid,
                    "detail": note,
                })
            else:
                confidence = "medium"
                note = "规范化题名一致（%s）。" % tk
            records.append({
                "action": "merge",
                "basis": "title",
                "confidence": confidence,
                "source_ids": sid,
                "note": note,
            })

    # 按根节点整理分组。
    groups = {}
    for i in range(n):
        groups.setdefault(uf.find(i), []).append(i)
    return uf, groups, records, uncertainties, kept_separate


def build_merged_list(refs, groups):
    """以信息最全的条目为主条目，归并组内缺失字段，输出统一结构。"""
    change_records = []
    merged_refs = []
    root_order = []

    for root in sorted(groups.keys(), key=lambda r: min(groups[r])):
        idxs = sorted(groups[root])
        canonical_i = max(idxs, key=lambda i: (completeness_score(refs[i]), -i))
        canonical = clean_entry(refs[canonical_i])

        # 用组内其他条目补齐主条目缺失字段（只搬运已有值，不造值）。
        for f, aliases in FIELD_ALIASES.items():
            cv = get_field(canonical, aliases)
            if has_value(cv):
                continue
            for i in idxs:
                if i == canonical_i:
                    continue
                v = get_field(refs[i], aliases)
                if has_value(v):
                    canonical[f] = v
                    change_records.append({
                        "action": "field_fill",
                        "target_id": entry_id(refs[canonical_i], canonical_i),
                        "from_id": entry_id(refs[i], i),
                        "field": f,
                        "basis": "归并时以已有条目值补齐，未生成新值",
                    })
                    break

        # 记录并排冲突：主条目与其它条目同字段均非空但值不同。
        for f, aliases in FIELD_ALIASES.items():
            cv = field_compare(f, get_field(canonical, aliases))
            for i in idxs:
                if i == canonical_i:
                    continue
                v = field_compare(f, get_field(refs[i], aliases))
                if cv and v and cv != v:
                    change_records.append({
                        "action": "field_conflict",
                        "target_id": entry_id(refs[canonical_i], canonical_i),
                        "from_id": entry_id(refs[i], i),
                        "field": f,
                        "kept": get_field(canonical, aliases),
                        "discarded": get_field(refs[i], aliases),
                        "note": "同字段值不一致，保留主条目值，丢弃候选值，需人工复核",
                    })

        missing = [f for f in REQUIRED_CHECK_FIELDS if not has_value(get_field(canonical, FIELD_ALIASES[f]))]
        rendered, format_notes = render_gbt7714(canonical)

        new_number = len(root_order) + 1
        root_order.append(root)
        merged_refs.append({
            "new_number": new_number,
            "id": entry_id(refs[canonical_i], canonical_i),
            "merged_ids": [entry_id(refs[i], i) for i in idxs],
            "original_numbers": [i + 1 for i in idxs],
            "dedup_basis": None,
            "dedup_confidence": "high",
            "fields": canonical,
            "missing_fields": missing,
            "formatted_gbt7714": rendered,
            "format_notes": format_notes,
        })

    return merged_refs, change_records, root_order


def _assign_dedup_meta(merged_refs, refs, records):
    """为归并结果补全 dedup_basis / dedup_confidence。"""
    for mr in merged_refs:
        idxs = [n - 1 for n in mr["original_numbers"]]
        if len(idxs) == 1:
            mr["dedup_basis"] = None
            mr["dedup_confidence"] = "high"
            continue
        basis_set = []
        conf_set = []
        for rec in records:
            if rec["action"] != "merge":
                continue
            sids = set(rec["source_ids"])
            if sids & set(entry_id(refs[i], i) for i in idxs):
                basis_set.append(rec["basis"])
                conf_set.append(rec["confidence"])
        mr["dedup_basis"] = ",".join(sorted(set(basis_set))) if basis_set else "title"
        # 优先级：不确定 > 中等 > 高。
        if "uncertain" in conf_set:
            mr["dedup_confidence"] = "uncertain"
        elif "medium" in conf_set:
            mr["dedup_confidence"] = "medium"
        else:
            mr["dedup_confidence"] = "high"
    return merged_refs


# ---------------------------------------------------------------------------
# 正文引用解析与一致性检查
# ---------------------------------------------------------------------------
def extract_citations(text):
    citations = []
    in_code = False
    for lineno, line in enumerate(text.splitlines(), 1):
        stripped = line.strip()
        if stripped.startswith("```"):
            in_code = not in_code
            continue
        if in_code:
            continue
        clean = re.sub(r"`[^`]*`", " ", line)
        for m in CITE_RE.finditer(clean):
            if clean[m.end():m.end() + 1] == "(":
                continue  # Markdown 链接 [1](url)
            numbers = _expand_inner(m.group(1))
            if numbers:
                citations.append({
                    "raw": m.group(0),
                    "numbers": numbers,
                    "line": lineno,
                    "context": clean[max(0, m.start() - 30):m.end() + 30].strip(),
                })
    return citations


def _expand_inner(inner):
    inner = inner.replace("，", ",").replace("、", ",").replace("；", ",").replace(";", ",")
    numbers = []
    for tok in re.split(r"[,\s]+", inner):
        tok = tok.strip()
        if not tok:
            continue
        m = re.match(r"^(\d+)\s*[-–—]\s*(\d+)$", tok)
        if m:
            a, b = int(m.group(1)), int(m.group(2))
            lo, hi = (a, b) if a <= b else (b, a)
            numbers.extend(range(lo, hi + 1))
        elif tok.isdigit():
            numbers.append(int(tok))
    seen = set()
    out = []
    for x in numbers:
        if x not in seen:
            seen.add(x)
            out.append(x)
    return out


def check_consistency(refs, citations):
    cited = sorted({x for c in citations for x in c["numbers"]})
    cited_set = set(cited)
    n_refs = len(refs)
    max_cited = max(cited) if cited else 0

    gaps = [x for x in range(1, max_cited + 1) if x not in cited_set]
    out_of_range = [x for x in cited if x < 1 or x > n_refs]
    uncited = [x for x in range(1, n_refs + 1) if x not in cited_set]
    malformed = [c for c in citations if not c["numbers"]]

    continuous = len(gaps) == 0
    one_to_one = continuous and len(out_of_range) == 0 and len(uncited) == 0

    return {
        "cited_numbers": cited,
        "total_citation_mentions": sum(len(c["numbers"]) for c in citations),
        "citation_group_count": len(citations),
        "max_cited": max_cited,
        "refs_total": n_refs,
        "continuous": continuous,
        "one_to_one": one_to_one,
        "gaps": gaps,
        "out_of_range": out_of_range,
        "uncited_entries": uncited,
        "malformed_groups": [c for c in citations if not c["numbers"]],
    }, cited, uncited, out_of_range, gaps


# ---------------------------------------------------------------------------
# 主流程
# ---------------------------------------------------------------------------
def run(args):
    case = {}
    case_path = None
    case_dir = None
    if args.case:
        case_path = _resolve_path(args.case, os.getcwd())
        if case_path:
            case_dir = os.path.dirname(case_path)
            try:
                case = _read_json_file(case_path)
                if not isinstance(case, dict):
                    case = {}
            except (OSError, ValueError, TypeError) as e:
                print("[warn] case.json 读取失败，忽略: %s" % e, file=sys.stderr)
                case = {}

    refs, manuscript, refs_origin, manuscript_origin, load_errors = locate_and_load(
        case, case_dir, args
    )

    # 工作目录与输出目录。
    workdir = os.path.abspath(args.workdir or os.getcwd())
    outdir = os.path.abspath(args.outdir or workdir)
    os.makedirs(outdir, exist_ok=True)

    case_id = ""
    output_contract = {}
    if isinstance(case, dict):
        case_id = _as_text(case.get("case_id") or case.get("id") or "").strip()
        oc = case.get("output_contract")
        if isinstance(oc, dict):
            output_contract = oc
    if not case_id:
        case_id = (args.case_id or "").strip() or "unknown"

    sources = [
        {"type": "case", "path": case_path},
        {"type": "references", "origin": refs_origin, "count": len(refs) if isinstance(refs, list) else None},
        {"type": "manuscript", "origin": manuscript_origin,
         "characters": len(manuscript) if isinstance(manuscript, str) else None},
    ]

    uncertainty = []
    change_records = []

    # 致命错误：缺输入或 refs 不是列表。
    if load_errors or refs is None or manuscript is None:
        status = "error"
        result = dict(output_contract)
        result.update({
            "case_id": case_id,
            "status": status,
            "sources": sources,
            "uncertainty": [
                {"type": "input_error", "detail": "; ".join(load_errors)}
            ] if load_errors else [
                {"type": "input_error", "detail": "未定位到 refs.json 或 manuscript.md"}
            ],
            "change_records": [],
            "summary": {"message": "输入缺失或损坏，未执行检查。"},
            "outputs": {
                "references_merged": None,
                "consistency_report": None,
                "result": None,
            },
        })
        out_path = os.path.join(outdir, "result.json")
        with open(out_path, "w", encoding="utf-8") as fh:
            json.dump(result, fh, ensure_ascii=False, indent=2)
        return status, outdir

    # refs 必须是数组。
    refs = _coerce_refs_list(refs)
    if not isinstance(refs, list):
        status = "error"
        result = dict(output_contract)
        result.update({
            "case_id": case_id,
            "status": status,
            "sources": sources,
            "uncertainty": [{"type": "input_error", "detail": "refs.json 不是条目数组"}],
            "change_records": [],
            "summary": {"message": "refs.json 不是条目数组。"},
        })
        with open(os.path.join(outdir, "result.json"), "w", encoding="utf-8") as fh:
            json.dump(result, fh, ensure_ascii=False, indent=2)
        return status, outdir

    refs = [e if isinstance(e, dict) else {} for e in refs]

    # 1) 去重归并。
    uf, groups, dedup_records, dedup_uncertainty, kept_separate = deduplicate(refs)
    merged_refs, merge_change_records, root_order = build_merged_list(refs, groups)
    merged_refs = _assign_dedup_meta(merged_refs, refs, dedup_records)
    change_records.extend(dedup_records)
    change_records.extend(merge_change_records)
    uncertainty.extend(dedup_uncertainty)
    for ks in kept_separate:
        uncertainty.append({
            "type": "kept_separate",
            "source_ids": ks["source_ids"],
            "detail": ks["reason"],
        })

    # 2) 正文引用与编号检查。
    citations = extract_citations(manuscript)
    consistency, cited, uncited, out_of_range, gaps = check_consistency(refs, citations)

    if out_of_range:
        uncertainty.append({
            "type": "citation_out_of_range",
            "detail": "正文引用了超出文末列表范围的编号：%s" % sorted(set(out_of_range)),
            "numbers": sorted(set(out_of_range)),
        })
    if not citations:
        uncertainty.append({
            "type": "no_citations_found",
            "detail": "正文中未检测到 [n] 编号引用，无法进行编号一致性检查。",
        })
    if gaps:
        uncertainty.append({
            "type": "citation_number_gap",
            "detail": "正文引用编号不连续，缺失编号：%s" % gaps,
            "numbers": gaps,
        })
    if uncited:
        uncertainty.append({
            "type": "uncited_list_entries",
            "detail": "文末列表有条目未被正文引用（顺序编码制下通常应删除或补引）：%s" % uncited,
            "numbers": uncited,
        })
    for c in consistency["malformed_groups"]:
        uncertainty.append({
            "type": "malformed_citation",
            "detail": "无法解析的引用标记：%s（第 %d 行）" % (c["raw"], c["line"]),
        })

    # 3) 编号重排建议：原始编号 -> 归并后编号。
    root_to_new = {r: idx + 1 for idx, r in enumerate(root_order)}
    renumber = {}
    for i in range(len(refs)):
        renumber[str(i + 1)] = root_to_new[uf.find(i)]
    change_records.append({
        "action": "renumber",
        "mapping": renumber,
        "note": "去重归并后的编号重排建议（原始编号 -> 新编号），仅建议，需与正文标记同步替换",
    })

    # 4) 输出 references.merged.json。
    merged_payload = {
        "schema": "merged-reference-list",
        "generator": "refs_check.py v%s" % VERSION,
        "original_total": len(refs),
        "total": len(merged_refs),
        "merge_groups_count": len(groups),
        "merge_records": dedup_records,
        "kept_separate": kept_separate,
        "references": merged_refs,
    }
    merged_path = os.path.join(outdir, "references.merged.json")
    with open(merged_path, "w", encoding="utf-8") as fh:
        json.dump(merged_payload, fh, ensure_ascii=False, indent=2)

    # 5) 输出 consistency_report.json。
    consistency_payload = {
        "schema": "citation-consistency-report",
        "generator": "refs_check.py v%s" % VERSION,
        "manuscript_origin": manuscript_origin,
        "refs_origin": refs_origin,
        "citations": citations,
        "numbering": consistency,
        "renumbering_suggestion": renumber,
        "missing_fields_by_entry": [
            {
                "new_number": mr["new_number"],
                "id": mr["id"],
                "missing_fields": mr["missing_fields"],
                "format_notes": mr["format_notes"],
            }
            for mr in merged_refs
        ],
    }
    report_path = os.path.join(outdir, "consistency_report.json")
    with open(report_path, "w", encoding="utf-8") as fh:
        json.dump(consistency_payload, fh, ensure_ascii=False, indent=2)

    # 6) 输出 result.json（合并 output_contract 全部字段）。
    status = "ok"
    if uncertainty:
        status = "partial"
    result = dict(output_contract)
    result.update({
        "case_id": case_id,
        "status": status,
        "sources": sources,
        "uncertainty": uncertainty,
        "change_records": change_records,
        "summary": {
            "refs_total": len(refs),
            "merged_total": len(merged_refs),
            "citation_group_count": len(citations),
            "cited_unique": len(cited),
            "continuous": consistency["continuous"],
            "one_to_one": consistency["one_to_one"],
            "gaps": gaps,
            "out_of_range": sorted(set(out_of_range)),
            "uncited_entries": uncited,
        },
        "outputs": {
            "references_merged": "references.merged.json",
            "consistency_report": "consistency_report.json",
            "result": "result.json",
        },
    })
    result_path = os.path.join(outdir, "result.json")
    with open(result_path, "w", encoding="utf-8") as fh:
        json.dump(result, fh, ensure_ascii=False, indent=2)

    print("[ok] 完成。状态=%s，原文献 %d 条 -> 归并后 %d 条；引用标记 %d 处，唯一引用编号 %d 个。"
          % (status, len(refs), len(merged_refs), len(citations), len(cited)))
    if consistency["continuous"]:
        print("[ok] 正文引用编号连续。")
    else:
        print("[warn] 正文引用编号存在缺口：%s" % (gaps or "无"))
    if out_of_range:
        print("[warn] 存在超出列表范围的引用：%s" % sorted(set(out_of_range)))
    if uncited:
        print("[info] 未被正文引用的列表条目：%s" % uncited)
    print("[info] 输出目录：%s" % outdir)
    return status, outdir


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="参考文献去重 + 正文—文末列表一致性 + GB/T 7714 字段检查（纯标准库，不联网）"
    )
    parser.add_argument("--refs", help="refs.json 路径（条目数组）")
    parser.add_argument("--manuscript", help="manuscript.md 路径（正文 [n] 编号引用）")
    parser.add_argument("--case", help="case.json 路径（可选，用于 case_id 与 output_contract）")
    parser.add_argument("--case-id", dest="case_id", help="显式指定 case_id（缺省时从 case.json 读取）")
    parser.add_argument("--workdir", help="工作目录（默认当前目录或 /app/work）")
    parser.add_argument("--outdir", help="输出目录（默认工作目录或 /app/output）")
    args = parser.parse_args(argv)

    if not args.workdir and os.path.isdir("/app/work"):
        args.workdir = "/app/work"
    if not args.outdir and os.path.isdir("/app/output"):
        args.outdir = "/app/output"

    status, outdir = run(args)
    return 0 if status in ("ok", "partial") else 2


if __name__ == "__main__":
    sys.exit(main())
