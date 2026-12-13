"""Compare consecutive takes locally, including quiet sections."""
import numpy as np
import soundfile as sf

from boundaries import RATE
from music_sync.reference import delay


def compare_takes(first, second):
    with sf.SoundFile(first) as a, sf.SoundFile(second) as b:
        if any(f.samplerate != RATE or f.channels != 2 for f in (a, b)):
            raise ValueError("Expected 48 kHz stereo recordings")
        if abs(len(a)-len(b)) > RATE//40:
            return dict(match=False, reason="length")
        length = min(len(a), len(b))
        radius = RATE//20
        shifts = []
        worst = 1.
        for start in range(0, length, RATE):
            end = min(start+RATE, length)
            if end-start < RATE//10:
                start = end-RATE//10
            lo = max(0, start-radius)
            a.seek(start)
            b.seek(lo)
            x = a.read(end-start)
            region = b.read(min(len(b), end+radius)-lo)
            # Nearby time alignment must stay consistent across active windows.
            if np.max(abs(x)) < .0001:
                if np.max(abs(region[start-lo:end-lo])) > .001:
                    return dict(match=False, reason="silence", second=start/RATE)
                continue
            k, _ = delay(x, region)
            y = region[k:k+len(x)]
            score = float((x*y).sum()/max(np.sqrt((x*x).sum()*(y*y).sum()), 1e-16))
            worst = min(worst, score)
            shifts.append(k+lo-start)
            if score < .97:
                return dict(match=False, reason="waveform", second=start/RATE, correlation=score)
        spread = (max(shifts)-min(shifts))/RATE if shifts else None
        return dict(match=bool(shifts) and spread < .025, active_windows=len(shifts),
                    min_correlation=worst, shift_spread_seconds=spread)
