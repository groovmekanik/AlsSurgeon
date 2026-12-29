from __future__ import annotations

import gzip
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from als_surgeon import files as surgeon


def write_als(path: Path, xml: str) -> None:
    with path.open("wb") as raw_handle:
        with gzip.GzipFile(filename="", mode="wb", fileobj=raw_handle, mtime=0) as handle:
            handle.write(xml.encode("utf-8"))


def ableton_xml(extra: str = "", metadata: str | None = None) -> str:
    attributes = (
        'MajorVersion="5" MinorVersion="12.0_12300" '
        'SchemaChangeCount="1" Creator="Ableton Live 12.3"'
        if metadata is None
        else metadata
    )
    return f"<Ableton {attributes}><LiveSet><Tracks>{extra}</Tracks></LiveSet></Ableton>"


class InspectorTests(unittest.TestCase):
    def test_source_change_during_inspection_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory, "set.als")
            write_als(path, ableton_xml())
            with patch.object(surgeon, "sha256_file", side_effect=["0" * 64, "1" * 64]):
                with self.assertRaises(surgeon.AlsInspectionError) as error:
                    surgeon.inspect_als(path, 4096)
            self.assertEqual(error.exception.code, "source_changed")

    def test_foreign_xml_and_racks_are_not_sets(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory, "foreign.als")
            for xml in ("<Unrelated />", "<Ableton><GroupDevicePreset /></Ableton>",
                        "<Ableton><LiveSet /><LiveSet /></Ableton>"):
                path.write_text(xml)
                with self.assertRaises(surgeon.AlsInspectionError) as error:
                    surgeon.inspect_als(path, 1024)
                self.assertEqual(error.exception.code, "not_live_set")

    def test_corrupt_deflate_is_a_stable_error(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory, "bad.als")
            path.write_bytes(b"\x1f\x8b\x08\x00" + b"\x00" * 6 + b"\x07" + b"\x00" * 8)
            with self.assertRaises(surgeon.AlsInspectionError) as error:
                surgeon.inspect_als(path, 1024)
            self.assertEqual(error.exception.code, "invalid_gzip")

    def test_dtd_is_rejected_including_utf16(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory, "entity.als")
            xml = '<!DOCTYPE Ableton [<!ENTITY x "payload">]><Ableton><LiveSet>&x;</LiveSet></Ableton>'
            for encoding in ("utf-8", "utf-16"):
                path.write_bytes(xml.encode(encoding))
                with self.assertRaises(surgeon.AlsInspectionError) as error:
                    surgeon.inspect_als(path, 1024)
                self.assertEqual(error.exception.code, "unsupported_dtd")

    def test_inspects_schema_and_typed_structural_features(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory, "set.als")
            write_als(path, ableton_xml('<AudioTrack Id="7"><Enabled Value="true" /></AudioTrack>'))

            analysis = surgeon.inspect_als(path, 1024 * 1024)

            self.assertEqual(analysis.schema["MinorVersion"], "12.0_12300")
            self.assertIn(
                "attribute:Ableton/LiveSet/Tracks/AudioTrack/@Id:int",
                analysis.features,
            )
            self.assertIn(
                "attribute:Ableton/LiveSet/Tracks/AudioTrack/Enabled/@Value:bool",
                analysis.features,
            )

    def test_child_order_features_collapse_consecutive_repetitions(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory, "set.als")
            write_als(path, ableton_xml("<AudioTrack /><AudioTrack /><MidiTrack />"))

            analysis = surgeon.inspect_als(path, 1024 * 1024)

            self.assertIn(
                "children:Ableton/LiveSet/Tracks=>AudioTrack,MidiTrack",
                analysis.features,
            )
            self.assertFalse(
                any("AudioTrack,AudioTrack" in feature for feature in analysis.features)
            )

    def test_missing_metadata_is_explicit(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory, "set.als")
            write_als(path, ableton_xml(metadata=""))

            analysis = surgeon.inspect_als(path, 1024 * 1024)

            self.assertIsNone(analysis.schema["Creator"])
            self.assertIn("Creator=<missing>", surgeon.schema_id(analysis.schema))

    def test_plain_xml_als_is_recognized(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory, "plain.als")
            path.write_text(ableton_xml(), encoding="utf-8")

            analysis = surgeon.inspect_als(path, 1024 * 1024)

            self.assertEqual(analysis.container_format, "plain_xml")

    def test_invalid_gzip_and_xml_have_stable_error_codes(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            directory_path = Path(directory)
            invalid_gzip = directory_path / "gzip.als"
            invalid_gzip.write_bytes(b"\x1f\x8bnot gzip")
            invalid_xml = directory_path / "xml.als"
            invalid_xml.write_text("<Ableton>", encoding="utf-8")

            with self.assertRaisesRegex(surgeon.AlsInspectionError, ".+") as gzip_error:
                surgeon.inspect_als(invalid_gzip, 1024 * 1024)
            with self.assertRaisesRegex(surgeon.AlsInspectionError, ".+") as xml_error:
                surgeon.inspect_als(invalid_xml, 1024 * 1024)

            self.assertEqual(gzip_error.exception.code, "invalid_gzip")
            self.assertEqual(xml_error.exception.code, "invalid_xml")

    def test_decompressed_size_limit_is_enforced(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory, "large.als")
            write_als(path, ableton_xml("<X />" * 100))

            with self.assertRaises(surgeon.AlsInspectionError) as error:
                surgeon.inspect_als(path, 64)

            self.assertEqual(error.exception.code, "xml_too_large")

    def test_decomposition_preserves_siblings_raw_values_and_opaque_content(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory, "set.als")
            path.write_text('<Ableton><LiveSet><Item Value="001">  00FF\nAA  </Item>tail'
                            '<!--keep--><?keep data?><Item Value="1e3" /></LiveSet></Ableton>')
            result = surgeon.decompose(path, 4096)
            nodes = result["nodes"]
            self.assertEqual([node["kind"] for node in nodes],
                             ["element", "element", "element", "comment", "processing_instruction", "element"])
            self.assertEqual(nodes[2]["attributes"], {"Value": "001"})
            self.assertEqual(nodes[2]["text"], "  00FF\nAA  ")
            self.assertEqual(nodes[2]["tail"], "tail")
            self.assertEqual(nodes[5]["parent_index"], 1)
            self.assertEqual(nodes[5]["child_index"], 3)
            self.assertEqual(nodes[5]["attributes"], {"Value": "1e3"})
            self.assertEqual(nodes[3]["text"], "keep")
            self.assertEqual(nodes[4]["text"], "keep data")

    def test_deep_xml_does_not_exhaust_python_recursion(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory, "deep.als")
            path.write_text('<Ableton><LiveSet>' + '<X>' * 1100 + '</X>' * 1100 + '</LiveSet></Ableton>')
            self.assertGreater(len(surgeon.inspect_als(path, 16384).features), 1100)
            self.assertEqual(len(surgeon.decompose(path, 16384)["nodes"]), 1102)

    def test_json_writes_are_deterministic_and_protect_sets_and_symlinks(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            output = root / "catalog.json.gz"
            surgeon.write_json({"value": "raw"}, output)
            first = output.read_bytes()
            surgeon.write_json({"value": "raw"}, output)
            self.assertEqual(first, output.read_bytes())
            self.assertEqual(json.loads(gzip.decompress(first)), {"value": "raw"})
            source = root / "original.als"
            source.write_bytes(b"original")
            link = root / "link.json"
            link.symlink_to(source)
            for target in (source, link):
                with self.assertRaises(surgeon.AlsInspectionError):
                    surgeon.write_json({}, target)
            self.assertEqual(source.read_bytes(), b"original")
            self.assertEqual(list(root.glob(".*.tmp")), [])

    def test_failed_output_replace_preserves_existing_file_and_cleans_temp(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory, "result.json")
            output.write_text("original")
            with patch.object(Path, "replace", side_effect=OSError("cannot replace")):
                with self.assertRaises(OSError):
                    surgeon.write_json({}, output)
            self.assertEqual(output.read_text(), "original")
            self.assertEqual(list(Path(directory).iterdir()), [output])

    def test_streamed_json_preserves_format_and_cleans_up_encoding_failures(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            data = {"unicode": "é☃", "rows": [{"id": i, "text": "x" * 40} for i in range(2000)]}
            expected = (json.dumps(data, indent=2, sort_keys=True, ensure_ascii=False) + "\n").encode("utf-8")
            self.assertGreater(len(list(surgeon.json_chunks(data))), 1)
            for name in ("data.json", "data.json.gz"):
                output = root / name
                surgeon.write_json(data, output)
                raw = output.read_bytes()
                self.assertEqual(gzip.decompress(raw) if name.endswith(".gz") else raw, expected)
                with self.assertRaises(TypeError):
                    surgeon.write_json({"a": "x" * 100000, "z": object()}, output)
                self.assertEqual(output.read_bytes(), raw)
            self.assertEqual(sorted(p.name for p in root.iterdir()), ["data.json", "data.json.gz"])
