# Work with Live Sets

Use Python 3.10+ from this checkout. The package and both data files are
self-contained. No Live session, input Set, package installation or network
access is needed to generate a Set.

1. Translate the request into a short Python script importing `als_surgeon`.
   Start with [examples/project.py](examples/project.py). Read the dataclasses
   in [generate.py](als_surgeon/generate.py) for exact field names. Do not
   modify the library or templates to make a project.
2. Plan the track order, group membership, sends, tempo, scenes and clip
   positions. Use `Track(kind, name, ...)`
   with kind `"Midi"`, `"Audio"`, `"Group"` or `"Return"`. Names must be unique. Nest groups in depth-first
   order and put returns last. Omit a group for Main output. Use raw mixer
   values, pan from -1 to 1 and sends from 0 to 1.
3. Query `devices()` and `parameters(tag)` before choosing devices. Use exact
   XML names. For example, a MIDI track can contain MidiChord, Drift and Eq8
   in that order. Use `Device("Gate", sidechain="Source")` for a pre-effects
   tap. Fixed racks have predefined branches. Report any unsupported request
   or proposed substitution explicitly.
4. Use beats for timing. Session scene indices and automation device indices
   start at zero. Note references in a probability group start at one in input
   order. The writer assigns IDs and envelope targets. Use the functions
   `structure`, `content` and `device_set` in [the tests](tests/test_generation.py)
   as worked specifications. Reference only user-authorised WAV files.
5. Call `write(spec, new_path)`. Reopen with `validate(new_path)`, require
   `within_definition` and inspect the requested content with `decompose`.
   Check actual note times, clip placements, chain order and target IDs against
   the request. Report inherited evidence, unusual values and media dependencies
   separately from structural findings. Give the user the output path.

For an existing Set, inspect first. Record its SHA-256 and exact format.
Use `edit_copy` as in the README, then `compare` and verify the source hash
again. Keep the original and opaque data intact. Refuse ambiguous paths.
A version header change cannot convert a Set. Never treat a major-base fallback
as proof of compatibility. Consult [EVIDENCE.md](EVIDENCE.md) before making
claims about Live. Keep Sets, samples and raw reports out of Git.

When changing the toolkit, run `python3 -m unittest discover -s tests -v`.
Investigate XML digest changes before updating expectations. Keep generated
and private data out of the definitions. Review decompressed contents before
redistributing either asset.
