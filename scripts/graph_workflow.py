#!/usr/bin/env python3
"""Evidence-bound literature graph checks, deterministic queries and exports.

No extraction model is hidden here: an Agent reads the actual material and authors
the candidate. Mechanical checks cannot establish scientific entailment.
"""
from __future__ import annotations

import argparse
from collections import deque
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import re
import sys
import xml.etree.ElementTree as ET

VERSION = "1.0.0"
sys.dont_write_bytecode = True


def read_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def write_json(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")


def issue(code, message, path="", severity="error"):
    return {"code": code, "message": message, "path": path, "severity": severity}


def nonempty(value):
    return isinstance(value, str) and bool(value.strip())


def evidence_key(e):
    return (e.get("source_id"), e.get("paragraph_id"), e.get("quote"), e.get("char_start"))


def unique_evidence(items):
    seen, result = set(), []
    for item in items:
        key = evidence_key(item)
        if key not in seen:
            seen.add(key)
            result.append(deepcopy(item))
    return result


def bind_evidence(items, index, path, errors):
    if not isinstance(items, list) or not items:
        errors.append(issue("missing_evidence", "Each substantive item needs source evidence.", path))
        return []
    bound = []
    for i, raw in enumerate(items):
        p = f"{path}/{i}"
        if not isinstance(raw, dict):
            errors.append(issue("invalid_evidence", "Evidence must be an object.", p))
            continue
        source, para, quote = raw.get("source_id"), raw.get("paragraph_id"), raw.get("quote")
        if not nonempty(source) or not nonempty(para) or not nonempty(quote):
            errors.append(issue("invalid_evidence", "source_id, paragraph_id and an exact nonempty quote are required.", p))
            continue
        segment = index.get((source, para))
        if not segment:
            errors.append(issue("unknown_evidence", "No unique corpus segment has this source_id and paragraph_id.", p))
            continue
        text = segment["text"]
        start = raw.get("char_start")
        end = raw.get("char_end")
        if start is None and end is None:
            start = text.find(quote)
            end = start + len(quote)
        if (type(start) is not int or type(end) is not int or start < 0 or end <= start
                or text[start:end] != quote):
            errors.append(issue("quote_mismatch", "Quote/character interval does not exactly match the source segment.", p))
            continue
        location = deepcopy(segment.get("location", {}))
        if "page" in raw and raw["page"] != location.get("page"):
            errors.append(issue("fabricated_page", "Evidence page differs from the actual source location.", p))
        if "location" in raw and raw["location"] != location:
            errors.append(issue("location_mismatch", "Evidence location must match the prepared corpus, not an invented PDF page.", p))
        bound.append({"source_id": source, "paragraph_id": para, "quote": quote,
                      "char_start": start, "char_end": end, "location": location})
    return bound


def validate(corpus, candidate):
    errors, warnings = [], []
    if not isinstance(corpus, dict) or not isinstance(candidate, dict):
        return {"valid": False, "errors": [issue("invalid_document", "Corpus and graph must be JSON objects.")], "warnings": []}, None
    replay_paths = corpus.get("input_paths")
    if not isinstance(replay_paths, list) or not replay_paths or not all(nonempty(p) for p in replay_paths):
        errors.append(issue("missing_input_provenance", "Corpus needs original input_paths from prepare; rebuild it from actual files."))
    else:
        try:
            from source_adapter import prepare
            replay = prepare(replay_paths)
            for key in ("sources", "segments", "issues"):
                if replay.get(key) != corpus.get(key):
                    errors.append(issue("corpus_replay_mismatch", "Re-reading original inputs differs from saved corpus " + key + "; prepare again and rebind all affected evidence.", "corpus/" + key))
            for item in replay.get("issues", []):
                if item.get("severity") == "error":
                    errors.append(issue("source_replay_error", item.get("message", "Source re-read failed."), "corpus/input_paths"))
        except Exception as exc:
            errors.append(issue("source_replay_failure", f"Cannot re-read original sources: {type(exc).__name__}: {exc}", "corpus/input_paths"))
    index, source_ids = {}, set()
    for i, source in enumerate(corpus.get("sources", [])):
        if not isinstance(source, dict) or not nonempty(source.get("source_id")):
            errors.append(issue("invalid_source", "Corpus source lacks a source_id.", f"sources/{i}"))
            continue
        sid = source["source_id"]
        if sid in source_ids:
            errors.append(issue("duplicate_source", "Each paper source_id must be unique; formats are representations.", f"sources/{i}"))
        source_ids.add(sid)
        if source.get("metadata", {}).get("identity_basis") == "file_only":
            errors.append(issue("unconfirmed_paper_identity", "A file-only identity does not establish an independent paper. Reconcile its identity from supplied bibliographic data/manifest before claiming cross-paper coverage.", f"sources/{i}"))
        # A valid preparation binds the actual file. Recheck available primary files
        # so editing a source after prepare cannot silently preserve stale evidence.
        source_path = source.get("path")
        expected_hash = source.get("sha256")
        if source_path and expected_hash:
            real = Path(source_path)
            if real.is_file():
                actual = hashlib.sha256(real.read_bytes()).hexdigest()
                if actual != expected_hash:
                    errors.append(issue("source_changed", "Source hash changed; prepare again and rebind evidence.", f"sources/{i}"))
            else:
                errors.append(issue("source_unavailable", "Primary source path is unavailable; evidence cannot be rechecked against the original file.", f"sources/{i}"))
    ambiguous = set()
    for i, segment in enumerate(corpus.get("segments", [])):
        if not isinstance(segment, dict) or not all(nonempty(segment.get(k)) for k in ("source_id", "paragraph_id", "text")):
            errors.append(issue("invalid_segment", "Corpus segment needs source_id, paragraph_id and text.", f"segments/{i}"))
            continue
        key = (segment["source_id"], segment["paragraph_id"])
        if key in index:
            ambiguous.add(key)
            errors.append(issue("duplicate_segment", "Ambiguous source_id/paragraph_id; prepare an unambiguous corpus.", f"segments/{i}"))
        index[key] = segment
        if key[0] not in source_ids:
            errors.append(issue("orphan_segment", "Segment source_id is not declared.", f"segments/{i}"))
    for key in ambiguous:
        index.pop(key, None)
    for item in corpus.get("issues", []):
        if isinstance(item, dict) and item.get("severity") == "error":
            errors.append(issue("source_preparation_error", str(item.get("message", item)), "corpus/issues"))
        else:
            warnings.append(item)
    if not index:
        errors.append(issue("missing_material", "No readable source segments are available."))
    if len({key[0] for key in index}) < 2:
        errors.append(issue("cross_paper_insufficient", "This revised literature-graph task needs two independent paper sources; multiple formats of one paper do not qualify."))
    graph = deepcopy(candidate)
    if "status" in graph and graph["status"] not in ("success", "partial", "cannot_determine", "refused"):
        errors.append(issue("invalid_status", "status must be success, partial, cannot_determine or refused.", "status"))
    changes = graph.get("change_records", [])
    if not isinstance(changes, list) or not all(isinstance(item, dict) and bool(item) for item in changes):
        errors.append(issue("invalid_change_records", "change_records must be an array of change-record objects.", "change_records"))
    node_map, edge_map = {}, {}
    for collection in ("nodes", "edges", "alignments", "queries"):
        if not isinstance(graph.get(collection), list):
            errors.append(issue("invalid_collection", f"{collection} must be an array.", collection))
            graph[collection] = []
    if not graph["nodes"] or not graph["edges"]:
        errors.append(issue("empty_graph", "A nonempty evidence-bound graph needs nodes and edges."))
    represented = set()
    for i, node in enumerate(graph["nodes"]):
        p = f"nodes/{i}"
        if not isinstance(node, dict):
            errors.append(issue("invalid_node", "Node must be an object.", p))
            continue
        nid = node.get("id")
        if not nonempty(nid) or nid in node_map:
            errors.append(issue("duplicate_or_missing_id", "Node ID must be nonempty and unique.", p))
            continue
        node_map[nid] = node
        if not nonempty(node.get("label")) or not nonempty(node.get("type")):
            errors.append(issue("invalid_node", "Node needs label and type.", p))
        if node.get("scope") not in ("concept", "instance"):
            errors.append(issue("invalid_scope", "scope must be concept or instance.", p))
        aliases = node.get("aliases", [])
        if not isinstance(aliases, list) or not all(nonempty(x) for x in aliases):
            errors.append(issue("invalid_aliases", "aliases must be an array of nonempty strings.", p))
        node["evidence"] = bind_evidence(node.get("evidence"), index, p + "/evidence", errors)
        represented.update(e["source_id"] for e in node["evidence"])
        if node.get("scope") == "instance" and len({e["source_id"] for e in node["evidence"]}) > 1:
            errors.append(issue("cross_paper_instance", "Keep physical samples, model instances, datasets and experimental results paper-specific. Represent a shared concept separately.", p))
    available = {key[0] for key in index}
    if available - represented:
        errors.append(issue("uncovered_sources", "Graph omits readable paper sources: " + ", ".join(sorted(available - represented))))
    relation_sources = set()
    for i, edge in enumerate(graph["edges"]):
        p = f"edges/{i}"
        if not isinstance(edge, dict):
            errors.append(issue("invalid_edge", "Edge must be an object.", p))
            continue
        eid = edge.get("id")
        if not nonempty(eid) or eid in edge_map:
            errors.append(issue("duplicate_or_missing_id", "Edge ID must be nonempty and unique.", p))
            continue
        edge_map[eid] = edge
        if edge.get("source") not in node_map or edge.get("target") not in node_map:
            errors.append(issue("dangling_edge", "Edge endpoints must name existing node IDs.", p))
        if not nonempty(edge.get("type")):
            errors.append(issue("invalid_relation_type", "Edge needs a meaningful relation type.", p))
        if edge.get("attribution") not in ("author", "cited", "hypothesis"):
            errors.append(issue("invalid_attribution", "Distinguish author statements, cited reports and hypotheses.", p))
        if edge.get("strength") not in ("direct", "indirect", "uncertain"):
            errors.append(issue("invalid_strength", "strength must be direct, indirect or uncertain.", p))
        if edge.get("attribution") in ("cited", "hypothesis") and edge.get("strength") == "direct":
            errors.append(issue("promoted_evidence", "A cited report or hypothesis is not direct primary evidence.", p))
        if not isinstance(edge.get("conditions"), list) or not all(nonempty(x) for x in edge.get("conditions", [])):
            errors.append(issue("invalid_conditions", "conditions must be an array; retain paper-specific conditions and use [] when none are stated.", p))
        edge["evidence"] = bind_evidence(edge.get("evidence"), index, p + "/evidence", errors)
        relation_sources.update(e["source_id"] for e in edge["evidence"])
    if available - relation_sources:
        errors.append(issue("uncovered_relation_sources", "No substantive relation is evidenced by these readable paper sources: " + ", ".join(sorted(available - relation_sources)) + ". Record the coverage gap rather than inventing an edge."))
    review = graph.get("semantic_review", {})
    if not isinstance(review, dict) or review.get("reviewed") is not True or not nonempty(review.get("notes")):
        errors.append(issue("missing_semantic_review", "Agent must review mentions, direction, conditions, attribution and conflicts; exact quotes alone do not prove entailment."))
        review = {}
    reviewed_edges = {}
    for item in review.get("edges", []) if isinstance(review.get("edges", []), list) else []:
        if isinstance(item, dict) and nonempty(item.get("edge_id")):
            if item["edge_id"] in reviewed_edges:
                errors.append(issue("duplicate_edge_review", "Each edge should have one semantic review record."))
            reviewed_edges[item["edge_id"]] = item
    for eid in edge_map:
        item = reviewed_edges.get(eid, {})
        if item.get("entailed") is not True or not nonempty(item.get("notes")):
            errors.append(issue("unreviewed_edge", f"Review {eid}: verify quoted support for its direction, attribution and conditions."))
    for eid in reviewed_edges.keys() - edge_map.keys():
        errors.append(issue("unknown_edge_review", f"Semantic review refers to unknown edge {eid}."))
    for i, item in enumerate(graph["alignments"]):
        p = f"alignments/{i}"
        if not isinstance(item, dict):
            errors.append(issue("invalid_alignment", "Alignment must be an object.", p))
            continue
        left, right = item.get("left"), item.get("right")
        if left not in node_map or right not in node_map or left == right:
            errors.append(issue("invalid_alignment", "Alignment must compare two distinct existing node IDs.", p))
            continue
        if item.get("decision") not in ("merge", "keep_separate", "uncertain") or not nonempty(item.get("reason")):
            errors.append(issue("invalid_alignment", "Record merge/keep_separate/uncertain and a substantive reason.", p))
        item["evidence"] = bind_evidence(item.get("evidence"), index, p + "/evidence", errors)
        endpoint_sources = {e["source_id"] for nid in (left, right) for e in node_map[nid]["evidence"]}
        alignment_sources = {e["source_id"] for e in item["evidence"]}
        if not endpoint_sources <= alignment_sources:
            errors.append(issue("one_sided_alignment", "Alignment evidence must cover both candidate nodes' papers.", p))
        if item.get("decision") == "merge":
            if node_map[left].get("scope") != "concept" or node_map[right].get("scope") != "concept":
                errors.append(issue("instance_merge", "Only shared concepts may merge; keep experimental instances separate.", p))
            if node_map[left].get("type") != node_map[right].get("type"):
                errors.append(issue("incompatible_merge", "Merging nodes must have the same entity type.", p))
            if item.get("canonical_id") not in (left, right):
                errors.append(issue("invalid_canonical_id", "Merge canonical_id must preserve one existing endpoint ID.", p))
    if not graph["alignments"]:
        errors.append(issue("missing_alignment_review", "Record cross-paper candidate alignment decisions, including different objects; do not force a merge."))
    coverage = graph.get("coverage")
    if not isinstance(coverage, dict) or not coverage:
        errors.append(issue("missing_coverage", "Record actual task requirements, completed scope and gaps in coverage."))
    if not isinstance(graph.get("uncertainty"), list) or not all(nonempty(x) or isinstance(x, dict) and bool(x) for x in graph.get("uncertainty", [])):
        errors.append(issue("missing_uncertainty", "uncertainty must be an array of nonempty strings/objects, including [] when no unresolved item is identified."))
    if len(graph["queries"]) < 3:
        errors.append(issue("insufficient_queries", "Provide at least three actual, distinct query definitions."))
    query_ids, query_specs = set(), set()
    for i, query in enumerate(graph["queries"]):
        p = f"queries/{i}"
        if not isinstance(query, dict):
            errors.append(issue("invalid_query", "Query must be an object.", p))
            continue
        qid = query.get("id")
        if not nonempty(qid) or qid in query_ids:
            errors.append(issue("duplicate_or_missing_id", "Query IDs must be nonempty and unique.", p))
        if nonempty(qid):
            query_ids.add(qid)
        signature = json.dumps({k: v for k, v in query.items() if k not in ("id", "question")}, sort_keys=True, ensure_ascii=False)
        if signature in query_specs:
            errors.append(issue("duplicate_query", "Changing only the ID/question does not create a distinct executed query.", p))
        query_specs.add(signature)
        qt = query.get("type")
        if qt == "neighbors":
            if query.get("node") not in node_map or query.get("direction", "out") not in ("out", "in", "both"):
                errors.append(issue("invalid_query", "neighbors needs an existing node and direction out/in/both.", p))
        elif qt in ("relation", "path"):
            if query.get("source") not in node_map or query.get("target") not in node_map:
                errors.append(issue("invalid_query", "relation/path needs existing source and target node IDs.", p))
            if qt == "path" and (type(query.get("max_hops", 3)) is not int or not 1 <= query.get("max_hops", 3) <= 8):
                errors.append(issue("invalid_query", "max_hops must be an integer between 1 and 8.", p))
        else:
            errors.append(issue("invalid_query", "Supported query types are neighbors, relation and directed path.", p))
        if "relation_type" in query and not nonempty(query["relation_type"]):
            errors.append(issue("invalid_query", "relation_type must be a nonempty string.", p))
    report = {"valid": not errors, "errors": errors, "warnings": warnings,
              "checks": {"sources": len(source_ids), "segments": len(index), "nodes": len(node_map), "edges": len(edge_map),
                         "queries": len(graph["queries"]), "scientific_entailment": "Agent-reviewed; not automatically proven"}}
    return report, graph


def canonicalize(graph):
    """Merge explicitly reviewed concepts; retain stable source IDs as redirects."""
    graph = deepcopy(graph)
    nodes = {n["id"]: n for n in graph["nodes"]}
    parent = {nid: nid for nid in nodes}

    def root(nid):
        while parent[nid] != nid:
            nid = parent[nid]
        return nid

    for item in graph["alignments"]:
        if item["decision"] == "merge":
            canonical = root(item["canonical_id"])
            other = root(item["right"] if item["canonical_id"] == item["left"] else item["left"])
            if canonical != other:
                parent[other] = canonical
    # A separate/uncertain decision cannot contradict a transitive merge.
    for item in graph["alignments"]:
        if item["decision"] != "merge" and root(item["left"]) == root(item["right"]):
            raise ValueError("Alignment decisions conflict after transitive merging: " + item["left"] + "/" + item["right"])
    merged = {}
    for nid, node in nodes.items():
        canonical = root(nid)
        if canonical not in merged:
            merged[canonical] = deepcopy(nodes[canonical])
            merged[canonical]["evidence"] = []
            merged[canonical]["aliases"] = []
            merged[canonical]["merged_from"] = []
        dest = merged[canonical]
        dest["merged_from"].append(nid)
        dest["evidence"].extend(node["evidence"])
        for alias in [node["label"]] + node.get("aliases", []):
            if alias != dest["label"] and alias not in dest["aliases"]:
                dest["aliases"].append(alias)
    for node in merged.values():
        node["evidence"] = unique_evidence(node["evidence"])
    graph["nodes"] = list(merged.values())
    graph["redirects"] = {nid: root(nid) for nid in nodes if root(nid) != nid}
    for edge in graph["edges"]:
        edge["original_endpoints"] = {"source": edge["source"], "target": edge["target"]}
        edge["source"], edge["target"] = root(edge["source"]), root(edge["target"])
    graph["schema_version"] = VERSION
    return graph


def execute_queries(graph):
    nodes = {n["id"]: n for n in graph["nodes"]}
    redirects = graph.get("redirects", {})
    resolve = lambda nid: redirects.get(nid, nid)
    results = []
    for query in graph["queries"]:
        qt = query["type"]
        edges = [e for e in graph["edges"] if "relation_type" not in query or e["type"] == query["relation_type"]]
        selected = []
        if qt == "neighbors":
            nid, direction = resolve(query["node"]), query.get("direction", "out")
            selected = [e for e in edges if (direction in ("out", "both") and e["source"] == nid)
                        or (direction in ("in", "both") and e["target"] == nid)]
            chosen_ids = {nid}
        elif qt == "relation":
            source, target = resolve(query["source"]), resolve(query["target"])
            selected = [e for e in edges if e["source"] == source and e["target"] == target]
            chosen_ids = {source, target}
        else:
            source, target = resolve(query["source"]), resolve(query["target"])
            chosen_ids = {source, target}
            queue, seen = deque([(source, [])]), {source}
            while queue:
                current, path = queue.popleft()
                if current == target and path:
                    selected = path
                    break
                if len(path) >= query.get("max_hops", 3):
                    continue
                for edge in edges:
                    if edge["source"] == current and edge["target"] not in seen:
                        seen.add(edge["target"])
                        queue.append((edge["target"], path + [edge]))
        for edge in selected:
            chosen_ids.update((edge["source"], edge["target"]))
        chosen_nodes = [deepcopy(n) for nid, n in nodes.items() if nid in chosen_ids]
        evidence = unique_evidence([e for n in chosen_nodes for e in n["evidence"]] +
                                   [e for edge in selected for e in edge["evidence"]])
        uncertainty = []
        if not selected:
            uncertainty.append("No matching supported edge/path was found in this graph. This does not prove absence in the literature.")
        elif qt == "path":
            uncertainty.append("This is a directed graph path, not proof of a transitive scientific or causal relationship.")
        if any(e["strength"] != "direct" or e["attribution"] != "author" for e in selected):
            uncertainty.append("The returned subgraph includes indirect, cited or uncertain evidence; inspect each edge.")
        results.append({"query_id": query["id"], "query": deepcopy(query), "executed": True,
                        "status": "found" if selected else "no_match", "nodes": chosen_nodes,
                        "edges": deepcopy(selected), "evidence": evidence, "uncertainty": uncertainty})
    return results


def export_graphml(path, graph):
    ns = "http://graphml.graphdrawing.org/xmlns"
    ET.register_namespace("", ns)
    tag = lambda x: "{" + ns + "}" + x
    doc = ET.Element(tag("graphml"))
    for key in ("label", "type", "scope", "evidence", "conditions", "attribution", "strength", "aliases", "merged_from", "original_endpoints"):
        ET.SubElement(doc, tag("key"), {"id": key, "for": "all", "attr.name": key, "attr.type": "string"})
    g = ET.SubElement(doc, tag("graph"), {"id": "literature_graph", "edgedefault": "directed"})
    for node in graph["nodes"]:
        elem = ET.SubElement(g, tag("node"), {"id": node["id"]})
        for key in ("label", "type", "scope", "evidence", "aliases", "merged_from"):
            if key in node:
                ET.SubElement(elem, tag("data"), {"key": key}).text = node[key] if isinstance(node[key], str) else json.dumps(node[key], ensure_ascii=False)
    for edge in graph["edges"]:
        elem = ET.SubElement(g, tag("edge"), {"id": edge["id"], "source": edge["source"], "target": edge["target"]})
        for key in ("type", "evidence", "conditions", "attribution", "strength", "original_endpoints"):
            ET.SubElement(elem, tag("data"), {"key": key}).text = edge[key] if isinstance(edge[key], str) else json.dumps(edge[key], ensure_ascii=False)
    ET.indent(doc, space="  ")
    ET.ElementTree(doc).write(path, encoding="utf-8", xml_declaration=True)


SCHEMA_KEYS = {"type", "properties", "required", "additionalProperties", "items", "minItems", "maxItems", "enum", "const", "anyOf", "oneOf", "allOf", "minimum", "maximum", "minLength", "maxLength", "pattern", "description", "title", "$schema", "$id", "$defs", "definitions", "$ref"}


def contract_errors(value, schema):
    """Fail-closed, documented subset of JSON Schema. No external dependency."""
    errors = []
    root = schema

    def inspect(sub, path, refs):
        if isinstance(sub, bool):
            return
        if not isinstance(sub, dict):
            errors.append(issue("unsupported_contract", "Contract must be a JSON Schema object/boolean.", path))
            return
        for key in sub.keys() - SCHEMA_KEYS:
            errors.append(issue("unsupported_contract", "Unsupported JSON Schema keyword: " + key, path))
        if "$ref" in sub:
            ref = sub["$ref"]
            if not isinstance(ref, str) or not ref.startswith("#/") or ref in refs:
                errors.append(issue("unsupported_contract", "Only acyclic local JSON references are supported.", path))
            else:
                try:
                    target = root
                    for part in ref[2:].split("/"):
                        target = target[part.replace("~1", "/").replace("~0", "~")]
                    inspect(target, path + "/$ref", refs | {ref})
                except (KeyError, TypeError):
                    errors.append(issue("invalid_contract", "Unresolved local schema reference.", path))
        for key in ("properties", "$defs", "definitions"):
            if key in sub:
                if not isinstance(sub[key], dict):
                    errors.append(issue("invalid_contract", key + " must be an object.", path))
                else:
                    for name, child in sub[key].items():
                        inspect(child, path + "/" + key + "/" + name, refs)
        for key in ("items", "additionalProperties"):
            if key in sub:
                inspect(sub[key], path + "/" + key, refs)
        for key in ("allOf", "anyOf", "oneOf"):
            if key in sub:
                if not isinstance(sub[key], list) or not sub[key]:
                    errors.append(issue("invalid_contract", key + " must be a nonempty array.", path))
                else:
                    for i, child in enumerate(sub[key]):
                        inspect(child, path + f"/{key}/{i}", refs)
        if "type" in sub and (not isinstance(sub["type"], (str, list)) or any(t not in ("null", "boolean", "integer", "number", "string", "array", "object") for t in ([sub["type"]] if isinstance(sub["type"], str) else sub["type"]))):
            errors.append(issue("invalid_contract", "Invalid schema type.", path))
        if "required" in sub and (not isinstance(sub["required"], list) or not all(isinstance(k, str) for k in sub["required"])):
            errors.append(issue("invalid_contract", "required must list property names.", path))
        if "pattern" in sub:
            try:
                re.compile(sub["pattern"])
            except (re.error, TypeError):
                errors.append(issue("invalid_contract", "Invalid regular expression.", path))
        for key in ("minItems", "maxItems", "minLength", "maxLength"):
            if key in sub and (type(sub[key]) is not int or sub[key] < 0):
                errors.append(issue("invalid_contract", key + " must be a nonnegative integer.", path))
        for key in ("minimum", "maximum"):
            if key in sub and type(sub[key]) not in (float, int):
                errors.append(issue("invalid_contract", key + " must be numeric.", path))
        if "enum" in sub and (not isinstance(sub["enum"], list) or not sub["enum"]):
            errors.append(issue("invalid_contract", "enum must be a nonempty array.", path))

    inspect(schema, "output_contract", set())
    if errors:
        return errors

    def equal(a, b):
        # JSON boolean is distinct from a numeric 0/1.
        if isinstance(a, bool) != isinstance(b, bool):
            return False
        if type(a) in (int, float) and type(b) in (int, float):
            return a == b
        if type(a) is not type(b):
            return False
        if isinstance(a, dict):
            return a.keys() == b.keys() and all(equal(a[k], b[k]) for k in a)
        if isinstance(a, list):
            return len(a) == len(b) and all(equal(x, y) for x, y in zip(a, b))
        return a == b

    def check(v, sub, p):
        if isinstance(sub, bool):
            return [] if sub else [issue("contract_violation", "Schema disallows this value.", p)]
        found = []
        if "$ref" in sub:
            target = root
            for part in sub["$ref"][2:].split("/"):
                target = target[part.replace("~1", "/").replace("~0", "~")]
            found.extend(check(v, target, p))
        kind = sub.get("type")
        if kind is not None:
            actual = "null" if v is None else "boolean" if isinstance(v, bool) else "integer" if isinstance(v, int) else "number" if isinstance(v, float) else "string" if isinstance(v, str) else "array" if isinstance(v, list) else "object" if isinstance(v, dict) else "unknown"
            allowed = [kind] if isinstance(kind, str) else kind
            if actual not in allowed and not (actual == "integer" and "number" in allowed):
                found.append(issue("contract_violation", "Wrong JSON type; expected " + str(kind), p))
                return found
        if "const" in sub and not equal(v, sub["const"]):
            found.append(issue("contract_violation", "Value differs from const.", p))
        if "enum" in sub and not any(equal(v, option) for option in sub["enum"]):
            found.append(issue("contract_violation", "Value is outside enum.", p))
        for key in ("anyOf", "oneOf", "allOf"):
            if key in sub:
                matches = [not check(v, child, p) for child in sub[key]]
                if not (any(matches) if key == "anyOf" else sum(matches) == 1 if key == "oneOf" else all(matches)):
                    found.append(issue("contract_violation", key + " condition failed.", p))
        if isinstance(v, dict):
            for key in sub.get("required", []):
                if key not in v:
                    found.append(issue("contract_violation", "Missing required property " + key, p))
            props = sub.get("properties", {})
            for key, val in v.items():
                if key in props:
                    found.extend(check(val, props[key], p + "/" + key))
                elif "additionalProperties" in sub:
                    found.extend(check(val, sub["additionalProperties"], p + "/" + key))
        if isinstance(v, list):
            if "minItems" in sub and len(v) < sub["minItems"] or "maxItems" in sub and len(v) > sub["maxItems"]:
                found.append(issue("contract_violation", "Array length is outside contract bounds.", p))
            if "items" in sub:
                for i, val in enumerate(v):
                    found.extend(check(val, sub["items"], p + f"/{i}"))
        if isinstance(v, str):
            if "minLength" in sub and len(v) < sub["minLength"] or "maxLength" in sub and len(v) > sub["maxLength"]:
                found.append(issue("contract_violation", "String length is outside contract bounds.", p))
            if "pattern" in sub and re.search(sub["pattern"], v) is None:
                found.append(issue("contract_violation", "String does not match pattern.", p))
        if type(v) in (int, float):
            if "minimum" in sub and v < sub["minimum"] or "maximum" in sub and v > sub["maximum"]:
                found.append(issue("contract_violation", "Number is outside contract bounds.", p))
        return found
    return check(value, schema, "result")


def finalize(corpus, candidate, out, case=None):
    out = Path(out)
    write_json(out, {"status": "partial", "reason": "Finalization started; validation has not completed.", "uncertainty": ["Not yet validated."]})
    report, bound = validate(corpus, candidate)
    if isinstance(candidate, dict) and candidate.get("status") in ("partial", "cannot_determine", "refused"):
        report["errors"].append(issue("candidate_incomplete", "Candidate explicitly declares incomplete/refused work; finalization cannot upgrade it to success.", "status"))
        report["valid"] = False
    normalized, queries = None, []
    if report["valid"]:
        try:
            normalized = canonicalize(bound)
            queries = execute_queries(normalized)
        except (KeyError, TypeError, ValueError) as exc:
            report["errors"].append(issue("graph_execution_error", str(exc)))
            report["valid"] = False
    native = {"schema_version": VERSION, "status": "success" if report["valid"] else ("cannot_determine" if not isinstance(corpus, dict) or not corpus.get("segments") else "partial"),
              "sources": corpus.get("sources", []) if isinstance(corpus, dict) else [],
              "graph": normalized or bound or {}, "query_results": queries,
              "coverage": candidate.get("coverage", {}) if isinstance(candidate, dict) and isinstance(candidate.get("coverage"), dict) else {},
              "uncertainty": candidate.get("uncertainty", []) if isinstance(candidate, dict) and isinstance(candidate.get("uncertainty"), list) else [],
              "change_records": [{"action": "canonicalize", "redirects": normalized.get("redirects", {})}] if normalized else [],
              "validation": report,
              "limitations": ["Exact quote and structural checks do not automatically prove scientific entailment."]}
    if isinstance(candidate, dict) and "case_id" in candidate:
        native["case_id"] = candidate["case_id"]
    if isinstance(candidate, dict) and isinstance(candidate.get("change_records", []), list):
        native["change_records"] = deepcopy(candidate.get("change_records", [])) + native["change_records"]
    if case is not None:
        if not isinstance(case, dict) or "case_id" not in case:
            report["errors"].append(issue("invalid_case", "Actual case.json must contain case_id."))
        else:
            native["case_id"] = case["case_id"]
        if isinstance(case, dict) and "output_contract" in case:
            contract = case["output_contract"]
            if isinstance(contract, dict) and set(contract) == {"schema"}:
                contract = contract["schema"]
            actual = candidate.get("contract_result") if isinstance(candidate, dict) else None
            if not isinstance(actual, dict):
                report["errors"].append(issue("missing_contract_result", "Agent must author contract_result from the actual output contract and supported findings."))
            else:
                actual = deepcopy(actual)
                if "case_id" in actual and actual["case_id"] != case.get("case_id"):
                    report["errors"].append(issue("case_id_mismatch", "contract_result case_id differs from the actual case."))
                actual["case_id"] = case.get("case_id")
                report["errors"].extend(contract_errors(actual, contract))
            report["valid"] = not report["errors"]
            report["contract_validation"] = "passed_supported_subset" if report["valid"] else "failed_or_unsupported"
            if report["valid"]:
                native["status"] = "success"
                final = actual
            else:
                native["status"] = "partial"
                native["unvalidated_contract_draft"] = actual
                final = native
        else:
            report["errors"].append(issue("missing_output_contract", "Supplied case has no output_contract; do not guess its formal result shape."))
            report["valid"] = False
            native["status"] = "partial"
            final = native
    else:
        final = native
    if report["errors"]:
        report["valid"] = False
        declared_status = candidate.get("status") if isinstance(candidate, dict) else None
        native["status"] = declared_status if declared_status in ("partial", "cannot_determine", "refused") else "cannot_determine" if not isinstance(corpus, dict) or not corpus.get("segments") else "partial"
        if not native["uncertainty"]:
            native["uncertainty"] = [e["message"] for e in report["errors"]]
        final = native
    write_json(out.parent / "graph.json", normalized or bound or {})
    write_json(out.parent / "query_results.json", queries)
    write_json(out.parent / "validation.json", report)
    write_json(out.parent / "workflow_result.json", native)
    if normalized:
        export_graphml(out.parent / "graph.graphml", normalized)
    elif (out.parent / "graph.graphml").is_file():
        (out.parent / "graph.graphml").unlink()
    write_json(out, final)
    return report


def build_parser():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--version", action="version", version=VERSION)
    sub = parser.add_subparsers(dest="command", required=True)
    prepare = sub.add_parser("prepare", help="Read real materials; no automatic scientific extraction.")
    prepare.add_argument("--source", action="append", required=True)
    prepare.add_argument("--out", required=True)
    for command in ("verify", "finalize"):
        p = sub.add_parser(command)
        p.add_argument("--corpus", required=True)
        p.add_argument("--graph", required=True)
        p.add_argument("--out", required=True)
        if command == "finalize":
            p.add_argument("--case")
    return parser


def main(argv=None):
    args = build_parser().parse_args(argv)
    try:
        if args.command == "prepare":
            from source_adapter import prepare
            corpus = prepare(args.source)
            write_json(args.out, corpus)
            failed = any(isinstance(i, dict) and i.get("severity") == "error" for i in corpus.get("issues", []))
            print(json.dumps({"status": corpus.get("status"), "sources": len(corpus.get("sources", [])), "segments": len(corpus.get("segments", [])), "output": args.out}, ensure_ascii=False))
            return 2 if failed or not corpus.get("segments") else 0
        corpus, graph = read_json(args.corpus), read_json(args.graph)
        if args.command == "verify":
            report, bound = validate(corpus, graph)
            if report["valid"]:
                try:
                    resolved = canonicalize(bound)
                    execute_queries(resolved)
                except (KeyError, TypeError, ValueError) as exc:
                    report["errors"].append(issue("graph_execution_error", str(exc)))
                    report["valid"] = False
            write_json(args.out, report)
        else:
            case = read_json(args.case) if args.case else None
            report = finalize(corpus, graph, args.out, case)
        print(json.dumps({"valid": report["valid"], "errors": len(report["errors"]), "warnings": len(report["warnings"]), "output": args.out}, ensure_ascii=False))
        return 0 if report["valid"] else 2
    except Exception as exc:
        error = issue("runtime_failure", f"{type(exc).__name__}: {exc}")
        failure = {"status": "cannot_determine", "failure_kind": "runtime_failure", "errors": [error],
                   "uncertainty": ["Execution failed; inspect inputs and repair the reported issue before using the result."]}
        try:
            write_json(args.out, failure)
        except OSError:
            pass
        print(json.dumps(failure, ensure_ascii=False), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
