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


def replay(audio, first, clock):
    """Require a matching prefix close to the independently observed restart."""
    radius = RATE//6
    size = min(RATE//4, (clock-first)//2)
    lo = max(first+size, clock-radius)
    ref = audio[first:first+size].astype(float).mean(1)
    region = audio[lo:clock+radius+size].astype(float).mean(1)
    power = ref@ref
    if power < 1e-7 or len(region) <= size:
        return None, 0.
    fft_size = 1 << (size+len(region)).bit_length()
    dot = np.fft.irfft(np.fft.rfft(region, fft_size)*np.fft.rfft(ref, fft_size).conj())
    energy = np.cumsum(np.r_[0., region*region])
    # FFT roundoff can dominate a zero-energy window. Exclude silence
    # before ranking, then verify the winning lag directly in float64.
    windows = energy[size:]-energy[:-size]
    scores = np.zeros_like(windows)
    valid = windows > max(1e-7, power*1e-6)
    scores[valid] = dot[:len(windows)][valid]/np.sqrt(power*windows[valid])
    k = int(scores.argmax())
    candidate = region[k:k+size]
    norm = np.sqrt(power*(candidate@candidate))
    score = float(np.clip((ref@candidate)/norm, -1., 1.)) if norm else 0.
    return (lo+k if score >= .98 else None), score


def locate(audio, timeline, uri, frames):
    start, info = estimate(audio, timeline, uri, frames)
    if info["method"] == "clock_only":
        clock = info["clock_origin"]
        # Playback may report a restart before the buffering silence ends.
        for a, b in silence(audio[:clock+RATE], RATE//20):
            if a <= clock < b < clock+RATE//2:
                start = b
                info["method"] = "restart_after_gap"
                break
    if info["method"] != "onset":
        repeat, score = replay(audio, info["first_signal"], info["clock_origin"])
        info["prefix_correlation"] = score
        if repeat is not None:
            info["replay_frame"] = repeat
            if info["method"] == "clock_only":
                start = repeat
                info["method"] = "matched_replay"
    return start, info


def tail(audio, start, frames):
    """Keep the final few milliseconds of capture clock drift before silence."""
    expected = start+frames
    if len(audio) < expected+RATE//5:
        raise ValueError("Not enough post-roll to check ending")
    post = audio[expected:expected+RATE//5]
    gaps = silence(post, RATE//10)
    extra = gaps[0][0] if gaps and gaps[0][0] <= RATE//50 else 0
    end = expected+extra
    after = float(np.max(abs(audio[end:end+RATE//10])))
    last = float(np.max(abs(audio[end-480:end])))
    flags = []
    if after > .001:
        flags.append("audio_after_cut")
    if last > .01:
        flags.append("active_tail")
    return end, dict(extra_frames=extra, last_10ms_peak=last, post_peak=after), flags


def quiet_lead(audio, start, info):
    """Keep up to 100 ms of captured quiet inside a delayed, unambiguous onset."""
    if info["method"] != "onset":
        return 0
    earliest = max(0, info["clock_origin"] + info["clock_spread"], start - RATE//10)
    if earliest >= start or np.max(np.abs(audio[earliest:start])) > 1e-7:
        return 0
    return start - earliest
