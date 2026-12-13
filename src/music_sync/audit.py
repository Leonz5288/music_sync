"""Native-rate, channel-preserving FLAC screening and optional STREAMINFO verification."""
from collections import Counter, defaultdict
import hashlib
from pathlib import Path
import time

import numpy as np
import soundfile as sf

from .storage import read_json, write_json


def screen(audio):
    rate = audio.samplerate
    n = min(16384, len(audio))
    if n < 4096:
        raise ValueError("too short for frequency analysis")
    spectra, active, low = [], 0, 0
    window = np.hanning(n)[:, None]
    for fraction in (.15, .5, .85):
        audio.seek(int((len(audio) - n) * fraction))
        pcm = audio.read(n, dtype="int32", always_2d=True)
        if len(pcm) != n:
            raise ValueError("short read")
        if np.max(np.abs(pcm.astype(float))) < 2**19:
            continue
        active += np.count_nonzero(pcm)
        low += np.count_nonzero(pcm & 65535)
        spectra.append(np.mean(abs(np.fft.rfft(pcm * window, axis=0)) ** 2, axis=1))
    if not spectra or rate < 40000:
        return dict(verdict="inconclusive", windows=len(spectra))
    freq = np.fft.rfftfreq(n, 1 / rate)
    power = np.median(spectra, axis=0)

    def band(lo, hi):
        return 10 * np.log10(power[(freq >= lo) & (freq < hi)].mean() + 1e-18)

    flags = []
    ref = band(6000, 12000)
    edges = {}
    for hz in (16000, 18000, 20000, 22050, 24000):
        if hz + 900 >= rate / 2:
            continue
        before = band(hz - 900, hz - 100)
        drop = before - band(hz + 100, hz + 900)
        edges[hz] = round(float(drop), 2)
        if drop > 35 and before > ref - 40:
            flags.append(f"edge-{hz}")
    if audio.subtype == "PCM_24" and low == 0:
        flags.append("16-bit-grid")
    upper = None
    if rate >= 88200:
        upper = round(float(band(22500, 40000) - ref), 2)
        if upper < -65:
            flags.append("weak-ultrasonic")
    return dict(verdict="review" if flags else "no-flag", flags=flags,
                windows=len(spectra), edge_drop_db=edges, ultrasonic_db=upper,
                low_bits_ratio=round(float(low / active), 6))


def verify(audio, row):
    bits = row["bit_depth"]
    if bits not in (16, 24, 32):
        raise ValueError("unsupported PCM precision")
    audio.seek(0)
    digest = hashlib.md5(usedforsecurity=False)
    frames = 0
    for block in audio.blocks(blocksize=65536, dtype="int32", always_2d=True):
        frames += len(block)
        raw = block.astype("<i4", copy=False).view("u1").reshape(-1, 4)
        digest.update(raw[:, 4 - bits // 8:].tobytes())
    if frames != len(audio):
        raise ValueError("incomplete decode")
    actual = digest.hexdigest()
    expected = row.get("stream_md5")
    if expected and actual != expected:
        raise ValueError("decoded PCM MD5 mismatch")
    return dict(pcm_md5=actual, integrity="verified" if expected else "decoded-no-reference")


def audit(state, folder, full=False):
    state = Path(state)
    index = read_json(state / "device.json")
    if not index:
        raise ValueError("Run inventory first")
    root = Path(index["root"]) / folder
    path = state / ("audit-full.json" if full else "audit.json")
    previous = read_json(path, {})
    cache = {r["source_path"]: r for r in previous.get("tracks", [])}
    selected = [r for r in index["tracks"] if r["extension"] == ".flac"
                and Path(r["source_path"]).is_relative_to(root)]
    if not selected:
        raise ValueError(f"No indexed FLAC files under {root}")
    rows, errors = [], []
    report = dict(root=str(root), tracks=rows, errors=errors, expected=len(selected),
                  completed=False, generated_at=int(time.time()))
    for i, row in enumerate(selected, 1):
        name = row["source_path"]
        try:
            stat = Path(name).stat()
            if [stat.st_size, stat.st_mtime_ns] != row["stamp"]:
                raise ValueError("changed since inventory")
            result = cache.get(name)
            if not result or result["stamp"] != row["stamp"]:
                with sf.SoundFile(name) as audio:
                    result = dict(row, **screen(audio))
                    if full:
                        result.update(verify(audio, row))
            rows.append(result)
        except (ValueError, OSError, sf.SoundFileError) as exc:
            errors.append(dict(source_path=name, error=str(exc)))
        if i % 50 == 0:
            write_json(path, report)
            print(f"{i}/{len(selected)}", flush=True)
    groups = defaultdict(list)
    for r in rows:
        md5 = r.get("pcm_md5") or r.get("stream_md5")
        if md5:
            groups[(r["sample_rate"], r["bit_depth"], r["channels"], md5)].append(r["source_path"])
    report.update(completed=True, verdicts=dict(Counter(r["verdict"] for r in rows)),
                  duplicates=[g for g in groups.values() if len(g) > 1])
    write_json(path, report)
    print(path, report["verdicts"], len(errors), "errors")
    return bool(errors)


def verify_duplicates(state):
    from .output import compare

    state = Path(state)
    report = read_json(state / "audit.json", {})
    if not report.get("completed"):
        raise ValueError("Run audit first")
    results = []
    for group in report["duplicates"]:
        for path in group[1:]:
            pair = [group[0], path]
            try:
                results.append(dict(paths=pair, **compare(*pair)))
            except (OSError, ValueError) as exc:
                results.append(dict(paths=pair, equal=None, error=str(exc)))
    write_json(state / "duplicates-verified.json", results)
    print(Counter(r["equal"] for r in results))
    return any(r["equal"] is None for r in results)
