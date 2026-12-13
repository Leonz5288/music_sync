"""Sample the desktop playback badge without delaying the audio clock."""
from concurrent.futures import ThreadPoolExecutor
import json
import re
import subprocess
import unicodedata

from music_sync.storage import write_json


def normalize(value):
    return "".join(c for c in unicodedata.normalize("NFKD", value.casefold()) if c.isalnum())


def read_badge(track, position, observed_uri, *, diagnose=False):
    raw = subprocess.run(["state/playing-quality"], capture_output=True, timeout=10, check=True)
    data = json.loads(raw.stdout)
    if "error" in data:
        return {"error": data["error"]}
    lines = [line for line in data["lines"] if line["confidence"] >= .5]
    # Exclude playlist rows above the controls, especially on tall windows.
    baselines = [l["y"] for l in lines if .20 < l["x"] < .5 and l["y"] < .1
                 and re.fullmatch(r"\d+:[0-5]\d", l["text"])]
    top = min(.16, min(baselines)*3.4) if baselines else .12
    bar = [line for line in lines if line["y"] < top and line["x"] < .25]
    # Keep original low-confidence readings for diagnosis only. Do not retain
    # the rest of the Spotify window or feed these readings into matching.
    evidence = {"ocr": [l for l in data["lines"] if
                        (l["y"] < top and l["x"] < .25) or
                        (.20 < l["x"] < .85 and l["y"] < .1 and
                         re.fullmatch(r"[0-9:：. ]{3,9}", l["text"]))]}
    evidence["observed_uri"] = observed_uri
    if observed_uri != track["spotify_uri"]:
        return dict(evidence, error="uri_mismatch")
    return {**evidence, **classify(track, position, lines, bar, diagnose)}


def classify(track, position, lines, bar, diagnose):
    title = normalize(track["title"])
    artists = [normalize(a) for a in track["artists"]]
    def seconds(label):
        minutes, rest = label.split(":")
        return int(minutes)*60+int(rest)

    durations = {l["text"] for l in lines if l["y"] < .1 and .50 < l["x"] < .85
                 and re.fullmatch(r"\d+:[0-5]\d", l["text"])}
    duration_ok = any(abs(seconds(d)-track["duration_ms"]/1000) <= 1 for d in durations)

    def title_matches(line):
        label = normalize(line["text"])
        return bool(label) and (label == title or (
            duration_ok and len(label) >= 12 and title.startswith(label)
            and line["text"].rstrip().endswith(("…", "..."))))

    title_ok = any(title_matches(l) for l in bar)
    artist_ok = any(a and a in normalize(l["text"]) for l in bar for a in artists)
    clocks = sorted({l["text"] for l in lines if l["y"] < .1 and .20 < l["x"] < .5
                     and re.fullmatch(r"\d+:[0-5]\d", l["text"])})
    if diagnose:
        print("Playback labels:", sorted({l["text"] for l in bar}))
        print("Player seconds:", round(position, 2), "OCR clocks:", clocks)
        print("Title:", title_ok, "Artist:", artist_ok, "Duration:", duration_ok)
    # Without title evidence require exact artist text and unambiguous clocks.
    exact_artist = any(normalize(l["text"]) in artists and normalize(l["text"]) for l in bar)
    position_ok = any(abs(seconds(c)-position) <= 3 for c in clocks)
    checks = dict(title=title_ok, artist=artist_ok, exact_artist=exact_artist,
                  duration=duration_ok, position=position_ok)
    result = {"checks": checks}
    if not artist_ok:
        return dict(result, error="artist_mismatch" if title_ok else "title_and_artist_mismatch")
    if not clocks:
        return dict(result, error="clock_unreadable")
    if not position_ok:
        return dict(result, error="stale_position", observed_clocks=clocks)
    if not title_ok:
        if not exact_artist:
            return dict(result, error="fallback_artist_ambiguous")
        if not duration_ok or len({seconds(d) for d in durations}) != 1:
            return dict(result, error="fallback_duration_mismatch")
        if len({seconds(c) for c in clocks}) != 1:
            return dict(result, error="fallback_clock_ambiguous")
    tiers = {"lossless":"lossless", "veryhigh":"very_high", "high":"high",
             "normal":"normal", "low":"low"}
    clock_y = [l["y"] for l in lines if .20 < l["x"] < .5 and l["text"] in clocks]
    badges = {tiers[normalize(l["text"])] for l in bar
              if any(abs(l["y"]-y) < .015 for y in clock_y)
              and normalize(l["text"]) in tiers and normalize(l["text"]) not in [title, *artists]}
    if len(badges) != 1:
        return dict(result, error="no_unique_badge")
    tier = badges.pop()
    result.update(tier=tier, source="now_playing_badge",
                  verification="title" if title_ok else "fallback")
    # Read bit depth only inside Playing quality, never the maximum capability.
    headings = [l for l in lines if l["x"] > .58 and normalize(l["text"]) == "playingquality"]
    for heading in headings:
        nearby = [l["text"] for l in lines if abs(l["x"]-heading["x"]) < .07
                  and 0 < heading["y"]-l["y"] < .09]
        bits = {m[1] for text in nearby if (m := re.fullmatch(
            r"Lossless\s*(16|24)[- ]?bit", text, re.I))}
        if tier == "lossless" and len(bits) == 1:
            result["displayed_bits"] = int(bits.pop())
    return result


GRADES = ("lossless_verified", "lossless_observed", "mixed", "lossy", "unverified")


def reading(sample, uri):
    """Separate a validated badge from a visible badge on a stale clock."""
    if sample.get("observed_uri", uri) != uri:
        return None, False
    if not sample.get("error"):
        return sample.get("tier"), False
    checks = sample.get("checks", {})
    if (sample["error"] != "stale_position" or sample.get("observed_uri") != uri
            or not all(checks.get(k) for k in ("title", "artist", "duration"))):
        return None, False
    lines = [l for l in sample.get("ocr", []) if l["confidence"] >= .5]
    clocks = [l["y"] for l in lines if .2 < l["x"] < .5 and l["y"] < .1
              and l["text"] in sample.get("observed_clocks", [])]
    labels = {normalize(l["text"]) for l in lines if l["x"] < .25
              and any(abs(l["y"]-y) < .015 for y in clocks)}
    badges = labels & {"lossless", "veryhigh", "high", "normal", "low"}
    return ("lossless", True) if badges == {"lossless"} else (None, False)


def summarize(samples, uri):
    readings = [reading(s, uri) for s in samples]
    tiers = {tier for tier, stale in readings if tier}
    if len(tiers) > 1:
        return "mixed"
    if tiers & {"low", "normal", "high", "very_high"}:
        return "lossy"
    if len(readings) == 3 and all(t == "lossless" for t, _ in readings):
        return "lossless_observed" if any(stale for _, stale in readings) else "lossless_verified"
    return "unverified"


class Monitor:
    def __init__(self, track, folder):
        self.track = track
        self.path = folder/"playing-quality.json"
        self.pool = ThreadPoolExecutor(max_workers=1)
        self.samples = []
        self.future = None

    def save(self):
        write_json(self.path, dict(uri=self.track["spotify_uri"], quality=summarize(self.samples, self.track["spotify_uri"]),
                                   samples=self.samples))

    def finish(self, pos=None, uri=None):
        if self.future is not None:
            try:
                evidence = self.future.result()
            except (OSError, ValueError, KeyError, subprocess.SubprocessError) as exc:
                evidence = {"error": type(exc).__name__}
            if pos is None or uri != self.track["spotify_uri"] or not 0 < pos-self.at < 12:
                evidence = {"error": "position_not_confirmed", "ocr": evidence.get("ocr", [])}
            self.samples.append(dict(position=self.at, **evidence))
            self.future = None
            self.save()

    def observe(self, pos, uri):
        if self.future is not None and not self.future.done():
            return
        self.finish(pos, uri)
        index = len(self.samples)
        if index < 3 and pos >= self.track["duration_ms"]/1000*(.12, .50, .85)[index]:
            self.at = pos
            self.future = self.pool.submit(read_badge, self.track, pos, uri)

    def close(self):
        self.pool.shutdown(wait=True)
        self.finish()
        self.save()


if __name__ == "__main__":
    import argparse
    from music_sync.storage import read_json
    from record import spotify

    cli = argparse.ArgumentParser(description="Inspect current Spotify labels without playback or writes")
    cli.add_argument("plan", help="Path to the batch plan.json")
    args = cli.parse_args()
    state, uri, pos = spotify("get {player state as text, id of current track, player position}").split(", ")
    track = next((t for t in read_json(args.plan)["entries"] if t["spotify_uri"] == uri), None)
    if not track:
        cli.error("The selected track is outside this plan")
    print(state, track["title"], track["artists"], "(diagnostic only)")
    print(read_badge(track, float(pos), uri, diagnose=True))
