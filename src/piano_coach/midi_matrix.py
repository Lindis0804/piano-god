"""Read Logic/GarageBand MIDI regions and write a MIDI file plus an event-level CSV."""

import csv
from pathlib import Path

MATRIX_FIELDS = [
    "track",
    "region",
    "region_number",
    "event_type",
    "bar",
    "beat_in_bar",
    "tick_from_bar_1",
    "channel",
    "pitch_midi",
    "note_name",
    "velocity",
    "duration_ticks",
    "duration_beats",
    "duration_seconds",
    "controller",
    "controller_value",
    "pedal_state",
]
NOTE_NAMES = ("C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B")


def _bar_and_beat(tick: int, meters: list[tuple[int, int, int]], *, ppq: int, bar_one: int):
    """Return one-based bar position and beat within the bar, including meter changes."""
    changes = sorted((at, numerator, denominator) for at, numerator, denominator in meters)
    before = [change for change in changes if change[0] <= bar_one]
    meter = before[-1][1:] if before else (4, 4)
    cursor = bar_one
    bar_number = 1

    for at, numerator, denominator in changes:
        if at <= bar_one or at > tick:
            continue
        bar_ticks = ppq * 4 * meter[0] / meter[1]
        whole_bars = int((at - cursor) // bar_ticks)
        cursor += int(whole_bars * bar_ticks)
        bar_number += whole_bars
        if cursor < at:
            # Logic meter changes normally land on a bar line. If one does not, treat the
            # change as the start of a new bar so positions after it remain unambiguous.
            cursor = at
            bar_number += 1
        meter = (numerator, denominator)

    bar_ticks = ppq * 4 * meter[0] / meter[1]
    beat_ticks = ppq * 4 / meter[1]
    delta = max(0, tick - cursor)
    whole_bars = int(delta // bar_ticks)
    offset = delta - whole_bars * bar_ticks
    bar_number += whole_bars
    beat = offset / beat_ticks + 1
    return bar_number + offset / bar_ticks, beat


def _seconds_between(start: int, end: int, tempos: list[tuple[int, float]], *, ppq: int) -> float:
    if end <= start:
        return 0.0
    changes = sorted(tempos)
    active = [change for change in changes if change[0] <= start]
    bpm = active[-1][1] if active else (changes[0][1] if changes else 120.0)
    cursor = start
    seconds = 0.0
    for at, next_bpm in changes:
        if at <= start or at >= end:
            continue
        seconds += (at - cursor) / ppq * 60 / bpm
        cursor = at
        bpm = next_bpm
    seconds += (end - cursor) / ppq * 60 / bpm
    return seconds


def write_midi_matrix(
    project_data: bytes,
    track_count: int | None,
    midi_path: Path,
    matrix_path: Path,
) -> dict:
    """Export active MIDI regions and their notes/CC64 events without editing the project."""
    from logicxkit.logic.services.midi.midi import read_midi
    from logicxkit.logic.services.midi.smf import meter_map, tempo_map, write_smf
    from logicxkit.logic.services.song.events import BAR_ONE, PPQ

    all_regions = read_midi(project_data, track_count)
    regions = [region for region in all_regions if not region.muted]
    tempos = tempo_map(project_data)
    meters = meter_map(project_data)
    midi_path.write_bytes(write_smf(regions, tempos=tempos, meters=meters))

    rows = []
    for region_number, region in enumerate(all_regions, start=1):
        if region.muted:
            continue
        for event in region.played:
            bar, beat = _bar_and_beat(event.tick, meters, ppq=PPQ, bar_one=BAR_ONE)
            common = {
                "track": region.track,
                "region": region.name,
                "region_number": region_number,
                "bar": round(bar, 6),
                "beat_in_bar": round(beat, 6),
                "tick_from_bar_1": event.tick - BAR_ONE,
                "channel": event.channel,
            }
            if event.kind == "note":
                pitch = event.pitch
                rows.append(
                    {
                        **common,
                        "event_type": "note",
                        "pitch_midi": pitch,
                        "note_name": f"{NOTE_NAMES[pitch % 12]}{pitch // 12 - 1}",
                        "velocity": event.velocity,
                        "duration_ticks": event.length,
                        "duration_beats": round(event.length / PPQ, 6),
                        "duration_seconds": round(
                            _seconds_between(
                                event.tick, event.tick + event.length, tempos, ppq=PPQ
                            ),
                            6,
                        ),
                        "controller": "",
                        "controller_value": "",
                        "pedal_state": "",
                    }
                )
            elif event.kind == "controller" and event.number == 64:
                rows.append(
                    {
                        **common,
                        "event_type": "sustain_pedal",
                        "pitch_midi": "",
                        "note_name": "",
                        "velocity": "",
                        "duration_ticks": "",
                        "duration_beats": "",
                        "duration_seconds": "",
                        "controller": 64,
                        "controller_value": event.value,
                        "pedal_state": "down" if event.value >= 64 else "up",
                    }
                )

    rows.sort(key=lambda row: (row["tick_from_bar_1"], row["region_number"], row["event_type"]))
    with matrix_path.open("w", newline="", encoding="utf-8-sig") as stream:
        writer = csv.DictWriter(stream, fieldnames=MATRIX_FIELDS)
        writer.writeheader()
        writer.writerows(rows)

    return {
        "region_count": len(regions),
        "muted_region_count": len(all_regions) - len(regions),
        "loop_region_count": sum(region.loop for region in regions),
        "note_count": sum(row["event_type"] == "note" for row in rows),
        "pedal_event_count": sum(row["event_type"] == "sustain_pedal" for row in rows),
        "tempo_event_count": len(tempos),
        "time_signature_count": len(meters),
    }
