"""Choose playlist sources without removing originals or equating bit depth with fidelity."""
from itertools import combinations
from pathlib import Path

import soundfile as sf
from music_sync.audit import screen, verify

from identity import isrc_key
from merge_preview import table
from music_sync.storage import read_json, write_json


def prefer(state, root, scores, output):
    evidence = read_json(root/"screen.json", {})
    device = {r["source_path"]: r for r in read_json(root/"device.json")["tracks"]}
    correlations = {tuple(sorted(r["paths"])): min(r["scores"]) for r in scores if r.get("scores")}
    media = state["media"]
    for g in state["groups"]:
        paths = g["candidates"] + g["captures"]
        for p in paths:
            if not p.lower().endswith(".flac"):
                continue
            stamp = media[p]["stamp"]
            prior = evidence.get(p, {})
            if not prior.get("error") and prior.get("stamp") == stamp and (len(paths) == 1 or prior.get("integrity")):
                continue
            try:
                st = Path(p).stat()
                if [st.st_size, st.st_mtime_ns] != stamp:
                    raise ValueError("Changed since inventory")
                with sf.SoundFile(p) as f:
                    row = dict(screen(f), stamp=stamp)
                    if len(paths) > 1:
                        row.update(verify(f, device.get(p, {"bit_depth": 24})))
                    evidence[p] = row
            except (OSError, RuntimeError, ValueError) as exc:
                evidence[p] = dict(error=str(exc), stamp=stamp)
    write_json(root/"screen.json", evidence)
    decisions = []
    for g in state["groups"]:
        t = state["tracks"][g["ids"][0]]
        code = isrc_key(t.get("isrc"))
        before = g["source"]
        candidates = g["valid"]
        paths = g["candidates"] + g["captures"]
        if not paths:
            continue
        checks = {p: evidence[p] for p in paths if p in evidence and
                  evidence[p].get("stamp") == media[p]["stamp"]}

        def clean(p):
            r = checks.get(p, {})
            return (r.get("integrity") in ("verified", "decoded-no-reference")
                    and r.get("verdict") == "no-flag" and not r.get("error"))

        def rank(p):
            d = device[p]
            return (d["bit_depth"], bool(code and media[p]["isrc"] == code),
                    -abs(media[p]["ms"] - t["duration_ms"]))

        flacs = [p for p in candidates if device[p]["codec"] == "flac" and clean(p)]
        pairs = list(combinations(candidates, 2))
        similar = pairs and all(correlations.get(tuple(sorted(pair)), 0) >= .88 for pair in pairs)
        reason = g["status"]
        # DSD and alternate masters need separate review.
        if flacs and similar and all(device[p]["codec"] in ("flac", "mp3", "mp4a.40.2")
                                     for p in candidates):
            best = max(flacs, key=rank)
            if len(flacs) == 1 or rank(best) > sorted(map(rank, flacs))[-2]:
                g.update(source=best, status="preferred")
                reason = "指纹相近，优先通过解码和频谱检查的 FLAC，再比较位深、ISRC、时长"
        if g["source"] in device and g["captures"]:
            reason = "已有本地无损，录音输出规格不能证明音源更优"
            if device[g["source"]]["codec"] in ("mp3", "mp4a.40.2"):
                reason = "保留原匹配，缺少可靠的无损替代"
                for cap in g["captures"]:
                    if (media[cap]["quality"] == "lossless_verified" and not media[cap]["flags"]
                            and clean(cap) and correlations.get(tuple(sorted((cap,g["source"]))), 0) >= .88):
                        g.update(source=cap, status="capture")
                        reason = "同录音，已验证无损播放的录音优先于本地有损"
                        break
        for p in paths:
            r = checks.get(p, {})
            d = device.get(p)
            fmt = (f'{d["codec"]} {d["bit_depth"]}bit {d["sample_rate"]}Hz' if d
                   else "录音 " + media[p]["quality"])
            decisions.append([t["title"], ", ".join(t["artists"]), g["ids"][0],
                              "选用" if p == g["source"] else "备选", fmt, reason,
                              r.get("integrity", ""), r.get("verdict", ""),
                              ", ".join(r.get("flags", []) + media[p].get("flags", [])),
                              r.get("error", ""), p, before])
    table(output/"source-selection.csv", ["歌曲","艺人","ID","结果","规格","选择依据",
          "完整解码","频谱","提示","检查错误","文件","原选择"], decisions)
    by_id = {k:g for g in state["groups"] for k in g["ids"]}
    rows = []
    for playlist in state["playlists"]:
        groups = [by_id[k] for k in playlist["ids"]]
        count = sum(g["source"] in device for g in groups)
        rows.append([playlist["name"], len(groups), count,
                     f"{count / len(groups):.1%}" if groups else "",
                     sum(g["status"] == "capture" for g in groups),
                     sum(g["status"] == "review" for g in groups),
                     sum(g["status"] == "missing" for g in groups)])
    table(output/"overlap.csv", ["歌单","条目","黑砖","覆盖率","本地录音","待确认","待录"], rows)
