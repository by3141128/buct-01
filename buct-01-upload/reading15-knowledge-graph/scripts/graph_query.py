#!/usr/bin/env python3
"""Execute declared graph queries and check resolvable evidence (stdlib only).

Reads graph.json and queries.json, resolves every result_subgraph node/edge and
every evidence ref, and exports query_results.jsonl. No facts are inferred.
"""
import argparse
import datetime
import json
import os
import sys


def load(path):
    with open(path, "r", encoding="utf-8-sig") as f:
        return json.load(f)


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--graph", required=True)
    ap.add_argument("--queries", required=True)
    ap.add_argument("--case")
    ap.add_argument("--outdir", required=True)
    args = ap.parse_args()
    outdir = os.path.abspath(args.outdir)
    os.makedirs(outdir, exist_ok=True)
    try:
        graph = load(args.graph)
        queries_data = load(args.queries)
    except Exception as exc:
        print("输入读取失败：%s" % exc, file=sys.stderr)
        return 2
    nodes = {str(n.get("id")): n for n in graph.get("nodes", []) if isinstance(n, dict)}
    edges = {str(e.get("id")): e for e in graph.get("edges", []) if isinstance(e, dict)}
    queries = queries_data.get("queries", [])
    if not isinstance(queries, list):
        queries = []
    results, problems = [], []
    for q in queries:
        if not isinstance(q, dict):
            problems.append("queries 含非对象条目")
            continue
        qid = str(q.get("id", "")).strip()
        sub = q.get("result_subgraph", {})
        hit_nodes = [str(x) for x in sub.get("nodes", [])] if isinstance(sub, dict) else []
        hit_edges = [str(x) for x in sub.get("edges", [])] if isinstance(sub, dict) else []
        missing = [x for x in hit_nodes if x not in nodes] + [x for x in hit_edges if x not in edges]
        evidence = q.get("evidence", [])
        evidence = evidence if isinstance(evidence, list) else []
        bad_ev = []
        for ev in evidence:
            if not isinstance(ev, dict) or str(ev.get("ref", "")) not in nodes and str(ev.get("ref", "")) not in edges:
                bad_ev.append(ev if isinstance(ev, dict) else str(ev))
        row = {"id": qid, "question": q.get("question", ""), "status": q.get("status", ""),
               "resolved_nodes": len(hit_nodes) - sum(1 for x in hit_nodes if x not in nodes),
               "resolved_edges": len(hit_edges) - sum(1 for x in hit_edges if x not in edges),
               "missing_refs": missing, "evidence_count": len(evidence), "invalid_evidence": bad_ev}
        results.append(row)
        if missing:
            problems.append("查询 %s 的 result_subgraph 含无法回查的 id：%s" % (qid or "?", missing))
        if bad_ev:
            problems.append("查询 %s 的 evidence 含无法回查的 ref" % (qid or "?"))
        if len(evidence) == 0:
            problems.append("查询 %s 缺少 evidence" % (qid or "?"))
    with open(os.path.join(outdir, "query_results.jsonl"), "w", encoding="utf-8") as f:
        for row in results:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
    cid = str(queries_data.get("meta", {}).get("case_id") or graph.get("meta", {}).get("case_id") or "unknown")
    contract = graph.get("output_contract", {})
    if args.case and os.path.isfile(args.case):
        try:
            case = load(args.case)
            cid = str(case.get("case_id") or case.get("id") or cid)
            contract = case.get("output_contract", contract)
        except Exception:
            pass
    report = {"case_id": cid, "status": "passed" if not problems else "partial",
              "query_count": len(results), "problems": problems, "queries": results}
    with open(os.path.join(outdir, "query_report.json"), "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=2)
    result_path = os.path.join(outdir, "result.json")
    result = load(result_path) if os.path.isfile(result_path) else {}
    result["case_id"] = result.get("case_id") or cid
    result["status"] = "partial" if problems else result.get("status", "success")
    result.setdefault("output_contract", contract)
    result.setdefault("sources", [])
    result.setdefault("uncertainty", []).extend(x for x in problems if x not in result["uncertainty"])
    result.setdefault("change_records", []).append({"timestamp": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        "script": "graph_query.py", "action": "execute_declared_queries"})
    result["query_summary"] = report
    result.setdefault("artifacts", {}).update({"query_results": "query_results.jsonl", "query_report": "query_report.json"})
    with open(result_path, "w", encoding="utf-8") as f:
        json.dump(result, f, ensure_ascii=False, indent=2)
    print(json.dumps(report, ensure_ascii=False))
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
