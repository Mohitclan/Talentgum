"""The sound-matching first pass: full plays found in any key and tempo, half plays and noise rejected,
transcription limited to the found stretches, and the CPU-only scan with its cache and CSV."""

import csv

import numpy as np
import pytest
import soundfile as sf

from ras.core.score.reference import load_reference
from ras.segment import ChromaConfig, annotate_class, find_songs, load_song_chromas, song_model
from ras.segment.chroma import audio_chroma, reference_chroma, windows
from ras.segment.scan import scan, write_csv
from ras.synth.performance import PerfSpec, simulate_performance
from ras.synth.render import render_notes
from ras.types import PerfNote, Transcription

SR = 44100
SONG_IDS = ["twinkle", "mary", "ode_to_joy", "frere_jacques", "au_clair"]


@pytest.fixture(scope="module")
def refs(song_dir):
    return {s: load_reference(song_dir / f"{s}.musicxml") for s in SONG_IDS}


@pytest.fixture(scope="module")
def chromas(refs):
    return {s: reference_chroma(r) for s, r in refs.items()}


def perform(ref, start_s, upto=None, **spec):
    truth = simulate_performance(ref, PerfSpec(seed=spec.pop("seed", 1), **spec))
    notes = truth.notes[:upto] if upto else truth.notes
    return [PerfNote(n.pitch, n.onset - 1.0 + start_s, n.offset - 1.0 + start_s, n.velocity) for n in notes]


def class_audio(notes, duration_s, seed=0):
    """The notes rendered as piano, over quiet room noise, `duration_s` long."""
    rng = np.random.default_rng(seed)
    y = 0.003 * rng.standard_normal(int(duration_s * SR)).astype(np.float32)
    if notes:
        played = render_notes(notes, SR, seed=seed)[: len(y)]
        y[: len(played)] += played
    return y


@pytest.fixture(scope="module")
def two_songs(refs):
    """Twinkle as written at 20 s; Mary a fourth higher and 20 % slower at 120 s; half of Ode to Joy at 220 s.
    The rest is room noise, as most of a class is talking."""
    notes = (perform(refs["twinkle"], 20) + perform(refs["mary"], 120, transpose=5, tempo_factor=0.8, seed=2)
             + perform(refs["ode_to_joy"], 220, upto=len(refs["ode_to_joy"].notes) // 2, seed=3))
    return notes, class_audio(notes, 300)


def test_full_plays_are_found_in_the_written_key_and_another_key(two_songs, chromas):
    _, audio = two_songs
    full = [p for p in find_songs(audio_chroma(audio, SR), chromas) if p["accepted"]]
    assert [(p["song_id"], p["key_shift"]) for p in full] == [("twinkle", 0), ("mary", 5)]
    assert full[0]["start_s"] == pytest.approx(20, abs=1.5) and full[1]["start_s"] == pytest.approx(120, abs=1.5)
    assert full[1]["length_ratio"] > 1.1  # played slower than the score


def test_half_a_song_is_not_a_full_play(two_songs, chromas):
    _, audio = two_songs
    ode = [p for p in find_songs(audio_chroma(audio, SR), chromas) if p["song_id"] == "ode_to_joy"]
    assert not any(p["accepted"] for p in ode)


def test_written_key_only_misses_the_transposed_play(two_songs, chromas):
    _, audio = two_songs
    cfg = ChromaConfig(keys=(0,))
    full = [p["song_id"] for p in find_songs(audio_chroma(audio, SR, cfg), chromas, cfg) if p["accepted"]]
    assert full == ["twinkle"]


def test_room_noise_alone_gives_no_full_plays(chromas):
    assert not any(p["accepted"] for p in find_songs(audio_chroma(class_audio([], 90), SR), chromas))


def test_windows_are_padded_merged_and_kept_inside_the_recording():
    plays = [{"start_s": 1.0, "end_s": 10.0}, {"start_s": 12.0, "end_s": 20.0}, {"start_s": 50.0, "end_s": 59.0}]
    assert windows(plays, 60.0, ChromaConfig(pad_s=3.0)) == [(0.0, 23.0), (47.0, 60.0)]


class WindowTranscriber:
    """Hears a known timeline; is handed the found windows in order, and remembers what it was asked."""

    name, version, sample_rate = "timeline", "timeline-1", SR

    def __init__(self, notes, spans):
        self.notes, self.spans, self.heard = notes, list(spans), []

    def transcribe(self, audio, sr):
        start, _ = self.spans[len(self.heard)]
        self.heard.append(len(audio) / sr)
        end = start + len(audio) / sr
        return Transcription(notes=[PerfNote(n.pitch, n.onset - start, n.offset - start, n.velocity)
                                    for n in self.notes if start <= n.onset < end])


def test_prefilter_transcribes_only_the_found_stretches(tmp_path, refs, chromas, two_songs):
    notes, audio = two_songs
    wav = tmp_path / "class_1.wav"
    sf.write(wav, audio, SR)
    spans = windows(find_songs(audio_chroma(audio, SR), chromas), len(audio) / SR)
    tr = WindowTranscriber(notes, spans)
    models = [song_model(s, r) for s, r in refs.items()]
    rec = annotate_class(wav, models, tr, tmp_path / "out", prefilter=chromas, cut_clips=False)
    assert sum(tr.heard) == pytest.approx(rec["first_pass"]["transcribed_s"], abs=0.1)
    assert sum(tr.heard) < 0.6 * len(audio) / SR
    assert [c["song_id"] for c in rec["clips"]][:2] == ["twinkle", "mary"]
    assert rec["clips"][1]["start_s"] == pytest.approx(120, abs=1.0)  # times are back on the class clock
    assert rec["transcriber"].endswith("+chroma-windows")


def test_scan_writes_csv_and_reuses_the_cache(tmp_path, song_dir, two_songs, monkeypatch):
    _, audio = two_songs
    for student in ("Ann", "Ben"):
        (tmp_path / "classes" / student).mkdir(parents=True)
        sf.write(tmp_path / "classes" / student / "1.wav", audio, SR)
    work = [(tmp_path / "classes" / s / "1.wav", s) for s in ("Ann", "Ben")]
    refs = load_song_chromas(song_dir)
    rows = scan(work, refs, cache=tmp_path / "cache")
    assert len(list((tmp_path / "cache").glob("*.npy"))) == 2
    write_csv(rows, tmp_path / "found.csv")
    table = list(csv.DictReader(open(tmp_path / "found.csv")))
    full = [r for r in table if r["accepted"] == "True"]
    assert sorted((r["song_id"], round(float(r["start_s"]))) for r in full)[:4] == [
        ("mary", 120), ("mary", 120), ("twinkle", 21), ("twinkle", 21)]
    assert {r["start"] for r in full} == {"00:00:21", "00:02:00"}
    assert all(r["student_id"].startswith("s_") and "Ann" not in r["class_file"] for r in table)

    def no_decoding(*a, **k):
        raise AssertionError("the cache should have been used")

    monkeypatch.setattr("ras.segment.scan.audio_chroma", no_decoding)
    assert len(scan(work, refs, cache=tmp_path / "cache")) == len(rows)
