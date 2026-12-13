"""Estimate audio boundaries on the capture clock, in stereo frames."""
import numpy as np

RATE = 48000


def playback_origin(timeline, uri, frames):
    # Ignore buffering and the state change at the end of the track.
    pairs = [(pos, count - pos*RATE) for _, state, track, pos, count in timeline
             if state == "playing" and track == uri and 12 < pos < frames/RATE-4]
    if len(pairs) < 5:
        raise ValueError("Insufficient stable playback observations")
    positions, offsets = np.array(pairs).T
    if np.ptp(positions) < frames/RATE*.5:
        raise ValueError("Incomplete playback timeline")
    lo, median, hi = np.percentile(offsets, [10, 50, 90])
    if hi-lo > RATE*.25:
        raise ValueError("Playback clock unstable, review raw capture")
    return round(float(median)), round(float(hi-lo))


def first_signal(audio):
    active = np.flatnonzero(np.max(abs(audio[:RATE*30]), axis=1) > 1e-7)
    if not len(active):
        raise ValueError("No audio onset")
    return int(active[0])


def silence(audio, minimum):
    silent = np.all(audio == 0, axis=1)
    edges = np.flatnonzero(np.diff(np.r_[False, silent, False])).reshape(-1, 2)
    return [(int(a), int(b)) for a, b in edges if b-a >= minimum]


def estimate(audio, timeline, uri, frames):
    first = first_signal(audio)
    clock, spread = playback_origin(timeline, uri, frames)
    if clock < -RATE or clock+frames > len(audio)+RATE//10:
        raise ValueError("Track outside captured interval")
    info = dict(first_signal=first, clock_origin=clock, clock_spread=spread)
    if clock-first <= RATE*.25:
        if first-clock > RATE:
            raise ValueError("Late onset, possible missing beginning")
        return first, dict(info, method="onset")
    # A short preview can precede a long run of exact zeros while buffering.
    gaps = silence(audio[first:clock+RATE//2], RATE//20)
    ends = [first+b for _, b in gaps if abs(first+b-clock) < RATE*.25]
    if ends:
        start = min(ends, key=lambda x: abs(x-clock))
        return min(start, clock+RATE//10), dict(info, method="restart_after_gap")
    return clock, dict(info, method="clock_only")
