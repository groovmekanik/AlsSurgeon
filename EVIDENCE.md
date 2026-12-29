# Evidence and limits

## Generation

On 2026-12-29, all three [public test Sets](tests/test_generation.py) opened,
saved and reopened without warnings in **Live 12.4.17 Suite**. The three
inputs and the impulse WAV matched the run manifest. The inputs also matched
the public XML digests after normalising the absolute sample path. All six
Sets passed structural and reference validation for `12.0_12402/5`.

Each column counts distinct XML paths reported by `compare` between a generated
Set and its own Live save. The earlier run used the original research components.

| Set | What survived the public round trip | Public paths changed | Earlier paths changed |
| --- | --- | ---: | ---: |
| Structure | Nested groups, Main and group routing, two returns, sends, eight scenes including 108 BPM in 3/4, two locators | 14 | 14 |
| Content | Session and Arrangement clips, note expression, probability group, groove, pan modulation, volume automation, warp markers and fades | 25 | 31 |
| Devices | 91 devices of 71 types in order across 35 chains, 17 rack mappings, four variations, Gate sidechain and sample links | 1,427 | 50 |

**Devices gained seven subtrees.** Both Simpler instances, including the one
in the drum rack, had enabled but empty filter, low-frequency oscillator and
pitch envelope slots. Sampler had an enabled but empty filter slot. Live
populated all seven on save, accounting for 1,379 added XML nodes. It assigned
143 new automation targets and 112 modulation targets, advancing
`NextPointeeId` from 24805 to 25060. No existing nodes were removed or
reordered. Existing control values and envelope targets were unchanged.

Live also renumbered MIDI controls under `NoteAlgorithms`, updated display
names, colours and sample metadata, and wrote `-1` for the empty Looper's
saved recording properties. All eight sample references still resolved to
the original WAV. The two numeric changes in Content preserved the groove
time at double precision and the volume point at single precision.

These checks cover the three public inputs only. Playback, including the
audible effect of the added device state, was not tested. The generated
header identifies Live 12.4.6. Opening in that build remains untested.

### Public components

`components.json.gz` contains XML fragments for assembly. No source Set is
required. The original fragments still encoded named preset settings and
sample-specific values even after their paths were removed. Public fragments
use per-control observations across Live 12 Sets, excluding file preset
references when collecting common values. The nested effects rack was rebuilt
from separate components, macro variations replaced with simple test values,
and sample references and region ends bound at write time. The examples and
tests need no external media. The tests synthesize a quiet impulse WAV.

The public API and original writer produced identical decompressed XML when
given the same sanitised component state, after replacing only the absolute
path to Probe.wav. Tests pin the **public** XML digests.

A separate comparison with the original private outputs found **26, 26 and
969 differing attribute values** respectively after the same path adjustment.
The first two include 24 return-effect controls, a synth serial field and a
colour counter. The third also includes rack and other device parameters,
sample regions and metadata. All three retained every element, child order,
attribute name, text, ID and reference relationship, and the same clip, note
and automation events. Device settings can change sound.

To verify a changed specification natively,
open a fresh output in 12.4.17 Suite, record any repair or media warnings,
Save As to a different path, close and reopen that copy, then compare it with
the generated input and check the relationships above.

## Reading the schema

`schema.zip` contains JSON. Use `definition()` for the index, an exact version
for its keys and evidence, or `"11"` or `"12"` for a major base. Exact identity
combines MinorVersion and SchemaChangeCount, including `missing`. A creator
label alone is insufficient. Prerelease saves contribute only where no release
sources existed. The 315 definition sources include 30 known native saves.
All 315 passed the distributed validator. They are calibration data.

- Keys normally match tags. Conflicting contexts use parent paths, resolved
  by `resolve_key`. Each key includes occurrences, source counts, lexical
  types, observed cardinalities and adjacent child pairs with witness counts.
  `child_order_classes` distinguishes ordered, unordered and sparse evidence.
- `version_differences` records 903 member differences with always, optional,
  absent and insufficient-evidence versions. The validator can borrow from a
  major base unless a difference blocks it. It reports inherited evidence
  separately. Presence and repetition checks use cross-version optionality
  and repetition. KeyMidi has a calibrated signature exception.
- `references` records six reference rules, two next-ID counters, resolution
  rates, scopes and sentinels. The toolkit also checks duplicate track,
  device, pointee and clip-local note IDs and probability-group membership.
  Other numeric IDs and routing strings are not generally resolved.
- Value summaries include small sets with source counts and numeric ranges.
  Potentially identifying literals and metadata are withheld (`redacted`).
  Counterexamples are advisory. Manual combines many unrelated parameters.
  Macro values may be fractional despite integer-only observations.
- `text_classes` distinguishes observed hex JSON and property lists from
  opaque state. No payloads, source lists or inventories are in the schema.

Historically 1,611 of 1,698 other Live 11/12 Sets matched the research
definition, including 839 of 915 from unrelated project folders. This is
observational coverage. Live 12.3 reached only 93.69% in the original
structural sampling exercise. Thin versions, MIDI Tools filters, mappings
and unobserved contexts remain gaps.

## Upgrade observations

Live 12.4.6 opened and resaved 26 of 27 older examples to `12.0_12402/5`.
Some reported missing media or plug-ins. The refusal had a rewritten
`11.0_11300/7` header and empty lane lists. Live 11.3.43 could resave it,
but 12.4.6 still refused that copy. The cause was not isolated. This is
not evidence against native 11.3 Sets.

| Inputs | Observed changes on upgrade |
| --- | --- |
| Older Live 11 and 12 | NeedRefreeze and NeedArrangerRefreeze removed where present |
| Live 11 and 12.0 | RootNote became Root, SideChainEq split into controls, WaveShaper replaced by Ws members, Limiter link controls changed |
| Live 11 | MasterTrack became MainTrack, ExpressionLane became MidiEditorLaneModel, lane counts changed from 4+2 to 5+3, send Active became EnabledByUser, MxDPatchRef became MxPatchRef, IsSongTempoMaster became IsSongTempoLeader |
| 12.0 | RecombineAlgorithm flags replaced by PermutedDimension, some MIDI effect scale flags removed |
| 12.1 | AudioClip AutoWarpPending and WasMuted removed |
| `12.0_12402/2` | Mixer UserTempoAutomation added |

These are co-occurring changes in individual examples. Some upgrades reduced
per-note event or clip-envelope counts. Reversibility and downgrade behaviour
are unknown. No conversion is implemented.
