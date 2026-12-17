#!/usr/bin/env python3
"""Skill 运行结束时的产物自检。只依赖标准库，可随 Skill 包一起提交。

用法：
  python selfcheck.py --case /input/case.json --output /app/output
                      [--family auto|data|ppt|figure] [--template DECK.pptx] [--expect-labels labels.csv]
退出码 0 表示没有 FAIL；1 表示存在 FAIL。报告写入 <output>/selfcheck.json。
FAIL 对应题面硬性要求；WARN 表示需要人工确认或写进不确定性说明。
"""
import argparse
import csv
import json
import os
import re
import sys
import zipfile
import xml.etree.ElementTree as ET
import zlib

FAIL, WARN = "FAIL", "WARN"
PREVIEW_EXT = (".pdf", ".png")
EDITABLE_PREVIEW = {".pptx": "pdf 或逐页 png", ".docx": "pdf 或 png", ".svg": "png"}
SOURCE_KEY = re.compile(r"source|evidence|ref|citation|origin|来源|依据|定位", re.I)
PLACEHOLDER = re.compile(r"\b(?:TODO|TBD|FIXME|lorem ipsum)\b|待补充|待填写|\{\{[^}]+\}\}|<placeholder>", re.I)
SENTINELS = {"-999", "-9999", "-99999", "na", "n/a", "nan", "null", "none", "缺失", "待补"}
ROW_KEYS = re.compile(r"^(n_?rows?|row_?count|num_?rows?|records?|samples?|行数|记录数|样本数|样本量)$", re.I)
CLEAN_NAME = re.compile(r"clean|清洗|tidy|processed", re.I)
REPORT_NAME = re.compile(r"quality|dq|report|质量", re.I)


class Result:
    def __init__(self):
        self.items = []

    def add(self, level, code, msg):
        self.items.append({"level": level, "code": code, "message": msg})

    def fail(self, code, msg):
        self.add(FAIL, code, msg)

    def warn(self, code, msg):
        self.add(WARN, code, msg)


def walk(root):
    out = []
    for dp, dns, fns in os.walk(root):
        dns[:] = [d for d in dns if d not in {"__pycache__", ".git", "input"}]
        for fn in fns:
            p = os.path.join(dp, fn)
            out.append(os.path.relpath(p, root).replace("\\", "/"))
    return sorted(out)


def load_json(path):
    with open(path, "rb") as f:
        return json.loads(f.read().decode("utf-8-sig"))


def is_empty(v):
    return v is None or v == "" or v == [] or v == {}


def contract_fields(case):
    """从 case.json 取出必填输出字段，兼容字段列表和“字段名: 说明”两种写法。"""
    names = []

    def take(f):
        if isinstance(f, str):
            names.append(f)
        elif isinstance(f, dict):
            n = f.get("name") or f.get("key") or f.get("field")
            req = f.get("required", True)
            if n and req not in (False, "false", "no", "optional"):
                names.append(n)

    oc = case.get("output_contract")
    if isinstance(oc, dict):
        if isinstance(oc.get("fields"), list):
            for f in oc["fields"]:
                take(f)
        else:
            for k, v in oc.items():
                if isinstance(v, dict) and v.get("required") in (False, "false", "no", "optional"):
                    continue
                names.append(k)
    elif isinstance(oc, list):
        for f in oc:
            take(f)
    if not names:
        for k in ("output_fields", "required_outputs", "required_fields"):
            if isinstance(case.get(k), list):
                for f in case[k]:
                    take(f)
    seen, out = set(), []
    for n in names:
        if n not in seen:
            seen.add(n)
            out.append(n)
    return out


def get_field(obj, name):
    if not isinstance(obj, dict):
        return None
    if name in obj:
        return obj[name]
    low = {k.lower(): k for k in obj}
    if name.lower() in low:
        return obj[low[name.lower()]]
    cur = obj
    for part in name.split("."):
        if isinstance(cur, dict) and part in cur:
            cur = cur[part]
        else:
            return None
    return cur


def leaves(obj, prefix=""):
    if isinstance(obj, dict):
        for k, v in obj.items():
            yield from leaves(v, f"{prefix}.{k}" if prefix else str(k))
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            yield from leaves(v, f"{prefix}[{i}]")
    else:
        yield prefix, obj


def png_size(path):
    with open(path, "rb") as f:
        head = f.read(24)
    if head[:8] != b"\x89PNG\r\n\x1a\n" or head[12:16] != b"IHDR":
        return None
    return int.from_bytes(head[16:20], "big"), int.from_bytes(head[20:24], "big")


def pdf_pages(path):
    with open(path, "rb") as f:
        data = f.read()
    if not data.startswith(b"%PDF"):
        return None
    return len(re.findall(rb"/Type\s*/Page(?![s/\w])", data))


def slide_limits(case):
    lo = hi = None

    def rec(o):
        nonlocal lo, hi
        if isinstance(o, dict):
            for k, v in o.items():
                kl = str(k).lower()
                ok = isinstance(v, int) and not isinstance(v, bool) and re.search(r"slide|page|页", kl)
                if ok and not re.search(r"ratio|width|height|size|dpi|percent|_id", kl):
                    if re.search(r"max|limit|upper|no_more", kl):
                        hi = v if hi is None else min(hi, v)
                    elif re.search(r"min", kl):
                        lo = v if lo is None else max(lo, v)
                    elif re.search(r"count|num|total|target|exact|fixed", kl) and lo is None and hi is None:
                        lo = hi = v
                elif isinstance(v, dict) and re.search(r"slide|page|页", kl) and not re.search(r"ratio|width|height|size", kl):
                    for kk, vv in v.items():
                        if isinstance(vv, int):
                            if re.search(r"max|limit|upper", str(kk).lower()):
                                hi = vv
                            elif re.search(r"min", str(kk).lower()):
                                lo = vv
                rec(v)
        elif isinstance(o, list):
            for x in o:
                rec(x)

    rec(case)
    return lo, hi


def pptx_info(path):
    with zipfile.ZipFile(path) as z:
        names = z.namelist()
        slides = sorted((n for n in names if re.fullmatch(r"ppt/slides/slide\d+\.xml", n)),
                        key=lambda s: int(re.findall(r"\d+", s)[-1]))
        notes = [n for n in names if re.fullmatch(r"ppt/notesSlides/notesSlide\d+\.xml", n)]
        pres = z.read("ppt/presentation.xml") if "ppt/presentation.xml" in names else b""
        m = re.search(rb'<p:sldSz[^>]*cx="(\d+)"[^>]*cy="(\d+)"', pres)
        size = (int(m.group(1)), int(m.group(2))) if m else None
        per = []
        for s in slides:
            xml = z.read(s).decode("utf-8", "replace")
            text = "".join(re.findall(r"<a:t>([^<]*)</a:t>", xml))
            per.append({"chars": len(text), "pics": xml.count("<p:pic"), "layout": "sldLayout" in xml})
        fonts = set(re.findall(r'typeface="([^"]+)"', b" ".join(z.read(s) for s in slides).decode("utf-8", "replace")))
        fonts -= {"", "+mn-lt", "+mj-lt", "+mn-ea", "+mj-ea"}
        return {"slides": len(slides), "notes": len(notes), "size": size, "per": per, "fonts": sorted(fonts)}


def svg_info(path):
    raw = open(path, "rb").read().decode("utf-8", "replace")
    root = ET.fromstring(raw)
    text = " ".join(t.strip() for t in root.itertext() if t.strip())
    fonts = set(re.findall(r"font-family\s*[:=]\s*\"?([^\";>]+)", raw))
    sizes = set(re.findall(r"font-size\s*[:=]\s*\"?([\d.]+)", raw))
    colors = set(c.lower() for c in re.findall(r"#[0-9a-fA-F]{6}\b", raw))
    return {"text": re.sub(r"\s+", "", text), "fonts": fonts, "sizes": sizes, "colors": colors,
            "width": root.get("width"), "height": root.get("height")}


def has_preview(files, rel):
    stem = os.path.splitext(rel)[0]
    base = os.path.basename(stem)
    dirs = {os.path.dirname(stem), ""}
    for f in files:
        if os.path.splitext(f)[1].lower() in PREVIEW_EXT:
            fstem, fbase = os.path.splitext(f)[0], os.path.basename(os.path.splitext(f)[0])
            if f in (stem + ".pdf", stem + ".png") or (
                    fbase == base and os.path.dirname(fstem) in dirs | {"preview", "previews", "render", "rendered", "导出预览"}):
                return f
    return None


def slide_numbers(obj):
    nums = set()

    def rec(o):
        if isinstance(o, dict):
            hit = False
            for k, v in o.items():
                if isinstance(v, (int, str)) and re.search(r"slide|page|页", str(k), re.I):
                    m = re.search(r"\d+", str(v))
                    if m:
                        nums.add(int(m.group()))
                        hit = True
                for m in re.finditer(r"(?:slide|page|页)[_\- ]*(\d+)", str(k), re.I):
                    nums.add(int(m.group(1)))
                    hit = True
            if not hit:
                for k, v in o.items():
                    if re.fullmatch(r"\d+", str(k)) and isinstance(v, (dict, list)):
                        nums.add(int(k))
            for v in o.values():
                rec(v)
        elif isinstance(o, list):
            for x in o:
                rec(x)

    rec(obj)
    return nums


def entry_has_source(v):
    if isinstance(v, dict):
        return any(SOURCE_KEY.search(str(k)) and not is_empty(x) for k, x in v.items())
    return not is_empty(v)


def read_csv(path):
    with open(path, "rb") as f:
        text = f.read().decode("utf-8-sig")
    delim = "\t" if path.lower().endswith(".tsv") else ","
    rows = list(csv.reader(text.splitlines(), delimiter=delim))
    return rows


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--case", required=True)
    ap.add_argument("--output", required=True)
    ap.add_argument("--family", default="auto")
    ap.add_argument("--template", help="案例给定的 pptx 模板，用于核对页面尺寸")
    ap.add_argument("--expect-labels", help="应出现在图稿中的文字清单（CSV，任一列）")
    a = ap.parse_args()
    r = Result()
    out = os.path.abspath(a.output)
    case = load_json(a.case)
    files = walk(out) if os.path.isdir(out) else []
    if not os.path.isdir(out):
        r.fail("NO_OUTPUT_DIR", out)
        files = []
    exts = {os.path.splitext(f)[1].lower() for f in files}

    # ---------- 家族识别 ----------
    family = a.family
    if family == "auto":
        blob = json.dumps(case, ensure_ascii=False).lower()
        if ".pptx" in exts or "ppt" in blob or "演示" in blob or "幻灯" in blob:
            family = "ppt"
        elif ".svg" in exts or "图稿" in blob or "figure" in blob:
            family = "figure"
        else:
            family = "data"

    # ---------- result.json 与 output_contract ----------
    rp = os.path.join(out, "result.json")
    res = None
    if not os.path.isfile(rp):
        r.fail("NO_RESULT_JSON", "缺少 /app/output/result.json")
    else:
        try:
            res = load_json(rp)
        except Exception as e:
            r.fail("RESULT_UNPARSEABLE", str(e)[:100])
    if isinstance(res, dict):
        cid = case.get("case_id") or case.get("id")
        got = get_field(res, "case_id")
        if is_empty(got):
            r.fail("NO_CASE_ID", "result.json 缺少 case_id")
        elif cid is not None and str(got) != str(cid):
            r.fail("CASE_ID_MISMATCH", f"result.json 的 case_id={got!r}，案例为 {cid!r}")
        for name in contract_fields(case):
            v = get_field(res, name)
            if v is None:
                r.fail("CONTRACT_FIELD_MISSING", f"output_contract 字段缺失：{name}")
            elif is_empty(v):
                r.fail("CONTRACT_FIELD_EMPTY", f"output_contract 字段为空：{name}")
        flat = dict(leaves(res))
        lowered = {k.lower(): v for k, v in flat.items()}
        status = next((v for k, v in lowered.items() if k.endswith("status")), None)
        if status is None:
            r.warn("NO_STATUS", "结果未写明运行状态")
        elif str(status).lower() in {"failed", "fail", "error", "运行失败"}:
            r.fail("STATUS_FAILED", f"运行状态为 {status}，不应作为成功交付")
        all_keys = []

        def collect(o):
            if isinstance(o, dict):
                for k, v in o.items():
                    all_keys.append(str(k))
                    collect(v)
            elif isinstance(o, list):
                for x in o:
                    collect(x)

        collect(res)
        for label, pat in (("来源/证据", r"source|evidence|citation|origin|来源|依据"),
                           ("不确定性", r"uncertain|limitation|限制|不确定"),
                           ("修改记录", r"change|revision|history|changelog|修改记录|变更")):
            if not any(re.search(pat, k, re.I) for k in all_keys):
                r.warn("MISSING_HONESTY_FIELD", f"结果未包含{label}")
        # 结果中引用的文件必须真实存在（来源类字段可以指向输入材料）
        for k, v in flat.items():
            if isinstance(v, str) and len(v) < 300 and "\n" not in v and re.fullmatch(
                    r"[\w\-./\s\u4e00-\u9fff]+\.(?:csv|tsv|xlsx|json|md|txt|png|jpe?g|pdf|svg|pptx|docx|py|r|sql|ya?ml|log|html|ipynb)", v, re.I):
                if re.search(r"source|evidence|citation|origin|来源|依据|change|record|log|note|comment|说明|记录", k.rsplit(".", 1)[-1].split("[")[0], re.I):
                    continue
                rel = re.sub(r"^(\./|/app/output/)", "", v.strip())
                if not os.path.exists(os.path.join(out, rel)):
                    r.fail("REFERENCED_FILE_MISSING", f"{k} 指向不存在的文件 {v}")
            if isinstance(v, str) and PLACEHOLDER.search(v):
                r.fail("PLACEHOLDER_IN_RESULT", f"{k} 仍含占位内容")
        for f in files:
            if os.path.splitext(f)[1].lower() in {".json", ".md", ".txt", ".csv", ".yaml", ".yml"} and f != "selfcheck.json":
                try:
                    text = open(os.path.join(out, f), "rb").read().decode("utf-8", "replace")
                except OSError:
                    continue
                m = PLACEHOLDER.search(text)
                if m:
                    r.warn("PLACEHOLDER_IN_FILE", f"{f} 含“{m.group(0)}”")

    # ---------- 可编辑产物必须有真实渲染预览 ----------
    for f in files:
        ext = os.path.splitext(f)[1].lower()
        if ext in EDITABLE_PREVIEW and not re.search(r"template|master|模板", f, re.I):
            if os.path.getsize(os.path.join(out, f)) == 0:
                r.fail("EMPTY_ARTIFACT", f)
            elif not has_preview(files, f):
                r.fail("NO_PREVIEW", f"{f} 没有对应的 {EDITABLE_PREVIEW[ext]} 预览")
    for f in files:
        if os.path.splitext(f)[1].lower() in {".png", ".pdf"} and os.path.getsize(os.path.join(out, f)) == 0:
            r.fail("EMPTY_PREVIEW", f)

    # ---------- data ----------
    if family == "data":
        tables = [f for f in files if os.path.splitext(f)[1].lower() in {".csv", ".tsv"}]
        if not tables and not exts & {".xlsx", ".parquet", ".sqlite", ".db"}:
            r.fail("NO_DATA_TABLE", "没有清洗结果表")
        if not any(os.path.splitext(f)[1].lower() in {".py", ".r", ".sql", ".ipynb"} for f in files):
            r.warn("NO_CODE", "没有保留代码，他人无法复算")
        if not any(re.search(r"rule|config|规则|dict", f, re.I) for f in files):
            r.warn("NO_RULES", "没有规则表或字段级处理配置")
        if not any(re.search(r"\.log$|log", f, re.I) for f in files):
            r.warn("NO_LOG", "没有运行日志")
        cleaned = [f for f in tables if CLEAN_NAME.search(f)] or sorted(tables, key=lambda f: -os.path.getsize(os.path.join(out, f)))[:1]
        nrow = None
        for f in cleaned[:1]:
            try:
                rows = read_csv(os.path.join(out, f))
            except Exception as e:
                r.fail("TABLE_UNREADABLE", f"{f}: {e}")
                continue
            nrow = max(len(rows) - 1, 0) if rows else 0
            if not rows or len(rows[0]) != len(set(rows[0])):
                r.fail("BAD_HEADER", f"{f} 表头为空或列名重复")
            width = len(rows[0]) if rows else 0
            leaks = 0
            for row in rows[1:]:
                if any(c.strip().lower() in SENTINELS or c.strip() == "" for c in row):
                    leaks += 1
            if leaks:
                r.warn("SENTINEL_OR_BLANK_CELLS", f"{f} 有 {leaks} 行含空白或哨兵值（-999/NA 等），需确认已在异常说明中逐项解释")
            if any(len(row) != width for row in rows[1:]):
                r.fail("RAGGED_ROWS", f"{f} 存在列数不一致的行")
        reports = [f for f in files if REPORT_NAME.search(f) and "selfcheck" not in f
                   and os.path.splitext(f)[1].lower() in {".json", ".md", ".txt"}]
        if not reports:
            r.warn("NO_QUALITY_REPORT", "没有数据质量报告")
        for f in reports:
            text = open(os.path.join(out, f), "rb").read().decode("utf-8", "replace")
            found = []
            if f.lower().endswith(".json"):
                try:
                    for k, v in leaves(json.loads(text)):
                        if ROW_KEYS.search(k.split(".")[-1].split("[")[0]) and isinstance(v, int):
                            found.append(v)
                except Exception:
                    pass
            found += [int(x) for x in re.findall(r"(?:行数|记录数|样本数|样本量|rows?)\D{0,12}(\d+)", text, re.I)]
            if not found:
                r.warn("REPORT_NO_ROWCOUNT", f"{f} 未给出结果行数")
            elif nrow is not None:
                for v in found:
                    if v != nrow and abs(v - nrow) > 0:
                        r.fail("REPORT_ROW_MISMATCH", f"{f} 报告行数 {v} 与结果表 {nrow} 不一致")
        if not any(re.search(r"anomal|issue|exception|异常|问题", f, re.I) or
                   (isinstance(res, dict) and get_field(res, "anomal")) for f in files):
            r.warn("NO_ANOMALY_NOTE", "未见异常说明文件或字段")

    # ---------- ppt ----------
    if family == "ppt":
        decks = [f for f in files if f.lower().endswith(".pptx") and not re.search(r"template|master|模板", f, re.I)
                 and not f.startswith(("input/", "/input/"))]
        for f in files:
            if f.lower().endswith(".pptx") and f not in decks:
                files.remove(f)  # a copied template is an input, not a deliverable
        if not decks:
            r.fail("NO_PPTX", "没有可编辑的 .pptx")
        for f in decks:
            try:
                info = pptx_info(os.path.join(out, f))
            except Exception as e:
                r.fail("PPTX_UNREADABLE", f"{f}: {e}")
                continue
            n = info["slides"]
            if n == 0:
                r.fail("PPTX_NO_SLIDES", f)
            lo, hi = slide_limits(case)
            if lo is not None and n < lo:
                r.fail("SLIDE_COUNT", f"{f} 共 {n} 页，少于案例要求的 {lo}")
            if hi is not None and n > hi:
                r.fail("SLIDE_COUNT", f"{f} 共 {n} 页，超过案例要求的 {hi}")
            if lo is None and hi is None:
                r.warn("SLIDE_LIMIT_UNKNOWN", "未能从 case.json 识别页数要求，请按题面人工核对")
            prev = has_preview(files, f)
            if prev and prev.lower().endswith(".pdf"):
                pages = pdf_pages(os.path.join(out, prev))
                if pages and pages != n:
                    r.fail("PREVIEW_PAGE_MISMATCH", f"{prev} 有 {pages} 页，演示文件有 {n} 页")
            empty = [i + 1 for i, s in enumerate(info["per"]) if s["chars"] < 2 and s["pics"] == 0]
            if empty:
                r.warn("EMPTY_SLIDES", f"空白页：{empty}")
            dense = [i + 1 for i, s in enumerate(info["per"]) if s["chars"] > 600]
            if dense:
                r.warn("DENSE_SLIDES", f"单页文字超过 600 字符，可能拥挤：{dense}")
            if n and info["notes"] < n / 2:
                r.warn("FEW_SPEAKER_NOTES", f"仅 {info['notes']}/{n} 页有讲稿或备注")
            if len(info["fonts"]) > 4:
                r.warn("FONT_VARIETY", f"使用了 {len(info['fonts'])} 种字体：{info['fonts']}")
            if a.template and os.path.isfile(a.template):
                t = pptx_info(a.template)
                if t["size"] and info["size"] and t["size"] != info["size"]:
                    r.fail("SLIDE_SIZE_MISMATCH", f"页面尺寸 {info['size']} 与模板 {t['size']} 不一致")
        maps = [f for f in files if re.search(r"evidence|mapping|来源|证据|映射", f, re.I)
                and os.path.splitext(f)[1].lower() in {".json", ".csv", ".md"}]
        if not maps:
            r.fail("NO_EVIDENCE_MAPPING", "没有页级证据映射")
        for f in maps:
            obj = None
            try:
                obj = load_json(os.path.join(out, f)) if f.lower().endswith(".json") else None
            except Exception:
                pass
            if obj is None:
                continue
            nums = slide_numbers(obj)
            if not nums:
                r.warn("MAPPING_UNPARSED", f"无法从 {f} 识别页码")
                continue
            n = pptx_info(os.path.join(out, decks[0]))["slides"] if decks else max(nums)
            missing = [i for i in range(1, n + 1) if i not in nums]
            if missing:
                r.fail("MAPPING_COVERAGE", f"{f} 未覆盖第 {missing} 页")
            entries = obj if isinstance(obj, list) else next((v for v in obj.values() if isinstance(v, list)), list(obj.values()))
            nosrc = [i + 1 for i, e in enumerate(entries) if not entry_has_source(e)]
            if nosrc:
                r.fail("MAPPING_NO_SOURCE", f"{f} 有 {len(nosrc)} 页未写来源（如第 {nosrc[:3]} 页）")

    # ---------- figure ----------
    if family == "figure":
        svgs = [f for f in files if f.lower().endswith(".svg")]
        if not svgs:
            r.fail("NO_SVG", "没有可编辑的 SVG 图稿")
        infos = {}
        for f in svgs:
            try:
                infos[f] = svg_info(os.path.join(out, f))
            except ET.ParseError as e:
                r.fail("SVG_UNPARSEABLE", f"{f}: {e}")
            prev = has_preview(files, f)
            if prev and prev.lower().endswith(".png"):
                size = png_size(os.path.join(out, prev))
                w = re.sub(r"[a-z%\s]", "", infos.get(f, {}).get("width") or "")
                h = re.sub(r"[a-z%\s]", "", infos.get(f, {}).get("height") or "")
                if size and w.isdigit() and h.isdigit() and (abs(int(w) - size[0]) > 2 or abs(int(h) - size[1]) > 2):
                    r.warn("PREVIEW_SIZE", f"{prev} 为 {size[0]}x{size[1]}，SVG 标称 {w}x{h}")
        if infos:
            fonts = set().union(*(i["fonts"] for i in infos.values()))
            sizes = set().union(*(i["sizes"] for i in infos.values()))
            colors = set().union(*(i["colors"] for i in infos.values()))
            if len(fonts) > 2:
                r.warn("FONT_INCONSISTENT", f"系列图字体不统一：{sorted(fonts)}")
            if len(sizes) > 6:
                r.warn("FONTSIZE_VARIETY", f"系列图字号过多：{sorted(sizes)}")
            if len(colors) > 12:
                r.warn("PALETTE_VARIETY", f"系列图颜色过多：{len(colors)} 种")
        blob = json.dumps(case, ensure_ascii=False)
        if re.search(r"风格|style|系列|统一", blob):
            if not any(re.search(r"style|theme|风格|样式", f, re.I) and f.lower().endswith((".json", ".yaml", ".yml")) for f in files):
                r.fail("NO_STYLE_CONFIG", "没有可复用的样式配置")
            if not any(re.search(r"mapping|asset|对应|素材", f, re.I) for f in files):
                r.fail("NO_ASSET_MAPPING", "没有素材对应关系文件")
        if re.search(r"文字|标签|label|text|双语|bilingual", blob, re.I):
            if not any(re.search(r"label|text|check|核对|标签", f, re.I) for f in files):
                r.fail("NO_LABEL_CHECK", "没有标签核对结果")
            if a.expect_labels and os.path.isfile(a.expect_labels):
                expect = {c.strip() for row in read_csv(a.expect_labels)[1:] for c in row if c.strip()}
                joined = "".join(i["text"] for i in infos.values())
                miss = sorted(s for s in expect if re.sub(r"\s+", "", s) not in joined)
                if miss:
                    r.fail("LABEL_MISSING", f"应出现的文字未在图稿中找到：{miss[:8]}")
            if re.search(r"双语|bilingual|中英", blob):
                for f, i in infos.items():
                    cjk = re.search(r"[\u4e00-\u9fff]", i["text"])
                    lat = re.search(r"[A-Za-z]{3,}", i["text"])
                    if not (cjk and lat):
                        r.warn("BILINGUAL_INCOMPLETE", f"{f} 未同时包含中英文文字")

    fails = [x for x in r.items if x["level"] == FAIL]
    report = {"family": family, "case_id": case.get("case_id") or case.get("id"),
              "summary": {"FAIL": len(fails), "WARN": len(r.items) - len(fails)}, "checks": r.items}
    if os.path.isdir(out):
        with open(os.path.join(out, "selfcheck.json"), "w", encoding="utf-8") as f:
            json.dump(report, f, ensure_ascii=False, indent=1)
    for x in r.items:
        print(f"{x['level']} {x['code']:<26} {x['message']}")
    print(f"family={family}  FAIL {len(fails)}  WARN {len(r.items) - len(fails)}")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
