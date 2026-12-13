"""Inspect the macOS default output and compare aligned local PCM files."""
import json
import subprocess

import numpy as np
import soundfile as sf


def output_info():
    command = subprocess.run(["system_profiler", "SPAudioDataType", "-json"],
                             capture_output=True, timeout=20)
    if command.returncode:
        raise ValueError("Could not inspect macOS audio devices")
    devices = json.loads(command.stdout)["SPAudioDataType"]
    for group in devices:
        for device in group.get("_items", []):
            if device.get("coreaudio_default_audio_output_device") == "spaudio_yes":
                rate = device.get("coreaudio_device_srate")
                return dict(device=device["_name"], sample_rate=rate,
                            matches_44100=None if not rate else int(rate) == 44100,
                            scope="Default output only. Spotify stream format and actual routing unknown.")
    raise ValueError("No macOS default audio output found")


def compare(first, second):
    try:
        with sf.SoundFile(first) as a, sf.SoundFile(second) as b:
            formats = [(s.samplerate, s.channels, len(s)) for s in (a, b)]
            if formats[0] != formats[1]:
                return dict(equal=False, rate_channels_frames=formats)
            if not len(a):
                raise ValueError("Empty recording")
            if any(s.subtype not in ("PCM_16", "PCM_24", "PCM_32") for s in (a, b)):
                raise ValueError("Comparison requires integer PCM or FLAC")
            changed = offset = 0
            peak = 0.0
            for x in a.blocks(blocksize=65536, dtype="float64", always_2d=True):
                y = b.read(len(x), dtype="float64", always_2d=True)
                if x.shape != y.shape:
                    raise ValueError("Incomplete decode")
                delta = np.abs(x - y)
                changed += int(np.count_nonzero(delta))
                peak = max(peak, float(delta.max()))
                offset += len(x)
            if offset != len(a):
                raise ValueError("Incomplete decode")
            return dict(equal=changed == 0, frames=offset, sample_rate=a.samplerate,
                        changed_samples=changed, peak_absolute_delta=peak)
    except sf.SoundFileError as exc:
        raise ValueError(str(exc)) from exc
