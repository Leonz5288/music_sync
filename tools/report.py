"""Produce a local playback evidence and export report without playing music."""
import argparse
from collections import Counter
from html import escape
from pathlib import Path
from urllib.parse import quote

import soundfile as sf
from mutagen.flac import FLAC
from music_sync.storage import read_json, write_json
from play_quality import GRADES, reading, summarize
from render import digest


def details(folder, t, item, verify):
    uri = t["spotify_uri"]
    samples = item.get("quality_samples", []) if item.get("uri") == uri else []
    row = dict(uri=uri, title=t["title"], artists=t["artists"], quality=summarize(samples, uri),
               samples=samples, flags=list(item.get("flags", [])), mode=item.get("mode", "—"),
               attempt=item.get("attempt"), status=item.get("status", "pending"),
               reason=item.get("error", ""), duration_ms=t["duration_ms"])
    if "file" not in item:
        return row
    path = folder/item["file"]
    row.update(file=item["file"], status="exported", shift_seconds=item.get("shift_seconds"),
               gain=item.get("gain"), boundary=item.get("boundary", {}).get("method"),
               sha256=item.get("sha256"), integrity="unchecked")
    if not path.resolve().is_relative_to(folder.resolve()) or not path.is_file():
        row.update(status="missing", integrity="missing")
    elif verify:
        try:
            meta = sf.info(path)
            valid = (meta.format == "FLAC" and meta.subtype == "PCM_24" and
                     meta.channels == 2 and meta.samplerate == 48000 and
                     meta.frames == item.get("frames", t["duration_ms"]*48) and
                     FLAC(path).get("spotify_uri", []) == [uri] and digest(path) == item["sha256"])
            row.update(integrity="ok" if valid else "invalid", bytes=path.stat().st_size)
        except (OSError, RuntimeError, ValueError, KeyError):
            row["integrity"] = "invalid"
    return row


def observation_html(sample, uri):
    label = sample.get("tier", sample.get("error", "unknown"))
    if reading(sample, uri)[1]:
        label = "Lossless · 进度滞后"
    if "displayed_bits" in sample:
        label += f' {sample["displayed_bits"]} bit'
    method = {"title": "歌名核验", "fallback": "备用核验"}.get(sample.get("verification"))
    if method:
        label += " · " + method
    text = escape(f'{sample["position"]:.0f}s {label}')
    if not sample.get("ocr"):
        return f"<div>{text}</div>"
    lines = []
    for line in sample["ocr"]:
        source = escape(line.get("pass", "OCR"))
        lines.append(f'<li>{source} · {line["confidence"]:.0%} · <code>{escape(line["text"])}</code></li>')
    checks = " · ".join(f'{escape(key)} {"✓" if ok else "✗"}'
                        for key, ok in sample.get("checks", {}).items())
    return (f"<details><summary>{text}</summary>{checks}"
            f"<ul>{''.join(lines)}</ul></details>")


def html_report(report):
    rows = []
    for i, row in enumerate(report["tracks"], 1):
        title = escape(row["title"])
        if row["status"] == "exported":
            title = f'<a href="{quote(row["file"])}">{title}</a>'
        observations = "".join(observation_html(s, row["uri"]) for s in row["samples"]) or "无记录"
        shift = row.get("shift_seconds")
        fields = [
                  row["status"], row.get("integrity", "—"), row["mode"], row["attempt"] or "—",
                  f"{shift:+.3f}s" if shift is not None else "—",
                  ", ".join(row["flags"]) or row["reason"] or "—"]
        cells = "".join(f"<td>{escape(str(x))}</td>" for x in fields)
        artist = escape(", ".join(row["artists"]))
        quality = escape(row["quality"])
        rows.append(f"<tr><td>{i}</td><td>{title}</td><td>{artist}</td>"
                    f"<td>{quality}</td><td>{observations}</td>{cells}</tr>")
    s = report["summary"]
    return f"""<!doctype html><html lang="zh"><meta charset="utf-8">
<title>{escape(report["playlist"])} · 录制报告</title>
<style>body{{font:15px system-ui;margin:3vw;color:#163633;background:#f7faf9}}
table{{border-collapse:collapse;width:100%;background:white}}td,th{{text-align:left;padding:10px;border-bottom:1px solid #dde6e4}}
th{{background:#163633;color:white;position:sticky;top:0}}a{{color:#03685a}}p{{line-height:1.65}}summary{{cursor:pointer;white-space:nowrap}}code{{white-space:pre-wrap}}</style>
<h1>{escape(report["playlist"])} · 录制报告</h1>
<p>歌单 {s["entries"]} 项　去重 {s["unique"]} 首　已导出 {s["exported"]} 首　
Lossless 已核验 {s["lossless"]} 首（其中 {s["lossless_fallback"]} 首使用过备用核验）　仅观察到 Lossless {s["qualities"]["lossless_observed"]} 首　
混合 {s["qualities"]["mixed"]} 首　有损 {s["qualities"]["lossy"]} 首　未验证 {s["unverified"]} 首　有音频告警 {s["flagged"]} 首</p>
<p>所有统计按唯一曲目计算。播放品质来自 Spotify 播放栏抽样，不能证明整首无损。
仅观察到表示三次看到 Lossless 且身份相符，但播放栏进度滞后。展开采样证据可看 OCR 原文与置信度。备用核验要求曲目 URI、歌手、进度、总时长与品质徽标通过检查。文件核验包含 SHA-256、曲目 ID、帧数和格式。歌单顺序核验 {s["playlist_order"]}。</p>
<table><thead><tr>{''.join('<th>'+h+'</th>' for h in
['#','曲目','歌手','播放品质','采样证据','导出','文件核验','模式','尝试','起点修正','告警与原因'])}</tr></thead>
<tbody>{''.join(rows)}</tbody></table></html>"""


def generate(folder, plan, results, verify=True):
    entries = plan["entries"]
    unique = {t["spotify_uri"]: t for t in entries}
    rows = [details(folder, t, results.get(uri, {}), verify) for uri, t in unique.items()]
    expected = [results[t["spotify_uri"]]["file"] for t in entries
                if "file" in results.get(t["spotify_uri"], {})]
    playlist = folder/"review.m3u8"
    order = playlist.exists() and playlist.read_text().splitlines() == ["#EXTM3U", *expected]
    counts = Counter(row["quality"] for row in rows)
    summary = dict(entries=len(entries), unique=len(rows), exported=sum(
        row["status"] == "exported" for row in rows), lossless=counts["lossless_verified"],
        lossless_fallback=sum(row["quality"] == "lossless_verified" and any(
            sample.get("verification") == "fallback" for sample in row["samples"]) for row in rows),
        unverified=counts["unverified"], flagged=sum(bool(row["flags"]) for row in rows),
        qualities={k: counts[k] for k in GRADES}, statuses=dict(Counter(r["status"] for r in rows)),
        integrity=dict(Counter(r["integrity"] for r in rows if "integrity" in r)),
        playlist_order="ok" if order else "mismatch")
    report = dict(playlist=plan["playlist"], summary=summary, tracks=rows)
    write_json(folder/"quality-report.json", report)
    tmp = folder/".quality-report.html.tmp"
    tmp.write_text(html_report(report), encoding="utf-8")
    tmp.replace(folder/"quality-report.html")
    return summary


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("folder", type=Path)
    cli.add_argument("--plan", type=Path)
    args = cli.parse_args()
    print(generate(args.folder, read_json(args.plan or args.folder/"plan.json"),
                   read_json(args.folder/"progress.json")))
