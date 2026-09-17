"""Conservative, explainable audio-source quality analysis.

The analyser can find evidence inconsistent with native high-resolution audio.
It deliberately never claims to prove that a file came from an original master;
that requires provenance or comparison with a trusted reference release.
"""

from __future__ import print_function

import os
import shutil
import subprocess
import time

from .library import LibraryError, quality_class
from .storage import write_json


class QualityAnalysisError(RuntimeError):
    pass


def _numpy():
    try:
        import numpy
        return numpy
    except ImportError:
        raise QualityAnalysisError("Quality analysis needs numpy. Install the project dependencies with 'python3 -m pip install -e .'.")


def _mutagen_info(path):
    try:
        import mutagen
    except ImportError:
        raise QualityAnalysisError("Quality analysis needs mutagen. Install the project dependencies with 'python3 -m pip install -e .'.")
    audio = mutagen.File(path, easy=False)
    if audio is None or getattr(audio, "info", None) is None:
        raise QualityAnalysisError("Mutagen could not read this audio file")
    info = audio.info
    return {
        "sample_rate": int(getattr(info, "sample_rate", 0) or 0),
        "bit_depth": getattr(info, "bits_per_sample", None) or getattr(info, "bits_per_raw_sample", None),
        "duration_seconds": float(getattr(info, "length", 0) or 0),
    }


def _run_ffmpeg(path, sample_rate, output_format, max_seconds, ffmpeg_command):
    executable = shutil.which(ffmpeg_command)
    if not executable:
        raise QualityAnalysisError("ffmpeg is required to decode analysis samples but was not found on PATH. Install ffmpeg and retry.")
    command = [
        executable, "-v", "error", "-i", path, "-t", str(max_seconds), "-ac", "1",
        "-ar", str(sample_rate), "-f", output_format, "pipe:1",
    ]
    completed = subprocess.run(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=False)
    if completed.returncode:
        raise QualityAnalysisError("ffmpeg could not decode file: {0}".format(completed.stderr.decode("utf-8", "replace").strip()))
    return completed.stdout


def classify_signals(sample_rate, bit_depth, high_vs_mid_db, low_16bit_nonzero_ratio):
    """Turn measured evidence into intentionally cautious, explainable verdicts."""
    evidence = []
    verdict = "no-obvious-upscale"
    if sample_rate >= 88200 and high_vs_mid_db is not None:
        if high_vs_mid_db < -65 and low_16bit_nonzero_ratio is not None and low_16bit_nonzero_ratio < 0.001:
            verdict = "likely-upsampled-from-16bit"
            evidence.append("very little energy above the CD Nyquist range and lower 16 bits are almost always zero")
        elif high_vs_mid_db < -65:
            verdict = "possible-upsample"
            evidence.append("very little energy above the CD Nyquist range")
    elif sample_rate in (44100, 48000) and high_vs_mid_db is not None and high_vs_mid_db < -70:
        verdict = "possible-lossy-source"
        evidence.append("upper-frequency energy is unusually low for this lossless container")

    if bit_depth and bit_depth >= 24 and low_16bit_nonzero_ratio is not None and low_16bit_nonzero_ratio < 0.001:
        evidence.append("decoded samples appear padded from 16-bit precision")
    return verdict, evidence


def _band_db(power, frequencies, low, high, numpy):
    mask = (frequencies >= low) & (frequencies < high)
    if not numpy.any(mask):
        return None
    return float(10.0 * numpy.log10(float(numpy.mean(power[mask])) + 1e-30))


def _spectral_measurements(samples, sample_rate, numpy):
    """Estimate high-frequency content from several windows of a decoded sample."""
    fft_size = 16384 if sample_rate >= 88200 else 8192
    if len(samples) < fft_size:
        raise QualityAnalysisError("Audio sample is too short for spectral analysis")
    window = numpy.hanning(fft_size)
    starts = numpy.linspace(0, len(samples) - fft_size, num=min(12, max(1, len(samples) // fft_size)), dtype=int)
    spectra = []
    for start in starts:
        frame = samples[start:start + fft_size]
        spectra.append(numpy.abs(numpy.fft.rfft(frame * window)) ** 2)
    power = numpy.median(numpy.vstack(spectra), axis=0)
    frequencies = numpy.fft.rfftfreq(fft_size, 1.0 / sample_rate)
    mid_high = min(18000.0, sample_rate / 2.0 * 0.70)
    mid_low = min(8000.0, mid_high / 2.0)
    mid_db = _band_db(power, frequencies, mid_low, mid_high, numpy)
    if sample_rate >= 88200:
        high_low = 22500.0
        high_high = min(sample_rate / 2.0 * 0.95, 40000.0)
    else:
        high_low = sample_rate / 2.0 * 0.72
        high_high = sample_rate / 2.0 * 0.95
    high_db = _band_db(power, frequencies, high_low, high_high, numpy)
    return {
        "mid_band_db": mid_db,
        "high_band_db": high_db,
        "high_vs_mid_db": None if mid_db is None or high_db is None else high_db - mid_db,
        "windows_analyzed": int(len(starts)),
    }


def _precision_measurement(path, sample_rate, bit_depth, numpy, max_seconds, ffmpeg_command):
    """Check for an exact zero lower 16-bit plane; dithered conversion remains inconclusive."""
    if not bit_depth or int(bit_depth) < 24:
        return None
    raw = _run_ffmpeg(path, sample_rate, "s32le", min(max_seconds, 30), ffmpeg_command)
    values = numpy.frombuffer(raw, dtype="<i4")
    if not len(values):
        return None
    low_16 = numpy.bitwise_and(values, 0xFFFF)
    return float(numpy.count_nonzero(low_16)) / float(len(values))


def analyze_file(path, max_seconds=90, ffmpeg_command="ffmpeg"):
    """Analyze one file and return an explainable report, not a provenance certificate."""
    numpy = _numpy()
    path = os.path.abspath(os.path.expanduser(path))
    if not os.path.isfile(path):
        raise QualityAnalysisError("File does not exist: {0}".format(path))
    info = _mutagen_info(path)
    sample_rate = info["sample_rate"]
    if sample_rate <= 0:
        raise QualityAnalysisError("Could not determine a valid sample rate")
    raw = _run_ffmpeg(path, sample_rate, "f32le", max_seconds, ffmpeg_command)
    samples = numpy.frombuffer(raw, dtype="<f4")
    measurements = _spectral_measurements(samples, sample_rate, numpy)
    low_16_ratio = _precision_measurement(path, sample_rate, info["bit_depth"], numpy, max_seconds, ffmpeg_command)
    verdict, evidence = classify_signals(sample_rate, info["bit_depth"], measurements["high_vs_mid_db"], low_16_ratio)
    return {
        "source_path": path,
        "analysis_version": 1,
        "verdict": verdict,
        "evidence": evidence,
        "sample_rate": sample_rate,
        "bit_depth": info["bit_depth"],
        "duration_seconds_analyzed": min(info["duration_seconds"], max_seconds),
        "low_16bit_nonzero_ratio": low_16_ratio,
        "measurements": measurements,
        "limitations": "This report can flag evidence of upsampling or lossy ancestry. It cannot prove a file is a native studio master.",
    }


def analyze_scan(scan, max_seconds=90, ffmpeg_command="ffmpeg"):
    reports = []
    errors = []
    for track in scan.get("tracks", []):
        try:
            report = analyze_file(track["source_path"], max_seconds, ffmpeg_command)
            report["sha256"] = track.get("sha256")
            reports.append(report)
        except (QualityAnalysisError, OSError, LibraryError) as error:
            errors.append({"source_path": track.get("source_path"), "sha256": track.get("sha256"), "error": str(error)})
    return {"schema_version": 1, "generated_at": int(time.time()), "tracks": reports, "errors": errors}


def analyse_to_report(scan, report_path, max_seconds=90, ffmpeg_command="ffmpeg"):
    report = analyze_scan(scan, max_seconds, ffmpeg_command)
    write_json(report_path, report)
    return report_path, report
