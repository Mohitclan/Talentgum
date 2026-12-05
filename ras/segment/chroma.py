"""Find complete plays of a song in a long class recording by matching sound against the score (no transcription).

Both the recording and the reference become a chroma sequence (how strongly each of the 12 pitch classes
sounds, about 5 times a second). Subsequence DTW then lines the whole song up against every stretch of
the recording, allowing the student to play between half and double speed. A stretch counts as a full
play only if the song matches well overall and in its worst quarter (so a play that stops halfway fails).

It runs on CPU in about a minute per class, so it is the fast first pass: `annotate_class(prefilter=True)`
transcribes only the stretches it finds instead of the whole 45-minute class.

Chroma ignores the octave, so an octave-up play still matches. It does not ignore the key, so every song is
also tried in the other 11 keys: on the first real classes a student played Jingle Bells in G instead of C.

Limits: talking and the teacher playing at the same time raise the cost, and only complete plays are found,
not abandoned attempts. The thresholds were set on 3 real classes (true plays cost 0.11-0.22, look-alike
stretches of other C-major tunes 0.35-0.45; docs/CLASS_RECORDINGS.md) and need checking on labelled classes.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from ras.core.score.reference import Reference

STEPS = np.array([[1, 1], [1, 2], [2, 1]])  # (score frames, recording frames): tempo between 0.5x and 2x


@dataclass
class ChromaConfig:
    sr: int = 22050
    hop: int = 4096  # ~0.19 s per frame; a multiple of 64, as the CQT needs
    silence_db: float = -45.0  # frames this far below the loudest are treated as silence
    overtone_5th: float = 0.3  # the reference also "sounds" its 3rd harmonic (a fifth up)...
    overtone_3rd: float = 0.15  # ...and its 5th harmonic (a major third up), as a real keyboard does
    max_mean_cost: float = 0.30  # average distance along the match
    max_worst_quarter: float = 0.45  # the song's worst quarter must still match
    min_ratio: float = 0.6  # played length / score length
    max_ratio: float = 2.5
    candidate_slack: float = 0.10  # also report near misses up to this much above max_mean_cost, to check
    # a play must beat what a typical stretch of the same recording scores against the song by this much
    # (end-of-alignment cost; real classes: background ~0.30, true plays 0.07-0.20, room noise ~0.04 below)
    min_contrast: float = 0.08
    keys: tuple[int, ...] = tuple(range(12))  # semitone shifts tried; (0,) = written key only
    pad_s: float = 3.0  # added around each play when it is cut or transcribed

    @property
    def fps(self) -> float:
        return self.sr / self.hop


def audio_chroma(audio: np.ndarray, sr: int, cfg: ChromaConfig | None = None) -> np.ndarray:
    """(12, frames) unit-length chroma of a recording; silent frames become flat (they match nothing well)."""
    import librosa

    cfg = cfg or ChromaConfig()
    if sr != cfg.sr:
        audio = librosa.resample(audio, orig_sr=sr, target_sr=cfg.sr)
    chroma = librosa.feature.chroma_cqt(y=audio, sr=cfg.sr, hop_length=cfg.hop, norm=None)
    rms = librosa.feature.rms(y=audio, frame_length=2 * cfg.hop, hop_length=cfg.hop)[0]
    n = min(chroma.shape[1], len(rms))
    chroma, rms = chroma[:, :n], rms[:n]
    loud = 20 * np.log10(rms / (rms.max() + 1e-12) + 1e-12) > cfg.silence_db
    chroma[:, ~loud] = 0.0
    return _unit(chroma)


def reference_chroma(ref: Reference, cfg: ChromaConfig | None = None) -> np.ndarray:
    """(12, frames) chroma of the score at the same frame rate, leading and trailing silence trimmed."""
    cfg = cfg or ChromaConfig()
    notes = ref.notes
    if len(notes) == 0:
        raise ValueError("reference has no notes")
    t0 = float(notes["onset_sec"].min())
    end = float((notes["onset_sec"] + notes["duration_sec"]).max()) - t0
    chroma = np.zeros((12, int(np.ceil(end * cfg.fps)) + 1))
    for pitch, onset, dur in zip(notes["pitch"], notes["onset_sec"] - t0, notes["duration_sec"]):
        a = int(round(onset * cfg.fps))
        b = max(a + 1, int(round((onset + dur) * cfg.fps)))
        pc = int(pitch) % 12
        chroma[pc, a:b] += 1.0
        chroma[(pc + 7) % 12, a:b] += cfg.overtone_5th
        chroma[(pc + 4) % 12, a:b] += cfg.overtone_3rd
    return _unit(chroma)


def _unit(chroma: np.ndarray) -> np.ndarray:
    """Columns scaled to length 1; an all-zero column becomes the flat vector."""
    chroma = np.asarray(chroma, dtype=np.float64)
    norm = np.linalg.norm(chroma, axis=0)
    out = np.full_like(chroma, 1 / np.sqrt(12))
    ok = norm > 1e-9
    out[:, ok] = chroma[:, ok] / norm[ok]
    return out


def find_plays(rec: np.ndarray, song_id: str, ref: np.ndarray, cfg: ChromaConfig | None = None,
               key_shift: int = 0) -> list[dict]:
    """Every stretch of `rec` where the whole of `ref` (moved up `key_shift` semitones) lines up, best first;
    each says whether it is accepted."""
    import librosa
    from scipy.signal import find_peaks

    cfg = cfg or ChromaConfig()
    ref = np.roll(ref, key_shift, axis=0)
    n, m = ref.shape[1], rec.shape[1]
    if m < cfg.min_ratio * n:
        return []
    cost = np.clip(1.0 - ref.T @ rec, 0.0, 1.0)  # cosine distance, (score frames, recording frames)
    acc, steps = librosa.sequence.dtw(C=cost, subseq=True, step_sizes_sigma=STEPS, backtrack=False,
                                      return_steps=True)
    end_cost = acc[-1] / n
    # what any stretch of this recording scores against the song: room noise, talking, other songs
    background = float(np.median(end_cost))
    ends, _ = find_peaks(-end_cost, distance=max(1, n // 2))
    if end_cost.argmin() not in ends:
        ends = np.append(ends, end_cost.argmin())
    ends = [int(e) for e in ends if end_cost[e] <= cfg.max_mean_cost + cfg.candidate_slack
            and background - end_cost[e] >= cfg.min_contrast]
    plays = []
    for e in ends:
        path = librosa.sequence.dtw_backtracking(steps, step_sizes_sigma=STEPS, subseq=True, start=e)
        plays.append(_judge(song_id, cost, path, n, cfg) | {"key_shift": key_shift,
                                                            "contrast": round(background - float(end_cost[e]), 3)})
    plays.sort(key=lambda p: p["mean_cost"])
    return _drop_overlaps(plays)


def _judge(song_id: str, cost: np.ndarray, path: np.ndarray, n: int, cfg: ChromaConfig) -> dict:
    rows, cols = path[:, 0], path[:, 1]
    along = cost[rows, cols]
    quarters = [along[rows * 4 // n == q].mean() for q in range(4) if np.any(rows * 4 // n == q)]
    start_f, end_f = int(cols.min()), int(cols.max())
    ratio = (end_f - start_f + 1) / n
    mean, worst = float(along.mean()), float(max(quarters))
    reasons = []
    if mean > cfg.max_mean_cost:
        reasons.append("poor_overall_match")
    if worst > cfg.max_worst_quarter:
        reasons.append("part_of_song_missing")
    if not cfg.min_ratio <= ratio <= cfg.max_ratio:
        reasons.append("too_fast" if ratio < cfg.min_ratio else "too_slow")
    return {
        "song_id": song_id,
        "accepted": not reasons,
        "start_s": round(start_f / cfg.fps, 2),
        "end_s": round((end_f + 1) / cfg.fps, 2),
        "duration_s": round((end_f - start_f + 1) / cfg.fps, 2),
        "mean_cost": round(mean, 3),
        "worst_quarter_cost": round(worst, 3),
        "length_ratio": round(ratio, 2),
        "reasons": reasons,
    }


def _overlap(a: dict, b: dict) -> float:
    inter = min(a["end_s"], b["end_s"]) - max(a["start_s"], b["start_s"])
    return max(0.0, inter) / min(a["duration_s"], b["duration_s"])


def _drop_overlaps(plays: list[dict], limit: float = 0.3) -> list[dict]:
    """Keep the best of plays that share more than `limit` of their length (input sorted best first)."""
    kept: list[dict] = []
    for p in plays:
        if all(_overlap(p, k) <= limit for k in kept):
            kept.append(p)
    return kept


def find_songs(rec: np.ndarray, refs: dict[str, np.ndarray], cfg: ChromaConfig | None = None) -> list[dict]:
    """Plays of every song in one recording's chroma, in time order. Where two songs claim the same stretch,
    the better match keeps it and names the other as its rival."""
    cfg = cfg or ChromaConfig()
    plays = [p for song_id, ref in refs.items() for key in cfg.keys for p in find_plays(rec, song_id, ref, cfg, key)
             if p["mean_cost"] <= cfg.max_mean_cost + cfg.candidate_slack]
    plays.sort(key=lambda p: (not p["accepted"], p["mean_cost"], p["key_shift"] != 0))
    kept: list[dict] = []
    for p in plays:
        rival = next((k for k in kept if _overlap(p, k) > 0.3), None)
        if rival is None:
            p["rival"] = None
            kept.append(p)
        elif rival["rival"] is None and rival["song_id"] != p["song_id"]:
            rival["rival"] = p["song_id"]
    return sorted(kept, key=lambda p: p["start_s"])


def windows(plays: list[dict], duration_s: float, cfg: ChromaConfig | None = None) -> list[tuple[float, float]]:
    """Padded, merged time ranges around the plays: what is worth transcribing."""
    cfg = cfg or ChromaConfig()
    spans = sorted((max(0.0, p["start_s"] - cfg.pad_s), min(duration_s, p["end_s"] + cfg.pad_s)) for p in plays)
    out: list[tuple[float, float]] = []
    for a, b in spans:
        if out and a <= out[-1][1]:
            out[-1] = (out[-1][0], max(out[-1][1], b))
        else:
            out.append((a, b))
    return out
