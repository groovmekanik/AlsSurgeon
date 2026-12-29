"""The three Live 12 construction specs, using the public API."""

import gzip
import hashlib
import io
import tempfile
import unittest
import wave
import xml.etree.ElementTree as ET
from pathlib import Path

from als_surgeon import Clip, Device, Note, Scene, Set, Track, build, devices, validate, write
from als_surgeon.schema import holder_names


FRAMES = 384000


def signal():
    # Low-level isolated calibration impulses, with no external media.
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setparams((1, 2, 48000, FRAMES, "NONE", "not compressed"))
        data = bytearray(FRAMES * 2)
        for pos in (4800, 48000, 144000, 336000):
            data[2 * pos : 2 * pos + 4] = b"\x00\x04\x00\xfc"
        w.writeframes(data)
    return buf.getvalue()


def probe(tracks, tempo, grooves=None):
    scenes = [Scene("Start"), Scene("Three", 108, 200), Scene("Break"), Scene("End")]
    return Set(
        tracks + [Track("Return", "Space", [Device("Reverb")]),
                  Track("Return", "Time", [Device("Delay")])],
        tempo=tempo, scenes=scenes + [Scene() for _ in range(4)],
        locators=[(0, "Start"), (16, "Check")], grooves=grooves or [], session_view=bool(grooves),
    )


def structure():
    return probe([
        Track("Group", "Outer", sends={"Space": 0.25}),
        Track("Group", "Inner", group="Outer"),
        Track("Midi", "Source", [Device("Drift")], group="Inner"),
        Track("Audio", "Bus", group="Outer"),
        Track("Audio", "Direct", pan=-0.25),
    ], 126)


def content(wav):
    groove = Clip("Offset", 4, [Note(60, i + (0.05 if i % 2 else 0), 0.25, 64 + i * 10)
                                for i in range(4)])
    notes = [Note(60, i, 0.25, 64 + i * 10) for i in range(4)]
    notes[0].deviation = 8
    notes[0].expression = {74: [(0, 50), (0.125, 95)]}
    midi = dict(notes=notes, groove="Offset", probability_group=(0.75, [3, 4]))
    audio = dict(sample=wav, warp=[(0, 0), (1, 2), (2, 4), (8, 16)])
    return probe([
        Track("Midi", "Expression", [Device("Drift")], [
            Clip("Session 1", 4, scene=0, modulation={"Pan": [(0, 0), (2, 0.25), (4, 0)]}, **midi),
            Clip("Timeline 1", 4, **midi),
        ], sends={"Space": 0.25}, automation={"Volume": [(0, 0.5), (2, 0.3), (4, 0.5)]}),
        Track("Audio", "Impulse", clips=[
            Clip("Session 2", 4, scene=0, **audio), Clip("Timeline 2", 4, fade=0.125, **audio),
        ]),
    ], 120, [groove])


def device_set(wav):
    tracks = [Track("Audio", "Probe input", sends={"Space": 0.25})]
    instruments = ("InstrumentGroupDevice DrumGroupDevice InstrumentImpulse OriginalSimpler MultiSampler "
                   "Operator Drift InstrumentMeld InstrumentVector UltraAnalog Collision LoungeLizard StringStudio").split()
    midi = [n for n in devices() if n.startswith("Midi")]
    effects = [n for n in devices() if n not in instruments + midi]

    def device(tag):
        if tag == "MultiSampler":
            return Device(tag, {"Lfo/IsOn": True, "Pitch/Envelope/IsOn": True}, sample=wav)
        if tag in {"DrumGroupDevice", "InstrumentImpulse", "OriginalSimpler", "Hybrid"}:
            return Device(tag, sample=wav)
        if tag == "Gate":
            return Device(tag, {"SideListen": True}, sidechain="Probe input")
        return Device(tag)

    for j, inst in enumerate(instruments):
        tracks.append(Track("Midi", inst, [device(n) for n in midi[j:j+1] + [inst]]))
    for j in range(0, len(effects), 5):
        tracks.append(Track("Audio", f"FX {j // 5 + 1}", [device(n) for n in effects[j:j+5]]))
    return probe(tracks, 132)


def generate(directory):
    wav = directory / "Probe.wav"
    with wav.open("xb") as handle:
        handle.write(signal())
    for name, spec in [("01-Structure", structure()), ("02-Content", content(wav)),
                       ("03-Devices", device_set(wav))]:
        write(spec, directory / (name + ".als"))


class GenerationTests(unittest.TestCase):
    def test_empty_looper(self):
        root = build(Set([Track("Audio", "Loop", [Device("Looper")])]))
        looper = root.find(".//Looper")
        self.assertIsNone(looper.find("SavedBuffer").text)
        for field in ("SavedSampleRate", "SavedChannelCount", "SavedTempo",
                      "SavedLengthInFrames", "SavedLengthInBeats"):
            with self.subTest(field=field):
                self.assertEqual(looper.find(field).get("Value"), "-1")

    def test_enabled_sampler_slots_have_initial_state(self):
        with tempfile.TemporaryDirectory() as tmp:
            wav = Path(tmp, "Probe.wav")
            wav.write_bytes(signal())
            root = build(device_set(wav), wav.parent)

        # Include both the standalone Simpler and the one inside the drum rack.
        expected = {"Filter": "SimplerFilter", "Lfo": "SimplerLfo", "Pitch/Envelope": "SimplerPitchEnvelope"}
        enabled = 0
        for device in root.findall(".//Devices/*"):
            if device.tag not in ("OriginalSimpler", "MultiSampler"):
                continue
            for path, tag in expected.items():
                if device.find(path + "/IsOn/Manual").get("Value") != "true":
                    continue
                enabled += 1
                with self.subTest(device=device.tag, module=path):
                    state = device.findall(path + "/Slot/Value/*")
                    self.assertEqual([node.tag for node in state], [tag])
        self.assertEqual(enabled, 9)

    def test_sampler_switches_are_independent(self):
        with tempfile.TemporaryDirectory() as tmp:
            wav = Path(tmp, "Probe.wav")
            wav.write_bytes(signal())
            tracks = []
            for name in ("Lfo", "Pitch/Envelope", "Default"):
                params = {} if name == "Default" else {name + "/IsOn": True, "Filter/IsOn": False}
                tracks.append(Track("Midi", name, [Device("MultiSampler", params, sample=wav)]))
            path = Path(tmp, "samplers.als")
            write(Set(tracks), path)
            root = ET.fromstring(gzip.decompress(path.read_bytes()))
            for track, device in zip(tracks, root.iter("MultiSampler"), strict=True):
                for module in ("Lfo", "Pitch/Envelope"):
                    with self.subTest(track=track.name, module=module):
                        slot = device.find(module + "/Slot/Value")
                        self.assertEqual(len(slot), int(module == track.name))
                self.assertIsNotNone(device.find("Filter/Slot/Value/SimplerFilter"))

            for tag in ("OriginalSimpler", "MultiSampler"):
                device = Device(tag, {"Shaper/IsOn": True}, sample=wav)
                with self.subTest(tag=tag), self.assertRaisesRegex(ValueError, "Shaper"):
                    build(Set([Track("Midi", tag, [device])]))

    def test_three_specs(self):
        # Only FileRef/Path depends on the test directory.
        expected = {
            "01-Structure": ("8d1b92cdc4a0bc51cbc52bb1b079eb450a13f9698aa68c8d86aeafb9159f99f5", 0),
            "02-Content": ("c10444fe8813f8b2d315b3cd5dfdb4b8a75856fda3c35df9495e6976eaf9068c", 2),
            "03-Devices": ("2e739cb842437ca7f8a79c3abf45543fea0f0d73205e4e25109f071deafe1d9a", 6),
        }
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp).resolve()
            generate(folder)
            for name, (digest, refs) in expected.items():
                path = folder / (name + ".als")
                report = validate(path)
                self.assertEqual(report["status"], "within_definition")
                self.assertEqual(report["format_version"], "12.0_12402/5")
                root = ET.fromstring(gzip.decompress(path.read_bytes()))
                paths = root.findall(".//FileRef/Path")
                self.assertEqual(len(paths), refs)
                for node in paths:
                    self.assertEqual(node.get("Value"), str(folder / "Probe.wav"))
                    node.set("Value", "Probe.wav")
                xml = b'<?xml version="1.0" encoding="UTF-8"?>\n' + ET.tostring(root) + b"\n"
                self.assertEqual(hashlib.sha256(xml).hexdigest(), digest)
                ids = [int(n.get("Id")) for n in root.iter() if "pointees" in holder_names(n.tag, n.attrib)]
                self.assertEqual(ids, list(range(16000, int(root.find("LiveSet/NextPointeeId").get("Value")))))
            chain = root.findall(".//Devices/*")
            self.assertEqual(len(chain), 91)
            self.assertEqual(len({d.tag for d in chain}), 71)
            self.assertEqual(len(root.findall(".//KeyMidi")), 17)
            self.assertEqual(len(root.findall(".//MacroSnapshot")), 4)

    def test_custom_project_and_no_clobber(self):
        from examples.project import project
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp, "a.als")
            spec = project()
            write(spec, path)
            data = path.read_bytes()
            root = ET.fromstring(gzip.decompress(data))
            tracks = root.find("LiveSet/Tracks")
            self.assertEqual(len(tracks), 5)
            self.assertEqual(len(root.findall(".//SendPreBool")), 1)
            self.assertEqual(len(tracks[1].findall(".//MidiNoteEvent")), 36)
            self.assertEqual(tracks[1].find(".//Drift/Filter_Frequency/Manual").get("Value"), "800")
            target = tracks[1].find(".//Drift/Filter_Frequency/AutomationTarget")
            self.assertEqual(tracks[1].find("AutomationEnvelopes//PointeeId").get("Value"), target.get("Id"))
            self.assertEqual(tracks[3].find(".//Gate//Routable/Target").get("Value"), "AudioIn/Track.3/PreFxOut")
            second = Path(tmp, "b.als")
            write(spec, second)
            self.assertEqual(second.read_bytes(), data)
            second.unlink()
            second.symlink_to(path)
            for dst in (path, second):
                with self.assertRaises(FileExistsError):
                    write(structure(), dst)
            self.assertEqual(path.read_bytes(), data)

    def test_wav_bounds_and_relative_path(self):
        with tempfile.TemporaryDirectory() as tmp:
            wav = Path(tmp, "a & b.wav")
            wav.write_bytes(signal())
            clip = Clip("Sound", 4, sample=wav, warp=[(0, 0), (9, 4)])
            spec = Set([Track("Audio", "Audio", clips=[clip])])
            dst = Path(tmp, "output", "new.als")
            with self.assertRaises(ValueError):
                write(spec, dst)
            clip.warp = [(0, 0), (8, 4)]
            write(spec, dst)
            root = ET.fromstring(gzip.decompress(dst.read_bytes()))
            self.assertEqual(root.find(".//RelativePath").get("Value"), "../a & b.wav")
            wav.write_bytes(signal()[:-20])
            with self.assertRaisesRegex(ValueError, "truncated"):
                write(spec, Path(tmp, "broken.als"))

    def test_invalid_inputs_produce_no_output(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp, "bad.als")
            for tracks in [
                [], [Track("Midi", "A", group="missing")],
                [Track("Audio", "A"), Track("Audio", "A")],
                [Track("Group", "G"), Track("Audio", "A"), Track("Midi", "B", group="G")],
                [Track("Midi", "A", sends={"missing": 1})],
                [Track("Audio", "A", [Device("Gate", sidechain="A")])],
                [Track("Audio", "A", [Device("Drift")])],
                [Track("Midi", "A", [Device("PluginDevice")])],
                [Track("Midi", "A", [Device("Drift", {"Unknown": 1})])],
                [Track("Midi", "A", [Device("MultiSampler")])],
                [Track("Midi", "A", pan=float("nan"))],
                [Track("Audio", "A", automation={"1/Feedback": [(0, 0)]})],
                [Track("Midi", "A", clips=[Clip("x", 4, [Note(128, 0, 1)])])],
                [Track("Midi", "A", clips=[Clip("x", 4, [Note(0, 0, 1)], probability_group=(1, [1, 2]))])],
                [Track("Midi", "A", clips=[Clip("x", 4, scene=8)])],
                [Track("Midi", "A", clips=[Clip("x", 4, scene=1)] * 2)],
                [Track("Midi", "A", clips=[Clip("x", 4), Clip("y", 4, start=3)])],
            ]:
                with self.subTest(tracks=tracks), self.assertRaises(ValueError):
                    write(Set(tracks), path)
                self.assertFalse(path.exists())
