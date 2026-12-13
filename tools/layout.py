"""Build a non-destructive local library view and relative M3U8 playlists."""
from collections import Counter, defaultdict
from hashlib import sha256
from pathlib import Path
import re
import unicodedata

from identity import artist, key
from merge_preview import table
from music_sync.library import safe_component

GENRES = {
    "Soundtrack": "soundtrack|ost|anime|原声",
    "Rock": "rock|metal|punk|alternative|金属|朋克|摇滚",
    "Electronic": "electronic|edm|dance|techno|house|电音|dj",
    "Hip-Hop": "rap|hip hop|嘻哈",
    "R&B": "r b|soul",
    "Jazz": "jazz|爵士",
    "Classical": "classical|古典",
    "Country": "country|乡村",
    "Folk": "folk|民谣",
    "Pop": "pop|流行",
}
DEFAULTS = {
    "Pop": "Jay Chou|Taylor Swift|Britney Spears|Ed Sheeran|Carly Rae Jepsen|Adele|Aimer|YOASOBI|Ronghao Li|Mariya Takeuchi|Anri|Kenshi Yonezu|Fujii Kaze|Christina Aguilera|JJ Lin|Michael Jackson|Allie X|Naoko Gushima|Katy Perry|Maroon 5|Westlife|Lefty Hand Cream|Leo Ieiri|Ella Henderson|yama",
    "Rock": "Glass Animals|Green Day|Low Roar|Bon Jovi|Jon Bon Jovi|Led Zeppelin|Linkin Park|Muse|Da Da Yue Dui|ONE OK ROCK|Beyond|ZUTOMAYO|Yorushika|Fine乐团|Coldplay|Oasis|John Mayer|Imagine Dragons|Kinoko Teikoku|新裤子乐队|汪峰",
    "Country": "Kacey Musgraves",
    "Electronic": "Anyma|Amelie Lens|Gorgon City|Max Styler|Adam Beyer|KID FRANCESCOLI",
    "Hip-Hop": "Migos|2Pac",
    "R&B": "David Tao|Khalil Fong|Honne|Bruno Mars|Haruy|MALIYA|Ariana Grande|haruno",
}
BY_ARTIST = {artist(a):g for g, names in DEFAULTS.items() for a in names.split("|")}


def genre(m):
    if "/JOJO/" in m["path"]:
        return "Soundtrack"
    if "/DSD music/" in m["path"] and re.search(
            "巴赫|萧邦|贝多芬|李斯特|柴可夫|舒伯特|Chopin|Bernstein|Rubinstein", m["path"]):
        return "Classical"
    for name, tokens in GENRES.items():
        if re.search(tokens, key(m.get("genre"))):
            return name
    return None


def component(text):
    # Limit both UTF-8 bytes and decomposed bytes for removable volumes.
    value = safe_component(text)
    while len(unicodedata.normalize("NFD", value).encode()) > 190:
        value = value[:-1]
    return value.rstrip(". ") or "Unknown"


def layout(state, folder):
    media = state["media"]
    selected = {p for p,m in media.items() if "sha256" not in m}
    selected.update(g["source"] for g in state["groups"] if g["source"])
    names = defaultdict(Counter)
    album_genre = defaultdict(Counter)
    votes = defaultdict(Counter)
    for path in sorted(selected):
        m = media[path]
        label = m["album_artist"] or m["artist"] or "Unknown Artist"
        who = artist(label)
        names[who][label] += 1
        tag = genre(m)
        if tag:
            album_genre[who, key(m["album"])][tag] += 1
            votes[who][tag] += 1
    used, paths, listing = set(), {}, []
    for path in sorted(selected):
        m = media[path]
        who = artist(m["album_artist"] or m["artist"] or "Unknown Artist")
        label = names[who].most_common(1)[0][0]
        choices = album_genre[who, key(m["album"])]
        category = choices.most_common(1)[0][0] if choices else BY_ARTIST.get(who)
        if not category and votes[who]:
            category = votes[who].most_common(1)[0][0]
        if not category:
            category = "Unclassified"
        prefix = Path("Music")/category/component(label)/component(m["album"])
        stem = component(m["title"])
        ext = Path(path).suffix.lower()
        rel = prefix/(stem+ext)
        if str(rel).casefold() in used:
            rel = prefix/(stem+" ["+sha256(path.encode()).hexdigest()[:12]+"]"+ext)
        if str(rel).casefold() in used:
            raise ValueError(f"Duplicate library path {rel}")
        used.add(str(rel).casefold())
        paths[path] = str(rel)
        listing.append((category, label, m["album"], m["title"], str(rel), path, m["stamp"][0]))
    table(folder/"library.csv", ["流派","专辑艺人","专辑","曲名","相对路径","原文件","字节"], listing)
    return paths, Counter(row[0] for row in listing)


def build(state, folder, paths):
    target = folder/"Library"
    target.mkdir()
    for path, rel in paths.items():
        dest = target/rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.symlink_to(Path(path).resolve())
    lists = target/"Playlists"
    lists.mkdir()
    lookup = {k:g for g in state["groups"] for k in g["ids"]}
    rows, used = [], set()
    for playlist in state["playlists"]:
        name = component(playlist["name"] or playlist["id"])
        if name.casefold() in used:
            name += " "+component(playlist["id"])
        used.add(name.casefold())
        lines = ["#EXTM3U"]
        for pos, tid in enumerate(playlist["ids"], 1):
            g = lookup[tid]
            ref = "../"+paths[g["source"]] if g["source"] else ""
            if ref:
                lines.append(ref)
            rows.append([name, pos, tid, state["tracks"][tid]["title"], ref, g["status"], g.get("chunk")])
        (lists/(name+".m3u8")).write_text("\n".join(lines)+"\n", encoding="utf-8")
    table(folder/"entries.csv", ["歌单","顺序","ID","曲名","相对引用","匹配","录制批次"], rows)
    return sum(bool(r[4]) for r in rows)
