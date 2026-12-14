"""Supervise the local Spotify desktop app and its isolated audio stream."""
import re
import subprocess
import time

from music_sync.storage import write_json
from record import spotify
from play_quality import Monitor
from continuity import check_progress, Discontinuity


class InterruptedPlayback(Exception):
    """Abort the batch instead of taking over another listening session."""


def status():
    state, uri, pos, duration = spotify(
        "get {player state as text, id of current track, player position, duration of current track}"
    ).split(", ")
    return state, uri, float(pos), int(duration)


def ensure_idle():
    if spotify("get player state as text") == "playing":
        raise InterruptedPlayback("Spotify already playing")


def pause_owned(uri):
    """Wait for a full second of idle state, including delayed restarts."""
    deadline = time.monotonic()+6
    idle_since = None
    while time.monotonic() < deadline:
        if spotify("get player state as text") != "playing":
            if idle_since is None:
                idle_since = time.monotonic()
            elif time.monotonic()-idle_since >= 1:
                return
        else:
            idle_since = None
            if spotify("get id of current track") != uri:
                raise InterruptedPlayback("Playback changed during cleanup")
            # Recheck inside Spotify immediately before sending pause.
            spotify(f'if (id of current track is "{uri}") then pause')
        time.sleep(.2)
    raise InterruptedPlayback("Could not confirm Spotify paused")


def capture(track, folder):
    uri = track["spotify_uri"]
    if not re.fullmatch(r"spotify:track:[a-zA-Z0-9]{22}", uri):
        raise ValueError("Invalid URI")
    ensure_idle()
    raw = folder / "audio.raw"
    ms = track["duration_ms"]
    if not 1000 < ms < 86_300_000:
        raise ValueError("Invalid duration")
    with (folder/"capture.log").open("w") as log, subprocess.Popen(
        ["state/capture", str(raw), str(ms//1000+55)], stdout=log, stderr=log
    ) as proc:
        owned = None
        monitor = Monitor(track, folder)
        try:
            deadline = time.monotonic()+20
            while "ready" not in (folder/"capture.log").read_text():
                if proc.poll() is not None or time.monotonic() > deadline:
                    raise RuntimeError("Capture unavailable, see capture.log")
                time.sleep(.15)
            ensure_idle()
            start = time.monotonic()
            owned = uri
            spotify(f'play track "{uri}"')
            last = 0.
            observations = []
            durations = []
            matches = 0
            selected = False
            while True:
                state, current, pos, duration = status()
                elapsed = time.monotonic()-start
                observations.append([round(elapsed, 3), state, current, pos, raw.stat().st_size//8])
                durations.append(duration)
                if proc.poll() is not None or elapsed > ms/1000+25:
                    raise RuntimeError("Capture or playback timed out")
                if not selected and elapsed < 12 and (
                        current != uri or state != "playing" or pos > elapsed+1):
                    time.sleep(.25)
                    continue
                selected = True
                if elapsed < 12 and last < 4 and current == uri and state == "playing" and pos < last-1:
                    last = 0.
                    time.sleep(.25)
                    continue
                if current != uri or state != "playing" or pos < last-1:
                    if last > ms/1000-1 and elapsed >= ms/1000-1 and state == "playing" and pos < 2:
                        if not re.fullmatch(r"spotify:track:[a-zA-Z0-9]{22}", current):
                            owned = None
                            raise InterruptedPlayback("Unrecognized next item")
                        owned = current
                        break
                    if current == uri and state == "stopped" and last > ms/1000-1:
                        break
                    if current == uri and state == "playing":
                        raise Discontinuity(f"Position reversed at {last:.2f}s")
                    owned = None
                    raise InterruptedPlayback("Unexpected pause or track change")
                matches = matches+1 if abs(duration-ms) <= 1000 else 0
                if elapsed >= 12 and not matches:
                    raise RuntimeError(f"Unexpected track duration at {elapsed:.2f}s "
                                       f"expected {ms} ms, observed {duration} ms")
                if len(observations) >= 2:
                    check_progress(observations[-2], observations[-1], ms/1000)
                if pos > elapsed+3:
                    raise Discontinuity("Playback skipped forward")
                monitor.observe(pos, current)
                last = pos
                time.sleep(.3 if ms/1000-pos < 4 else 1.5)
            if matches < 2:
                raise RuntimeError(f"Unconfirmed duration, expected {ms} ms, "
                                   f"observed {durations[-3:-1]} ms before transition")
        finally:
            try:
                if owned:
                    try:
                        pause_owned(owned)
                    except subprocess.SubprocessError as exc:
                        raise InterruptedPlayback("Spotify pause could not be verified") from exc
            finally:
                if proc.poll() is None:
                    proc.terminate()
                try:
                    if "observations" in locals():
                        write_json(folder/"timeline.json", observations)
                        write_json(folder/"duration.json", dict(expected_ms=ms, observed_ms=durations))
                finally:
                    monitor.close()
