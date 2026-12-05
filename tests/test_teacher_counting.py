"""Counting notes the way TalentGum's teachers do (rubric option teacher_style_counting, beginner v2).

Built from a student's Ode to Joy class clip (Dec 2026), where the model disagreed most with the teachers:
a video call muted the sound three times, the student struck notes again after each gap, and warmed up
before the song.
"""

import numpy as np

from ras.core.audio.decode import find_dropouts
from ras.core.errors.analyze import Analysis, NoteResult


def _analysis(results):
    count = {s: sum(r.status == s for r in results) for s in ("correct", "wrong_pitch", "wrong_octave", "missing",
                                                              "extra")}
    return Analysis(results=results, n_ref=sum(r.ref_index is not None for r in results),
                    n_perf=sum(r.perf_index is not None for r in results), n_correct=count["correct"],
                    n_wrong_pitch=count["wrong_pitch"], n_wrong_octave=count["wrong_octave"],
                    n_missing=count["missing"], n_extra=count["extra"], n_optional_played=0, chords_total=0,
                    chords_correct=0, onset_dev_ms=np.array([]), duration_ratio=np.array([]), ref_bpm=100.0,
                    mean_bpm=100.0, tempo_cv=None)


def ok(r, p, pitch, t):
    return NoteResult("correct", r, p, ref_pitch=pitch, perf_pitch=pitch, perf_onset_s=t)


def missing(r, pitch, expected):
    return NoteResult("missing", r, ref_pitch=pitch, expected_onset_s=expected)


def extra(p, pitch, t):
    return NoteResult("extra", None, p, perf_pitch=pitch, perf_onset_s=t)


def test_a_missing_note_played_late_in_order_counts_as_played():
    # score 67 67 65; the second 67 came after a pause, later than the timing map expected
    a = _analysis([ok(0, 0, 67, 12.9), missing(1, 67, 13.5), ok(2, 2, 65, 18.8), extra(1, 67, 17.2)])
    assert a.pair_late_notes() == 1
    assert (a.n_correct, a.n_missing, a.n_extra) == (3, 0, 0)
    played = next(r for r in a.results if r.ref_index == 1)
    assert played.status == "correct" and played.perf_onset_s == 17.2


def test_a_note_outside_its_neighbours_or_of_another_pitch_is_not_paired():
    a = _analysis([ok(0, 0, 67, 12.9), missing(1, 67, 13.5), ok(2, 2, 65, 18.8),
                   extra(1, 67, 19.5),  # after the next score note: out of order
                   extra(3, 62, 15.0)])  # wrong pitch
    assert a.pair_late_notes() == 0 and a.n_missing == 1 and a.n_extra == 2


def test_notes_before_the_song_are_not_extras_but_a_wrong_first_note_still_is():
    warm_up = [extra(0, 67, 0.5), extra(1, 65, 1.4), extra(2, 61, 2.7)]
    a = _analysis(warm_up + [extra(3, 63, 4.9), ok(0, 4, 64, 5.3), ok(1, 5, 64, 5.9)])
    assert a.ignore_before_start(gap_s=1.5) == 3  # 2.7 -> 4.9 is a 2.2 s gap; 4.9 runs into the song
    assert a.n_extra == 1 and a.n_before_start == 3
    assert next(r for r in a.results if r.perf_index == 3).status == "extra"


def test_a_note_struck_again_after_a_silence_is_not_an_extra():
    # 64 played, the sound cut out, 64 struck again to carry on
    a = _analysis([ok(0, 0, 62, 24.8), extra(1, 64, 25.3), ok(1, 2, 64, 28.2), ok(2, 3, 62, 29.7),
                   extra(4, 62, 30.0)])  # a quick repeat with no silence stays an extra
    assert a.restart_repeats(gap_s=1.0) == 1
    assert a.n_extra == 1 and a.n_replayed == 1


def test_missing_notes_inside_a_dropout_are_found():
    a = _analysis([ok(0, 0, 67, 8.6), missing(1, 62, 9.2), missing(2, 60, 9.7), missing(3, 60, 11.5),
                   ok(4, 1, 64, 10.2)])
    idx = a.missing_in_dropouts([(9.25, 10.15)])
    a.mark_uncertain(idx)
    assert [a.results[i].ref_index for i in idx] == [1, 2]
    assert (a.n_missing, a.n_uncertain) == (1, 2)


def test_dropouts_are_video_call_silence_not_a_quiet_room():
    sr = 8000
    rng = np.random.default_rng(0)
    t = np.arange(int(1.0 * sr)) / sr
    note = 0.3 * np.sin(2 * np.pi * 440 * t)
    room = 0.003 * rng.standard_normal(int(1.0 * sr))  # about -50 dB: a quiet room between notes
    cut = 1e-5 * rng.standard_normal(int(1.0 * sr))  # about -100 dB: the call muted the line
    x = np.concatenate([note, room, note, cut, note]).astype(np.float32)
    gaps = find_dropouts(x, sr)
    assert len(gaps) == 1
    assert abs(gaps[0][0] - 3.0) < 0.06 and abs(gaps[0][1] - 4.0) < 0.06
