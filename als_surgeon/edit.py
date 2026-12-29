"""Narrow edits to UTF-8 XML without reserializing any other bytes."""

import re
from pathlib import Path
from xml.parsers import expat
from xml.sax.saxutils import escape

from . import files, schema

_ATTRIBUTE = re.compile(rb"""([^\s=<>]+)\s*=\s*(["'])(.*?)\2""", re.S)


def edit_copy(source: Path, output: Path, changes: dict[str, str], *, expected_sha256: str) -> dict:
    """Patch existing Value attributes by unique ElementTree paths relative to Ableton."""
    source = Path(source).expanduser().resolve()
    if files.sha256_file(source) != expected_sha256:
        raise files.AlsInspectionError("source_changed", "source does not match expected SHA-256")
    xml, _ = files.read_als_xml(source, files.LIMIT)
    root = files.parse_als_xml(xml)
    if not changes:
        raise ValueError("supply at least one edit")
    targets = {}
    for path, value in changes.items():
        nodes = root.findall(path)
        if len(nodes) != 1 or nodes[0] in targets:
            raise ValueError(f"expected one distinct target for {path}")
        node = nodes[0]
        if node.tag not in {"Name", "UserName", "EffectiveName", "Annotation", "Color", "Manual"} or "Value" not in node.attrib:
            raise ValueError(f"unsupported edit at {path}")
        targets[node] = value

    # Expat reports byte offsets. Match attributes only on the selected start
    # tags, skipping quoted content so e.g. embedded 'Value=' is harmless.
    parser = expat.ParserCreate()
    nodes = iter(root.iter())
    patches = []

    def declaration(version, encoding, standalone):
        if encoding and encoding.lower() != "utf-8":
            raise ValueError("edits require UTF-8 XML")

    def start(name, attributes):
        node = next(nodes)
        if node not in targets:
            return
        raw = escape(targets[node], {'"': "&quot;", "'": "&apos;", "\n": "&#10;",
                                     "\r": "&#13;", "\t": "&#9;"}).encode()
        for match in _ATTRIBUTE.finditer(xml, parser.CurrentByteIndex):
            if match[1] == b"Value":
                patches.append((*match.span(3), raw))
                break

    parser.XmlDeclHandler = declaration
    parser.StartElementHandler = start
    if b"\0" in xml:
        raise ValueError("edits require UTF-8 XML")
    parser.Parse(xml, True)
    if len(patches) != len(targets):
        raise ValueError("could not locate every attribute")
    data = bytearray(xml)
    for left, right, raw in reversed(patches):
        data[left:right] = raw
    edited = files.parse_als_xml(bytes(data))
    for old, new in zip(root.iter(), edited.iter(), strict=True):
        if old in targets and new.get("Value") != targets[old]:
            raise ValueError("edit did not round-trip")
    report = schema.check(edited)
    if report["status"] != "within_definition":
        raise ValueError(report)
    if files.sha256_file(source) != expected_sha256:
        raise files.AlsInspectionError("source_changed", "source changed during editing")
    files.write_new(output, bytes(data))
    return report
