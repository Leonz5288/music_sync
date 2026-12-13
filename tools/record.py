"""Record one Spotify desktop track locally into a review directory."""
import argparse
import json
import math
from pathlib import Path
import re
import subprocess
import time

import numpy as np
import soundfile as sf


def spotify(command):
    return subprocess.check_output(
        ["osascript", "-e", 'tell application "Spotify" to ' + command],
        timeout=10, text=True).strip()


def record(uri, folder):
    if spotify("get player state as text") == "playing":
        raise RuntimeError("Pause existing playback first")
    spotify("play track " + '"' + uri + '"')
    try:
        for _ in range(60):
            if spotify("get spotify url of current track") == uri:
                break
            time.sleep(.25)
        else:
            raise RuntimeError("Unexpected track")
        spotify("pause")
        ms = int(spotify("get duration of current track"))
        if not 1000 < ms < 86400000-15000:
            raise ValueError("Unexpected duration")
        spotify("set player position to 0")
        raw = folder / "audio.raw"
        with subprocess.Popen(["state/capture", str(raw), str(math.ceil(ms/1000)+12)],
                              stdout=subprocess.PIPE, text=True) as proc:
            try:
                for line in proc.stdout:
                    if line.strip() == "ready":
                        break
                else:
                    raise RuntimeError("Capture failed to start")
                time.sleep(1)
                spotify("play")
                deadline = time.monotonic() + ms/1000 + 8
                last = 0
                while True:
                    if spotify("get spotify url of current track") != uri:
                        break
                    pos = float(spotify("get player position"))
                    if pos < last - 1 or spotify("get player state as text") != "playing":
                        break
                    if time.monotonic() > deadline:
                        raise RuntimeError("Playback timed out")
                    last = pos
                    time.sleep(.5)
                spotify("pause")
                if last < ms/1000 - 2 or proc.wait(timeout=25):
                    raise RuntimeError("Incomplete recording")
            finally:
                if proc.poll() is None:
                    proc.terminate()
    finally:
        spotify("pause")
    y = np.memmap(raw, dtype="<f4", mode="r").reshape(-1, 2)
    start = next(i for i, frame in enumerate(y) if frame.any())
    frames = ms * 48
    z = y[start:start+frames]
    if len(z) != frames or not np.isfinite(z).all():
        raise RuntimeError("Invalid capture")
    gain = min(1., .99999 / float(np.max(np.abs(z))))
    sf.write(folder/"review.flac", z*gain, 48000, subtype="PCM_24")
    (folder/"record.json").write_text(json.dumps(dict(
        uri=uri, duration_ms=ms, offset=start, gain=gain, quality="unverified"), indent=2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("uri", type=str)
    args = parser.parse_args()
    if not re.fullmatch("spotify:track:[a-zA-Z0-9]{22}", args.uri):
        parser.error("Expected spotify:track:<22-character ID>")
    folder = Path("state/recordings") / args.uri.split(":")[-1]
    folder.mkdir(parents=True, exist_ok=False)
    record(args.uri, folder)
