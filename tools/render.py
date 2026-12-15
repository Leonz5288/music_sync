"""Render an isolated float stream into a tagged review file."""
import hashlib

import numpy as np
import soundfile as sf
from mutagen.flac import FLAC
from music_sync.storage import read_json, write_json
from boundaries import locate, tail, quiet_lead
from continuity import suspicious_regions
from play_quality import summarize


def digest(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def render(t, folder, output=None, *, pending=False):
    output = output or folder
    y = np.memmap(folder/"audio.raw", dtype="<f4", mode="r").reshape(-1, 2)
    n = t["duration_ms"]*48
    start, boundary = locate(y, read_json(folder/"timeline.json"), t["spotify_uri"], n)
    end, ending, flags = tail(y, start, n)
    if boundary["method"] == "clock_only":
        flags.append("uncertain_start")
    z = y[start:end]
    n = end-start
    if len(z) != n or not np.isfinite(z).all():
        raise ValueError(f"Invalid samples or short capture {len(z)}/{n}")
    peak = float(abs(z).max())
    blocks = z[:n//4800*4800].reshape(-1, 9600)
    quiet = np.max(abs(blocks), axis=1) < 1e-6
    if peak < .001 or quiet.mean() > .15:
        raise ValueError("Silent or excessive gaps")
    gain = min(1., .99999/peak)
    # Keep all quality checks and tail estimation on the original interval.
    lead = quiet_lead(y, start, boundary)
    boundary.update(onset_frame=start, lead_frames=lead)
    export = y[start-lead:end]
    path = output/"review.flac"
    sf.write(path, export*gain, 48000, subtype="PCM_24")
    f = FLAC(path)
    f["title"], f["artist"], f["album"] = t["title"], t["artists"], t["album"]
    f["spotify_uri"] = t["spotify_uri"]
    if t.get("isrc"):
        f["isrc"] = t["isrc"]
    f.save()
    with sf.SoundFile(path) as audio:
        if len(audio) != len(export) or audio.channels != 2 or audio.samplerate != 48000:
            raise ValueError("Invalid FLAC format")
        for i in range(0, len(export), 48000):
            expected = export[i:i+48000]*gain
            if np.max(abs(audio.read(len(expected))-expected)) > 1.3e-7:
                raise ValueError("PCM roundtrip mismatch")
    flags.extend(suspicious_regions(z))
    evidence = read_json(folder/"playing-quality.json", {})
    samples = evidence.get("samples", []) if evidence.get("uri") == t["spotify_uri"] else []
    result = dict(uri=t["spotify_uri"], duration_ms=t["duration_ms"], offset=start-lead,
                  frames=len(export), boundary=boundary, ending=ending,
                  gain=gain, peak=peak, flags=flags, sha256=digest(path), quality=summarize(samples, t["spotify_uri"]),
                  quality_samples=samples)
    if pending:
        result["decision"] = "pending"
    write_json(output/"record.json", result)
    return result
