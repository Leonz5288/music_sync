"""Compare reference and rendered files in moving windows with clock drift."""
import argparse
from pathlib import Path
import tempfile
import subprocess

import numpy as np
import soundfile as sf

from .storage import write_json

RATE = 48000


def decode(path, target):
    from imageio_ffmpeg import get_ffmpeg_exe
    subprocess.run([get_ffmpeg_exe(), "-nostdin", "-v", "error", "-xerror",
                    "-i", str(Path(path).resolve()), "-map", "0:a:0", "-ar", str(RATE),
                    "-ac", "2", "-f", "f32le", "-n", str(target)], check=True)
    return np.memmap(target, dtype="<f4", mode="r").reshape(-1, 2)


def delay(u, search):
    """Normalized cross-correlation, invariant to gain and opposite polarity."""
    a, b = u.mean(axis=1), search.mean(axis=1)
    size = 1 << (len(a) + len(b)).bit_length()
    c = np.fft.irfft(np.fft.rfft(b, size) * np.fft.rfft(a, size).conj())
    p = np.cumsum(np.r_[0, b*b])
    scores = c[:len(b)-len(a)+1] / np.sqrt((a@a)*(p[len(a):]-p[:-len(a)]) + 1e-18)
    k = int(abs(scores).argmax())
    frac = 0.
    if 0 < k < len(scores)-1:
        left, mid, right = scores[k-1:k+2]
        if left+right != 2*mid:
            frac = .5*(left-right)/(left+right-2*mid)
    return k, float(frac)


def compare(ref, render):
    results = []
    for sec in range(1, min(len(ref), len(render))//RATE-1, 2):
        start = sec*RATE
        u = ref[start:start+RATE].astype(float)
        if np.mean(u*u) < 1e-7:
            continue
        lo = start-RATE//2
        region = render[lo:start+RATE+RATE//2].astype(float)
        i, frac = delay(u, region)
        v = region[i:i+RATE]
        if not v.any():
            results.append(dict(second=sec, dropout=True))
            continue
        a = np.fft.rfft(u, axis=0)
        b = np.fft.rfft(v, axis=0)
        b *= np.exp(2j*np.pi*np.fft.rfftfreq(RATE)*frac)[:, None]
        a[20000:] = b[20000:] = 0
        x = np.fft.irfft(a, axis=0)[250:-250]
        y = np.fft.irfft(b, axis=0)[250:-250]
        gain = (x*y).sum()/max((x*x).sum(), 1e-20)
        error = ((x*gain-y)**2).sum()/max((y*y).sum(), 1e-20)
        corr = (x*y).sum()/max(np.sqrt((x*x).sum()*(y*y).sum()), 1e-20)
        results.append(dict(second=sec, shift_samples=i+lo-start+frac,
                            correlation=float(corr), gain_db=float(20*np.log10(max(abs(gain),1e-15))),
                            residual_db=float(10*np.log10(max(error,1e-30)))))
    valid = [r for r in results if "correlation" in r]
    if not valid:
        raise ValueError("No overlapping active audio")
    median = {k: float(np.median([r[k] for r in valid]))
              for k in ("correlation", "gain_db", "residual_db")}
    return dict(median=median, reference_seconds=len(ref)/RATE, output_seconds=len(render)/RATE,
                weak_windows=sum(abs(w.get("correlation", 0)) < .95 for w in results),
                windows=results)


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("reference", type=Path)
    cli.add_argument("render", type=Path)
    cli.add_argument("report", type=Path)
    args = cli.parse_args()
    args.report.parent.mkdir(parents=True, exist_ok=True)
    if args.report.exists():
        cli.error("Choose a new report path")
    with tempfile.TemporaryDirectory(dir=args.report.parent) as folder:
        ref = decode(args.reference, Path(folder)/"ref.raw")
        data = decode(args.render, Path(folder)/"render.raw")
        result = compare(ref, data)
        write_json(args.report, result)
        print(result["median"], len(result["windows"]), "windows,", result["weak_windows"], "weak")


if __name__ == "__main__":
    main()
