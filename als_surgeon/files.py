"""Read-only Ableton Live Set inspection."""

from __future__ import annotations

import gzip
import hashlib
import json
import os
import re
import sys
import tempfile
import xml.etree.ElementTree as ET
import zlib
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable


DEFAULT_MAX_XML_MIB = 512
LIMIT = DEFAULT_MAX_XML_MIB * 1024 * 1024
SCHEMA_ATTRIBUTES = ("MajorVersion", "MinorVersion", "SchemaChangeCount", "Creator")


class AlsInspectionError(Exception):
    """A stable, user-facing error for an unreadable or invalid Live Set."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


@dataclass(frozen=True)
class Analysis:
    path: str
    sha256: str
    size_bytes: int
    mtime_ns: int
    container_format: str
    schema: dict[str, str | None]
    features: frozenset[str]

    @property
    def feature_fingerprint(self) -> str:
        digest = hashlib.sha256()
        for feature in sorted(self.features):
            digest.update(feature.encode("utf-8"))
            digest.update(b"\0")
        return digest.hexdigest()

    def to_record(self, include_features: bool = True) -> dict[str, object]:
        record: dict[str, object] = {
            "path": self.path,
            "sha256": self.sha256,
            "size_bytes": self.size_bytes,
            "mtime_ns": self.mtime_ns,
            "container_format": self.container_format,
            "schema": self.schema,
            "feature_count": len(self.features),
            "feature_fingerprint": self.feature_fingerprint,
        }
        if include_features:
            record["features"] = sorted(self.features)
        return record


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    try:
        with path.open("rb") as handle:
            for chunk in iter(lambda: handle.read(1024 * 1024), b""):
                digest.update(chunk)
    except OSError as exc:
        raise AlsInspectionError("read_error", str(exc)) from exc
    return digest.hexdigest()


def read_als_xml(path: Path, max_xml_bytes: int) -> tuple[bytes, str]:
    try:
        with path.open("rb") as handle:
            signature = handle.read(2)
        if signature == b"\x1f\x8b":
            with gzip.open(path, "rb") as handle:
                xml_bytes = handle.read(max_xml_bytes + 1)
            container_format = "gzip_xml"
        else:
            with path.open("rb") as handle:
                xml_bytes = handle.read(max_xml_bytes + 1)
            container_format = "plain_xml"
    except (gzip.BadGzipFile, EOFError, zlib.error) as exc:
        raise AlsInspectionError("invalid_gzip", str(exc)) from exc
    except OSError as exc:
        raise AlsInspectionError("read_error", str(exc)) from exc

    if len(xml_bytes) > max_xml_bytes:
        raise AlsInspectionError(
            "xml_too_large",
            f"decompressed XML exceeds {max_xml_bytes} bytes",
        )
    return xml_bytes, container_format


def value_type(value: str) -> str:
    lowered = value.lower()
    if lowered in {"true", "false"}:
        return "bool"
    try:
        int(value)
    except ValueError:
        pass
    else:
        return "int"
    try:
        float(value)
    except ValueError:
        return "empty" if value == "" else "string"
    return "float"


def structural_features(root: ET.Element) -> frozenset[str]:
    features: set[str] = set()
    pending = [(root, "")]
    while pending:
        element, parent_path = pending.pop()
        path = f"{parent_path}/{element.tag}" if parent_path else element.tag
        features.add(f"element:{path}")
        for name, value in sorted(element.attrib.items()):
            features.add(f"attribute:{path}/@{name}:{value_type(value)}")

        children = list(element)
        if children:
            ordered_runs: list[str] = []
            for child in children:
                if not ordered_runs or ordered_runs[-1] != child.tag:
                    ordered_runs.append(str(child.tag))
            child_order = ",".join(ordered_runs)
            features.add(f"children:{path}=>{child_order}")

        if element.text and element.text.strip():
            features.add(f"text:{path}:{value_type(element.text.strip())}")

        pending.extend((child, path) for child in reversed(children))
    return frozenset(features)


class SetTreeBuilder(ET.TreeBuilder):
    def doctype(self, name: str, pubid: str | None, system: str | None) -> None:
        raise AlsInspectionError("unsupported_dtd", "Live Set evidence must not contain a DTD")


def parse_als_xml(xml_bytes: bytes, preserve_misc: bool = False) -> ET.Element:
    try:
        parser = ET.XMLParser(target=SetTreeBuilder(
            insert_comments=preserve_misc, insert_pis=preserve_misc,
        ))
        root = ET.fromstring(xml_bytes, parser=parser)
    except (ET.ParseError, LookupError, ValueError) as exc:
        raise AlsInspectionError("invalid_xml", str(exc)) from exc
    if root.tag != "Ableton" or len(root.findall("LiveSet")) != 1:
        raise AlsInspectionError("not_live_set", "expected Ableton root with one direct LiveSet child")
    return root


def inspect_als(path: Path, max_xml_bytes: int = LIMIT, known_sha256: str | None = None) -> Analysis:
    resolved = Path(path).expanduser().resolve()
    try:
        stat = resolved.stat()
    except OSError as exc:
        raise AlsInspectionError("read_error", str(exc)) from exc
    if not resolved.is_file():
        raise AlsInspectionError("not_file", "path is not a regular file")

    digest = known_sha256 or sha256_file(resolved)
    xml_bytes, container_format = read_als_xml(resolved, max_xml_bytes)
    root = parse_als_xml(xml_bytes)
    if sha256_file(resolved) != digest:
        raise AlsInspectionError("source_changed", "source changed during inspection")

    schema: dict[str, str | None] = {"RootTag": str(root.tag)}
    schema.update({name: root.get(name) for name in SCHEMA_ATTRIBUTES})
    return Analysis(
        path=str(resolved),
        sha256=digest,
        size_bytes=stat.st_size,
        mtime_ns=stat.st_mtime_ns,
        container_format=container_format,
        schema=schema,
        features=structural_features(root),
    )


def schema_id(schema: dict[str, str | None]) -> str:
    fields = ("RootTag",) + SCHEMA_ATTRIBUTES
    return " | ".join(f"{name}={schema.get(name) or '<missing>'}" for name in fields)


def json_chunks(data: object) -> Iterable[bytes]:
    # Decomposed JSON can exceed a GiB. Buffer small encoder chunks instead of
    # retaining the complete JSON string and its encoded byte copy together.
    encoder = json.JSONEncoder(indent=2, sort_keys=True, ensure_ascii=False)
    parts = []
    size = 0
    for part in encoder.iterencode(data):
        parts.append(part)
        size += len(part)
        if size >= 65536:
            yield "".join(parts).encode("utf-8")
            parts = []
            size = 0
    yield ("".join(parts) + "\n").encode("utf-8")


def write_json(data: object, output: Path | None) -> None:
    if output is None:
        for chunk in json_chunks(data):
            sys.stdout.write(chunk.decode("utf-8"))
        return
    if output.suffix.lower() == ".als" or output.is_symlink():
        raise AlsInspectionError("unsafe_output", "output must not be an .als file or a symbolic link")
    output.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(dir=output.parent, prefix=f".{output.name}.", delete=False) as handle:
            temporary = Path(handle.name)
            if output.suffix.lower() == ".gz":
                with gzip.GzipFile(filename="", mode="wb", fileobj=handle, mtime=0) as compressed:
                    for chunk in json_chunks(data):
                        compressed.write(chunk)
            else:
                for chunk in json_chunks(data):
                    handle.write(chunk)
        temporary.replace(output)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def decompose(path: Path, max_xml_bytes: int = LIMIT) -> dict[str, object]:
    """Expose ordered parsed nodes with raw string values, including opaque text.

    XML parsing normalizes entities and line endings. This is not a byte-preserving
    serialization format; the original file remains the authority for edits.
    """
    path = Path(path).expanduser().resolve()
    digest = sha256_file(path)
    xml_bytes, container = read_als_xml(path, max_xml_bytes)
    root = parse_als_xml(xml_bytes, preserve_misc=True)
    if sha256_file(path) != digest:
        raise AlsInspectionError("source_changed", "source changed during decomposition")
    nodes = []
    pending = [(root, None, 0)]
    while pending:
        element, parent_index, child_index = pending.pop()
        index = len(nodes)
        kind = "comment" if element.tag is ET.Comment else "processing_instruction" if element.tag is ET.ProcessingInstruction else "element"
        nodes.append({
            "index": index,
            "parent_index": parent_index,
            "child_index": child_index,
            "kind": kind,
            "tag": element.tag if kind == "element" else None,
            "attributes": dict(element.attrib),
            "observed_attribute_types": {name: value_type(value) for name, value in element.attrib.items()},
            "text": element.text,
            "tail": element.tail,
        })
        pending.extend((child, index, offset) for offset, child in reversed(list(enumerate(element))))
    return {
        "format_version": 1,
        "evidence_level": "parsed_xml_only",
        "path": str(path.expanduser().resolve()),
        "sha256": digest,
        "xml_sha256": hashlib.sha256(xml_bytes).hexdigest(),
        "container_format": container,
        "limitations": ["Not a byte-preserving serialization; XML syntax and prolog are not retained.",
                        "Types are lexical observations, not Ableton property definitions."],
        "nodes": nodes,
    }


def node_table(root: ET.Element) -> tuple[dict, dict]:
    """Nodes keyed by path with per-tag sibling ordinals, plus each parent's child-tag sequence."""
    nodes, sequences = {}, {}
    pending = [(root, f"{root.tag}[1]")]
    while pending:
        element, path = pending.pop()
        text = element.text.strip() if element.text and element.text.strip() else None
        nodes[path] = (dict(element.attrib), text)
        counts = {}
        children = []
        for child in element:
            counts[child.tag] = counts.get(child.tag, 0) + 1
            children.append((child, f"{path}/{child.tag}[{counts[child.tag]}]"))
        sequences[path] = [child.tag for child in element]
        pending.extend(reversed(children))
    return nodes, sequences


def compare(first: Path, second: Path, max_xml_bytes: int = LIMIT, examples: int = 5) -> dict:
    """Structural differences between two sets, grouped by path without sibling ordinals.

    Nodes are matched by path and per-tag sibling ordinal, so an insertion shifts the
    ordinals of later siblings of the same tag; reordering is reported per parent.
    """
    tables, hashes = [], []
    for path in (first, second):
        path = Path(path).expanduser().resolve()
        hashes.append({"path": str(path), "sha256": sha256_file(path)})
        xml_bytes, _ = read_als_xml(path, max_xml_bytes)
        tables.append(node_table(parse_als_xml(xml_bytes)))
        if sha256_file(path) != hashes[-1]["sha256"]:
            raise AlsInspectionError("source_changed", "source changed during comparison")
    (old_nodes, old_sequences), (new_nodes, new_sequences) = tables
    groups = {}

    def note(kind: str, path: str, detail) -> None:
        group = groups.setdefault(re.sub(r"\[\d+\]", "", path), {}).setdefault(kind, {"count": 0, "examples": []})
        group["count"] += 1
        if len(group["examples"]) < examples:
            group["examples"].append(detail)

    for path in sorted(old_nodes.keys() - new_nodes.keys()):
        note("removed", path, path)
    for path in sorted(new_nodes.keys() - old_nodes.keys()):
        note("added", path, {"path": path, "attributes": new_nodes[path][0]})
    for path in sorted(old_nodes.keys() & new_nodes.keys()):
        (old_attributes, old_text), (new_attributes, new_text) = old_nodes[path], new_nodes[path]
        for name in sorted(old_attributes.keys() | new_attributes.keys()):
            if old_attributes.get(name) != new_attributes.get(name):
                note(f"@{name}", path, {"path": path, "old": old_attributes.get(name), "new": new_attributes.get(name)})
        if old_text != new_text:
            note("text", path, {"path": path, "old_sha256": old_text and hashlib.sha256(old_text.encode()).hexdigest(),
                                "new_sha256": new_text and hashlib.sha256(new_text.encode()).hexdigest()})
        if (path in old_sequences and old_sequences[path] != new_sequences.get(path)
                and sorted(old_sequences[path]) == sorted(new_sequences.get(path, []))):
            note("child_order", path, {"path": path, "old": old_sequences[path], "new": new_sequences[path]})
    return {
        "format_version": 1,
        "kind": "structural_comparison",
        "evidence_level": "parsed_xml_only",
        "first": hashes[0],
        "second": hashes[1],
        "identical_structure_and_values": not groups,
        "limitations": ["Paths use per-tag sibling ordinals; an inserted sibling shifts later ordinals of that tag.",
                        "XML syntax, whitespace and declaration differences are not reported."],
        "differences": groups,
    }


def write_new(path: Path, xml: bytes) -> None:
    """Publish complete data atomically. A competing file or symlink wins."""
    path = Path(path).expanduser()
    if path.suffix.lower() != ".als":
        raise ValueError("choose a new .als path")
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent) as handle:
        handle.write(gzip.compress(xml, mtime=0))
        handle.flush()
        os.link(handle.name, path)
