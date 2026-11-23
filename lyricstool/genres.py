"""Genres for albums without one. An album is a folder: looked up once, reviewed as one row, and written only into its songs whose genre is empty."""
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
FLAGS = {"from_artist": "The album has no genres on MusicBrainz; these are the artist's", "broad": "QQ Music's genres are broad",
         "untranslated": "A genre from QQ Music with no English name"}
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


def _same_artist(tag, credited):
    lead, c = fold((artist_parts(tag) or [tag])[0]), fold(credited)
    return bool(lead and c) and (lead in c or fuzz.token_set_ratio(lead, c) >= 90)


def _either(name):
    """A Lucene phrase for each spelling, as tagged and in Simplified."""
    return " OR ".join(dict.fromkeys('"' + n.replace("\\", "\\\\").replace('"', '\\"') + '"' for n in (name, T2S.convert(name))))


def _get_lines(url, **headers):
    """Refusals as _get_json takes them, for MusicBrainz's list of genres, which comes whole only as text."""
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=30) as r:
            return r.read().decode("utf-8").splitlines()
    except OSError as e:
        raise Retry() from e


def _credit(credit):
    return "".join(c.get("name", "") + c.get("joinphrase", "") for c in credit or [])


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

    def _search(self, artist, album):
        """By album and artist, then by album alone: a tag such as "蛋堡 Soft Lipa" may not be how MusicBrainz names the artist."""
        for query in (f"releasegroup:({_either(album)}) AND artist:({_either(artist)})", f"releasegroup:({_either(album)})"):
            for g in self._get("release-group", query=query, limit=25).get("release-groups") or []:
                if _same_title(album, g.get("title", "")) and _same_artist(artist, _credit(g.get("artist-credit"))):
                    return g
        return None

    def find(self, artist, album, mbid):
        """By the release the files name when they have one, else by searching; the artist's genres when the album has none."""
        group = None
        if mbid:
            r = self._get(f"release/{mbid}", inc="release-groups+genres+artists")
            group, credit = r.get("release-group"), r.get("artist-credit")
            genres = _most_voted((group or {}).get("genres"))
        if not group:
            group = self._search(artist, album)
            if not group:
                return None
            credit, genres = group.get("artist-credit"), self._genres(group.get("tags"))
        matched = f"{_credit(credit)} - {group.get('title', '')}"
        if genres:
            return Found(genres, self.label, matched)
        if credit:
            genres = _most_voted(self._get(f"artist/{credit[0]['artist']['id']}", inc="genres").get("genres"))
            if genres:
                return Found(genres, self.label, matched, [["from_artist"]])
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

    def find(self, artist, album, mbid):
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
    """Songs without a genre, by folder."""
    out = {}
    for t in store.without_genre():
        out.setdefault(os.path.dirname(t["path"]), []).append(t)
    return out


def describe(tracks):
    """Artist, title and MusicBrainz release of an album, as most of its songs give them."""
    common = lambda key: (Counter(t[key] for t in tracks if t[key]).most_common(1) or [("", 0)])[0][0]
    return common("album_artist") or common("artist"), common("album"), common("mb_album")


def targets(store, again=False, text=""):
    """Albums with songs that have no genre, not yet looked up; with `again`, also those not found or removed before."""
    done = store.albums(["found"] if again else ["found", "notfound", "dismissed"])
    needle = text.lower()
    return {f: ts for f, ts in by_album(store).items() if f not in done and needle in f"{' '.join(describe(ts))} {f}".lower()}


def _ask(sources, artist, album, mbid, ctx):
    """QQ Music only when MusicBrainz has nothing. MusicBrainz is often busy for a minute or two, so a refusing source is waited for
    a few times; still refusing then raises Busy."""
    for attempt in range(PATIENCE + 1):
        try:
            return next((f for f in (s.find(artist, album, mbid) for s in sources) if f), None)
        except Busy:
            if attempt == PATIENCE or ctx.cancelled():
                raise
            ctx.wait(max(s.lim.suspended_until for s in sources) - time.monotonic() + 1, tr("Waiting for sources to recover; asking again in {} s"))


def run_lookup(store, cfg, ctx, again=False, text=""):
    albums = targets(store, again, text)
    if not albums:
        ctx.log(tr("No albums to look up"))
        return {}
    sources = [MusicBrainz(ctx), QQGenres(ctx)]
    known = spellings(store)
    counts = Counter()
    for n, (folder, tracks) in enumerate(albums.items(), 1):
        if ctx.cancelled():
            break
        artist, album, mbid = describe(tracks)
        ctx.progress(n - 1, len(albums), f"{artist} - {album}")
        if not mbid and not (artist and album):
            store.save_album(folder, "notfound")
            counts["notfound"] += 1
            continue
        try:
            found = _ask(sources, artist, album, mbid, ctx)
        except Busy:
            if not ctx.cancelled():
                ctx.log(tr("The sources keep refusing; stopped. Look up again later to carry on"))
            break
        except Exception:  # an answer in a shape not seen before: this album is left out, the others carry on
            log.exception("genre lookup failed: %s", folder)
            counts["error"] += 1
            continue
        if found:
            store.save_album(folder, "found", list(dict.fromkeys(spell(g, known) for g in found.genres)), found.source, found.matched, found.flags)
        else:
            store.save_album(folder, "notfound")
        counts["found" if found else "notfound"] += 1
        ctx.log(tr("{status}: {artist} - {album}", status=tr(STATUS["found" if found else "notfound"]), artist=artist, album=album), "found" if found else "notfound")
    ctx.progress(len(albums), len(albums), "")
    ctx.log(tr("Genre lookup done. Found: {found}, not found: {notfound}, failed: {error}", found=counts["found"], notfound=counts["notfound"], error=counts["error"]))
    return dict(counts)


def run_write(store, cfg, ctx):
    """Only into songs that still have no genre when it comes to writing; one that got one meanwhile is left as it is."""
    chosen = [a for a in store.albums(["found"]).values() if a["selected"]]
    songs = by_album(store)
    folder, backup = "", None
    if cfg["backup_enabled"]:
        folder = os.path.join(os.path.abspath(cfg["backup_root"]), time.strftime("genre_%Y-%m-%d_%H%M%S"))
        backup = audio.Backup(folder)
        ctx.log(tr("Backup folder: {folder}", folder=folder))
    result = {"ok": 0, "failed": [], "stale": [], "folder": folder}
    for n, a in enumerate(chosen, 1):
        if ctx.cancelled():
            break
        ctx.progress(n - 1, len(chosen), os.path.basename(a["folder"]))
        genres, failed = json.loads(a["genres"]), len(result["failed"])
        for t in songs.get(a["folder"], []):
            path = t["path"]
            try:
                if audio.read_info(path)["genre"]:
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
        if len(result["failed"]) == failed:  # otherwise it stays on the list, to write the rest again
            store.set_album([a["folder"]], status="written")
    ctx.progress(len(chosen), len(chosen), "")
    ctx.log(tr("Write done: {ok} written, {failed} failed, {stale} skipped because the file changed", ok=result["ok"], failed=len(result["failed"]), stale=len(result["stale"])))
    for path, why in result["failed"] + result["stale"]:
        ctx.log(tr("  {why}: {path}", why=why, path=path))
    return result
