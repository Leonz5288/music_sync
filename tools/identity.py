"""Conservative recording identity, keeping issue and performance variants."""
from functools import lru_cache
from pathlib import Path
import re
import unicodedata

from opencc import OpenCC
from music_sync.library import isrc_key, normalise_text

converter = OpenCC("t2s")
ALIASES = {
    "lady antebellum": "Lady A", "温岚": "Landy Wen",
    "周杰伦": "Jay Chou", "陶喆": "David Tao", "李荣浩": "Ronghao Li",
    "方大同": "Khalil Fong", "陈奕迅": "Eason Chan", "林俊杰": "JJ Lin",
    "王力宏": "Leehom Wang", "孙燕姿": "Stefanie Sun", "王菲": "Faye Wong",
    "五月天": "Mayday", "张学友": "Jacky Cheung", "邓紫棋": "G.E.M.",
    "蔡依林": "Jolin Tsai", "林宥嘉": "Yoga Lin", "张惠妹": "A-Mei",
    "ヨルシカ": "Yorushika", "ずっと真夜中でいいのに": "ZUTOMAYO",
    "米津玄师": "Kenshi Yonezu", "宇多田ヒカル": "Hikaru Utada",
    "藤井风": "Fujii Kaze", "竹内まりや": "Mariya Takeuchi", "杏里": "Anri",
    "具岛直子": "Naoko Gushima", "家入レオ": "Leo Ieiri", "みゆな": "Miyuna",
    "きのこ帝国": "Kinoko Teikoku", "シド": "SID", "福原美穂": "Miho Fukuhara",
    "达达乐队": "Da Da Yue Dui", "fine乐团": "Fine乐团",
}


@lru_cache(maxsize=50000)
def key(text):
    text = unicodedata.normalize("NFKC", text or "")
    return normalise_text(converter.convert(text))


def artist(text):
    return key(ALIASES.get(key(text), text))


def identity(title, performer):
    # Only remove featured credits. Remix artist names, years and live venues stay.
    title = re.sub(r"(?i)[（(\[]\s*(?:feat\.?|ft\.?|featuring)\s+[^）)\]]+[）)\]]", "", title or "")
    return artist(performer), key(title)


def local(row):
    path = Path(row["source_path"])
    folder = path.parent.name
    stem = re.sub(r"-----.*$", "", path.stem)
    stem = re.sub(r"^\(?\d{1,3}\)?(?:\s*[-.]\s*|\s+)", "", stem)
    album = row.get("album") or folder
    performer = row.get("artist") or ""
    if not performer:
        if folder == "汪峰" and "+-+" in stem:
            performer, stem = "汪峰", stem.split("+-+", 1)[1]
        elif folder.startswith("舒曼，贝多芬"):
            performer = "Schumann & Beethoven"
        elif " - " in stem:
            performer, stem = stem.split(" - ", 1)
        elif stem.startswith("[") and "]" in stem:
            performer, stem = stem[1:].split("]", 1)
        elif folder.startswith("Michael Jackson -"):
            performer, album = "Michael Jackson", "Thriller"
        elif "巴赫" in folder:
            performer = "J.S. Bach"
        elif " - " in folder:
            performer, album = folder.split(" - ", 1)
        elif "Chopin" in folder:
            performer = "Chopin"
        elif folder.startswith("Leonard Bernstein"):
            performer = folder
    title = row.get("title") or stem.strip()
    return dict(path=str(path), title=title, artist=performer.strip(), album=album,
                album_artist=row.get("album_artist") or performer.strip(),
                inferred=not (row.get("title") and row.get("artist")),
                ms=round(row["duration_seconds"]*1000), genre=row.get("genre"),
                isrc=isrc_key(row.get("isrc")), stamp=row["stamp"])


def online_groups(tracks):
    groups = []
    buckets = {}
    for tid, track in tracks.items():
        code = isrc_key(track.get("isrc"))
        who, title = identity(track["title"], (track["artists"] or [""])[0])
        bucket = buckets.setdefault((code, who, title), [])
        if code and title and who and track.get("spotify_id") and track.get("duration_ms"):
            for group in bucket:
                if all(abs(tracks[k]["duration_ms"]-track["duration_ms"]) <= 2000 for k in group):
                    group.append(tid)
                    break
            else:
                group = [tid]
                groups.append(group)
                bucket.append(group)
        else:
            groups.append([tid])
    return groups


def alternate_ids(state):
    """Explain merged IDs, reused captures and unresolved metadata collisions."""
    from collections import defaultdict
    from itertools import combinations

    tracks = state["tracks"]
    buckets = defaultdict(list)
    for g in state["groups"]:
        tid, *others = g["ids"]
        t = tracks[tid]
        for other in others:
            yield ("已合并", tid, other, "同录音匹配")
        if g["status"] == "capture":
            saved = state["media"][g["source"]]["capture_uri"].split(":")[-1]
            if saved not in g["ids"]:
                yield ("已复用", tid, saved, "跨 ID 历史录音")
        code = isrc_key(t.get("isrc"))
        name = identity(t["title"], (t.get("artists") or [""])[0])
        if code:
            buckets[("同 ISRC", code)].append(tid)
        if all(name):
            buckets[("同歌手曲名", name)].append(tid)
    pairs = defaultdict(list)
    for (reason, _), ids in buckets.items():
        for pair in combinations(ids, 2):
            pairs[pair].append(reason)
    for (left, right), reasons in pairs.items():
        yield ("未合并", left, right, " / ".join(reasons))
