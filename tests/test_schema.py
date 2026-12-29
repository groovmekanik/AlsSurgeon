import gzip
import hashlib
import subprocess
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

from als_surgeon import (AlsInspectionError, Device, Set, Track, build, compare, definition,
                         edit_copy, resolve_key, validate, write)
from test_generation import content, signal, structure


class SchemaTests(unittest.TestCase):
    def test_archive(self):
        index = definition()
        self.assertEqual(len(index["versions"]), 28)
        self.assertEqual(sum(v["source_count"] for v in index["versions"].values()), 315)
        self.assertEqual(len(index["version_differences"]), 903)
        for version, meta in index["versions"].items():
            keys = definition(version)["keys"]
            self.assertEqual(len(keys), meta["key_count"])
            self.assertIn("MainTrack" if version.startswith("12") else "MasterTrack", keys)
        self.assertEqual(resolve_key(index["keying"], ["MidiClip", "Name"])[0], "MidiClip/Name")
        self.assertEqual(index["references"]["references"]["PerNoteEventList/@NoteId"]["scope"], "clip")

    def test_version_status_and_findings(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp, "check.als")
            def check(root):
                path.write_bytes(ET.tostring(root))
                return validate(path)
            root = build(structure())
            self.assertEqual(check(root)["status"], "within_definition")
            s = root.find("LiveSet")
            s[0], s[1] = s[1], s[0]
            s.find("NextPointeeId").set("Value", "1")
            s.find("Tracks/GroupTrack/TrackGroupId").set("Value", "999")
            s.append(ET.Element("UnknownField"))
            findings = check(root)["findings"]
            self.assertIn("order_reversed", findings)
            self.assertIn("reference_bound_exceeded", findings)
            self.assertIn("unobserved_context", findings)
            self.assertIn("TrackGroupId/@Value", findings["reference_unresolved"])
            root.set("SchemaChangeCount", "999")
            self.assertEqual(check(root)["status"], "format_version_undefined")
            root.set("MinorVersion", "10.0_1")
            self.assertEqual(check(root)["status"], "out_of_scope")

    def test_local_references_and_duplicates(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp, "broken.als")
            spec = content(None)
            del spec.tracks[1]
            root = build(spec)
            first = root.find(".//MidiClip")
            first.find(".//MidiNoteEvent").set("NoteId", "2")
            first.find(".//NoteId").set("NoteId", "99")
            tracks = root.find("LiveSet/Tracks")
            tracks[1].set("Id", "1")
            a, b = root.findall(".//AutomationTarget")[:2]
            b.set("Id", a.get("Id"))
            tracks[0].find(".//PointeeId").set("Value", tracks[1].find(".//AutomationTarget").get("Id"))
            path.write_bytes(ET.tostring(root))
            findings = validate(path)["findings"]
            self.assertIn("duplicate_identifier", findings)
            self.assertIn("PerNoteEventList/@NoteId", findings["reference_unresolved"])
            self.assertIn("PointeeId/@Value", findings["reference_unresolved"])
            self.assertIn("NoteId/@NoteId", findings["reference_unresolved"])

    def test_enabled_sampler_requires_matching_slot_state(self):
        with tempfile.TemporaryDirectory() as tmp:
            wav = Path(tmp, "Probe.wav")
            wav.write_bytes(signal())
            src, dst = Path(tmp, "source.als"), Path(tmp, "copy.als")
            spec = Set([Track("Midi", "Sampler", [Device("MultiSampler", sample=wav)])])
            write(spec, src)
            report = validate(src)
            self.assertEqual(report["status"], "within_definition")
            with self.assertRaisesRegex(ValueError, "invalid_sampler_slot"):
                edit_copy(src, dst, {".//MultiSampler/Lfo/IsOn/Manual": "true"},
                          expected_sha256=report["sha256"])
            self.assertFalse(dst.exists())

            root = build(Set([Track("Midi", "Rack", [Device("DrumGroupDevice", sample=wav)])]))
            slot = root.find(".//OriginalSimpler/Filter/Slot/Value")
            slot.clear()
            for state in (None, "SimplerLfo"):
                if state:
                    ET.SubElement(slot, state)
                dst.write_bytes(ET.tostring(root))
                findings = validate(dst)["findings"]
                self.assertIn("OriginalSimpler/Filter", findings["invalid_sampler_slot"])

    def test_copy_preserves_unrelated_xml(self):
        with tempfile.TemporaryDirectory() as tmp:
            src, dst = Path(tmp, "source.als"), Path(tmp, "copy.als")
            write(Set([Track("Audio", "Mic", [Device("Looper")])]), src)
            xml = gzip.decompress(src.read_bytes()).replace(
                b'<UserName Value="Mic"', '''<!--é Value="x"--><?demo abc?><UserName Value='Mic' '''.encode())
            opaque = b"<SavedBuffer>\r\n    01AB02CD\r\n    FFFF\r\n</SavedBuffer>"
            self.assertIn(b"<SavedBuffer />", xml)
            xml = xml.replace(b"<SavedBuffer />", opaque)
            src.write_bytes(xml)
            digest = hashlib.sha256(xml).hexdigest()
            path = "LiveSet/Tracks/AudioTrack/Name/UserName"
            change = {path: "A&B's"}
            with self.assertRaises(AlsInspectionError):
                edit_copy(src, dst, change, expected_sha256="stale")
            for bad in (".//Manual", "LiveSet/Tracks/Missing", "LiveSet/NextPointeeId"):
                with self.assertRaises(ValueError):
                    edit_copy(src, dst, {bad: "2"}, expected_sha256=digest)
            self.assertFalse(dst.exists())
            edit_copy(src, dst, change, expected_sha256=digest)
            self.assertEqual(src.read_bytes(), xml)
            self.assertEqual(gzip.decompress(dst.read_bytes()), xml.replace(b"'Mic'", b"'A&amp;B&apos;s'"))
            self.assertEqual(list(compare(src, dst)["differences"]), ["Ableton/LiveSet/Tracks/AudioTrack/Name/UserName"])
            with self.assertRaises(FileExistsError):
                edit_copy(src, src, change, expected_sha256=digest)

    def test_cli_protects_inputs(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp, "invalid.xml")
            source.write_text("<foreign/>")
            for args, code in [(["decompose", source], "not_live_set"),
                               (["inspect", source, "--output", source], "unsafe_output")]:
                run = subprocess.run([sys.executable, "-m", "als_surgeon", *args], capture_output=True, text=True)
                self.assertEqual(run.returncode, 1)
                self.assertIn(f"error [{code}]", run.stderr)
                self.assertNotIn("Traceback", run.stderr)
            self.assertEqual(source.read_text(), "<foreign/>")
