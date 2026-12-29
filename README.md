# alsSurgeon

[MIT licence](LICENSE)

Build, inspect, compare and edit Ableton Live Sets offline with Python 3.10+.
Only the standard library is required. Clone the repository and run Python from
its root, or put the checkout on `PYTHONPATH`. Keep the two data files inside
`als_surgeon/` with the code.

Generation targets **`12.0_12402/5`**. Validation covers 28 observed Live 11 and
12 formats. All three test Sets opened, saved and reopened without warnings
in **Live 12.4.17 Suite**. Live preserved the tested musical events, routing
and device controls. Playback was not tested.
See [verification and limits](EVIDENCE.md#generation).

## Make a Set

```python
from als_surgeon import Clip, Device, Note, Set, Track, write

riff = Clip("Answer", 4, [Note(48, 0, 1), Note(55, 1.5, 0.5), Note(60, 3, 1)])
song = Set([
    Track("Midi", "Keys", [Device("Drift", {"Filter_Frequency": 850})],
          clips=[riff], sends={"Space": 0.2},
          automation={"Volume": [(0, 0.4), (4, 0.65)]}),
    Track("Return", "Space", [Device("Reverb")]),
], tempo=114)
report = write(song, "Answer.als")
print(report)
```

`write` checks the serialized XML before atomically creating a **new** gzip
file. Existing files and symlinks are refused. Use a filesystem supporting
hard links. `build(song)` returns a fresh ElementTree root for inspection.

- Tracks use unique names. Put group children immediately after their parent
  with `group="Band"`. Put returns last. Sends reference return names. A Gate
  accepts `sidechain="Keys"` for a pre-effects input from another track.
- Times are beats from zero. `Note(pitch, time, duration, velocity=100)` uses
  clip-relative time. Arrangement clips use `start=` and cannot overlap.
  Use `scene=0` for the first Session slot. The default is eight scenes.
- `Clip("Loop", 8, sample="loop.wav")` maps the whole mono or stereo PCM WAV
  to eight beats. Supply `warp=[(seconds, beat), ...]` and `fade=` in beats
  for more control. Samples stay external. The Set stores relative and absolute
  paths. Keep media together and review paths before sharing.
- `devices()` lists 69 insertable XML tags. `parameters("Drift")` lists
  controls and raw starting values. Use booleans or numbers, in XML units.
  Order MIDI effects before the instrument and audio effects after it.
  DrumGroupDevice, MultiSampler, OriginalSimpler, InstrumentImpulse and Hybrid
  need `Device(tag, sample=...)`. Each uses one WAV across its sample slots.
- Enable Sampler's LFO and pitch envelope with
  `Device("MultiSampler", {"Lfo/IsOn": True, "Pitch/Envelope/IsOn": True}, sample="hit.wav")`.
  The writer fills both slots and assigns fresh target IDs. Enabling a module
  without available state raises `ValueError`. Disabling one preserves its state.
- Track automation and Session clip modulation accept lists of increasing
  `(beat, value)` points. Use `Volume`, `Pan` or a zero-based device index
  and path such as `0/Filter_Frequency`. Use continuous controls only.
  Parameter meanings, units and legal ranges are only partially understood.

Run [minimal](examples/minimal.py) and [multi-track](examples/project.py)
examples with `python3 -m examples.minimal` and `python3 -m examples.project`.
See [the three test specifications](tests/test_generation.py) for nested groups,
scene changes, grooves, expression, probability groups, audio and racks.

## Inspect and check

```sh
python3 -m als_surgeon inspect Answer.als --output inspection.json
python3 -m als_surgeon decompose Answer.als --output nodes.json.gz
python3 -m als_surgeon validate Answer.als
python3 -m unittest discover -s tests
```

Commands read gzip or plain XML and print JSON unless given `--output`.
The default decompressed limit is 512 MiB (`--max-xml-mb`). Reports may include
private data. Validation exits nonzero for unknown formats or structural
findings. Inherited evidence and value exceptions are advisory. Comparison
groups changes by XML path and matches same-tag siblings by position.
Decomposition exposes ordered nodes, comments and opaque text. XML parsing
normalises entities and line endings.

## Edit a copy

```python
from als_surgeon import compare, edit_copy, inspect_als

source = "Answer.als"
before = inspect_als(source)
edit_copy(source, "Edited.als", {
    "LiveSet/Tracks/MidiTrack/Name/UserName": "Lead",
    "LiveSet/Tracks/MidiTrack/Name/EffectiveName": "Lead",
}, expected_sha256=before.sha256)
print(compare(source, "Edited.als")["differences"])
```

Each path must select one existing `Value` attribute's element under `Ableton`.
Supported tags are Name, UserName, EffectiveName, Annotation, Color and Manual.
Edits patch UTF-8 bytes, preserve all other decompressed bytes, and require a
matching source hash and a passing result. They do not update related labels,
automation or media. An edit cannot enable an empty Simpler or Sampler slot.
Inspect the diff before using the copy.

To save the comparison as a JSON report, run

```sh
python3 -m als_surgeon compare Answer.als Edited.als --output diff.json
```

## Explore the schema

```python
from als_surgeon import definition, resolve_key

index = definition()
print(list(index["versions"]))
key, _ = resolve_key(index["keying"], ["Ableton", "LiveSet", "Tracks", "MidiTrack"])
print(definition("11.0_11300/7")["keys"][key]["child_order"])
print([d for d in index["version_differences"] if d["key"] == key])
```

This is an independent observational toolkit. No version conversion, plug-in
or Max device generation, hardware configuration, arbitrary rack design,
playback guarantee or complete Ableton schema is provided.

## Contributing

Issues and pull requests are welcome. Contributions that improve our
understanding of the ALS format are particularly valuable, including
observations from different versions of Live, undocumented structures,
compatibility findings and generation or validation failures.

**Reporting issues**

- Include the exact Live version, operating system and Python version where
  relevant.
- Describe the expected and observed behaviour, with a minimal reproducible
  example where possible.
- Remove personal information, private project content, filesystem paths and
  proprietary material before sharing files or reports.

**Submitting pull requests**

- Keep changes focused and consistent with the existing implementation.
- Include regression tests for fixes and new functionality.
- Distinguish observed schema behaviour from assumptions and native Live
  verification.
- Run `python3 -m unittest discover -s tests -v` before submitting.

For substantial changes, please open an issue first to discuss the proposed
approach.

## Origins and future work

alsSurgeon started as an investigation into what it would take to open a
Live 12 Set in Live 11 without losing the music. Comparing hundreds of Sets
revealed how Live stores tracks, clips, devices and automation, and how
those structures change between versions. That research also made it
possible to build new Sets from scratch.

Backwards compatibility remains a goal. A useful next step is to map what
happens to individual devices and their automation when Live upgrades a Set.
That would help a future converter explain which parts an older version can
preserve, which need translating and which would be lost.
