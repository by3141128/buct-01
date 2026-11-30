#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""export_graph.py — 文献知识图谱导出与统计脚本（纯 Python3 标准库，无第三方依赖）。

读取 graph.json（必选）与 queries.json（推荐），原样导出可回查的图谱文件，并做
纯计数统计，生成最终 result.json。脚本只做「计数 + 原样导出」，**不跨篇合成数值、
不新建合并实体、不改写 graph.json / queries.json**；合并与冲突均以作者在
graph.json 中已提供的字段为准。

输出（默认写到 --out 目录，缺省为 graph.json 所在目录）：
  - nodes.jsonl            逐行一个节点对象（保留全部字段与证据三字段）
  - edges.jsonl            逐行一条边对象（保留全部字段与证据三字段）
  - query_subgraphs.jsonl  逐行一条查询结果子图（含命中节点/边完整对象与证据）
  - graph_stats.json       节点/边/实体类型/关系类型计数、证据覆盖、冲突与合并记录
  - result.json            最终结构化结果（case_id/status/sources/uncertainty/
                           change_records + output_contract + validation_summary）

用法：
    python export_graph.py --graph graph.json --queries queries.json \
        [--manifest corpus-manifest.json] [--validation validation.json] \
        [--case-id CASE] [--out .]
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

# 与 SKILL.md / kg_validate.py 保持一致。
ENTITY_TYPES = {"研究者", "材料", "方法", "任务", "指标", "结论"}
RELATIONS = {"使用", "比较", "优于", "支持", "矛盾", "属于", "验证", "提出", "报告", "测量"}
EVIDENCE_STRENGTHS = {"direct", "inferred", "uncertain"}
QUERY_STATUSES = {"answered", "partial", "unanswered"}


def load_json(path: Path) -> Any:
    """读取 JSON 文件；缺失或非法时抛出可读错误。"""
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


def collect_sources(manifest: Optional[Any]) -> List[Dict[str, Any]]:
    """宽容解析 corpus-manifest.json，返回来源条目列表。"""
    entries: List[Dict[str, Any]] = []
    if manifest is None:
        return entries

    def sid_of(entry: Dict[str, Any]) -> Optional[str]:
        for key in ("source_id", "id", "doi"):
            if is_nonempty_str(entry.get(key)):
                return entry[key].strip()
        return None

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
                    if not sid_of(entry):
                        entry.setdefault("source_id", key)
                    entries.append(entry)
    for item in raw:
        if isinstance(item, dict):
            entry = dict(item)
            if not sid_of(entry):
                entry.setdefault("source_id", entry.get("id") or entry.get("doi") or "")
            entries.append(entry)
    return entries


def full_evidence(item: Dict[str, Any]) -> bool:
    """节点/边是否带齐 source_id + paragraph_id + quote。"""
    return (is_nonempty_str(item.get("source_id"))
            and is_nonempty_str(item.get("paragraph_id"))
            and is_nonempty_str(item.get("quote")))


def build_stats(graph: Dict[str, Any], query_list: List[Dict[str, Any]],
                case_id: str) -> Dict[str, Any]:
    """纯计数统计：不合成跨篇数值、不新建合并实体。"""
    nodes = [n for n in graph.get("nodes", []) if isinstance(n, dict)]
    edges = [e for e in graph.get("edges", []) if isinstance(e, dict)]

    entity_types: Counter = Counter()
    relation_types: Counter = Counter()
    evidence_strength: Counter = Counter()
    node_src: Counter = Counter()
    edge_src: Counter = Counter()
    paragraph_nodes: Dict[str, Counter] = {}
    paragraph_edges: Dict[str, Counter] = {}

    node_full = 0
    node_with_src = 0
    node_with_para = 0
    node_with_quote = 0
    for node in nodes:
        etype = node.get("type")
        if not isinstance(etype, str):
            etype = "<非字符串>"
        entity_types[etype] += 1
        sid = node.get("source_id")
        if is_nonempty_str(sid):
            sid = sid.strip()
            node_src[sid] += 1
            node_with_src += 1
        if is_nonempty_str(node.get("paragraph_id")):
            node_with_para += 1
        if is_nonempty_str(node.get("quote")):
            node_with_quote += 1
        if full_evidence(node):
            node_full += 1
        if is_nonempty_str(sid) and is_nonempty_str(node.get("paragraph_id")):
            paragraph_nodes.setdefault(sid.strip(), Counter())[node["paragraph_id"].strip()] += 1

    edge_full = 0
    edge_with_src = 0
    edge_with_para = 0
    edge_with_quote = 0
    cross_source_edges = 0
    for edge in edges:
        rel = edge.get("relation")
        if not isinstance(rel, str):
            rel = "<非字符串>"
        relation_types[rel] += 1
        sid = edge.get("source_id")
        if is_nonempty_str(sid):
            sid = sid.strip()
            edge_src[sid] += 1
            edge_with_src += 1
        if is_nonempty_str(edge.get("paragraph_id")):
            edge_with_para += 1
        if is_nonempty_str(edge.get("quote")):
            edge_with_quote += 1
        if full_evidence(edge):
            edge_full += 1
        if edge.get("cross_source") is True:
            cross_source_edges += 1
        strength = edge.get("evidence_strength")
        evidence_strength[strength if strength in EVIDENCE_STRENGTHS else "missing"] += 1
        if is_nonempty_str(sid) and is_nonempty_str(edge.get("paragraph_id")):
            paragraph_edges.setdefault(sid.strip(), Counter())[edge["paragraph_id"].strip()] += 1

    merged_nodes: List[Dict[str, Any]] = []
    conflict_nodes: List[Dict[str, Any]] = []
    for node in nodes:
        nid = node.get("id")
        if not is_nonempty_str(nid):
            continue
        nid = nid.strip()
        if node.get("merged") is True:
            merged_nodes.append({
                "node_id": nid,
                "merge_rationale": node.get("merge_rationale", ""),
                "merged_from_count": len(node.get("merged_from", [])
                                          if isinstance(node.get("merged_from"), list) else []),
            })
        if node.get("conflict") is True:
            conflict_nodes.append({
                "node_id": nid,
                "conflict_note": node.get("conflict_note", ""),
            })
    conflict_edges: List[Dict[str, Any]] = []
    for edge in edges:
        eid = edge.get("id")
        if not is_nonempty_str(eid):
            continue
        if edge.get("conflict") is True:
            conflict_edges.append({
                "edge_id": eid.strip(),
                "relation": edge.get("relation", ""),
                "conflict_note": edge.get("conflict_note", ""),
            })

    query_status: Counter = Counter()
    query_ids: List[str] = []
    for q in query_list:
        qid = q.get("id", "")
        query_ids.append(qid)
        status = q.get("status")
        query_status[status if status in QUERY_STATUSES else "missing"] += 1

    return {
        "generated_at": utc_now(),
        "case_id": case_id,
        "counts": {
            "nodes": len(nodes),
            "edges": len(edges),
            "queries": len(query_list),
            "sources": {
                sid: {"nodes": node_src.get(sid, 0), "edges": edge_src.get(sid, 0)}
                for sid in sorted(set(list(node_src.keys()) + list(edge_src.keys())))
            },
            "entity_types": dict(sorted(entity_types.items())),
            "relation_types": dict(sorted(relation_types.items())),
            "evidence_strength": {
                k: evidence_strength.get(k, 0) for k in ("direct", "inferred", "uncertain", "missing")
            },
        },
        "evidence_coverage": {
            "nodes": {
                "total": len(nodes),
                "with_source_id": node_with_src,
                "with_paragraph_id": node_with_para,
                "with_quote": node_with_quote,
                "with_full_evidence": node_full,
                "coverage": round(node_full / len(nodes), 3) if nodes else 0.0,
            },
            "edges": {
                "total": len(edges),
                "with_source_id": edge_with_src,
                "with_paragraph_id": edge_with_para,
                "with_quote": edge_with_quote,
                "with_full_evidence": edge_full,
                "coverage": round(edge_full / len(edges), 3) if edges else 0.0,
            },
            "unique_paragraph_ids_by_source": {
                sid: {
                    "paragraph_ids": sorted(set(list(paragraph_nodes.get(sid, {}).keys())
                                                + list(paragraph_edges.get(sid, {}).keys()))),
                }
                for sid in sorted(set(list(paragraph_nodes.keys()) + list(paragraph_edges.keys())))
            },
        },
        "conflicts_and_merges": {
            "merged_node_count": len(merged_nodes),
            "merged_nodes": merged_nodes,
            "conflict_node_count": len(conflict_nodes),
            "conflict_nodes": conflict_nodes,
            "conflict_edge_count": len(conflict_edges),
            "conflict_edges": conflict_edges,
            "cross_source_edge_count": cross_source_edges,
        },
        "queries": {
            "count": len(query_list),
            "status_counts": {k: query_status.get(k, 0) for k in ("answered", "partial", "unanswered", "missing")},
            "query_ids": query_ids,
        },
    }


def resolve_subgraphs(graph: Dict[str, Any], query_list: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """把 queries.json 每条查询的结果子图解析为完整节点/边对象 + 证据。"""
    node_by_id: Dict[str, Dict[str, Any]] = {}
    edge_by_id: Dict[str, Dict[str, Any]] = {}
    for node in graph.get("nodes", []):
        if isinstance(node, dict) and is_nonempty_str(node.get("id")):
            node_by_id[node["id"].strip()] = node
    for edge in graph.get("edges", []):
        if isinstance(edge, dict) and is_nonempty_str(edge.get("id")):
            edge_by_id[edge["id"].strip()] = edge

    subgraphs: List[Dict[str, Any]] = []
    for q in query_list:
        qid = q.get("id", "<无 id>")
        sub = q.get("result_subgraph") if isinstance(q.get("result_subgraph"), dict) else {}
        ref_nodes = sub.get("nodes") if isinstance(sub.get("nodes"), list) else []
        ref_edges = sub.get("edges") if isinstance(sub.get("edges"), list) else []

        hit_nodes: List[Dict[str, Any]] = []
        unresolved_nodes: List[str] = []
        for ref in ref_nodes:
            if is_nonempty_str(ref) and ref.strip() in node_by_id:
                hit_nodes.append(node_by_id[ref.strip()])
            else:
                unresolved_nodes.append(ref if isinstance(ref, str) else json.dumps(ref, ensure_ascii=False))

        hit_edges: List[Dict[str, Any]] = []
        unresolved_edges: List[str] = []
        for ref in ref_edges:
            if is_nonempty_str(ref) and ref.strip() in edge_by_id:
                hit_edges.append(edge_by_id[ref.strip()])
            else:
                unresolved_edges.append(ref if isinstance(ref, str) else json.dumps(ref, ensure_ascii=False))

        evidence = q.get("evidence") if isinstance(q.get("evidence"), list) else []

        subgraphs.append({
            "query_id": qid,
            "question": q.get("question", ""),
            "status": q.get("status", "missing"),
            "hit_nodes": hit_nodes,
            "hit_edges": hit_edges,
            "evidence": evidence,
            "undetermined": q.get("undetermined", []),
            "unresolved_node_ids": unresolved_nodes,
            "unresolved_edge_ids": unresolved_edges,
        })
    return subgraphs


def build_result(case_id: str, status: str,
                 sources: List[Dict[str, Any]],
                 author_change_records: List[Any],
                 author_notes: List[str],
                 stats: Dict[str, Any],
                 subgraphs: List[Dict[str, Any]],
                 validation_summary: Dict[str, Any]) -> Dict[str, Any]:
    """构造最终 result.json（含 output_contract 全部字段）。"""
    merged_nodes = stats["conflicts_and_merges"]["merged_nodes"]
    conflict_items = (stats["conflicts_and_merges"]["conflict_nodes"]
                      + stats["conflicts_and_merges"]["conflict_edges"])

    uncertainty: Dict[str, Any] = {
        "notes": list(author_notes) + [
            "export_graph.py 仅做计数与原样导出：未跨篇合成数值，未无依据合并实体；"
            "合并/冲突以 graph.json 作者已提供的字段为准。",
        ],
        "cross_paper_or_undetermined_hint": (
            "跨篇对比需各自保留条件/样本/数值，不得合成单一结论；"
            "未报告与源内冲突按原文保留。"),
        "unresolved_query_refs": [
            s for s in subgraphs
            if s.get("unresolved_node_ids") or s.get("unresolved_edge_ids")
        ][:100],
    }

    query_summaries = [
        {
            "id": s.get("query_id"),
            "question": s.get("question"),
            "status": s.get("status"),
            "hit_node_count": len(s.get("hit_nodes", [])),
            "hit_edge_count": len(s.get("hit_edges", [])),
            "evidence_count": len(s.get("evidence", [])),
        }
        for s in subgraphs
    ]

    output_contract: Dict[str, Any] = {
        "case_id": case_id,
        "status": status,
        "sources": sources,
        "uncertainty": uncertainty,
        "change_records": author_change_records,
        "main_result": {
            "graph_file": "graph.json",
            "nodes_file": "nodes.jsonl",
            "edges_file": "edges.jsonl",
            "query_subgraphs_file": "query_subgraphs.jsonl",
            "graph_stats_file": "graph_stats.json",
            "node_count": stats["counts"]["nodes"],
            "edge_count": stats["counts"]["edges"],
            "query_count": stats["counts"]["queries"],
            "query_summaries": query_summaries,
        },
        "evidence": {
            "merged_nodes": merged_nodes,
            "conflict_items": conflict_items,
            "evidence_coverage": stats["evidence_coverage"],
        },
    }

    return {
        "case_id": case_id,
        "status": status,
        "sources": sources,
        "uncertainty": uncertainty,
        "change_records": author_change_records,
        "output_contract": output_contract,
        "validation_summary": validation_summary,
        "graph_stats": {
            "node_count": stats["counts"]["nodes"],
            "edge_count": stats["counts"]["edges"],
            "query_count": stats["counts"]["queries"],
            "merged_node_count": stats["conflicts_and_merges"]["merged_node_count"],
            "conflict_item_count": len(conflict_items),
            "cross_source_edge_count": stats["conflicts_and_merges"]["cross_source_edge_count"],
        },
    }


def derive_status(nodes: int, edges: int, queries: int, case_id: str,
                  validation_summary: Optional[Dict[str, Any]]) -> str:
    """优先采用 kg_validate.py 的校验状态，否则按数据完整性估算。"""
    if isinstance(validation_summary, dict) and validation_summary.get("status") in ("success", "partial", "failed"):
        status = validation_summary["status"]
    else:
        if nodes == 0 and edges == 0:
            status = "failed"
        elif nodes > 0 and edges > 0 and queries >= 3:
            status = "success"
        else:
            status = "partial"
    if case_id == "missing" and status == "success":
        status = "partial"
    return status


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="文献知识图谱导出与统计脚本（纯标准库）")
    parser.add_argument("--graph", default="graph.json", help="graph.json 路径")
    parser.add_argument("--queries", default=None, help="queries.json 路径（可选，缺省为 graph.json 同目录）")
    parser.add_argument("--manifest", default=None, help="corpus-manifest.json 路径（可选）")
    parser.add_argument("--validation", default=None, help="validation.json 路径（可选，来自 kg_validate.py）")
    parser.add_argument("--case-id", default=None, help="案例标识；缺省时从 graph/queries meta 读取")
    parser.add_argument("--out", default=None, help="输出目录；缺省为 graph.json 所在目录")
    args = parser.parse_args(argv)

    graph_path = Path(args.graph).resolve()
    try:
        graph = load_json(graph_path)
    except RuntimeError as exc:
        print("FATAL: %s" % exc, file=sys.stderr)
        return 2
    if not isinstance(graph, dict):
        print("FATAL: graph.json 必须是 JSON 对象", file=sys.stderr)
        return 2

    out_dir = Path(args.out).resolve() if args.out else graph_path.parent

    queries_path = Path(args.queries) if args.queries else graph_path.parent / "queries.json"
    queries: Optional[Any] = None
    if queries_path.exists():
        try:
            queries = load_json(queries_path)
        except RuntimeError as exc:
            print("WARN: %s" % exc, file=sys.stderr)
    else:
        print("WARN: 未找到 queries.json（%s），将导出 0 条查询子图" % queries_path, file=sys.stderr)

    query_list: List[Dict[str, Any]] = []
    if isinstance(queries, dict) and isinstance(queries.get("queries"), list):
        query_list = [q for q in queries["queries"] if isinstance(q, dict)]
    if len(query_list) < 3:
        print("WARN: queries=%d 条，题面要求 ≥3 条查询结果子图" % len(query_list), file=sys.stderr)

    manifest: Optional[Any] = None
    manifest_path = Path(args.manifest) if args.manifest else graph_path.parent / "corpus-manifest.json"
    if manifest_path.exists():
        try:
            manifest = load_json(manifest_path)
        except RuntimeError as exc:
            print("WARN: %s" % exc, file=sys.stderr)

    validation_summary: Optional[Dict[str, Any]] = None
    validation_path = Path(args.validation) if args.validation else out_dir / "validation.json"
    if validation_path.exists():
        try:
            validation = load_json(validation_path)
        except RuntimeError as exc:
            print("WARN: %s" % exc, file=sys.stderr)
            validation = None
        if isinstance(validation, dict):
            validation_summary = validation.get("summary") if isinstance(validation.get("summary"), dict) \
                else validation.get("validation_summary")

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
        print("WARN: 未提供 case_id（--case-id 或 meta.case_id）", file=sys.stderr)

    nodes = [n for n in graph.get("nodes", []) if isinstance(n, dict)]
    edges = [e for e in graph.get("edges", []) if isinstance(e, dict)]

    # 来源：优先 corpus-manifest，否则从 graph 的 source_id 去重统计。
    declared_entries = collect_sources(manifest)
    node_src: Counter = Counter()
    edge_src: Counter = Counter()
    for node in nodes:
        sid = node.get("source_id")
        if is_nonempty_str(sid):
            node_src[sid.strip()] += 1
    for edge in edges:
        sid = edge.get("source_id")
        if is_nonempty_str(sid):
            edge_src[sid.strip()] += 1

    sources: List[Dict[str, Any]] = []
    if declared_entries:
        seen: set = set()
        for entry in declared_entries:
            sid = None
            for key in ("source_id", "id", "doi"):
                if is_nonempty_str(entry.get(key)):
                    sid = entry[key].strip()
                    break
            if not sid or sid in seen:
                continue
            seen.add(sid)
            sources.append({
                "source_id": sid,
                "doi": entry.get("doi", ""),
                "title": entry.get("title", ""),
                "authors": entry.get("authors", ""),
                "license": entry.get("license", ""),
                "source_hash": entry.get("source_hash", entry.get("hash", "")),
                "declared_in_manifest": True,
                "node_count": node_src.get(sid, 0),
                "edge_count": edge_src.get(sid, 0),
            })
    else:
        for sid in sorted(set(list(node_src.keys()) + list(edge_src.keys()))):
            sources.append({
                "source_id": sid,
                "declared_in_manifest": False,
                "node_count": node_src.get(sid, 0),
                "edge_count": edge_src.get(sid, 0),
            })

    # 作者提供的 change_records / uncertainty.notes（脚本不臆造科研变更）。
    author_change_records: List[Any] = []
    author_notes: List[str] = []
    if isinstance(graph.get("meta"), dict):
        meta = graph["meta"]
        cr = meta.get("change_records")
        if isinstance(cr, list):
            author_change_records = cr
        if isinstance(meta.get("uncertainty"), dict):
            notes = meta["uncertainty"].get("notes")
            if isinstance(notes, list):
                author_notes = [n for n in notes if isinstance(n, str)]
    if not author_change_records and isinstance(queries, dict) \
            and isinstance(queries.get("meta"), dict) \
            and isinstance(queries["meta"].get("change_records"), list):
        author_change_records = queries["meta"]["change_records"]

    stats = build_stats(graph, query_list, case_id)
    subgraphs = resolve_subgraphs(graph, query_list)
    status = derive_status(len(nodes), len(edges), len(query_list), case_id, validation_summary)

    if validation_summary is None:
        validation_summary = {
            "source": "export_graph",
            "status": status,
            "note": "validation.json 未提供；status 由 export_graph 按数据完整性估算",
        }

    result = build_result(case_id, status, sources, author_change_records,
                          author_notes, stats, subgraphs, validation_summary)

    out_dir.mkdir(parents=True, exist_ok=True)

    # 1) nodes.jsonl / edges.jsonl：原样导出（不改字段、不合并）。
    nodes_path = out_dir / "nodes.jsonl"
    edges_path = out_dir / "edges.jsonl"
    with nodes_path.open("w", encoding="utf-8") as fh:
        for node in nodes:
            fh.write(json.dumps(node, ensure_ascii=False) + "\n")
    with edges_path.open("w", encoding="utf-8") as fh:
        for edge in edges:
            fh.write(json.dumps(edge, ensure_ascii=False) + "\n")

    # 2) query_subgraphs.jsonl：每条查询一条，含命中节点/边与证据。
    subgraphs_path = out_dir / "query_subgraphs.jsonl"
    with subgraphs_path.open("w", encoding="utf-8") as fh:
        for sub in subgraphs:
            fh.write(json.dumps(sub, ensure_ascii=False) + "\n")

    # 3) graph_stats.json
    stats_path = out_dir / "graph_stats.json"
    stats_path.write_text(json.dumps(stats, ensure_ascii=False, indent=2), encoding="utf-8")

    # 4) result.json（最终结果，覆盖 kg_validate.py 的中间版）
    result_path = out_dir / "result.json"
    result_path.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")

    print("nodes.jsonl         -> %s" % nodes_path)
    print("edges.jsonl         -> %s" % edges_path)
    print("query_subgraphs.jsonl -> %s" % subgraphs_path)
    print("graph_stats.json    -> %s" % stats_path)
    print("result.json         -> %s" % result_path)
    print("status=%s nodes=%d edges=%d queries=%d merged=%d conflict=%d" % (
        status,
        len(nodes),
        len(edges),
        len(query_list),
        stats["conflicts_and_merges"]["merged_node_count"],
        len(stats["conflicts_and_merges"]["conflict_nodes"]) + len(stats["conflicts_and_merges"]["conflict_edges"]),
    ))
    return 0


if __name__ == "__main__":
    sys.exit(main())
