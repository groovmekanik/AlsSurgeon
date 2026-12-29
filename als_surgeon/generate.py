"""Build a new Live 12 Set from ordered components and an explicit specification."""

from __future__ import annotations

import gzip
import json
import math
import os
import wave
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

from . import files, schema

VERSION = "12.0_12402/5"
ORDER = """
NextPointeeId OverwriteProtectionNumber LomId LomIdView Tracks MainTrack PreHearTrack
SendsPre Scenes Transport SessionScrollPos SelectedBreakpointValue SignalModulations
GlobalQuantisation AutoQuantisation Grid ScaleInformation InKey SmpteFormat TimeSelection
SequencerNavigator IsContentSplitterOpen IsExpressionSplitterOpen ExpressionLanes
ContentLanes ViewStateFxSlotCount ViewStateSessionMixerVolumeSectionHeight
ViewStateArrangerMixerVolumeSectionHeight ShouldSceneTempoAndTimeSignatureBeVisible
WaveformVerticalZoomFactor IsWaveformVerticalZoomActive Locators DetailClipKeyMidis
TracksListWrapper VisibleTracksListWrapper ReturnTracksListWrapper ScenesListWrapper
CuePointsListWrapper SelectedDocumentViewInMainWindow Annotation SoloOrPflSavedValue
SoloInPlace CrossfadeCurve LatencyCompensation HighlightedTrackIndex GroovePool
AutomationMode SnapAutomationToGrid ArrangementOverdub ColorSequenceIndex
AutoColorPickerForPlayerAndGroupTracks AutoColorPickerForReturnAndMainTracks ViewData
ResetNonautomatedMidiControllersOnClipStarts MidiFoldIn MidiFoldMode MultiClipFocusMode
MultiClipLoopBarHeight MidiPrelisten LinkedTrackGroups NoteSpellingPreference
AccidentalSpellingPreference PreferFlatRootNote UseWarperLegacyHiQMode VideoWindowRect
ShowVideoWindow TuningSystems TrackHeaderWidth ViewStateMainWindowClipDetailOpen
ViewStateMainWindowHiddenOtherDocViewTypeClipDetailOpen
ViewStateMainWindowHiddenOtherDocViewTypeDeviceDetailOpen
ViewStateMainWindowDeviceDetailOpen ViewStateSecondWindowClipDetailOpen
ViewStateSecondWindowDeviceDetailOpen ViewStates NoteAlgorithms
""".split()
SUB = ET.SubElement
INSTRUMENTS = frozenset("""
InstrumentGroupDevice DrumGroupDevice InstrumentImpulse OriginalSimpler MultiSampler
Operator Drift InstrumentMeld InstrumentVector UltraAnalog Collision LoungeLizard StringStudio
""".split())
Points = list[tuple[float, float]]


@dataclass
class Scene:
    name: str = ""
    tempo: float | None = None
    meter: int | None = None  # Live's TimeSignatureId


@dataclass
class Note:
    pitch: int
    time: float
    duration: float
    velocity: int = 100
    deviation: int = 0
    expression: dict[int, Points] = field(default_factory=dict)


@dataclass
class Clip:
    name: str
    length: float
    notes: list[Note] = field(default_factory=list)
    scene: int | None = None  # zero-based Session slot, otherwise Arrangement
    start: float = 0
    groove: str | None = None
    # One probability group per clip, referencing one-based input note numbers.
    probability_group: tuple[float, list[int]] | None = None
    modulation: dict[str, Points] = field(default_factory=dict)
    sample: Path | None = None
    warp: Points = field(default_factory=list)  # seconds, beat
    fade: float = 0


@dataclass
class Device:
    tag: str
    parameters: dict[str, float | bool] = field(default_factory=dict)
    sidechain: str | None = None
    sample: Path | None = None


@dataclass
class Track:
    kind: str
    name: str
    devices: list[Device] = field(default_factory=list)
    clips: list[Clip] = field(default_factory=list)
    group: str | None = None
    sends: dict[str, float] = field(default_factory=dict)
    volume: float = 0.5
    pan: float = 0
    automation: dict[str, Points] = field(default_factory=dict)


@dataclass
class Set:
    tracks: list[Track]
    tempo: float = 120
    scenes: list[Scene] = field(default_factory=lambda: [Scene() for _ in range(8)])
    locators: list[tuple[float, str]] = field(default_factory=list)
    grooves: list[Clip] = field(default_factory=list)
    session_view: bool = False


@lru_cache(maxsize=1)
def _parts():
    with gzip.open(Path(__file__).with_name("components.json.gz")) as handle:
        return json.load(handle)


def component(key):
    return ET.fromstring(_parts()[key])


def devices() -> list[str]:
    """Top-level device tags. DrumCell and Flanger are embedded rack components."""
    return sorted(k[7:] for k in _parts()
                  if k.startswith("device/"))


def parameters(tag: str) -> dict[str, str]:
    """Unique parameter paths and their raw initial Manual values."""
    if tag not in devices():
        raise ValueError(f"unsupported device {tag!r}")
    result = {}

    def visit(node, prefix):
        for child in node:
            if child.tag == "Devices":
                continue
            path = prefix + child.tag
            manual = child.find("Manual")
            if manual is not None:
                result[path] = manual.get("Value")
            else:
                visit(child, path + "/")

    root = component("device/" + tag)
    visit(root, "")
    result.pop("SideChain/OnOff", None)  # Routing is configured via sidechain.
    return {k: v for k, v in result.items() if len(root.findall(k)) == 1}


def value(parent, tag, v):
    return SUB(parent, tag, Value=str(v))


def setv(parent, path, v):
    parent.find(path).set("Value", str(v))


def number(v, low=-math.inf, high=math.inf):
    if type(v) not in (int, float) or not math.isfinite(v) or not low <= v <= high:
        raise ValueError(f"expected a finite number in [{low}, {high}], got {v!r}")
    return v


def integer(v, low, high):
    if type(v) is not int:
        raise ValueError(f"expected an integer, got {v!r}")
    return number(v, low, high)


def points(items, end=math.inf):
    previous = -1
    if not items:
        raise ValueError("expected at least one point")
    for t, v in items:
        if number(t, 0, end) <= previous:
            raise ValueError("point times must increase")
        previous = t
        yield t, number(v)


def attach_sample(node, path, directory):
    path = Path(path).expanduser().resolve()
    with wave.open(str(path), "rb") as w:
        frames, rate = w.getnframes(), w.getframerate()
        if not frames or not rate or w.getnchannels() not in (1, 2):
            raise ValueError("expected non-empty mono or stereo PCM WAV")
        w.setpos(frames - 1)
        if len(w.readframes(1)) != w.getsampwidth() * w.getnchannels():
            raise ValueError("truncated WAV")
    for ref in node.iter("SampleRef"):
        for key, v in [
            ("FileRef/RelativePath", Path(os.path.relpath(path, directory)).as_posix()),
            ("FileRef/Path", path), ("FileRef/OriginalFileSize", path.stat().st_size),
            ("DefaultDuration", frames), ("DefaultSampleRate", rate),
        ]:
            setv(ref, key, v)
    for part in node.iter("MultiSamplePart"):
        for key in ("SampleEnd", "SustainLoop/End", "ReleaseLoop/End"):
            setv(part, key, frames - 1)
    return frames / rate


def midi_notes(notes, spec):
    keys = SUB(notes, "KeyTracks")
    lists = SUB(SUB(notes, "PerNoteEventStore"), "EventLists")
    groups = SUB(notes, "NoteProbabilityGroups")
    pitches = {}
    for i, note in enumerate(spec.notes, 1):
        integer(note.pitch, 0, 127)
        number(note.time, 0, spec.length)
        if number(note.duration) <= 0 or note.time >= spec.length:
            raise ValueError("a note must start inside the clip and have positive duration")
        pitches.setdefault(note.pitch, []).append((i, note))
        for cc, curve in note.expression.items():
            expr = SUB(SUB(lists, "PerNoteEventList", Id=str(len(lists)),
                           NoteId=str(i), CC=str(integer(cc, 0, 127))), "Events")
            for t, v in points(curve, note.duration):
                SUB(expr, "PerNoteEvent", TimeOffset=str(t), Value=str(v))

    for pitch, entries in sorted(pitches.items()):
        key = SUB(keys, "KeyTrack", Id=str(len(keys)))
        events = SUB(key, "Notes")
        value(key, "MidiKey", pitch)
        for i, note in sorted(entries, key=lambda pair: pair[1].time):
            event = SUB(events, "MidiNoteEvent", Time=str(note.time), Duration=str(note.duration),
                        Velocity=str(integer(note.velocity, 1, 127)), OffVelocity="64", NoteId=str(i))
            if note.deviation:
                event.set("VelocityDeviation", str(integer(note.deviation, -127, 127)))
    if spec.probability_group is not None:
        probability, members = spec.probability_group
        if len(set(members)) != len(members) or len(members) < 2:
            raise ValueError("expected at least two distinct note numbers")
        group = component("NoteProbabilityGroup")
        for i in members:
            SUB(group.find("Notes"), "NoteId", NoteId=str(integer(i, 1, len(spec.notes))))
        setv(group, "Probability", number(probability, 0, 1))
        groups.append(group)
    value(SUB(notes, "ProbabilityGroupIdGenerator"), "NextId", 1 + len(groups))
    value(SUB(notes, "NoteIdGenerator"), "NextId", 1 + len(spec.notes))


def clip(spec, index, grooves, directory):
    midi = spec.sample is None
    if number(spec.length) <= 0 or (spec.groove is not None and spec.groove not in grooves):
        raise ValueError("clip needs positive length and a known groove")
    start = number(spec.start, 0)
    if spec.scene is not None and start:
        raise ValueError("Session clips start at zero")
    c = component("MidiClip" if midi else "AudioClip")
    c.attrib.update(Id=str(index), Time=str(start))
    for p, v in [
        ("Name", spec.name), ("CurrentStart", start), ("CurrentEnd", number(start + spec.length)),
        ("Loop/LoopEnd", spec.length), ("Loop/OutMarker", spec.length),
        ("Loop/HiddenLoopEnd", spec.length), ("GrooveSettings/GrooveId", grooves.get(spec.groove, -1)),
        ("TimeSelection/AnchorTime", 0), ("TimeSelection/OtherTime", spec.length),
    ]:
        setv(c, p, v)
    if midi:
        if spec.warp or spec.fade:
            raise ValueError("warp markers and fades require audio")
        midi_notes(c.find("Notes"), spec)
    else:
        if spec.notes or spec.probability_group:
            raise ValueError("audio clips cannot have notes")
        seconds = attach_sample(c, spec.sample, directory)
        markers = spec.warp or [(0, 0), (seconds, spec.length)]
        previous = -1
        for j, (sec, beat) in enumerate(points(markers, seconds)):
            if (j == 0 and (sec or beat)) or beat <= previous:
                raise ValueError("warp must start at (0, 0) with increasing beats")
            SUB(c.find("WarpMarkers"), "WarpMarker", Id=str(j), SecTime=str(sec), BeatTime=str(beat))
            previous = beat
        if previous < spec.length:
            raise ValueError("warp must cover the clip")
        setv(c, "IsWarped", "true")
        setv(c, "Fade", "true")
        if spec.fade:
            for side in ("In", "Out"):
                setv(c, "Fades/Fade" + side + "Length", number(spec.fade, 0, spec.length / 2))
                setv(c, "Fades/IsDefaultFade" + side, "false")
    return c


def add_devices(dest, spec, ids, directory):
    audio = spec.kind != "Midi"
    for j, device in enumerate(spec.devices):
        tag = device.tag
        if tag not in devices():
            raise ValueError(f"unsupported device {tag!r}")
        if tag in INSTRUMENTS:
            if audio:
                raise ValueError("instruments require MIDI input")
            audio = True
        elif (tag.startswith("Midi") and audio) or (not tag.startswith("Midi") and not audio):
            raise ValueError(f"{tag} is misplaced on {spec.name}")
        d = component("device/" + tag)
        d.set("Id", str(j))
        if device.sidechain is not None:
            if tag != "Gate" or device.sidechain == spec.name or device.sidechain not in ids:
                raise ValueError("Gate requires a different source track")
            setv(d, "SideChain/OnOff/Manual", "true")
            route = d.find(".//Routable")
            setv(route, "Target", f"AudioIn/Track.{ids[device.sidechain]}/PreFxOut")
            setv(route, "UpperDisplayString", device.sidechain)
            setv(route, "LowerDisplayString", "Pre FX")
        if (d.find(".//SampleRef") is not None) != (device.sample is not None):
            raise ValueError(f"sample missing or inapplicable for {tag}")
        if device.sample is not None:
            attach_sample(d, device.sample, directory)
        if device.parameters:
            allowed = parameters(tag)
            for key, v in device.parameters.items():
                if key not in allowed:
                    raise ValueError(f"unsupported control {tag}/{key}")
                if allowed[key] in ("true", "false"):
                    if type(v) is not bool:
                        raise ValueError(f"{key} requires a boolean")
                    v = str(v).lower()
                else:
                    number(v)
                setv(d, key + "/Manual", v)
            if tag in ("OriginalSimpler", "MultiSampler"):
                for path in schema.SAMPLER_SLOTS:
                    if not device.parameters.get(path + "/IsOn"):
                        continue
                    slot = d.find(path + "/Slot/Value")
                    if len(slot):
                        continue
                    if path not in ("Lfo", "Pitch/Envelope"):
                        raise ValueError(f"no initial state for {tag}/{path}")
                    # Both instruments use the same module XML. IDs are allocated after assembly.
                    source = component("device/OriginalSimpler")
                    slot.append(source.find(path + "/Slot/Value")[0])
        dest.append(d)


def track(spec, index, ids, returns, scenes, directory):
    kind = spec.kind
    t = component(kind + "Track")
    if index:
        t.set("Id", str(index))
    parent = ids.get(spec.group, -1)
    for p, v in [
        ("Name/UserName", spec.name), ("Name/EffectiveName", spec.name),
        ("TrackGroupId", parent), ("DeviceChain/Mixer/Volume/Manual", number(spec.volume, 0, 1.99526238)),
        ("DeviceChain/Mixer/Pan/Manual", number(spec.pan, -1, 1)),
    ]:
        if t.find(p) is not None:
            setv(t, p, v)
    if index:
        setv(t, "Color", index % 60)
    if parent != -1:
        out = t.find("DeviceChain/AudioOutputRouting")
        setv(out, "Target", "AudioOut/GroupTrack")
        setv(out, "UpperDisplayString", "Group")
    if kind == "Group":
        setv(t, "TrackUnfolded", "true")
    for j in range(len(scenes)):
        if kind == "Group":
            value(SUB(t.find("Slots"), "GroupTrackSlot", Id=str(j)), "LomId", 0)
        if kind != "Return":
            for slots in t.findall(".//ClipSlotList"):
                slot = SUB(slots, "ClipSlot", Id=str(j))
                value(slot, "LomId", 0)
                SUB(SUB(slot, "ClipSlot"), "Value")
                value(slot, "HasStop", "true")
    if spec.sends.keys() - set(returns) or (kind == "Return" and spec.sends):
        raise ValueError(f"invalid return send on {spec.name}")
    if index:
        for j, name in enumerate(returns):
            send = component("TrackSendHolder")
            send.set("Id", str(j))
            if kind == "Return":
                setv(send, "EnabledByUser", "false")
            elif name in spec.sends:
                setv(send, "Send/Manual", number(spec.sends[name], 0, 1))
            t.find("DeviceChain/Mixer/Sends").append(send)
    add_devices(t.find("DeviceChain/DeviceChain/Devices"), spec, ids, directory)
    return t


def envelope(dest, target, events, meter=False, length=None):
    env = component("MeterEnvelope" if meter else "TempoEnvelope")
    env.set("Id", str(len(dest)))
    setv(env, "EnvelopeTarget/PointeeId", target.get("Id"))
    container = env.find("Automation/Events")
    container.clear()
    for i, (time, v) in enumerate(events):
        SUB(container, "EnumEvent" if meter else "FloatEvent", Id=str(i), Time=str(time), Value=str(v))
    if length is not None:
        env.tag = "ClipEnvelope"
        SUB(SUB(env, "LoopSlot"), "Value")
        scroller = SUB(env, "ScrollerTimePreserver")
        value(scroller, "LeftTime", 0)
        value(scroller, "RightTime", length)
    dest.append(env)


def automate(t, curves, c=None, length=None):
    for key, curve in curves.items():
        if key in ("Volume", "Pan"):
            control = t.find("DeviceChain/Mixer/" + key)
        else:
            slot, _, path = key.partition("/")
            chain = t.find("DeviceChain/DeviceChain/Devices")
            if slot not in {str(i) for i in range(len(chain))} or path not in parameters(chain[int(slot)].tag):
                raise ValueError(f"unknown automation target {key!r}")
            control = chain[int(slot)].find(path)
        target = control.find("AutomationTarget" if c is None else "ModulationTarget")
        initial = control.find("Manual").get("Value")
        if target is None or initial in ("true", "false"):
            raise ValueError(f"unsupported envelope for {key}")
        dest = t.find("AutomationEnvelopes/Envelopes") if c is None else c.find("Envelopes/Envelopes")
        events = [(-63072000, initial if c is None else 0), *points(curve, length or math.inf)]
        envelope(dest, target, events, length=length)


def add_clips(t, spec, grooves, directory):
    seq = t.find("DeviceChain/MainSequencer")
    end = 0
    for item in sorted(spec.clips, key=lambda c: c.start):
        if spec.kind not in ("Audio", "Midi") or (spec.kind == "Audio") != (item.sample is not None):
            raise ValueError(f"incompatible clip on {spec.name}")
        if item.scene is not None:
            slots = seq.find("ClipSlotList")
            slot = slots[integer(item.scene, 0, len(slots) - 1)]
            dest = slot.find("ClipSlot/Value")
            if len(dest):
                raise ValueError("Session slot is occupied")
        else:
            if item.start < end or item.modulation:
                raise ValueError("Arrangement clips must not overlap or carry Session modulation")
            end = item.start + item.length
            path = "Sample" if item.sample is not None else "ClipTimeable"
            dest = seq.find(path + "/ArrangerAutomation/Events")
        c = clip(item, len(dest), grooves, directory)
        dest.append(c)
        automate(t, item.modulation, c, item.length)


def build(spec: Set, directory: Path = Path(".")) -> ET.Element:
    """Construct a fresh tree. Relative sample paths use the Set's output directory."""
    if not spec.scenes or not spec.tracks or spec.tracks[0].kind == "Return":
        raise ValueError("supply at least one scene and one regular track")
    ids = {}
    returns = []
    parents = [None]
    for index, item in enumerate(spec.tracks, 1):
        if not item.name or item.name in ids or item.kind not in ("Midi", "Audio", "Group", "Return"):
            raise ValueError("tracks need a supported kind and a unique nonempty name")
        if item.kind == "Return":
            if item.group is not None:
                raise ValueError("returns cannot belong to a group")
            returns.append(item.name)
        elif returns:
            raise ValueError("place returns last")
        if item.group not in parents:
            raise ValueError("group children must follow their parent contiguously")
        parents = parents[:parents.index(item.group) + 1]
        if item.kind == "Group":
            parents.append(item.name)
        ids[item.name] = index

    minor, change = VERSION.split("/")
    root = ET.Element(
        "Ableton",
        MajorVersion="5",
        MinorVersion=minor,
        SchemaChangeCount=change,
        Creator="Ableton Live 12.4.6",
        Revision="0de5c8fa9a692293676cb7700a15afb2046ee1f7",
    )
    s = SUB(root, "LiveSet")
    for key in ORDER:
        if key == "MainTrack":
            s.append(track(Track("Main", "Main"), 0, ids, returns, spec.scenes, directory))
        elif key == "PreHearTrack":
            s.append(track(Track("PreHear", "Preview"), 0, ids, returns, spec.scenes, directory))
        elif key in ("Tracks", "Scenes", "Locators", "GroovePool"):
            SUB(s, key)
        else:
            s.append(component("global/" + key))
    tracks = s.find("Tracks")
    for item in spec.tracks:
        tracks.append(track(item, ids[item.name], ids, returns, spec.scenes, directory))
    sends = s.find("SendsPre")
    sends.clear()
    for j in range(len(returns)):
        SUB(sends, "SendPreBool", Id=str(j), Value="false")
    for j, item in enumerate(spec.scenes):
        scene = component("Scene")
        scene.set("Id", str(j))
        setv(scene, "Name", item.name)
        if item.meter is not None:
            setv(scene, "IsTimeSignatureEnabled", "true")
            if integer(item.meter, 200, 204) not in (200, 201, 204):
                raise ValueError("use an observed scene meter ID (200, 201, 204)")
            setv(scene, "TimeSignatureId", item.meter)
        if item.tempo is not None:
            setv(scene, "IsTempoEnabled", "true")
            setv(scene, "Tempo", number(item.tempo, 20, 999))
        s.find("Scenes").append(scene)
    locs = SUB(s.find("Locators"), "Locators")
    for i, (beat, name) in enumerate(sorted(spec.locators)):
        loc = SUB(locs, "Locator", Id=str(i))
        for p, v in [("LomId", 0), ("Time", number(beat, 0)), ("Name", name),
                     ("Annotation", ""), ("IsSongStart", "false")]:
            value(loc, p, v)
    pool = s.find("GroovePool")
    value(pool, "LomId", 0)
    grooves = SUB(pool, "Grooves")
    groove_ids = {}
    for i, item in enumerate(spec.grooves, 1):
        if (not item.name or item.name in groove_ids or item.start or item.scene is not None
                or item.sample is not None or item.modulation):
            raise ValueError("grooves require uniquely named, unplaced MIDI clips")
        g = component("Groove")
        g.set("Id", str(i))
        setv(g, "Name", item.name)
        g.find("Clip/Value").append(clip(item, 0, {}, directory))
        grooves.append(g)
        groove_ids[item.name] = i
    value(pool, "DefaultGrooveId", 1 if spec.grooves else -1)
    SUB(pool, "GroovesListWrapper", LomId="0")
    setv(s, "HighlightedTrackIndex", 0)
    setv(s, "SelectedDocumentViewInMainWindow", 0 if spec.session_view else 1)

    # Allocate after assembling nested chains. Envelopes refer to the final IDs.
    counter = 16000
    for x in s.iter():
        if "pointees" in schema.holder_names(x.tag, x.attrib):
            x.set("Id", str(counter))
            counter += 1
    setv(s, "NextPointeeId", counter)
    main = s.find("MainTrack")
    mixer = main.find("DeviceChain/Mixer")
    setv(mixer, "Tempo/Manual", number(spec.tempo, 20, 999))
    dest = main.find("AutomationEnvelopes/Envelopes")
    envelope(dest, mixer.find("TimeSignature/AutomationTarget"), [(-63072000, 201)], True)
    envelope(dest, mixer.find("Tempo/AutomationTarget"), [(-63072000, spec.tempo)])
    for t, item in zip(tracks, spec.tracks):
        add_clips(t, item, groove_ids, directory)
        automate(t, item.automation)
    return root


def write(spec: Set, path: Path) -> dict:
    """Validate the serialized Set before publishing to a new file."""
    path = Path(path).expanduser()
    root = build(spec, path.parent.resolve())
    xml = b'<?xml version="1.0" encoding="UTF-8"?>\n' + ET.tostring(root, encoding="utf-8") + b"\n"
    report = schema.check(files.parse_als_xml(xml))
    if report["status"] != "within_definition":
        raise ValueError(report)
    files.write_new(path, xml)
    return report
