"""Genres for albums without one. An album is a folder, reviewed as one row and written only into its songs whose genre is empty.
Genres are looked up by artist, once for all of an artist's albums: an artist is far likelier to be known than each album, and asked once, not per album."""
import json
import logging
import os
import re
import time
import urllib.parse
import urllib.request
from collections import Counter
from dataclasses import dataclass, field

from rapidfuzz import fuzz

from . import __version__, audio
from .clean import T2S, fold
from .i18n import tr
from .jobs import scan_one
from .sources import S2T, Busy, Limiter, Retry, _get_json, artist_parts

log = logging.getLogger("lyricstool")
QQ_ALBUMS = 2  # an artist's albums asked about on QQ Music before giving up on the artist
PATIENCE = 3  # rests waited out for one album before the lookup stops
MOST = 3  # genres kept per album, the most voted first; past that MusicBrainz lists what only one or two people thought
UA = f"LyricNest/{__version__} ( https://github.com/machichou/LyricNest )"  # MusicBrainz asks every program to say who it is
UPPER = {"edm", "idm", "ebm", "uk", "us", "dj"}
LOWER = {"and", "of", "n"}  # inside a name, as in Drum and Bass
# QQ Music's genres come in Chinese or English; in Chinese, these are the ones it uses, with the English the rest of a library has.
QQ_GENRES = {"流行": "Pop", "摇滚": "Rock", "民谣": "Folk", "电子": "Electronic", "爵士": "Jazz", "古典": "Classical", "嘻哈": "Hip Hop", "说唱": "Hip Hop",
             "轻音乐": "Easy Listening", "新世纪": "New Age", "乡村": "Country", "蓝调": "Blues", "金属": "Metal", "朋克": "Punk", "雷鬼": "Reggae",
             "拉丁": "Latin", "世界音乐": "World", "原声": "Soundtrack", "影视原声": "Soundtrack", "舞曲": "Dance", "另类": "Alternative", "独立": "Indie",
             "后摇": "Post-Rock", "实验": "Experimental", "灵魂乐": "Soul", "儿童": "Children's Music", "动漫": "Anime"}
FLAGS = {"broad": "QQ Music's genres are broad", "untranslated": "A genre from QQ Music with no English name", "replaces": "Replaces the genres already there"}
STATUS = {"found": "Found", "notfound": "No genre found"}
EDITION = re.compile(r"\s*[(\[（【][^)\]）】]*[)\]）】]")


@dataclass
class Found:
    genres: list
    source: str
    matched: str
    flags: list = field(default_factory=list)


def _same_title(tag, other):
    """Whole titles, after anything in brackets, as (Deluxe Edition) or （黑胶版）: "Summer" is not "Summer Hits 2010"."""
    a, b = fold(EDITION.sub("", tag) or tag), fold(EDITION.sub("", other) or other)
    return bool(a and b) and fuzz.ratio(a, b) >= 90


def lead(artist):
    """The first artist of a tag such as "A feat. B" or "A; B"."""
    return (artist_parts(artist) or [artist])[0]


def _same_artist(tag, credited):
    """Loose, for an album whose title already matched."""
    a, c = fold(lead(tag)), fold(credited)
    return bool(a and c) and (a in c or fuzz.token_set_ratio(a, c) >= 90)


def _is_artist(tag, names):
    """Every word of the tag is in the artist's names: "蛋堡 Soft Lipa" is 蛋堡, also called Soft Lipa, while TV Girl is not Girl."""
    words = set(fold(lead(tag)).split())
    return bool(words) and words <= {w for n in names for w in fold(n).split()}


def _get_lines(url, **headers):
    """Refusals as _get_json takes them, for MusicBrainz's list of genres, which comes whole only as text."""
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=30) as r:
            return r.read().decode("utf-8").splitlines()
    except OSError as e:
        raise Retry() from e


def _most_voted(genres):
    return [g["name"] for g in sorted(genres or [], key=lambda g: -g.get("count", 0)) if g.get("count", 0) > 0][:MOST]


class MusicBrainz:
    label = "MusicBrainz"

    def __init__(self, ctx):
        # At most one request a second, as MusicBrainz asks. Even so it turns away up to a third of them when busy, asking for another
        # try a second later (measured 2026-11-23), so a refusal gets short retries on the spot, not a rest.
        self.lim = Limiter("MusicBrainz", 1.1, [1, 2, 2, 3, 5, 5], ctx)
        self.genre_names = None

    def _get(self, path, **params):
        url = f"https://musicbrainz.org/ws/2/{path}?" + urllib.parse.urlencode({**params, "fmt": "json"})
        return self.lim.call(lambda: _get_json(url, **{"User-Agent": UA})) or {}

    def _genres(self, tags):
        """Search results carry tags, not genres: the tags MusicBrainz counts as genres, which leaves out the likes of "seen live"."""
        if self.genre_names is None:
            self.genre_names = set(self.lim.call(lambda: _get_lines("https://musicbrainz.org/ws/2/genre/all?fmt=txt", **{"User-Agent": UA})))
        return _most_voted([t for t in tags or [] if t.get("name") in self.genre_names])

    def find(self, artist):
        """Searched by words, not as a phrase: no name or alias need be the tag as a whole. Words only, so nothing in them reads as search syntax."""
        words = " ".join(dict.fromkeys(fold(lead(artist)).split() + re.sub(r"[^\w\s]", " ", lead(artist)).split()))
        for a in self._get("artist", query=f"artist:({words})", limit=10).get("artists") or []:
            if _is_artist(artist, [a.get("name", ""), a.get("sort-name", "")] + [x.get("name", "") for x in a.get("aliases") or []]):
                genres = self._genres(a.get("tags"))
                return Found(genres, self.label, a.get("name", "")) if genres else None
        return None


class QQGenres:
    label = "QQ 音樂"

    def __init__(self, ctx):
        self.lim = Limiter("QQ 音樂", 2.0, [15], ctx)

    def _get(self, url):
        return self.lim.call(lambda: _get_json(url, Referer="https://y.qq.com/")) or {}

    def _search(self, artist, album):
        """By artist and album, then by album alone, as MusicBrainz is searched."""
        for key in dict.fromkeys(T2S.convert(k) for k in (f"{artist} {album}", album)):
            found = self._get("https://c.y.qq.com/splcloud/fcgi-bin/smartbox_new.fcg?" + urllib.parse.urlencode({"key": key, "format": "json"}))
            yield from ((found.get("data") or {}).get("album") or {}).get("itemlist") or []

    def find(self, artist, album):
        """QQ Music has genres for albums only."""
        for a in self._search(artist, album):
            if not (_same_title(album, a.get("name") or "") and _same_artist(artist, a.get("singer") or "")):
                continue
            d = self._get("https://c.y.qq.com/v8/fcg-bin/fcg_v8_album_info_cp.fcg?" + urllib.parse.urlencode({"albummid": a["mid"], "format": "json"})).get("data") or {}
            genres = [re.sub(r"[^\x00-\x7f]+", "", g).strip() or QQ_GENRES.get(g.strip(), g.strip()) for g in (d.get("genre") or "").split("/") if g.strip()]  # "Pop 流行": the English
            if not genres:
                return None
            flags = [["broad"]] + ([["untranslated"]] if not all(g.isascii() for g in genres) else [])
            return Found([S2T.convert(g) for g in genres], self.label, S2T.convert(f"{d.get('singername') or a.get('singer')} - {d.get('name') or a.get('name')}"), flags)
        return None


def spellings(store):
    """How the library already spells each genre, the most used way first: 'hip hop' from MusicBrainz is written as the library writes it."""
    seen = Counter(g for value in store.genres_in_library() for g in value.split("; "))
    out = {}
    for g, _ in seen.most_common():
        out.setdefault(fold(g), g)
    return out


def spell(name, known):
    """MusicBrainz writes genres in lower case; a library mostly has them capitalised. Words already capitalised, as QQ Music sends them, stay so."""
    word = lambda m: m[0].upper() if m[0] in UPPER else m[0] if m[0] in LOWER and m.start() else m[0][0].upper() + m[0][1:]
    return known.get(fold(name)) or re.sub(r"\b[a-z][a-z']*", word, name)


def by_album(store):
    """Songs that can take a genre, by folder."""
    out = {}
    for t in store.genre_songs():
        out.setdefault(os.path.dirname(t["path"]), []).append(t)
    return out


def _missing(tracks):
    return [t for t in tracks if not t["genre"]]


def to_write(album, tracks):
    """The songs a write goes into: for an album whose songs all had genres when looked up, those not already given these;
    for the rest, only those without a genre, so a genre already there stays."""
    if ["replaces"] in json.loads(album["flags"]):
        return [t for t in tracks if t["genre"] != "; ".join(json.loads(album["genres"]))]
    return _missing(tracks)


def describe(tracks):
    """Artist and title of an album, as most of its songs give them."""
    common = lambda key: (Counter(t[key] for t in tracks if t[key]).most_common(1) or [("", 0)])[0][0]
    return common("album_artist") or common("artist"), common("album")


def targets(store, again=False, text="", tagged=False):
    """Albums with songs that have no genre, not yet looked up; with `again`, also those not found or removed before;
    with `tagged`, also albums whose songs all have one, except those given theirs here."""
    done = store.albums(["found"] if again else ["found", "notfound", "dismissed"])
    written = store.albums(["written"]) if tagged else {}
    needle = text.lower()
    return {f: ts for f, ts in by_album(store).items()
            if (_missing(ts) or tagged and f not in written) and f not in done and needle in f"{' '.join(describe(ts))} {f}".lower()}


def _ask(mb, qq, artist, albums, ctx):
    """The artist on MusicBrainz, which splits genres finer; else the first of the artist's albums QQ Music has a genre for.
    A source that keeps refusing is waited for a few times; still refusing then raises Busy."""
    for attempt in range(PATIENCE + 1):
        try:
            return mb.find(artist) or next((f for f in (qq.find(artist, a) for a in albums[:QQ_ALBUMS]) if f), None)
        except Busy:
            if attempt == PATIENCE or ctx.cancelled():
                raise
            ctx.wait(max(s.lim.suspended_until for s in (mb, qq)) - time.monotonic() + 1, tr("Waiting for sources to recover; asking again in {} s"))


def run_lookup(store, cfg, ctx, again=False, text="", tagged=False):
    albums = targets(store, again, text, tagged)
    if not albums:
        ctx.log(tr("No albums to look up"))
        return {}
    artists = {}
    for folder, tracks in albums.items():
        artist, album = describe(tracks)
        artists.setdefault(fold(lead(artist)), []).append((folder, artist, album))
    mb, qq = MusicBrainz(ctx), QQGenres(ctx)
    known = spellings(store)
    counts = Counter()
    for n, group in enumerate(artists.values(), 1):
        if ctx.cancelled():
            break
        artist = group[0][1]
        ctx.progress(n - 1, len(artists), artist)
        if not artist:
            for folder, _, _ in group:
                store.save_album(folder, "notfound")
            counts["notfound"] += len(group)
            continue
        try:
            found = _ask(mb, qq, artist, [album for _, _, album in group if album], ctx)
        except Busy:
            if not ctx.cancelled():
                ctx.log(tr("The sources keep refusing; stopped. Look up again later to carry on"))
            break
        except Exception:  # an answer in a shape not seen before: this artist is left out, the others carry on
            log.exception("genre lookup failed: %s", artist)
            counts["error"] += len(group)
            continue
        status = "found" if found else "notfound"
        for folder, _, _ in group:
            if found:
                replaces = not _missing(albums[folder])
                store.save_album(folder, status, list(dict.fromkeys(spell(g, known) for g in found.genres)), found.source, found.matched, found.flags + [["replaces"]] * replaces)
                if replaces:  # left unticked: the genres already there may well be better than the artist's
                    store.set_album([folder], selected=0)
            else:
                store.save_album(folder, status)
        counts[status] += len(group)
        ctx.log(tr("{status}: {artist} ({n} albums)", status=tr(STATUS[status]), artist=artist, n=len(group)), status)
        ctx.emit("albums", None)
    ctx.progress(len(artists), len(artists), "")
    ctx.log(tr("Genre lookup done. Found: {found}, not found: {notfound}, failed: {error}", found=counts["found"], notfound=counts["notfound"], error=counts["error"]))
    return dict(counts)


def run_write(store, cfg, ctx):
    """Into the songs `to_write` gives. Unless the album's genres are being replaced, a song that got a genre meanwhile is left as it is."""
    chosen = [a for a in store.albums(["found"]).values() if a["selected"]]
    songs = by_album(store)
    folder, backup = "", None
    if cfg["backup_enabled"]:
        folder = os.path.join(os.path.abspath(cfg["backup_root"]), time.strftime("genre_%Y-%m-%d_%H%M%S"))
        backup = audio.Backup(folder)
        ctx.log(tr("Backup folder: {folder}", folder=folder))
    else:
        ctx.log(tr("Backups are off; this write cannot be undone"))
    result = {"ok": 0, "failed": [], "stale": [], "folder": folder}
    for n, a in enumerate(chosen, 1):
        if ctx.cancelled():
            ctx.log(tr("Stopped. Every song written passed verification; the rest stay on the list"))
            break
        ctx.progress(n - 1, len(chosen), os.path.basename(a["folder"]))
        genres, failed, ok = json.loads(a["genres"]), len(result["failed"]), result["ok"]
        tracks, replace = to_write(a, songs.get(a["folder"], [])), ["replaces"] in json.loads(a["flags"])
        for t in tracks:
            path = t["path"]
            try:
                if not replace and audio.read_info(path)["genre"]:
                    result["stale"].append((path, tr("Already has a genre")))
                    continue
                audio.write_genres(path, genres, backup)
            except Exception as e:  # one bad file must not stop the batch; the original is untouched
                log.exception("genre write failed: %s", path)
                result["failed"].append((path, str(e)))
                continue
            result["ok"] += 1
            scan_one(store, path, os.path.splitext(path)[1].lower(), os.stat(path))
        store.commit()
        artist, album = describe(tracks)
        ctx.log(tr("Written {n}/{total}: {artist} - {album}", n=result["ok"] - ok, total=len(tracks), artist=artist, album=album or os.path.basename(a["folder"])),
                "found" if result["ok"] - ok == len(tracks) else "notfound")
        if len(result["failed"]) == failed:  # otherwise it stays on the list, to write the rest again
            store.set_album([a["folder"]], status="written")
    ctx.progress(len(chosen), len(chosen), "")
    ctx.log(tr("Write done: {ok} written, {failed} failed, {stale} skipped because the file changed", ok=result["ok"], failed=len(result["failed"]), stale=len(result["stale"])))
    for path, why in result["failed"] + result["stale"]:
        ctx.log(tr("  {why}: {path}", why=why, path=path))
    return result
