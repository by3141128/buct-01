#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""kg_validate.py — 文献知识图谱自检脚本（纯 Python3 标准库，无第三方依赖）。

读取 graph.json 与 queries.json，按固定受控词表与证据绑定规则逐条校验，
生成 validation.json（逐条检查）与 result.json（含 case_id/status/sources/
uncertainty/change_records 以及 output_contract 全部字段）。

用法：
    python kg_validate.py --graph graph.json --queries queries.json --case-id CASE \
        [--manifest corpus-manifest.json] [--material material.json] [--out .]

脚本只做校验与汇总，不修改 graph.json / queries.json，也不臆造科研内容。
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

# 与 SKILL.md 保持一致：6 类实体、10 个受控关系、3 档证据强度。
ENTITY_TYPES = {"研究者", "材料", "方法", "任务", "指标", "结论"}
RELATIONS = {"使用", "比较", "优于", "支持", "矛盾", "属于", "验证", "提出", "报告", "测量"}
EVIDENCE_STRENGTHS = {"direct", "inferred", "uncertain"}
QUERY_STATUSES = {"answered", "partial", "unanswered"}


def load_json(path: Path) -> Any:
    """读取 JSON 文件；不存在或非法时抛出可读错误。"""
    try:
        with path.open("r", encoding="utf-8") as fh:
            return json.load(fh)
    except FileNotFoundError:
        raise RuntimeError("找不到文件: %s" % path)
    except json.JSONDecodeError as exc:
        raise RuntimeError("JSON 解析失败 %s: %s" % (path, exc))


def is_nonempty_str(value: Any) -> bool:
    return isinstance(value, str) and bool(value.strip())


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def make_check(check_id: str, name: str, status: str, message: str,
               ok: int = 0, bad: int = 0,
               examples: Optional[List[str]] = None) -> Dict[str, Any]:
    """构造一条检查记录。status 取值：pass / warn / fail。"""
    item: Dict[str, Any] = {
        "check_id": check_id,
        "name": name,
        "status": status,
        "message": message,
        "count": {"ok": ok, "bad": bad},
    }
    if examples:
        item["examples"] = examples[:20]
    return item


# --------------------------------------------------------------------------- #
# 可选输入（corpus-manifest.json / material.json）的宽容解析
# --------------------------------------------------------------------------- #

def _entry_source_id(entry: Dict[str, Any]) -> Optional[str]:
    for key in ("source_id", "id", "doi"):
        value = entry.get(key)
        if is_nonempty_str(value):
            return value.strip()
    return None


def collect_sources(manifest: Optional[Any]) -> Tuple[List[Dict[str, Any]], Set[str]]:
    """返回 (来源条目列表, 已声明 source_id 集合)。

    兼容形态：
      - [ {source_id/id/doi, ...}, ... ]
      - { "sources": [...] } / { "papers": [...] } / { "documents": [...] }
      - { "<source_id>": { ... }, ... }
    """
    entries: List[Dict[str, Any]] = []
    if manifest is None:
        return entries, set()

    raw: List[Any] = []
    if isinstance(manifest, list):
        raw = manifest
    elif isinstance(manifest, dict):
        recognized = False
        for key in ("sources", "papers", "documents", "entries"):
            if isinstance(manifest.get(key), list):
                raw = manifest[key]
                recognized = True
                break
        if not recognized:
            for key, value in manifest.items():
                if isinstance(value, dict):
                    entry = dict(value)
                    if not _entry_source_id(entry):
                        entry.setdefault("source_id", key)
                    entries.append(entry)
    for item in raw:
        if isinstance(item, dict):
            entry = dict(item)
            if not _entry_source_id(entry):
                entry.setdefault("source_id", entry.get("id") or entry.get("doi") or "")
            entries.append(entry)
    source_ids = {sid for sid in (_entry_source_id(e) for e in entries) if sid}
    return entries, source_ids


def collect_paragraph_index(material: Optional[Any]) -> Tuple[Set[Tuple[str, str]], Dict[str, Set[str]]]:
    """返回 ((source_id, paragraph_id) 集合, paragraph_id -> 所属 source_id 集合)。

    兼容形态：
      - { "<source_id>": { "<paragraph_id>": {...}, ... } }
      - { "<source_id>": [ {paragraph_id: ...}, ... ] 或 [ "<paragraph_id>", ... ] }
      - [ {source_id, paragraph_id, ...}, ... ]
    """
    pairs: Set[Tuple[str, str]] = set()
    owner: Dict[str, Set[str]] = {}

    def add(source_id: Any, paragraph_id: Any) -> None:
        if not is_nonempty_str(source_id) or not is_nonempty_str(paragraph_id):
            return
        sid = source_id.strip()
        pid = paragraph_id.strip()
        pairs.add((sid, pid))
        owner.setdefault(pid, set()).add(sid)

    if material is None:
        return pairs, owner
    if isinstance(material, list):
        for item in material:
            if isinstance(item, dict):
                add(item.get("source_id"), item.get("paragraph_id"))
    elif isinstance(material, dict):
        for source_id, body in material.items():
            if isinstance(body, dict):
                for paragraph_id in body.keys():
                    add(source_id, paragraph_id)
            elif isinstance(body, list):
                for item in body:
                    if isinstance(item, dict):
                        add(source_id, item.get("paragraph_id") or item.get("id"))
                    elif is_nonempty_str(item):
                        add(source_id, item)
    return pairs, owner


# --------------------------------------------------------------------------- #
# 校验核心（唯一实现）
# --------------------------------------------------------------------------- #

def validate(graph: Any, queries: Any,
             manifest: Optional[Any], material: Optional[Any],
             case_id: str) -> Dict[str, Any]:
    """执行全部检查，返回 {"checks": [...], "result": {...}}。"""
    checks: List[Dict[str, Any]] = []

    # --- 0. 顶层结构 ---
    nodes: List[Dict[str, Any]] = []
    edges: List[Dict[str, Any]] = []
    if not isinstance(graph, dict) or not isinstance(graph.get("nodes"), list) \
            or not isinstance(graph.get("edges"), list):
        checks.append(make_check("graph_schema", "graph.json 结构", "fail",
                                 "graph.json 必须是含 nodes/edges 列表的对象"))
        return {"checks": checks,
                "result": _finalize(checks, case_id, [], [], [], graph, queries)}

    nodes = [n for n in graph["nodes"] if isinstance(n, dict)]
    edges = [e for e in graph["edges"] if isinstance(e, dict)]
    if len(nodes) != len(graph["nodes"]) or len(edges) != len(graph["edges"]):
        checks.append(make_check("graph_schema", "graph.json 结构", "fail",
                                 "nodes/edges 中存在非对象元素", ok=0, bad=1))
    else:
        checks.append(make_check("graph_schema", "graph.json 结构", "pass",
                                 "nodes=%d, edges=%d" % (len(nodes), len(edges)),
                                 ok=len(nodes) + len(edges), bad=0))

    query_list: List[Dict[str, Any]] = []
    if not isinstance(queries, dict) or not isinstance(queries.get("queries"), list):
        checks.append(make_check("queries_schema", "queries.json 结构", "fail",
                                 "queries.json 必须是含 queries 列表的对象"))
        return {"checks": checks,
                "result": _finalize(checks, case_id, nodes, edges, [], graph, queries)}

    query_list = [q for q in queries["queries"] if isinstance(q, dict)]
    if len(query_list) != len(queries["queries"]):
        checks.append(make_check("queries_schema", "queries.json 结构", "warn",
                                 "queries 中存在非对象元素，已跳过",
                                 ok=len(query_list),
                                 bad=len(queries["queries"]) - len(query_list)))
    else:
        checks.append(make_check("queries_schema", "queries.json 结构", "pass",
                                 "queries=%d" % len(query_list), ok=len(query_list), bad=0))

    # --- 可选材料索引 ---
    declared_entries, declared_sources = collect_sources(manifest)
    paragraph_pairs, paragraph_owner = collect_paragraph_index(material)

    node_ids: Set[str] = set()
    edge_ids: Set[str] = set()
    node_source: Dict[str, str] = {}

    # --- 1. 节点 ---
    node_bad_evidence: List[str] = []
    node_bad_type: List[str] = []
    node_dup: List[str] = []
    seen_node: Set[str] = set()
    for node in nodes:
        nid = node.get("id")
        if not is_nonempty_str(nid):
            node_bad_type.append("<无 id>")
            continue
        nid = nid.strip()
        node_ids.add(nid)
        node_source[nid] = node.get("source_id", "").strip() \
            if is_nonempty_str(node.get("source_id")) else ""
        if nid in seen_node:
            node_dup.append(nid)
        seen_node.add(nid)
        if not is_nonempty_str(node.get("label")):
            node_bad_type.append("%s:label" % nid)
        if node.get("type") not in ENTITY_TYPES:
            node_bad_type.append("%s:type=%s" % (nid, node.get("type")))
        if not (is_nonempty_str(node.get("source_id"))
                and is_nonempty_str(node.get("paragraph_id"))
                and is_nonempty_str(node.get("quote"))):
            node_bad_evidence.append(nid)

    checks.append(make_check("node_schema", "节点 id/label/type 合法且唯一",
                             "fail" if (node_bad_type or node_dup) else "pass",
                             "类型需在受控实体类型内，id 唯一",
                             ok=max(0, len(nodes) - len(node_bad_type) - len(node_dup)),
                             bad=len(node_bad_type) + len(node_dup),
                             examples=node_bad_type[:10] + node_dup[:10]))
    checks.append(make_check("node_evidence", "每个节点都有 source_id+paragraph_id+quote",
                             "fail" if node_bad_evidence else "pass",
                             "节点必须绑定证据三字段",
                             ok=max(0, len(nodes) - len(node_bad_evidence)),
                             bad=len(node_bad_evidence), examples=node_bad_evidence[:10]))

    # --- 2. 边 ---
    edge_bad_relation: List[str] = []
    edge_bad_evidence: List[str] = []
    edge_bad_ref: List[str] = []
    edge_bad_strength: List[str] = []
    edge_dup: List[str] = []
    seen_edge: Set[str] = set()
    for edge in edges:
        eid = edge.get("id")
        if not is_nonempty_str(eid):
            edge_bad_relation.append("<无 id>")
            continue
        eid = eid.strip()
        edge_ids.add(eid)
        if eid in seen_edge:
            edge_dup.append(eid)
        seen_edge.add(eid)
        if edge.get("relation") not in RELATIONS:
            edge_bad_relation.append("%s:relation=%s" % (eid, edge.get("relation")))
        if not (is_nonempty_str(edge.get("source_id"))
                and is_nonempty_str(edge.get("paragraph_id"))
                and is_nonempty_str(edge.get("quote"))):
            edge_bad_evidence.append(eid)
        head = edge.get("head")
        tail = edge.get("tail")
        if not is_nonempty_str(head) or not is_nonempty_str(tail):
            edge_bad_ref.append("%s:head/tail 缺失" % eid)
        else:
            if head.strip() not in node_ids:
                edge_bad_ref.append("%s:head=%s 不存在" % (eid, head))
            if tail.strip() not in node_ids:
                edge_bad_ref.append("%s:tail=%s 不存在" % (eid, tail))
        strength = edge.get("evidence_strength")
        if strength is None:
            edge_bad_strength.append("%s:evidence_strength 缺失(建议补齐)" % eid)
        elif strength not in EVIDENCE_STRENGTHS:
            edge_bad_strength.append("%s:evidence_strength=%s 非法" % (eid, strength))

    checks.append(make_check("edge_schema", "边 id 唯一且 head/tail 可回查",
                             "fail" if (edge_bad_ref or edge_dup) else "pass",
                             "head/tail 必须引用已存在节点",
                             ok=max(0, len(edges) - len(edge_bad_ref) - len(edge_dup)),
                             bad=len(edge_bad_ref) + len(edge_dup),
                             examples=edge_bad_ref[:10] + edge_dup[:10]))
    checks.append(make_check("relation_vocab", "关系在受控词表内",
                             "fail" if edge_bad_relation else "pass",
                             "受控词表: " + "/".join(sorted(RELATIONS)),
                             ok=max(0, len(edges) - len(edge_bad_relation)),
                             bad=len(edge_bad_relation), examples=edge_bad_relation[:10]))
    checks.append(make_check("edge_evidence", "每条边都有 source_id+paragraph_id+quote",
                             "fail" if edge_bad_evidence else "pass",
                             "边必须绑定证据三字段",
                             ok=max(0, len(edges) - len(edge_bad_evidence)),
                             bad=len(edge_bad_evidence), examples=edge_bad_evidence[:10]))
    if edge_bad_strength:
        checks.append(make_check("evidence_strength", "证据强度取值合法",
                                 "warn", "evidence_strength 建议为 direct/inferred/uncertain 之一",
                                 ok=max(0, len(edges) - len(edge_bad_strength)),
                                 bad=len(edge_bad_strength), examples=edge_bad_strength[:10]))
    else:
        checks.append(make_check("evidence_strength", "证据强度取值合法",
                                 "pass", "所有边 evidence_strength 合法", ok=len(edges), bad=0))

    # --- 3. 来源一致性（同 source_id 不混入错误来源） ---
    unverified: List[str] = []
    wrong_source: List[str] = []
    undeclared: List[str] = []

    def check_provenance(kind: str, item_id: str, source_id: str, paragraph_id: str) -> None:
        if declared_sources and source_id not in declared_sources:
            undeclared.append("%s:%s 未在 corpus-manifest 声明" % (kind, item_id))
        if paragraph_pairs:
            if (source_id, paragraph_id) in paragraph_pairs:
                return
            if paragraph_id in paragraph_owner and source_id not in paragraph_owner[paragraph_id]:
                wrong_source.append("%s:%s 的 paragraph_id=%s 属于其他 source(%s)"
                                    % (kind, item_id, paragraph_id,
                                       ",".join(sorted(paragraph_owner[paragraph_id]))))
                return
            unverified.append("%s:%s (%s, %s) 在 material.json 中未找到"
                              % (kind, item_id, source_id, paragraph_id))
        else:
            if source_id and paragraph_id:
                return
            unverified.append("%s:%s 缺 source_id/paragraph_id" % (kind, item_id))

    for node in nodes:
        nid = node.get("id")
        if is_nonempty_str(nid):
            check_provenance("node", nid.strip(),
                             node.get("source_id", "").strip(),
                             node.get("paragraph_id", "").strip())
    for edge in edges:
        eid = edge.get("id")
        if is_nonempty_str(eid):
            check_provenance("edge", eid.strip(),
                             edge.get("source_id", "").strip(),
                             edge.get("paragraph_id", "").strip())

    if undeclared:
        checks.append(make_check("source_declared", "source_id 已在 corpus-manifest 声明",
                                 "warn", "存在未在 manifest 声明的 source_id",
                                 ok=0, bad=len(undeclared), examples=undeclared[:10]))
    else:
        checks.append(make_check("source_declared", "source_id 已在 corpus-manifest 声明",
                                 "pass", "所有 source_id 已声明（或未提供 manifest）",
                                 ok=len(nodes) + len(edges), bad=0))
    if wrong_source:
        checks.append(make_check("source_consistency", "同 source_id 不混入错误来源",
                                 "fail", "paragraph_id 与 source_id 归属不一致",
                                 ok=0, bad=len(wrong_source), examples=wrong_source[:10]))
    else:
        checks.append(make_check("source_consistency", "同 source_id 不混入错误来源",
                                 "pass", "未发现 paragraph_id 串源",
                                 ok=len(nodes) + len(edges), bad=0))
    if unverified:
        checks.append(make_check("paragraph_traceable", "paragraph_id 可回查",
                                 "warn", "部分 paragraph_id 无法在 material.json 验证（或未提供 material.json）",
                                 ok=0, bad=len(unverified), examples=unverified[:10]))
    else:
        checks.append(make_check("paragraph_traceable", "paragraph_id 可回查",
                                 "pass", "所有证据三字段均可定位",
                                 ok=len(nodes) + len(edges), bad=0))

    # --- 4. 跨篇边 ---
    cross_bad: List[str] = []
    for edge in edges:
        eid = edge.get("id")
        head = edge.get("head")
        tail = edge.get("tail")
        if not is_nonempty_str(eid) or not is_nonempty_str(head) or not is_nonempty_str(tail):
            continue
        head_src = node_source.get(head.strip(), "")
        tail_src = node_source.get(tail.strip(), "")
        if head_src and tail_src and head_src != tail_src:
            if not (edge.get("cross_source") is True) \
                    or not is_nonempty_str(edge.get("cross_rationale")):
                cross_bad.append("%s: %s(%s)->%s(%s) 跨篇边需 cross_source=true 且 cross_rationale 非空"
                                 % (eid, head, head_src, tail, tail_src))
    if cross_bad:
        checks.append(make_check("cross_paper_edge", "跨篇边证据绑定",
                                 "fail", "跨篇边必须声明 cross_source 与 cross_rationale",
                                 ok=0, bad=len(cross_bad), examples=cross_bad[:10]))
    else:
        checks.append(make_check("cross_paper_edge", "跨篇边证据绑定",
                                 "pass", "跨篇边均有 cross_source/cross_rationale（或无跨篇边）",
                                 ok=len(edges), bad=0))

    # --- 5. 合并与冲突 ---
    merge_bad: List[str] = []
    merged_nodes: List[Dict[str, Any]] = []
    conflict_items: List[Dict[str, Any]] = []
    for node in nodes:
        nid = node.get("id")
        if not is_nonempty_str(nid):
            continue
        nid = nid.strip()
        merged = node.get("merged") is True
        merged_from = node.get("merged_from")
        if merged or (isinstance(merged_from, list) and merged_from):
            merged_nodes.append({"node_id": nid, "merge_rationale": node.get("merge_rationale", "")})
            if not is_nonempty_str(node.get("merge_rationale")):
                merge_bad.append("%s: 合并项缺 merge_rationale" % nid)
            for entry in (merged_from if isinstance(merged_from, list) else []):
                if not isinstance(entry, dict) \
                        or not (is_nonempty_str(entry.get("source_id"))
                                and is_nonempty_str(entry.get("paragraph_id"))
                                and is_nonempty_str(entry.get("quote"))):
                    merge_bad.append("%s: merged_from 条目缺 source_id/paragraph_id/quote" % nid)
        if node.get("conflict") is True:
            conflict_items.append({"node_id": nid, "conflict_note": node.get("conflict_note", "")})
    for edge in edges:
        eid = edge.get("id")
        if not is_nonempty_str(eid):
            continue
        eid = eid.strip()
        if edge.get("relation") == "矛盾" and edge.get("conflict") is not True:
            merge_bad.append("%s: 关系为“矛盾”的边必须带 conflict=true" % eid)
        if edge.get("conflict") is True:
            conflict_items.append({"edge_id": eid, "conflict_note": edge.get("conflict_note", "")})

    if merge_bad:
        checks.append(make_check("merge_rationale", "合并项有 merge_rationale",
                                 "fail", "合并节点必须给出依据，矛盾项必须带 conflict 标记",
                                 ok=0, bad=len(merge_bad), examples=merge_bad[:10]))
    else:
        checks.append(make_check("merge_rationale", "合并项有 merge_rationale",
                                 "pass", "合并依据完整", ok=len(merged_nodes), bad=0))
    if conflict_items and not merge_bad:
        checks.append(make_check("conflict_marker", "冲突项有 conflict 标记",
                                 "pass", "冲突项数量=%d（建议都写 conflict_note）" % len(conflict_items),
                                 ok=len(conflict_items), bad=0))
    elif not conflict_items:
        checks.append(make_check("conflict_marker", "冲突项有 conflict 标记",
                                 "pass", "未发现需标记的冲突项", ok=0, bad=0))
    else:
        checks.append(make_check("conflict_marker", "冲突项有 conflict 标记",
                                 "fail", "存在缺 conflict 标记的矛盾项",
                                 ok=len(conflict_items), bad=len(merge_bad), examples=merge_bad[:10]))

    # --- 6. 查询 ---
    query_count = len(query_list)
    if query_count < 3:
        checks.append(make_check("query_count", "至少 3 条查询",
                                 "fail", "queries 数量=%d，需 ≥3" % query_count,
                                 ok=query_count, bad=max(0, 3 - query_count)))
    else:
        checks.append(make_check("query_count", "至少 3 条查询",
                                 "pass", "queries=%d" % query_count, ok=query_count, bad=0))

    query_bad: List[str] = []
    query_evidence_bad: List[str] = []
    query_summaries: List[Dict[str, Any]] = []
    for q in query_list:
        qid = q.get("id", "<无 id>")
        if not is_nonempty_str(q.get("id")) or not is_nonempty_str(q.get("question")):
            query_bad.append("%s: 缺 id 或 question" % qid)
            continue
        sub = q.get("result_subgraph")
        sub_nodes = sub.get("nodes") if isinstance(sub, dict) else None
        sub_edges = sub.get("edges") if isinstance(sub, dict) else None
        if not isinstance(sub_nodes, list) or not isinstance(sub_edges, list):
            query_bad.append("%s: result_subgraph 需含 nodes/edges 列表" % qid)
            continue
        for ref in sub_nodes:
            if not is_nonempty_str(ref) or ref.strip() not in node_ids:
                query_bad.append("%s: 子图节点 %s 不可回查" % (qid, ref))
        for ref in sub_edges:
            if not is_nonempty_str(ref) or ref.strip() not in edge_ids:
                query_bad.append("%s: 子图边 %s 不可回查" % (qid, ref))
        evidence = q.get("evidence")
        if not isinstance(evidence, list) or not evidence:
            query_evidence_bad.append("%s: evidence 非空列表" % qid)
        else:
            for ev in evidence:
                if not isinstance(ev, dict) or not is_nonempty_str(ev.get("ref")) \
                        or not is_nonempty_str(ev.get("quote")):
                    query_evidence_bad.append("%s: evidence 条目需 ref+quote" % qid)
                    continue
                ref = ev["ref"].strip()
                if ref not in node_ids and ref not in edge_ids:
                    query_evidence_bad.append("%s: 证据 ref=%s 不可回查" % (qid, ref))
        status = q.get("status")
        if status is not None and status not in QUERY_STATUSES:
            query_bad.append("%s: status=%s 非法" % (qid, status))
        query_summaries.append({
            "id": qid,
            "question": q.get("question"),
            "status": q.get("status", "answered"),
            "node_refs": [r for r in sub_nodes if is_nonempty_str(r)],
            "edge_refs": [r for r in sub_edges if is_nonempty_str(r)],
            "evidence_count": len(evidence) if isinstance(evidence, list) else 0,
        })

    checks.append(make_check("query_schema", "查询结构合法且子图可回查",
                             "fail" if query_bad else "pass",
                             "每条查询需 question/result_subgraph/evidence",
                             ok=max(0, query_count - len({x.split(':')[0] for x in query_bad})),
                             bad=len(query_bad), examples=query_bad[:10]))
    checks.append(make_check("query_evidence", "查询证据可回查",
                             "fail" if query_evidence_bad else "pass",
                             "每条查询的 evidence 非空且 ref 可回查",
                             ok=max(0, query_count - len({x.split(':')[0] for x in query_evidence_bad})),
                             bad=len(query_evidence_bad), examples=query_evidence_bad[:10]))

    result = _finalize(checks, case_id, nodes, edges, query_summaries, graph, queries,
                       merged_nodes=merged_nodes, conflict_items=conflict_items,
                       unverified=unverified, declared_entries=declared_entries)
    return {"checks": checks, "result": result}


def _finalize(checks: List[Dict[str, Any]], case_id: str,
              nodes: List[Dict[str, Any]], edges: List[Dict[str, Any]],
              query_summaries: List[Dict[str, Any]],
              graph: Any, queries: Any,
              merged_nodes: Optional[List[Dict[str, Any]]] = None,
              conflict_items: Optional[List[Dict[str, Any]]] = None,
              unverified: Optional[List[str]] = None,
              declared_entries: Optional[List[Dict[str, Any]]] = None) -> Dict[str, Any]:
    merged_nodes = merged_nodes or []
    conflict_items = conflict_items or []
    unverified = unverified or []
    declared_entries = declared_entries or []

    n_pass = sum(1 for c in checks if c["status"] == "pass")
    n_warn = sum(1 for c in checks if c["status"] == "warn")
    n_fail = sum(1 for c in checks if c["status"] == "fail")

    if n_fail == 0:
        status = "success"
    elif not nodes and not edges and not query_summaries:
        status = "failed"
    else:
        status = "partial"
    if case_id == "missing":
        status = "failed" if status == "failed" else "partial"

    # sources：优先来自 manifest，否则从 graph 去重统计。
    sources: List[Dict[str, Any]] = []
    if declared_entries:
        used: Set[str] = set()
        for entry in declared_entries:
            sid = _entry_source_id(entry)
            if not sid or sid in used:
                continue
            used.add(sid)
            sources.append({
                "source_id": sid,
                "doi": entry.get("doi", ""),
                "title": entry.get("title", ""),
                "authors": entry.get("authors", ""),
                "license": entry.get("license", ""),
                "source_hash": entry.get("source_hash", entry.get("hash", "")),
                "declared_in_manifest": True,
            })
    else:
        counts: Dict[str, int] = {}
        for n in nodes:
            sid = n.get("source_id")
            if is_nonempty_str(sid):
                counts[sid.strip()] = counts.get(sid.strip(), 0) + 1
        for sid in sorted(counts):
            sources.append({"source_id": sid, "node_count": counts[sid],
                            "declared_in_manifest": False})

    # 作者提供的变更记录（脚本不臆造、不修改 graph/queries）。
    change_records: List[Any] = []
    if isinstance(graph, dict) and isinstance(graph.get("meta"), dict):
        change_records = graph["meta"].get("change_records", change_records)
    if not change_records and isinstance(queries, dict) \
            and isinstance(queries.get("meta"), dict):
        change_records = queries["meta"].get("change_records", [])
    if not isinstance(change_records, list):
        change_records = []

    author_notes: List[str] = []
    if isinstance(graph, dict) and isinstance(graph.get("meta"), dict) \
            and isinstance(graph["meta"].get("uncertainty"), dict):
        notes = graph["meta"].get("uncertainty", {}).get("notes", [])
        if isinstance(notes, list):
            author_notes = notes

    uncertainty: Dict[str, Any] = {
        "notes": author_notes,
        "unverified_evidence": unverified[:200],
        "cross_paper_or_undetermined_hint": (
            "跨篇对比需各自保留条件/样本/数值，不得合成单一结论；"
            "未报告与源内冲突按原文保留。"),
    }

    output_contract: Dict[str, Any] = {
        "case_id": case_id,
        "status": status,
        "sources": sources,
        "uncertainty": uncertainty,
        "change_records": change_records,
        "main_result": {
            "graph_file": "graph.json",
            "queries_file": "queries.json",
            "node_count": len(nodes),
            "edge_count": len(edges),
            "query_summaries": query_summaries,
        },
        "evidence": {
            "merged_nodes": merged_nodes,
            "conflict_items": conflict_items,
        },
    }

    return {
        "case_id": case_id,
        "status": status,
        "sources": sources,
        "uncertainty": uncertainty,
        "change_records": change_records,
        "output_contract": output_contract,
        "validation_summary": {
            "checks": n_pass + n_warn + n_fail,
            "pass": n_pass,
            "warn": n_warn,
            "fail": n_fail,
            "status": status,
        },
    }


# --------------------------------------------------------------------------- #
# 命令行入口
# --------------------------------------------------------------------------- #

def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="文献知识图谱自检脚本（纯标准库）")
    parser.add_argument("--graph", default="graph.json", help="graph.json 路径")
    parser.add_argument("--queries", default="queries.json", help="queries.json 路径")
    parser.add_argument("--manifest", default=None, help="corpus-manifest.json 路径（可选）")
    parser.add_argument("--material", default=None, help="material.json 路径（可选）")
    parser.add_argument("--case-id", default=None, help="案例标识；缺省时从 graph/queries meta 读取")
    parser.add_argument("--out", default=None, help="输出目录；缺省为 graph.json 所在目录")
    args = parser.parse_args(argv)

    graph_path = Path(args.graph).resolve()
    queries_path = Path(args.queries).resolve()
    try:
        graph = load_json(graph_path)
    except RuntimeError as exc:
        print("FATAL: %s" % exc, file=sys.stderr)
        return 2
    try:
        queries = load_json(queries_path)
    except RuntimeError as exc:
        print("FATAL: %s" % exc, file=sys.stderr)
        return 2

    out_dir = Path(args.out).resolve() if args.out else graph_path.parent

    manifest: Optional[Any] = None
    material: Optional[Any] = None
    manifest_path = Path(args.manifest) if args.manifest else graph_path.parent / "corpus-manifest.json"
    material_path = Path(args.material) if args.material else graph_path.parent / "material.json"
    if manifest_path.exists():
        try:
            manifest = load_json(manifest_path)
        except RuntimeError as exc:
            print("WARN: %s" % exc, file=sys.stderr)
    if material_path.exists():
        try:
            material = load_json(material_path)
        except RuntimeError as exc:
            print("WARN: %s" % exc, file=sys.stderr)

    case_id = args.case_id
    if not case_id:
        if isinstance(graph, dict) and isinstance(graph.get("meta"), dict) \
                and is_nonempty_str(graph["meta"].get("case_id")):
            case_id = graph["meta"]["case_id"].strip()
        elif isinstance(queries, dict) and isinstance(queries.get("meta"), dict) \
                and is_nonempty_str(queries["meta"].get("case_id")):
            case_id = queries["meta"]["case_id"].strip()
    if not case_id:
        case_id = "missing"
        print("WARN: 未提供 case_id（--case-id 或 meta.case_id），result.json 将标记为 partial", file=sys.stderr)

    outcome = validate(graph, queries, manifest, material, case_id)
    checks = outcome["checks"]
    result = outcome["result"]

    validation: Dict[str, Any] = {
        "schema": "kg_validate",
        "generated_at": utc_now(),
        "case_id": case_id,
        "files": {
            "graph": str(graph_path),
            "queries": str(queries_path),
            "manifest": str(manifest_path) if manifest is not None else None,
            "material": str(material_path) if material is not None else None,
        },
        "summary": result["validation_summary"],
        "checks": checks,
    }

    out_dir.mkdir(parents=True, exist_ok=True)
    validation_path = out_dir / "validation.json"
    result_path = out_dir / "result.json"
    validation_path.write_text(
        json.dumps(validation, ensure_ascii=False, indent=2), encoding="utf-8")
    result_path.write_text(
        json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")

    print("validation.json -> %s" % validation_path)
    print("result.json     -> %s" % result_path)
    print("status=%s (pass=%d warn=%d fail=%d)" % (
        result["status"],
        result["validation_summary"]["pass"],
        result["validation_summary"]["warn"],
        result["validation_summary"]["fail"],
    ))
    return 0


if __name__ == "__main__":
    sys.exit(main())
