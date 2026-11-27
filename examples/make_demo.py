"""Generate a clearly synthetic graph candidate for the two teaching texts.

This is an interface demonstration, never an answer generator for real papers.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path


def make_graph() -> dict:
    root = Path(__file__).resolve().parent
    papers = {key: json.loads((root / f"demo-{key}.json").read_text(encoding="utf-8")) for key in ("a", "b")}

    def evidence(key, number):
        para = papers[key]["paragraphs"][number - 1]
        return {"source_id": papers[key]["source_id"], "paragraph_id": para["paragraph_id"], "quote": para["text"]}

    nodes = []
    edges = []
    reviews = []
    for key, temperature, score in (("a", "20 C", "0.82"), ("b", "40 C", "0.76")):
        nodes.extend([
            {"id": f"method-{key}", "label": "beam fitting", "type": "method", "scope": "concept", "aliases": ["BF"], "evidence": [evidence(key, 1)]},
            {"id": f"sample-{key}", "label": f"Alpha in Study {key.upper()}", "type": "material", "scope": "instance", "aliases": ["Alpha"], "evidence": [evidence(key, 2)]},
            {"id": f"finding-{key}", "label": f"score {score} in Study {key.upper()}", "type": "finding", "scope": "instance", "aliases": [], "evidence": [evidence(key, 2)]},
        ])
        conditions = [f"Study {key.upper()}", temperature, f"test set {key.upper()}"]
        for rel, target in (("uses", f"method-{key}"), ("has_finding", f"finding-{key}")):
            edge_id = f"{rel}-{key}"
            edges.append({"id": edge_id, "source": f"sample-{key}", "target": target, "type": rel,
                          "conditions": conditions, "evidence": [evidence(key, 2)], "attribution": "author", "strength": "direct"})
            reviews.append({"edge_id": edge_id, "entailed": True, "notes": f"Synthetic paragraph {key}-p2 explicitly states the sample's method and score, scoped to {', '.join(conditions)}."})
    return {
        "schema_version": "1.0", "case_id": "synthetic-teaching-demo", "status": "success",
        "nodes": nodes, "edges": edges,
        "alignments": [
            {"left": "method-a", "right": "method-b", "canonical_id": "method-a", "decision": "merge",
             "reason": "Both texts explicitly define BF as the general beam fitting method; this merges only a method concept.", "evidence": [evidence("a", 1), evidence("b", 1)]},
            {"left": "sample-a", "right": "sample-b", "decision": "keep_separate",
             "reason": "Study B explicitly identifies distinct physical specimens. The studies use different temperatures and test sets.", "evidence": [evidence("a", 2), evidence("b", 2), evidence("b", 3)]},
        ],
        "queries": [
            {"id": "q1-method-users", "type": "neighbors", "node": "method-a", "direction": "in", "relation_type": "uses"},
            {"id": "q2-study-a-finding", "type": "path", "source": "sample-a", "target": "finding-a", "max_hops": 2},
            {"id": "q3-no-direct-comparison", "type": "relation", "source": "sample-a", "target": "sample-b", "relation_type": "outperforms"},
        ],
        "coverage": {"sources": ["demo-a", "demo-b"], "topic": "Synthetic method use and source-specific findings", "limitations": ["Not an exhaustive extraction or scientific benchmark."]},
        "uncertainty": ["No direct comparison supports outperforms between the samples; distinct test sets prevent ranking from the reported scores.", "No graph edge means no recorded supported relation, not proof of absence."],
        "semantic_review": {"reviewed": True, "notes": "Manually reviewed against the two synthetic texts. No real scientific claims or platform scores.", "edges": reviews},
        "change_records": [{"action": "create", "reason": "Original synthetic teaching demo; no prior graph."}],
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(make_graph(), ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(args.out)


if __name__ == "__main__":
    main()
