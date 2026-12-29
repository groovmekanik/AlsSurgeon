# Evidence and limits

## Generation

All [three test Sets](tests/test_generation.py) opened, saved and reopened
without warnings in **Live 12.4.17 Suite**. The generated and saved files
passed structural and reference validation for `12.0_12402/5`. Tests check
the generated XML digest after normalising only the absolute sample path.
The generated header identifies Live 12.4.6. Opening in that build and audio
playback are untested.

| Set | Coverage | Changed XML paths |
| --- | --- | ---: |
| Structure | Nested groups, Main and group routing, two returns, sends, eight scenes including 108 BPM in 3/4, two locators | 14 |
| Content | Session and Arrangement clips, note expression, probability group, groove, pan modulation, volume automation, warp markers and fades | 25 |
| Devices | 91 devices of 71 types across 35 chains, 17 rack mappings, four variations, Gate sidechain and six sample links | 49 |

`compare` groups differences by XML path. Structure and Content preserved the
tested routing and musical events. Live updated metadata and display values.
Both Content sample links resolved to the same WAV. The groove time and
volume point retained their values at double and single precision respectively.

For a native check, open the generated Set, record any repair or media
warnings, save to a separate path, close and reopen the copy. Validate both
files and compare the saved copy with the untouched input. Check device order,
control values, automation targets, routing and sample links.

### Devices comparison

Live preserved all 58,067 elements in order, all 4,092 `Manual` values and
all target IDs and references. The nine enabled Simpler and Sampler slots
matched exactly, including Sampler's LFO and pitch envelope. The empty
Looper retained `-1` in all five recording fields.

The 49 paths account for 127 attribute changes.

| Paths | Attributes | What changed on save |
| ---: | ---: | --- |
| 1 | 2 | Live creator and build revision |
| 12 | 83 | MIDI control IDs under `NoteAlgorithms`. Control names, order and rack mappings stayed intact. |
| 11 | 16 | Effective return and rack chain names, plus chain colours |
| 18 | 18 | Relative paths, checksums and timestamps. All six relative and absolute links resolved to the same WAV. |
| 5 | 6 | Track selection and highlight, Session scroll position, Sampler page and StringStudio tab |
| 2 | 2 | DrumCell and InstrumentImpulse `SamplesToAutoWarp` changed from 1 to 0. Sample durations and rates stayed intact. The playback effect is unknown. |

### Component state

`components.json.gz` contains standalone XML fragments with sanitised
control settings and fixed rack structures. Sample paths and region ends are
bound at write time. The tests create a quiet impulse WAV.

- Enabled Simpler and Sampler modules require one matching child under
  `Slot/Value`. Disabled modules may retain state. Sampler's optional LFO and
  pitch envelope use the same module structures as Simpler. Their starting
  values come from Live 12.4.17's Simpler state. The writer assigns target
  IDs across the assembled Set.
- An empty Looper uses `-1` for saved sample rate, channel count, tempo and
  both lengths, as observed in Live 12.4.17 saves. The schema's Looper
  observations cover recorded buffers, so these values produce range
  advisories and `SavedTempo` accepts an integer in a float field.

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

Structural sampling covered 1,698 additional Live 11/12 Sets. Of these,
1,611 matched the observed definitions, including 839 of 915 from unrelated
project folders. Coverage for Live 12.3 was 93.69%. Sparsely sampled versions,
MIDI Tools filters, mappings and unobserved contexts remain gaps.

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
