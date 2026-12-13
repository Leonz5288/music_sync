"""Local evidence for interrupted playback and repeated audio."""
import numpy as np

from boundaries import RATE


class Discontinuity(RuntimeError):
    """Discard this take and require independent confirmation on retry."""


def check_progress(previous, current, duration):
    elapsed, state, uri, pos, frames = current
    before, old_state, old_uri, last, count = previous
    if state != "playing" or old_state != state or uri != old_uri:
        return
    if last < 4 or last >= duration-.5 or pos >= duration-.1:
        return
    advance = pos-last
    audio = (frames-count)/RATE
    wall = elapsed-before
    if advance < .05 and wall > .4:
        raise Discontinuity(f"Position stalled at {last:.2f}s")
    if abs(audio-advance) > .25 or abs(wall-advance) > .4:
        raise Discontinuity(f"Clock jump at {last:.2f}s: audio {audio:.3f}, "
                            f"player {advance:.3f}, elapsed {wall:.3f}")


def suspicious_regions(samples):
    # Ignore quiet lead-in and fade-out. Only compare active stereo blocks.
    hop = RATE//100
    blocks = samples[:len(samples)//hop*hop].reshape(-1, hop*2)
    peaks = np.max(np.abs(blocks), axis=1)
    active = np.flatnonzero(peaks > .001)
    if len(active) < 2:
        return ["no_active_program"]
    quiet = peaks < 1e-6
    quiet[:active[0]] = False
    quiet[active[-1]:] = False
    edges = np.flatnonzero(np.diff(np.r_[False, quiet, False])).reshape(-1, 2)
    flags = []
    if any(b-a >= 10 for a, b in edges):
        flags.append("internal_silence")
    # Look for an almost exact replay within the preceding two seconds.
    # Coarse block energies shortlist candidates before a stereo PCM check.
    energy = np.mean(blocks*blocks, axis=1)
    for lag in range(10, min(201, len(blocks))):
        matches = (energy[lag:] > 1e-5) & (
            abs(energy[lag:]-energy[:-lag]) < energy[lag:]*.005)
        candidates = np.flatnonzero(matches & np.roll(matches, -1) & np.roll(matches, -2))
        for k in candidates:
            if k+lag+10 > len(blocks):
                break
            a = blocks[k:k+10].ravel()
            b = blocks[k+lag:k+lag+10].ravel()
            if np.sum((a-b)**2) < .0002*np.sum(a*a):
                return flags + ["possible_replay"]
    return flags
