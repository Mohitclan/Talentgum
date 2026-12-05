"""Scan many class recordings with the sound-matching pass only (CPU, no transcription) and write one CSV row
per possible full play: the quick index of where each song is played across all classes."""

from __future__ import annotations

import csv
import hashlib
import subprocess
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np

from ras.core.audio.decode import decode_audio

from .chroma import ChromaConfig, audio_chroma, find_songs
from .classfile import student_id

COLUMNS = ["class_file", "student_id", "song_id", "accepted", "start", "end", "start_s", "end_s", "duration_s",
           "key_shift", "mean_cost", "worst_quarter_cost", "length_ratio", "contrast", "rival", "reasons",
           "clip"]


def _clock(s: float) -> str:
    s = int(round(s))
    return f"{s // 3600:02d}:{s % 3600 // 60:02d}:{s % 60:02d}"


def _cache_path(cache: Path, path: Path, cfg: ChromaConfig) -> Path:
    st = path.stat()
    key = f"{path.resolve()}|{st.st_size}|{st.st_mtime_ns}|{cfg.sr}|{cfg.hop}|{cfg.silence_db}"
    return cache / f"{hashlib.sha256(key.encode()).hexdigest()[:20]}.npy"


def class_chroma(path: Path, cfg: ChromaConfig, cache: Path | None = None) -> np.ndarray:
    """The recording's chroma, from the cache when the file and settings are unchanged."""
    cached = _cache_path(cache, path, cfg) if cache else None
    if cached and cached.is_file():
        return np.load(cached)
    chroma = audio_chroma(decode_audio(path, cfg.sr), cfg.sr, cfg)
    if cached:
        cache.mkdir(parents=True, exist_ok=True)
        np.save(cached, chroma)
    return chroma


def _chroma_job(args: tuple[Path, ChromaConfig, Path | None]) -> np.ndarray:
    return class_chroma(*args)


def scan(work: list[tuple[Path, str]], refs: dict[str, np.ndarray], cfg: ChromaConfig | None = None,
         cache: Path | None = None, workers: int = 1, keep_names: bool = False, log=None) -> list[dict]:
    """Rows for every possible full play in each (recording, student folder) pair."""
    cfg = cfg or ChromaConfig()
    rows: list[dict] = []
    jobs = [(path, cfg, cache) for path, _ in work]
    with ProcessPoolExecutor(max_workers=workers) if workers > 1 else _Inline() as pool:
        for k, ((path, student), chroma) in enumerate(zip(work, pool.map(_chroma_job, jobs)), 1):
            plays = find_songs(chroma, refs, cfg)
            for p in plays:
                rows.append({c: p[c] for c in COLUMNS if c in p} |
                            {"class_file": f"{student}/{path.name}" if keep_names else path.name,
                             "student_id": student_id(student, keep_names),
                             "start": _clock(p["start_s"]), "end": _clock(p["end_s"]),
                             "reasons": " ".join(p["reasons"]), "clip": "", "_path": path})
            if log:
                log(f"[{k}/{len(work)}] {path.name}: {sum(p['accepted'] for p in plays)} full plays, "
                    f"{sum(not p['accepted'] for p in plays)} to check")
    return rows


class _Inline:
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    @staticmethod
    def map(fn, items):
        return map(fn, items)


def cut(rows: list[dict], out_dir: Path, cfg: ChromaConfig | None = None, accepted_only: bool = True) -> None:
    """Write one clip per row (padded by `cfg.pad_s`) with ffmpeg, and record its path in the row."""
    cfg = cfg or ChromaConfig()
    out_dir.mkdir(parents=True, exist_ok=True)
    for k, r in enumerate(rows, 1):
        if accepted_only and not r["accepted"]:
            continue
        a = max(0.0, r["start_s"] - cfg.pad_s)
        dest = out_dir / f"{r['student_id']}_{Path(r['class_file']).stem}_{r['song_id']}_{int(r['start_s']):05d}.wav"
        subprocess.run(["ffmpeg", "-v", "error", "-nostdin", "-y", "-ss", f"{a:.2f}", "-i", str(r["_path"]),
                        "-t", f"{r['end_s'] + cfg.pad_s - a:.2f}", "-ac", "1", "-ar", "44100", str(dest)], check=True)
        r["clip"] = str(dest)


def write_csv(rows: list[dict], path: Path) -> None:
    with open(path, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=COLUMNS, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)
