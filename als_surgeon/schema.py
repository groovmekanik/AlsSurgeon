"""Observed XML evidence, never inferred permission to edit or migrate a set."""

from __future__ import annotations

import binascii
import json
import math
import plistlib
import zipfile
from functools import lru_cache

from pathlib import Path
import xml.etree.ElementTree as ET

from . import files as surgeon

# Each non-sentinel reference must match a holder in its scope.
ID_HOLDERS = {
    # PointeeId targets: automation and modulation targets, and clip MIDI controller targets.
    "automation_targets": ("Id", frozenset({"AutomationTarget"}), ("ControllerTargets.",), ("ModulationTarget",)),
    "pointees": ("Id", frozenset({"AutomationTarget", "Pointee"}), ("ControllerTargets.",), ("ModulationTarget",)),
    "group_tracks": ("Id", frozenset({"GroupTrack"}), (), ()),
    "linked_track_groups": ("Id", frozenset({"LinkedTrackGroup"}), (), ()),
    "grooves": ("Id", frozenset({"Groove"}), (), ()),
    "notes": ("NoteId", frozenset({"MidiNoteEvent"}), (), ()),
}
REFERENCES = {
    "PointeeId/@Value": ("PointeeId", None, "Value", "automation_targets"),
    "TrackGroupId/@Value": ("TrackGroupId", None, "Value", "group_tracks"),
    "LinkedTrackGroupId/@Value": ("LinkedTrackGroupId", None, "Value", "linked_track_groups"),
    "GrooveId/@Value": ("GrooveId", None, "Value", "grooves"),
    "DefaultGrooveId/@Value": ("DefaultGrooveId", None, "Value", "grooves"),
    "PerNoteEventList/@NoteId": ("PerNoteEventList", None, "NoteId", "notes"),
}
# Next-identifier counters: the value exceeds every identifier of the holders in its scope.
ID_BOUNDS = {
    "NextPointeeId/@Value": ("NextPointeeId", None, "Value", "pointees", "file"),
    "NoteIdGenerator/NextId/@Value": ("NextId", "NoteIdGenerator", "Value", "notes", "clip"),
}
TRACK_TAGS = frozenset({"AudioTrack", "MidiTrack", "GroupTrack", "ReturnTrack", "MasterTrack", "MainTrack", "PreHearTrack"})
CLIP_TAGS = frozenset({"MidiClip", "AudioClip"})
SCOPES = ("clip", "device", "track", "file")
SAMPLER_SLOTS = {
    "Filter": "SimplerFilter",
    "Lfo": "SimplerLfo",
    "Pitch/Envelope": "SimplerPitchEnvelope",
    "Player/SubOsc": "SimplerSubOsc",
    "Shaper": "SimplerShaper",
    "AuxEnv": "SimplerAuxEnvelope",
    "AuxLfos.0": "SimplerAuxLfo",
    "AuxLfos.1": "SimplerAuxLfo",
}


def holder_names(tag: str, attributes: dict) -> list[str]:
    names = []
    for name, (attribute, tags, prefixes, suffixes) in ID_HOLDERS.items():
        if attribute in attributes and (tag in tags or tag.startswith(prefixes) or tag.endswith(suffixes)):
            names.append(name)
    return names


def parse_identifier(value: str) -> int | None:
    try:
        return int(value)
    except ValueError:
        return None


def reference_profile(root: ET.Element, rules: dict) -> dict:
    """Resolve the established references and next-identifier bounds within one set.

    Scope is the narrowest container (clip, device, track, file) that holds both the
    reference and a matching identifier.
    """
    holders = {name: {} for name in ID_HOLDERS}
    references, bounds = [], []
    duplicates = set()
    counter = 0
    pending = [(root, "", (None, None, None))]
    while pending:
        element, parent_tag, containers = pending.pop()
        tag = element.tag
        clip, device, track = containers
        if tag in CLIP_TAGS or tag in TRACK_TAGS or parent_tag == "Devices":
            counter += 1
            clip = counter if tag in CLIP_TAGS else clip
            device = counter if parent_tag == "Devices" else device
            track = counter if tag in TRACK_TAGS else track
            containers = (clip, device, track)
        if tag in ("Tracks", "Devices"):
            ids = [parse_identifier(child.get("Id")) for child in element if "Id" in child.attrib]
            if len(set(ids)) != len(ids):
                duplicates.add(tag + "/*/@Id")
        attributes = element.attrib
        if attributes:
            for name in holder_names(tag, attributes):
                value = parse_identifier(attributes[ID_HOLDERS[name][0]])
                if value is not None:
                    places = holders[name].setdefault(value, [])
                    if name == "pointees" and places:
                        duplicates.add("pointees")
                    if name == "notes" and any(p[0] == clip for p in places):
                        duplicates.add("MidiNoteEvent/@NoteId")
                    places.append(containers)
            if tag == "NoteId" and parent_tag == "Notes" and "NoteId" in attributes:
                references.append(("NoteId/@NoteId", attributes["NoteId"], containers))
            for name, (ref_tag, ref_parent, attribute, _) in REFERENCES.items():
                if tag == ref_tag and (ref_parent is None or ref_parent == parent_tag) and attribute in attributes:
                    references.append((name, attributes[attribute], containers))
            for name, (ref_tag, ref_parent, attribute, _, _) in ID_BOUNDS.items():
                if tag == ref_tag and (ref_parent is None or ref_parent == parent_tag) and attribute in attributes:
                    bounds.append((name, attributes[attribute], containers))
        pending.extend((child, tag, containers) for child in reversed(element))
    result = {"references": {}, "bounds": {}, "duplicates": sorted(duplicates)}
    for name, raw, containers in references:
        entry = result["references"].setdefault(name, {"count": 0, "resolved": 0, "unresolved": {}, "scope": {}})
        entry["count"] += 1
        value = parse_identifier(raw)
        matches = holders[rules[name]["holder_set"]].get(value) if value is not None else None
        if not matches:
            entry["unresolved"][raw] = entry["unresolved"].get(raw, 0) + 1
            continue
        scope = "file"
        for level, scope_name in enumerate(SCOPES[:3]):
            if containers[level] is not None and any(match[level] == containers[level] for match in matches):
                scope = scope_name
                break
        if SCOPES.index(scope) > SCOPES.index(rules[name]["scope"]):
            entry["unresolved"][raw] = entry["unresolved"].get(raw, 0) + 1
            continue
        entry["resolved"] += 1
        entry["scope"][scope] = entry["scope"].get(scope, 0) + 1
    maxima = {}
    for name, raw, containers in bounds:
        _, _, _, holder, scope = ID_BOUNDS[name]
        if (holder, scope) not in maxima:
            table = {}
            for value, places in holders[holder].items():
                for place in places:
                    group = place[0] if scope == "clip" else None
                    table[group] = max(table.get(group, value), value)
            maxima[(holder, scope)] = table
        entry = result["bounds"].setdefault(name, {"count": 0, "exceeded": 0})
        value = parse_identifier(raw)
        highest = maxima[(holder, scope)].get(containers[0] if scope == "clip" else None)
        entry["count"] += 1
        # The counter must be above every identifier already issued in its scope.
        if value is None or (highest is not None and value <= highest):
            entry["exceeded"] += 1
    return result


def format_version(schema: dict) -> str | None:
    minor = schema.get("MinorVersion")
    if schema.get("MajorVersion") != "5" or not minor or minor.split(".")[0] not in {"11", "12"}:
        return None
    return f"{minor}/{schema.get('SchemaChangeCount') or 'missing'}"


def text_format(text: str) -> tuple[str, int]:
    """Classify element text as hex-encoded plist, JSON or binary, or plain text; return its size.

    Observed AU preset buffers contain XML property lists and Max blobs contain
    NUL-terminated JSON objects.
    """
    body = "".join(text.split())
    try:
        data = binascii.unhexlify(body)
    except (binascii.Error, ValueError):
        return "text", len(text.encode("utf-8"))
    if data.startswith(b"<?xml"):
        try:
            plistlib.loads(data)
            return "hex:plist", len(data)
        except Exception:
            pass
    if data.startswith(b"{"):
        try:
            if isinstance(json.loads(data.rstrip(b"\0").decode("utf-8")), dict):
                return "hex:json", len(data)
        except (UnicodeDecodeError, ValueError, RecursionError):
            pass
    return "hex:binary", len(data)


def resolve_key(keying: dict, tags: list[str]) -> tuple[str | None, str]:
    """Return the element key for an ancestry, or None and the deepest unmatched context."""
    if tags[-1] not in keying:
        return None, tags[-1]
    node = keying[tags[-1]]
    depth = 1
    while node is not None:
        parent = tags[-depth - 1] if len(tags) > depth else ""
        if parent not in node["by_parent"]:
            return None, "/".join(tags[-depth - 1:])
        node = node["by_parent"][parent]
        depth += 1
    return "/".join(tags[-depth:]), ""


def max_key_depth(keying: dict) -> int:
    def depth(node) -> int:
        return 1 if node is None else 1 + max(depth(child) for child in node["by_parent"].values())
    return max((depth(node) for node in keying.values()), default=1)


def precedes(context: dict, scope: str, key: str, order: list, first: str, second: str) -> bool:
    """True when the definition shows first before second and never the reverse."""
    # Order differs between format versions, so cache reachability per version (or base) and key.
    reach = context["reach"].get((scope, key))
    if reach is None:
        graph = {}
        for a, b, _ in order:
            graph.setdefault(a, set()).add(b)
        reach = {}
        for start in graph:
            seen, pending = set(), [start]
            while pending:
                for nxt in graph.get(pending.pop(), ()):
                    if nxt not in seen:
                        seen.add(nxt)
                        pending.append(nxt)
            reach[start] = seen
        context["reach"][(scope, key)] = reach
    return second in reach.get(first, ()) and first not in reach.get(second, ())


def validate_root(root: ET.Element, version_name: str, context: dict) -> tuple[dict, dict, dict]:
    """Count elements outside a version's definition, those accepted from its major base,
    and values that contradict the major base's value observations.

    A key, member or type missing from the version is accepted from the major base unless
    version_differences shows the member absent in this version. Presence and count are
    checked only where the definition makes a calibrated claim. Value counterexamples are
    evidence about value domains; they do not place a source outside the definition.
    """
    keying, limit = context["keying"], context["depth"] + 1
    version = context["version"]
    base = context["major"]["keys"]
    absent = context["absent"]
    unordered, content_members = context["unordered"], context["content_members"]
    text_classes = context["text_classes"]
    findings, inherited, values = {}, {}, {}

    def report(kind: str, item: str, borrowed: bool = False) -> None:
        target = inherited if borrowed else findings
        target[(kind, item)] = target.get((kind, item), 0) + 1

    pending = [(root, (root.tag,))]
    while pending:
        element, tags = pending.pop()
        pending.extend((child, (tags + (child.tag,))[-limit:]) for child in reversed(element))
        if element.tag in ("OriginalSimpler", "MultiSampler"):
            for path, expected in SAMPLER_SLOTS.items():
                switch = element.find(path + "/IsOn/Manual")
                if switch is not None and switch.get("Value") == "true":
                    state = element.findall(path + "/Slot/Value/*")
                    if len(state) != 1 or state[0].tag != expected:
                        report("invalid_sampler_slot", f"{element.tag}/{path}")
        key, unmatched = resolve_key(keying, list(tags))
        if key is None:
            report("unobserved_context", unmatched)
            continue
        entry, fallback, scope = version["keys"].get(key), base.get(key), version_name
        if entry is None:
            if fallback is None:
                report("key_unobserved_in_version", key)
                continue
            report("key_unobserved_in_version", key, borrowed=True)
            entry, fallback, scope = fallback, None, f"major:{version_name[:2]}"

        def lookup(section: str, name: str, member: str, kind: str, item: str):
            own = entry[section].get(name)
            if own is not None:
                return own, False
            borrowed = fallback[section].get(name) if fallback is not None else None
            if borrowed is not None and (version_name, key, member) not in absent:
                report(kind, item, borrowed=True)
                return borrowed, True
            content = content_members.get(member) if section == "children" else None
            if (content is not None and (version_name, key, member) not in absent
                    and all(entry["children"].get(m, {}).get("presence") == "always" if not m.startswith("@")
                            else entry["attributes"].get(m[1:], {}).get("presence") == "always"
                            for m in content["signature"])):
                report("child_accepted_by_signature", item, borrowed=True)
                return None, False
            report(kind, item)
            return None, False

        base_entry = base.get(key)
        for name, value in element.attrib.items():
            attribute, borrowed = lookup("attributes", name, f"@{name}", "attribute_unobserved", f"{key}/@{name}")
            kind = surgeon.value_type(value)
            major = base_entry["attributes"].get(name) if base_entry is not None else None
            if attribute is not None and kind not in attribute["lexical_types"]:
                base_attribute = fallback["attributes"].get(name) if fallback is not None and not borrowed else None
                item = f"{key}/@{name}:{kind}"
                if base_attribute is not None and kind in base_attribute["lexical_types"]:
                    report("attribute_type_unobserved", item, borrowed=True)
                elif ((kind == "int" and "float" in attribute["lexical_types"])
                      or (kind == "float" and set(attribute["lexical_types"]) == {"int"}
                          and not (major is not None and major["claim_integer"]))):
                    # Live writes integral floats without a decimal point.
                    report("attribute_type_widened", item, borrowed=True)
                else:
                    report("attribute_type_unobserved", item)
            if major is not None:
                observed = major["values"]
                checks = None
                if major["claim_values"]:
                    checks = values.setdefault(f"{key}/@{name}", [0, 0, 0, 0])
                    checks[0] = 1
                    if value not in observed["set"]:
                        checks[1] = 1
                if "min" in observed and (kind == "int" or kind == "float"):
                    number = float(value)
                    if math.isfinite(number):
                        checks = checks or values.setdefault(f"{key}/@{name}", [0, 0, 0, 0])
                        checks[2] = 1
                        if not observed["min"] <= number <= observed["max"]:
                            checks[3] = 1
        for name, attribute in entry["attributes"].items():
            if attribute["claim_always"] and name not in element.attrib:
                report("attribute_always_missing", f"{key}/@{name}")
        counts = {}
        previous = None
        check_order = key not in unordered
        for child in element:
            counts[child.tag] = counts.get(child.tag, 0) + 1
            if (check_order and previous is not None and previous != child.tag
                    and precedes(context, scope, key, entry["child_order"], child.tag, previous)):
                report("order_reversed", f"{key}: {previous} before {child.tag}")
            previous = child.tag
        for tag, count in counts.items():
            child, _ = lookup("children", tag, tag, "child_unobserved", f"{key}/{tag}")
            if child is not None and count > 1 and child["claim_at_most_one"]:
                report("child_count_above_one", f"{key}/{tag}")
        for tag, child in entry["children"].items():
            if child["claim_always"] and tag not in counts:
                report("child_always_missing", f"{key}/{tag}")
        if element.text and element.text.strip():
            kind = surgeon.value_type(element.text.strip())
            if kind not in entry["text_types"]:
                report("text_type_unobserved", f"{key}:{kind}",
                       borrowed=fallback is not None and kind in fallback["text_types"])
            text_class = text_classes.get(key, {}).get(tags[-2] if len(tags) > 1 else "", {}).get("class", "")
            if text_class.startswith("structured:"):
                fmt, _ = text_format(element.text)
                if fmt != text_class[len("structured:"):]:
                    report("text_format_unobserved", f"{key}:{fmt}")
    rules = context["references"]
    profile = reference_profile(root, rules["references"])
    for item in profile["duplicates"]:
        report("duplicate_identifier", item)
    for name, entry in profile["references"].items():
        rule = rules["references"][name]
        if rule["enforced"] and any(raw not in rule["sentinels"] for raw in entry["unresolved"]):
            report("reference_unresolved", name)
    for name, entry in profile["bounds"].items():
        if rules["bounds"][name]["enforced"] and entry["exceeded"]:
            report("reference_bound_exceeded", name)
    return findings, inherited, values


def definition(name: str = "index") -> dict:
    """Read the index, an exact format version or a major base (11 or 12)."""
    with zipfile.ZipFile(Path(__file__).with_name("schema.zip")) as archive:
        return json.loads(archive.read(name + ".json"))


@lru_cache(maxsize=1)
def _index():
    return definition()


@lru_cache(maxsize=1)
def _context(version):
    index = _index()
    # Probability group members refer to notes in the same clip.
    references = dict(index["references"]["references"])
    references["NoteId/@NoteId"] = dict(holder_set="notes", scope="clip", enforced=True, sentinels={})
    return dict(
        keying=index["keying"], depth=max_key_depth(index["keying"]), reach={},
        version=definition(version), major=definition(version[:2]),
        absent={(version, d["key"], d["member"]) for d in index["version_differences"]
                if version in d["absent"]},
        unordered={k for k, v in index["child_order_classes"].items() if v["class"] == "unordered"},
        references=dict(references=references, bounds=index["references"]["bounds"]),
        text_classes=index["text_classes"],
        content_members=index["content_optional_members"],
    )


def check(root: ET.Element) -> dict:
    """Check a parsed Set against observational evidence. Values are advisory."""
    version = format_version(root.attrib)
    result = {"format_version": version, "evidence_level": "observed_structure_only"}
    if version is None:
        return dict(result, status="out_of_scope")
    if version not in _index()["versions"]:
        return dict(result, status="format_version_undefined")

    findings, inherited, values = validate_root(root, version, _context(version))

    def grouped(items):
        groups = {}
        for (kind, item), count in items.items():
            groups.setdefault(kind, {})[item] = count
        return groups

    return dict(result, status="outside_definition" if findings else "within_definition",
                findings=grouped(findings), inherited=grouped(inherited),
                value_unobserved=sorted(k for k, c in values.items() if c[1]),
                value_out_of_range=sorted(k for k, c in values.items() if c[3]))


def validate(path: Path, max_xml_bytes: int = surgeon.LIMIT) -> dict:
    path = Path(path).expanduser().resolve()
    digest = surgeon.sha256_file(path)
    xml, _ = surgeon.read_als_xml(path, max_xml_bytes)
    result = check(surgeon.parse_als_xml(xml))
    if surgeon.sha256_file(path) != digest:
        raise surgeon.AlsInspectionError("source_changed", "source changed during validation")
    return dict(result, sha256=digest)
