"""Compare short acoustic fingerprints for review without replacing masters."""
from collections import defaultdict
from itertools import combinations
from pathlib import Path
import subprocess

import numpy as np
from imageio_ffmpeg import get_ffmpeg_exe
from music_sync.storage import read_json, write_json
from identity import identity


def signature(path, seconds):
    parts = []
    for fraction in (.2, .5, .8):
        data = subprocess.check_output([
            get_ffmpeg_exe(), "-nostdin", "-v", "error", "-ss", str(max(0, min(seconds*fraction, seconds-10.1))),
            "-i", path, "-t", "10", "-map", "0:a:0", "-ar", "8000", "-ac", "1",
            "-f", "f32le", "-"], timeout=40, stderr=subprocess.PIPE)
        signal = np.frombuffer(data, dtype="<f4")
        if len(signal) < 72000:
            raise ValueError("Short decode")
        frames = np.lib.stride_tricks.sliding_window_view(signal, 1024)[::400]
        power = abs(np.fft.rfft(frames*np.hanning(1024)))**2
        bands = np.unique(np.geomspace(6, 500, 33).astype(int))
        features = np.log(1e-9+np.add.reduceat(power, bands, axis=1)[:, :-1])
        parts.append(features-features.mean(axis=0))
    return parts


def similarity(left, right):
    def score(a, b):
        length = min(len(a), len(b))
        scores = []
        for shift in range(-44, 45):
            x = a[max(shift, 0):length+min(shift, 0)]
            y = b[max(-shift, 0):length-max(shift, 0)]
            scores.append(float((x*y).sum()/max(1e-12, np.sqrt((x*x).sum()*(y*y).sum()))))
        return round(max(scores), 4)
    return [score(a, b) for a,b in zip(left,right)]


def inspect(media, links, exports, cache_file):
    cache = read_json(cache_file, {})
    groups = defaultdict(list)
    for path, t in media.items():
        name = identity(t["title"], t["artist"].split(", ")[0])
        if all(name):
            groups[name].append(path)
    pairs = set()
    for paths in [*groups.values(), *links]:
        for a, b in combinations(sorted(set(paths)), 2):
            if abs(media[a]["ms"]-media[b]["ms"]) <= 2000:
                pairs.add((a,b))
    for a,b in exports:
        pairs.add((a,b))
    features = {}
    results = []
    for a,b in sorted(pairs):
        stamps = [media[p]["stamp"] for p in (a,b)]
        token = a+"\n"+b
        previous = cache.get(token, {})
        if previous.get("stamps") != stamps or "scores" not in previous:
            try:
                for p, stamp in zip((a,b), stamps):
                    st = Path(p).stat()
                    if [st.st_size, st.st_mtime_ns] != stamp:
                        raise ValueError("Changed file")
                    if p not in features:
                        features[p] = signature(p, media[p]["ms"]/1000)
                scores = similarity(features[a], features[b])
                previous = dict(stamps=stamps, scores=scores, similar=min(scores) >= .80)
            except (OSError, ValueError, subprocess.SubprocessError) as e:
                previous = dict(stamps=stamps, error=str(e))
            cache[token] = previous
            write_json(cache_file, cache)
        results.append(dict(paths=[a,b], **previous))
    return results
