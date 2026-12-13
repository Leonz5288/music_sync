"""Pack unique unresolved online recordings in stable playlist order."""
import re
from music_sync.storage import write_json
from merge_preview import table


def schedule(state, folder, hours=8):
    limit = round(hours*3600000)
    if limit <= 0:
        raise ValueError("Choose a positive duration")
    chunks = []
    used = 0
    for group in state["groups"]:
        if group["status"] != "missing":
            continue
        track = state["tracks"][group["ids"][0]]
        key = track.get("spotify_id") or ""
        ms = track.get("duration_ms") or 0
        if (not re.fullmatch(r"[a-zA-Z0-9]{22}", key) or
                track.get("spotify_uri") != "spotify:track:"+key or not 1000 < ms <= limit):
            group["status"] = "invalid"
            continue
        if not chunks or used+ms > limit:
            chunks.append([])
            used = 0
        chunks[-1].append(track)
        group["chunk"] = len(chunks)
        used += ms
    folder.mkdir()
    totals = []
    for i, entries in enumerate(chunks, 1):
        name = f"{i:02}"
        duration = sum(t["duration_ms"] for t in entries)
        write_json(folder/name/"plan.json", dict(playlist=f"Library · {name}", entries=entries,
                                                 duration_ms=duration, budget_ms=limit))
        h, rem = divmod(duration//1000, 3600)
        totals.append((name, len(entries), f"{h}:{rem//60:02}:{rem%60:02}",
                       entries[0]["title"], entries[-1]["title"], duration))
    table(folder/"schedule.csv", ["批次","首数","原曲时长","第一首","最后一首","毫秒"], totals)
    return dict(chunks=len(totals), queued=sum(r[1] for r in totals),
                hours=sum(r[-1] for r in totals)/3600000)
