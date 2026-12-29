"""An original eight-beat sketch. Run with python3 -m examples.project."""

from als_surgeon import Clip, Device, Note, Scene, Set, Track, write


def project():
    keys = [
        Note(pitch, beat, 1.75, velocity)
        for beat, chord, velocity in [
            (0, (50, 57, 64), 80), (2, (53, 60, 67), 68),
            (4, (48, 55, 62), 76), (6, (52, 59, 65), 72),
        ]
        for pitch in chord
    ]
    bass = [Note(pitch, i * 2 + 0.5, 1, 84) for i, pitch in enumerate([38, 41, 36, 40])]
    return Set(
        tempo=112,
        scenes=[Scene("Open"), Scene("Lift", tempo=116), Scene("Close")],
        locators=[(0, "Intro"), (8, "Lift")],
        tracks=[
            Track("Group", "Band", sends={"Room": 0.18}),
            Track("Midi", "Chords", group="Band", pan=-0.15,
                  devices=[Device("Drift", {"Filter_Frequency": 800, "Mixer_NoiseOn": False})],
                  clips=[Clip("Open", 8, keys, scene=0, modulation={"Pan": [(0, 0), (6, 0.3)]}),
                         Clip("Intro", 8, keys), Clip("Lift", 8, keys, start=8)],
                  automation={"0/Filter_Frequency": [(0, 800), (8, 2600), (16, 1000)]}),
            Track("Midi", "Bass", group="Band", devices=[Device("Operator")],
                  clips=[Clip("Answer", 8, bass, scene=1), Clip("Answer", 8, bass, start=8)]),
            Track("Audio", "Texture", [Device("Gate", sidechain="Bass", parameters={"SideListen": False})]),
            Track("Return", "Room", [Device("Reverb", {"MixDirect": 1})]),
        ],
    )


if __name__ == "__main__":
    print(write(project(), "Sketch.als"))
