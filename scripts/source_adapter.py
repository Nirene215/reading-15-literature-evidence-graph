"""Read supplied literature files without assigning scientific meaning to their text.

Python 3.10+. All adapters use the standard library except PDF (optional pypdf).
prepare(paths) returns the evidence corpus consumed by graph_workflow.py.
"""
from __future__ import annotations

import hashlib
import json
import re
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

VERSION = "1.0.0"
MAX_BYTES = 32 * 1024 * 1024
TEXT_KEYS = ("text", "content", "paragraph_text", "full_text")
ID_KEYS = ("source_id", "paper_id", "document_id", "article_id")
CHILD_KEYS = ("paragraphs", "segments", "chunks", "sections", "body", "abstract", "fulltext")
DOC_KEYS = ("papers", "documents", "articles", "sources", "materials")
METADATA_KEYS = ("doi", "title", "authors", "license", "url", "publication_year")


def _hash(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def _doi(value: Any) -> str:
    if not isinstance(value, str):
        return ""
    return re.sub(r"^(?:https?://(?:dx\.)?doi\.org/|doi\s*:\s*)", "", value.strip(), flags=re.I).strip().lower()


def _sid(obj: dict) -> str:
    return next((str(obj[key]).strip() for key in ID_KEYS if obj.get(key) is not None and str(obj[key]).strip()), "")


def _metadata(obj: dict) -> dict:
    result = {}
    for candidate in (obj.get("metadata"), obj):
        if isinstance(candidate, dict):
            result.update({key: candidate[key] for key in METADATA_KEYS if candidate.get(key) is not None})
    if result.get("doi"):
        result["doi"] = _doi(result["doi"])
    return result


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


class _Corpus:
    def __init__(self) -> None:
        self.sources: dict[str, dict] = {}
        self.segments: dict[tuple[str, str], dict] = {}
        self.issues: list[dict] = []
        self.by_doi: dict[str, str] = {}
        self.aliases: dict[str, str] = {}
        self.manifest_records: list[dict] = []
        self.path_records: dict[str, list[dict]] = {}
        self.sequence: dict[str, int] = {}
        self.current_path = ""
        self.current_hash = ""
        self._unconfirmed: set[str] = set()

    def issue(self, code: str, message: str, severity: str = "warning", **extra: Any) -> None:
        row = {"code": code, "message": message, "severity": severity, "path": self.current_path}
        row.update(extra)
        if row not in self.issues:
            self.issues.append(row)

    def identity(self, hint: str, metadata: dict, *, allow_path: bool = True) -> str:
        """Resolve only explicit IDs, DOIs and manifest file mappings, never labels."""
        md = dict(metadata)
        doi = _doi(md.get("doi"))
        records = []
        for rec in self.manifest_records:
            if hint and _sid(rec) == hint or doi and _doi(_metadata(rec).get("doi")) == doi:
                records.append(rec)
        if not records and allow_path:
            candidates = self.path_records.get(Path(self.current_path).name, [])
            if len(candidates) == 1:
                records = candidates
        if len(records) > 1:
            identities = {(_sid(x), _doi(_metadata(x).get("doi"))) for x in records}
            if len(identities) > 1:
                self.issue("manifest_identity_ambiguous", "Multiple manifest entries match; identity is not guessed.", "error")
                records = []
        if records:
            rec = records[0]
            rec_md = _metadata(rec)
            rec_doi = _doi(rec_md.get("doi"))
            if doi and rec_doi and doi != rec_doi:
                self.issue("manifest_doi_conflict", "File and manifest declare different DOIs.", "error", declared_doi=doi, manifest_doi=rec_doi)
            else:
                md = {**rec_md, **md}
                doi = doi or rec_doi
                hint = hint or _sid(rec)
        if hint in self.aliases:
            existing = self.sources[self.aliases[hint]]
            old_doi = _doi(existing["metadata"].get("doi"))
            if doi and old_doi and doi != old_doi:
                self.issue("source_id_doi_conflict", "One source_id refers to two different DOIs; kept as distinct sources.", "error", source_id=hint, doi=doi, existing_doi=old_doi)
                hint = hint + "~doi-" + _hash(doi.encode())[:10]
            elif doi and doi in self.by_doi and self.by_doi[doi] != self.aliases[hint]:
                self.issue("identity_collision", "Explicit source ID and DOI map to inconsistent existing papers.", "error", source_id=hint)
                hint = hint + "~doi-" + _hash(doi.encode())[:10]
        canonical = self.by_doi.get(doi) if doi else None
        canonical = canonical or self.aliases.get(hint) or hint or ("doi:" + doi if doi else "file:" + self.current_hash[:16])
        if not hint and not doi and canonical not in self._unconfirmed:
            self.issue("unconfirmed_paper_identity", "No explicit paper ID/DOI/manifest mapping; file identity requires manual resolution before claiming distinct papers.", source_id=canonical)
            self._unconfirmed.add(canonical)
        identity_basis = "doi" if doi else "manifest" if records else "declared_id" if hint else "file_only"
        md["identity_basis"] = identity_basis
        md["identity_note"] = "A declared paper ID is retained; independent publication identity must be checked against supplied bibliographic sources." if identity_basis == "declared_id" else "Identity follows the supplied DOI/manifest; its scientific contents are not externally verified." if identity_basis in ("doi", "manifest") else "File identity alone does not establish an independent paper."
        if canonical not in self.sources:
            self.sources[canonical] = {"source_id": canonical, "path": self.current_path, "sha256": self.current_hash, "status": "empty", "metadata": md, "representations": []}
        else:
            old_md = self.sources[canonical]["metadata"]
            for key, value in md.items():
                if key in old_md and old_md[key] != value:
                    self.issue("metadata_conflict", f"Different declared {key} values for one paper; first value retained and conflict recorded.", source_id=canonical, field=key, existing=old_md[key], incoming=value)
                else:
                    old_md[key] = value
        if hint:
            self.aliases[hint] = canonical
        if doi:
            self.by_doi[doi] = canonical
        self.representation(canonical, "empty")
        return canonical

    def representation(self, sid: str, status: str) -> None:
        src = self.sources[sid]
        row = next((x for x in src["representations"] if x["path"] == self.current_path), None)
        if row is None:
            row = {"path": self.current_path, "sha256": self.current_hash, "status": status}
            src["representations"].append(row)
        if status != "empty" or row["status"] == "empty":
            row["status"] = status
        states = {x["status"] for x in src["representations"]}
        src["status"] = "ok" if "ok" in states else status

    def add(self, sid: str, pid: str, text: str, location: dict) -> None:
        if not isinstance(text, str) or not text.strip():
            return
        self.sequence[sid] = self.sequence.get(sid, 0) + 1
        if not pid:
            pid = f"generated-{self.sequence[sid]:05d}"
            location["generated"] = True
        location = {"kind": "paragraph", "generated": False, "path": self.current_path, **location}
        key = (sid, pid)
        if key in self.segments:
            old = self.segments[key]
            if old["text"] == text:
                old.setdefault("alternate_locations", []).append(location)
                self.issue("duplicate_representation", "Identical paragraph from another representation was deduplicated.", source_id=sid, paragraph_id=pid)
                self.representation(sid, "ok")
                return
            new_pid = pid + "~variant-" + _hash(text.encode("utf-8"))[:10]
            self.issue("paragraph_representation_conflict", "The same paper/paragraph ID has different text. Alternate text has a variant ID; inspect original files before citing divergent content.", source_id=sid, paragraph_id=pid, variant_id=new_pid)
            location["original_paragraph_id"] = pid
            location["representation_variant"] = True
            pid = new_pid
            key = (sid, pid)
        self.segments[key] = {"source_id": sid, "paragraph_id": pid, "text": text, "location": location}
        self.representation(sid, "ok")

    def manifest(self, data: Any) -> bool:
        def collect(value: Any) -> list[dict]:
            if isinstance(value, list):
                return [x for x in value if isinstance(x, dict)]
            if isinstance(value, dict):
                for key in ("sources", "papers", "documents", "articles", "corpus"):
                    if key in value:
                        return collect(value[key])
                if _sid(value) or _metadata(value).get("doi"):
                    return [value]
            return []
        rows = collect(data)
        for rec in rows:
            if not (_sid(rec) or _metadata(rec).get("doi")):
                continue
            self.manifest_records.append(rec)
            for filename, expected_hash in _file_entries(rec):
                entry = dict(rec)
                entry["_expected_sha256"] = expected_hash
                entry["_filename"] = filename
                self.path_records.setdefault(Path(filename).name, []).append(entry)
        if not rows:
            self.issue("unsupported_manifest", "Manifest has no identifiable paper records.", "error")
        return bool(rows)

    def json(self, data: Any) -> None:
        found = [0]
        def walk(value: Any, inherited_sid: str = "", inherited_md: dict | None = None, locator: str = "$", section: str = "") -> None:
            if isinstance(value, list):
                for index, child in enumerate(value):
                    walk(child, inherited_sid, inherited_md, f"{locator}[{index}]", section)
                return
            if isinstance(value, str):
                # Strings are body text only beneath an explicitly selected text container.
                if value.strip():
                    sid = self.identity(inherited_sid, inherited_md or {}, allow_path=False)
                    self.add(sid, "", value, {"json_pointer": locator, "section": section})
                    found[0] += 1
                return
            if not isinstance(value, dict):
                return
            local_sid = _sid(value)
            local_md = _metadata(value)
            sid_hint = local_sid or inherited_sid
            md = dict(inherited_md or {})
            # A child with its own ID/DOI is its own paper; root primary metadata
            # must not bleed into secondary paragraphs in an aggregate index.
            if local_sid and inherited_sid and local_sid != inherited_sid:
                md = {}
            elif local_md.get("doi") and md.get("doi") and local_md["doi"] != md["doi"]:
                md = {}
                sid_hint = local_sid
            md.update(local_md)
            this_section = str(value.get("section") or value.get("section_title") or section)
            text = next((value[k] for k in TEXT_KEYS if isinstance(value.get(k), str)), None)
            if text is not None:
                # A mixed-source aggregate's root bibliography belongs only to
                # its matching root paper. ID-less root metadata never propagates
                # through a collection of explicitly identified paragraphs.
                sid = self.identity(sid_hint, md, allow_path=not bool(local_sid and inherited_sid and local_sid != inherited_sid))
                pid = str(value.get("paragraph_id") or value.get("paragraphId") or value.get("pid") or value.get("id") or "")
                loc = {"json_pointer": locator, "section": this_section}
                for key in ("table_id", "figure_id", "formula_id"):
                    if value.get(key) is not None:
                        loc[key] = value[key]
                if isinstance(value.get("location"), dict):
                    loc["original_locator"] = value["location"]
                self.add(sid, pid, text, loc)
                found[0] += 1
            document_children = [(key, value[key]) for key in DOC_KEYS if isinstance(value.get(key), (list, dict))]
            if document_children:
                for key, child in document_children:
                    walk(child, "", {}, f"{locator}.{key}", "")
            for key in CHILD_KEYS:
                if isinstance(value.get(key), (list, dict, str)):
                    child = value[key]
                    # When an ID-less aggregate supplies several explicit IDs,
                    # its top-level DOI/title/authors cannot identify all of them.
                    child_md = md
                    if not sid_hint and isinstance(child, list) and any(isinstance(x, dict) and _sid(x) for x in child):
                        child_md = {}
                        if md:
                            self.issue("aggregate_root_metadata_not_inherited", "Root bibliography is not assigned to explicitly identified child papers.")
                    walk(child, sid_hint, child_md, f"{locator}.{key}", this_section)
            # Some formats use content as nested sections instead of scalar text.
            if isinstance(value.get("content"), (list, dict)):
                walk(value["content"], sid_hint, md, f"{locator}.content", this_section)
        walk(data)
        if not found[0]:
            self.issue("unsupported_json_structure", "No supported paragraph/body fields were found; arbitrary JSON was not treated as paper text.", "error")

    def plain(self, text: str) -> None:
        md, hint = {}, ""
        for line in text.splitlines()[:30]:
            match = re.match(r"^\s*(source_id|paper_id|doi|title|license)\s*:\s*(.+?)\s*$", line, re.I)
            if match:
                key, val = match.group(1).lower(), match.group(2).strip().strip("\"'")
                if key in ID_KEYS:
                    hint = val
                else:
                    md[key] = val
        sid = self.identity(hint, md)
        if not text.strip():
            self.issue("empty_text", "Input has no non-whitespace text.", "error", source_id=sid)
            return
        for index, match in enumerate(re.finditer(r"\S.*?(?=\r?\n[ \t]*\r?\n|\Z)", text, re.S), 1):
            self.add(sid, f"text-p{index:05d}", match.group(), {"generated": True, "kind": "text", "start_line": text.count("\n", 0, match.start()) + 1})

    def xml(self, text: str) -> None:
        root = ET.fromstring(text)
        md, hint = {}, ""
        # Only the main article's front metadata identifies this paper. DOI/title
        # elements in references and nested sub-articles do not identify it.
        front = next((el for el in root if _local(el.tag) == "front"), None)
        article_meta = next((el for el in front if _local(el.tag) == "article-meta"), None) if front is not None else None
        for el in article_meta.iter() if article_meta is not None else []:
            tag = _local(el.tag)
            if tag == "article-id" and el.attrib.get("pub-id-type", "").lower() == "doi":
                md["doi"] = "".join(el.itertext()).strip()
            elif tag == "article-id" and el.attrib.get("pub-id-type", "").lower() in ("publisher-id", "pmc") and not hint:
                hint = "".join(el.itertext()).strip()
            elif tag == "article-title" and "title" not in md:
                md["title"] = "".join(el.itertext()).strip()
            elif tag == "license" and "license" not in md:
                md["license"] = "".join(el.itertext()).strip()
        if article_meta is not None:
            authors = []
            for el in article_meta.iter():
                if _local(el.tag) == "contrib" and el.attrib.get("contrib-type", "author") == "author":
                    name = next((x for x in el if _local(x.tag) in ("name", "string-name", "collab")), None)
                    if name is not None:
                        authors.append(" ".join(t.strip() for t in name.itertext() if t.strip()))
            if authors:
                md["authors"] = authors
        sid = self.identity(hint, md)
        has_formula = any(_local(el.tag) in ("inline-formula", "disp-formula", "sup", "sub") for el in root.iter())
        if has_formula:
            self.issue("xml_formula_linearized", "XML formula/superscript/subscript text is linearized. Inspect the original XML for formula semantics and do not infer missing numbers.", source_id=sid)
        count = [0]
        def visit(el: ET.Element, section: str = "", in_reference: bool = False) -> None:
            tag = _local(el.tag)
            if tag == "sub-article":
                self.issue("xml_sub_article_not_extracted", "Nested sub-article was not assigned to the parent paper; supply it independently with its own identity.", source_id=sid)
                return
            in_reference = in_reference or tag in ("ref-list", "ref")
            if tag == "sec":
                title = next((c for c in el if _local(c.tag) == "title"), None)
                section = "".join(title.itertext()).strip() if title is not None else section
            if tag == "p" and not in_reference:
                raw = "".join(el.itertext()).strip()
                if raw:
                    count[0] += 1
                    pid = el.attrib.get("id") or el.attrib.get("{http://www.w3.org/XML/1998/namespace}id") or ""
                    self.add(sid, pid, raw, {"kind": "jats", "section": section, "generated": not bool(pid), "xml_element": "p"})
            for child in el:
                visit(child, section, in_reference)
        visit(root)
        if not count[0]:
            self.issue("xml_no_paragraphs", "XML contains no supported non-reference p elements.", "error", source_id=sid)

    def pdf(self, path: Path) -> None:
        try:
            from pypdf import PdfReader
        except ImportError:
            sid = self.identity("", {})
            self.representation(sid, "dependency_missing")
            self.issue("pdf_dependency_missing", "PDF requires pypdf; supply/install that dependency or use a provided text representation.", "error", source_id=sid)
            return
        reader = PdfReader(path)
        if reader.is_encrypted and not reader.decrypt(""):
            sid = self.identity("", {})
            self.representation(sid, "encrypted")
            self.issue("pdf_encrypted", "Encrypted PDF could not be read without a password.", "error", source_id=sid)
            return
        sid = self.identity("", {})
        for page_no, page in enumerate(reader.pages, 1):
            text = page.extract_text() or ""
            if not text.strip():
                self.issue("pdf_page_needs_ocr", "PDF page has no extractable text; OCR was not performed.", "error", source_id=sid, page=page_no)
            else:
                for part_no, part in enumerate(re.split(r"\n\s*\n", text), 1):
                    if part.strip():
                        self.add(sid, f"pdf-p{page_no:04d}-{part_no:03d}", part, {"kind": "pdf", "page": page_no, "page_type": "physical_pdf_1based", "generated": True})
        if not any(x[0] == sid for x in self.segments):
            self.representation(sid, "needs_ocr" if len(reader.pages) else "empty")


def _file_entries(rec: dict) -> list[tuple[str, str]]:
    """Read common manifest path entries; hashes are checked, not trusted."""
    entries: list[tuple[str, str]] = []
    def visit(value: Any, inherited_hash: str = "") -> None:
        if isinstance(value, str):
            if re.search(r"\.(?:json|md|txt|xml|pdf)$", value, re.I):
                entries.append((value, inherited_hash))
        elif isinstance(value, list):
            for item in value:
                visit(item, inherited_hash)
        elif isinstance(value, dict):
            sha = value.get("sha256") or value.get("source_sha256") or value.get("hash") or inherited_hash
            for key in ("path", "file", "filename", "text_file", "json_file", "markdown_file", "xml_file", "pdf_file", "files", "artifacts", "representations"):
                if key in value:
                    child = value[key]
                    if key in ("files", "artifacts", "representations") and isinstance(child, dict):
                        for entry in child.values():
                            visit(entry, sha)
                    else:
                        visit(child, sha)
    visit(rec)
    return entries


def prepare(paths: list[str | Path]) -> dict:
    """Build an exact-quote evidence corpus from explicitly supplied local files.

    Unsupported/missing inputs are diagnostics, not fabricated text. Warnings
    require the agent's review; errors force overall partial/cannot_determine.
    """
    corpus = _Corpus()
    inputs: list[tuple[Path, bytes | None, Any]] = []
    seen: set[str] = set()
    for item in paths:
        path = Path(item)
        absolute = str(path.resolve())
        if absolute in seen:
            continue
        seen.add(absolute)
        corpus.current_path = absolute
        corpus.current_hash = _hash(absolute.encode("utf-8"))
        try:
            if path.stat().st_size > MAX_BYTES:
                raise ValueError(f"File exceeds {MAX_BYTES} bytes")
            raw = path.read_bytes()
            corpus.current_hash = _hash(raw)
            parsed = json.loads(raw.decode("utf-8-sig")) if path.suffix.lower() == ".json" else None
            inputs.append((path, raw, parsed))
        except (OSError, UnicodeError, ValueError) as exc:
            sid = corpus.identity("", {}, allow_path=False)
            status = "missing" if isinstance(exc, FileNotFoundError) else "invalid" if isinstance(exc, (ValueError, UnicodeError)) else "unreadable"
            corpus.representation(sid, status)
            corpus.issue("input_" + status, str(exc), "error", source_id=sid)
    # Load manifests first, regardless of CLI order. No undeclared files are read.
    manifests: set[str] = set()
    for path, raw, parsed in inputs:
        if "manifest" in path.stem.lower() and path.suffix.lower() == ".json":
            corpus.current_path, corpus.current_hash = str(path.resolve()), _hash(raw)
            corpus.manifest(parsed)
            manifests.add(str(path.resolve()))
    for path, raw, parsed in inputs:
        absolute = str(path.resolve())
        if absolute in manifests:
            continue
        corpus.current_path, corpus.current_hash = absolute, _hash(raw)
        for rec in corpus.path_records.get(path.name, []):
            expected = rec.get("_expected_sha256")
            if expected and str(expected).lower().removeprefix("sha256:") != corpus.current_hash:
                corpus.issue("manifest_hash_mismatch", "Actual file SHA-256 differs from the supplied manifest.", "error", expected_sha256=expected, actual_sha256=corpus.current_hash)
        try:
            ext = path.suffix.lower()
            if ext == ".pdf":
                corpus.pdf(path)
            elif ext == ".json":
                corpus.json(parsed)
            elif ext in (".xml", ".jats", ".nxml"):
                corpus.xml(raw.decode("utf-8-sig"))
            elif ext in (".txt", ".md", ".markdown"):
                corpus.plain(raw.decode("utf-8-sig"))
            else:
                sid = corpus.identity("", {})
                corpus.representation(sid, "unsupported")
                corpus.issue("unsupported_format", f"Unsupported suffix {ext!r}; no text was invented.", "error", source_id=sid)
        except Exception as exc:
            # Parse errors are recorded in a saved corpus so the caller can write
            # a partial deliverable. Do not swallow process-control exceptions.
            sid = corpus.identity("", {})
            corpus.representation(sid, "parse_failed")
            corpus.issue("parse_failed", f"{type(exc).__name__}: {exc}", "error", source_id=sid)
    has_errors = any(issue["severity"] == "error" for issue in corpus.issues)
    status = "cannot_determine" if not corpus.segments else "partial" if has_errors else "success"
    if not paths:
        corpus.issue("no_inputs", "No input material paths were supplied.", "error")
    return {"schema_version": VERSION, "status": status, "input_paths": [str(Path(item).resolve()) for item in paths], "sources": list(corpus.sources.values()), "segments": list(corpus.segments.values()), "issues": corpus.issues, "source_aliases": corpus.aliases}
