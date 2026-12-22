"""Run with: python -m unittest discover tests. Uses ffmpeg to make real audio in a temp folder; never touches the music library."""
import ast
import base64
import csv
import hashlib
import json
import os
import re
import shutil
import sqlite3
import string
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.parse
import wave
import xml.etree.ElementTree as ET
from unittest import mock

from mutagen.flac import FLAC
from mutagen.id3 import ID3, TALB, TCON

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from lyricstool import audio, genres, i18n, jobs
from lyricstool.clean import clean_lrc, clean_plain, is_credit, strip_credits, two_digit_stamps
from lyricstool.sources import Busy, Genius, Hit, Lane, Limiter, NetEase, Paused, OnlineLrclib, PetitLyrics, QQMusic, Retry, build_sources, Sidecar, make_query, matches, names_for, usable
from lyricstool.store import Store, data_dir, default_config, text_hash

i18n.use("zh-TW")  # the texts expected below are the Chinese ones


class Fake:
    """A source that gives a fixed answer and remembers what it was asked."""
    label = "假來源"

    def __init__(self, reply):
        self.reply = reply

    def find(self, q):
        self.q = q
        return self.reply


LRC ="\n".join(f"[00:{i:02d}.50]第 {i} 行" for i in range(10, 25))
CREDITS = """作曲 : 陳綺貞|作词 : 青葉市子|编曲 : 青葉市子|制作和编曲 : 方大同|所有乐器和编程 : Soulboy|数字编辑 : Jeff Li|混音 : Eric Lau|母带处理 : Randy Merrill@Sterling Sound
制作人 : 青葉市子/zAK|音頻編輯Audio Edited by：李卓@TC Faders|Recording Engineering：馬昀迪|Drum Recording Engineering：郭子敬|Recording Studio：南京指音錄音棚
Mixing Engineering：Eric|Mastering Engineering：時俊峰|編曲 Arrangement : 鍾成虎 Tiger|贝斯 : Fred Sablan|吉他 : Chino Moreno/Stephen Carpenter|键盘 : Frank Delgado
母带工程师 : Howie Weinberg/Will Borza|鼓 : Abe Cunningham|录音工程师 : Nathan Yarborough|混音师 : Rich Costey|絃樂編寫Strings Arranged by：張晁毓
樂器錄音Instruments Recorded by：李楊/宋禹@55T.E.C Studio|錄音師（樂器）Recording Engineer (Instruments) : 蔡周翰|錄音室（人聲）Recording Studio (Vocal) : 亞爸的山
母帶後期工作室 Mastering Studio : 有禾錄音室|詞：陳綺貞|曲：陳綺貞|製作人 Producer：鍾成虎 Tiger|木吉他 Acoustic guitar：陳綺貞 Cheer|鼓手 Dummer：陳柏州 Mr. Q
和聲＋和聲編寫 All chorus：陳綺貞 Cheer|Producer Assistant 製作助理：周谷淳 Gibson|Mix Assistant 混音助理：柯宗佑|手風琴：張瀚中|小提琴：王心為|專輯製作人：陳建騏
母帶後期錄音室：鈺德科技|監製：方大同|Feat：黃韻玲|唸白 : Anchi|唱片公司 : 賦音乐|监制 : Khalil Fong|Piano: Febian Reza Pane|Recorded At: Soundtrack Studios
Mixed At: Audio City|Mastered At: Onkio Haus|Photography By: Shoji Uchida|Manufactured By: Toshiba EMI Ltd|Liner Notes: Lisa Ono/Oscar Castro-Neves|Trumpet: Luis Valle
Co-producer/Acoustic Guitar/Backing Vocals/Basic Arrangement Arranged By: Toninho Horta|Phonographic Copyright ℗: Toshiba EMI Ltd|【版權所有，未經許可請勿使用】|©️版權所有，未經許可請勿使用
經紀人：杜文清|藝人經紀管理：杜文清|藝人經紀協力：侯瑩|媒體宣傳：牛佳鈺|電影音樂推廣：奔跑怪物|鈴鼓：林暐哲|打擊樂 : 鄭紫莉|長號 : 張碩（特邀樂手）|童聲 : 何沈希顏/陳嫿苮/潘翰林
EP 文案：北海|OP/SP：瓦茲妙贊|歌手:溫室雜草|專輯:《Intro_鞋》|鼓Drums：孫仲熙 Jhong Si Sun|Publisher : Sam Duann|Vibraphone: Laura Allen|Special Thanks: 張洪泰 / JNKYRD / RM
陳綺貞: Acoustic Guitar|李欣芸: Piano|Sato Knudsen: Cello|施佑霖: Nylon Guitar|林心怡: Bass|童志偉: Drums""".replace("\n", "|").split("|")
# Every one of these is a sung line found in the real library.
SUNG = """讓你不斷拍案著說：「喔幹！」|押韻不斷 讓你不斷拍案著說：「喔幹！」|但他拍手 求我：拜托再继续！|她說: "去你媽的花海"|我說: "妳這麼說好帥"|Te disse: aloha, haole na|Dizer: aloha
Bem me avisaram: Não facilite|Each one she passes goes: Ah!|Maybe every 2:30, I go to rest|說個笑話：「世界和平。」|happy happy 谁想要sad:))|Spread love and cc: the whole society
And the wise man say: "I don't want to hear your voice"|The message spirals: Don't get saggy, don't get grey|Los Angeles, 3:33, nothing on the stereo|Four words: forwards, can't we rewind?|她會說：「謝謝你愛我」
Me dices: "ciеlo, cada momento|Lessons learned:  no one's concern|提示: 月光下 答案: 我和你|Thursday, 12:30|And then she asks me, Do I look all right?  然後她問我：我看起來還好嗎？|I could swear I heard someone say: "Please"
"The important thing is: we're awake now.|Dating Courtesy: A girl is right to assume her date|That I'm loving Halo 3: ODST and these Newports that I smoke|裝在透明噴砂的玻璃罐 細看 這牌子寫著：「Soft Lipa」|對 這感覺就是:「Soft Lipa」
la mia voce che ti dice:|Ты, зажмурившись, кричал:|А я скажу в ответ: ты не напугал|My father said: "don't be so scared"|They got one thing in common: they always come back
這之間居然還有餘裕思考：|不會有人在意我 不會有人說：|早上醒來敲敲籠子說: "哈囉"|輕輕的喊我 (ay): "起床啦，別睡啦！"|Wake up at 6:30|學費 絕對 沒有白費：
然後跟我說：“ 我們再一起看著生活繼續滾動吧。”|他們早在 幾年前就有過類似焦躁：|Hoping that we hold it dear:|The trees, the bushes, the animals, the flowers, the grasses... they all cried with fear: "The Rainbow Goblins""".replace("\n", "|").split("|")


class Languages(unittest.TestCase):
    @staticmethod
    def code():
        """(file name, tree, string literals) of each module, leaving out regexes and docstrings; clean.py matches words inside lyrics."""
        root = os.path.join(os.path.dirname(__file__), "..", "lyricstool")
        for name in os.listdir(root):
            if not name.endswith(".py") or name in ("clean.py", "i18n.py"):
                continue
            with open(os.path.join(root, name), encoding="utf-8") as fh:
                tree = ast.parse(fh.read())
            skip = set()
            for node in ast.walk(tree):
                regex = isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and getattr(node.func.value, "id", "") == "re"
                docstring = isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant)
                if regex or docstring:
                    skip |= {id(n) for n in ast.walk(node)}
            yield name, tree, [n for n in ast.walk(tree) if isinstance(n, ast.Constant) and isinstance(n.value, str) and id(n) not in skip]

    def test_the_code_is_written_in_english(self):
        """Chinese is left only in values kept in the database and in the names of examples; an f-string with Chinese in it fails here too."""
        cjk = re.compile("[　-〿぀-ヿ㐀-鿿＀-￯]")
        typed = {"＝"}  # what people type into the alias box: read and never shown
        left = [f"{name}:{n.lineno} {n.value!r}" for name, _, consts in self.code() for n in consts
                if cjk.search(n.value) and n.value not in i18n.STORED and n.value not in i18n.ZH and n.value not in typed]
        self.assertEqual(left, [])

    def test_every_text_shown_has_a_chinese_one(self):
        """Texts handed to tr() as written, and the tables whose entries go through tr() when shown."""
        from lyricstool import app
        missing = [f"{name}:{n.lineno} {n.args[0].value!r}" for name, tree, _ in self.code() for n in ast.walk(tree)
                   if isinstance(n, ast.Call) and getattr(n.func, "id", "") == "tr" and isinstance(n.args[0], ast.Constant) and n.args[0].value not in i18n.ZH]
        tables = [*jobs.KIND_NAMES.values(), *jobs.FLAGS.values(), *jobs.LABELS.values(), *app.WHY.values(), *(name for name, _ in app.CARDS.values()),
                  *(name for name, _, _ in app.CARD_COLUMNS), *genres.FLAGS.values(), *genres.STATUS.values(), app.ALBUM_HINT]
        self.assertEqual(missing + [t for t in tables if t not in i18n.ZH], [])

    def test_chinese_fills_in_the_same_values(self):
        names = lambda s: sorted(f for _, f, _, _ in string.Formatter().parse(s) if f is not None)
        self.assertEqual([k for k, v in i18n.ZH.items() if names(k) != names(v)], [])

    def test_english(self):
        i18n.use("en")
        self.addCleanup(i18n.use, "zh-TW")
        self.assertEqual(jobs.summary({"found": 2, "busy": 1}), "Found: 2, To ask again: 1")
        self.assertEqual(i18n.stored_text("網易雲（已轉繁體）"), "NetEase (converted to Traditional)")
        self.assertEqual(i18n.stored_text("網易雲、酷狗；純音樂：LRCLIB（線上）"), "NetEase, Kugou; instrumental: LRCLIB (online)")
        self.assertEqual(jobs.flag_text(["length_diff", 2.8]), "Length differs by 2.8 s")
        self.assertTrue(jobs.alias_prompt(["陳綺貞"], {})[0].startswith("Please"))

    def test_flags_stored_as_chinese_words_become_codes(self):
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d)
        store = Store(os.path.join(d, "s.sqlite"))
        self.addCleanup(store.db.close)
        old = ["長度差 2.0 秒", "僅 17 行", "部分文字被遮蔽（*）", "會取代純文字歌詞"]
        store.put_item("a.flac", "new", "網易雲", "", [], old, 20, "", 0, "")
        store.put_item("b.flac", "new", "網易雲", "", [], [["few_lines", 4]], 4, "", 0, "")
        jobs.upgrade_flags(store)
        flags = {r["path"]: json.loads(r["flags"]) for r in store.db.execute("select path,flags from items")}
        self.assertEqual(flags, {"a.flac": [["length_diff", 2.0], ["few_lines", 17], ["masked"], ["replaces_plain"]], "b.flac": [["few_lines", 4]]})
        self.assertEqual([jobs.flag_text(f) for f in flags["a.flac"]], old, "worded as before")
        store.put_item("c.flac", "new", "網易雲", "", [], ["沒聽過的標記"], 20, "", 0, "")
        with self.assertRaises(ValueError):
            jobs.upgrade_flags(store)

    def test_a_language_from_an_edited_settings_file(self):
        self.addCleanup(i18n.use, "zh-TW")
        i18n.use("klingon")
        self.assertIn(i18n.LANG, i18n.LANGUAGES)


class Credits(unittest.TestCase):
    def test_real_credit_lines_are_caught(self):
        self.assertEqual([c for c in CREDITS if not is_credit(c)], [])

    def test_real_sung_lines_survive(self):
        self.assertEqual([s for s in SUNG if is_credit(s)], [])

    def test_strip_credits_changes_nothing_else(self):
        raw = "[ti:x]\n[00:01.00]作曲 : A\n[00:02.00]  hello \n\n[00:03.00]Piano: B\n[00:04.00]"
        out, gone = strip_credits(raw)
        self.assertEqual(out, "[ti:x]\n[00:02.00]  hello \n\n[00:04.00]")
        self.assertEqual(gone, ["作曲 : A", "Piano: B"])


class Clean(unittest.TestCase):
    def test_switched_off_keeps_credits_but_never_counts_them(self):
        raw = "[00:00.50]距離 - 陳綺貞\n[00:01.00]作曲 : 某人\n[00:02.00]前奏\n[00:03.00]壞�字\n[00:10.00]第一句\n[00:20.00]第二句\n[00:30.00]第三句"
        c = clean_lrc(raw, "距離", ["陳綺貞"], strip=False)
        for kept in ("距離 - 陳綺貞", "作曲 : 某人", "前奏"):
            self.assertIn(kept, c.lrc)
        self.assertEqual((c.removed, c.sung), (["壞�字"], 3))
        self.assertEqual(clean_lrc(raw, "距離", ["陳綺貞"]).sung, 3)

    def test_plain_lyrics_lose_section_labels_and_credits_and_keep_one_blank_line_between_verses(self):
        c = clean_plain("[Verse 1]\n作詞 : 某人\n后来\n头发\n\n\n[Chorus: 某人]\n第三句\n")
        self.assertEqual((c.lrc, c.removed, c.sung, c.converted), ("後來\n頭髮\n\n第三句", ["作詞 : 某人"], 3, True))

    def test_order_multistamp_and_tw(self):
        c = clean_lrc("[00:05.00]后来\n[00:01.00][00:03.50]头发\n[00:07.123]软件", "x")
        self.assertEqual(c.lrc, "[00:01.00]頭髮\n[00:03.50]頭髮\n[00:05.00]後來\n[00:07.12]軟件")
        self.assertTrue(c.converted)

    def test_japanese_is_not_converted(self):
        c = clean_lrc("[00:01.00]どこか遠くへ\n[00:02.00]发\n[00:03.00]行きたい", "x")
        self.assertIn("发", c.lrc)
        self.assertFalse(c.converted)

    def test_headers_cues_and_mojibake_go(self):
        raw = "[00:00.38]陳綺貞\n[00:01.96]距離(distance)\n[00:09.58]進一步\n[00:20.00]（前奏）\n[00:21.00]a�b\n[00:30.00]第二句\n[00:40.00]music\n[00:50.00]第三句"
        c = clean_lrc(raw, "距離", ["陳綺貞"])
        self.assertEqual(c.lrc.count("\n"), 2)
        self.assertEqual(c.sung, 3)

    def test_title_later_in_song_is_kept(self):
        c = clean_lrc("[00:30.00]會不會\n[00:40.00]離開\n[00:50.00]會不會", "會不會")
        self.assertEqual(c.sung, 3)

    def test_title_dash_artist_header(self):
        c = clean_lrc("[00:00.10]Undecided - 小野麗莎\n[00:10.00]First\n[00:20.00]Second\n[00:30.00]Third", "Undecided")
        self.assertEqual(c.sung, 3)
        self.assertEqual(c.removed, ["Undecided - 小野麗莎"])

    def test_header_with_censored_title(self):
        c = clean_lrc("[00:00.00]*王 - 蛋堡\n[00:19.06]當個屎王\n[00:21.18]b\n[00:23.50]c", "屎王", ["蛋堡", "Soft Lipa"])
        self.assertEqual(c.removed, ["*王 - 蛋堡"])

    def test_kangxi(self):
        self.assertIn("一", clean_lrc("[00:01.00]⼀個\n[00:02.00]b\n[00:03.00]c", "x", convert=False).lrc)

    def test_unusual_stamps_are_kept_and_normalized(self):
        self.assertEqual(clean_lrc("[00:12]a\n[00:13.5]b\n[00:14:123]c", "x").lrc, "[00:12.00]a\n[00:13.50]b\n[00:14.12]c")

    def test_first_line_that_starts_with_the_title_is_sung(self):
        self.assertEqual(clean_lrc("[00:02.00]愛是一道光\n[00:10.00]b\n[00:20.00]c", "愛").sung, 3)


class Matching(unittest.TestCase):
    def setUp(self):
        self.q = make_query("Lisa Ono", "Tea for Two (Remastered)", "", 200, "", {"lisa ono": ["小野リサ", "Lisa Ono"]})

    def test_alias_and_noise(self):
        self.assertTrue(matches(self.q, "小野リサ", "Tea For Two", 201))

    def test_track_numbers_and_takes_are_left_out_of_the_search(self):
        searched = {t: make_query("a", t, "", 1, "", {}).search_title for t in
                    ["01. 後話", "02 心不在焉", "16 大禹 (feat. 9m88)", "Mary Moffett (Demo)", "Overboard (Dirty Gold cover)",
                     "少年維持著煩惱(Acoustic版)", "airplane (20131125)", "21 Guns", "299 Addiction", "1979"]}
        self.assertEqual(list(searched.values()), ["後話", "心不在焉", "大禹", "Mary Moffett", "Overboard", "少年維持著煩惱", "airplane",
                                                   "21 Guns", "299 Addiction", "1979"])

    def test_rejects_length_artist_title(self):
        self.assertFalse(matches(self.q, "小野リサ", "Tea For Two", 204))
        self.assertFalse(matches(self.q, "Someone Else", "Tea For Two", 200))
        self.assertFalse(matches(self.q, "小野リサ", "Night and Day", 200))

    def test_a_language_version_is_not_the_original(self):
        q = make_query("HUNTR/X", "Golden (Tagalog Version)", "", 192, "", {})
        self.assertFalse(matches(q, "HUNTR/X", "Golden", 193))
        self.assertTrue(matches(q, "HUNTR/X", "Golden (Tagalog Version)", 193))
        self.assertFalse(matches(make_query("HUNTR/X", "Golden", "", 192, "", {}), "HUNTR/X", "Golden (Tagalog Version)", 193))
        self.assertTrue(matches(make_query("IVE", "Will (Korean Ver.)", "", 200, "", {}), "IVE", "Will -Korean ver.-", 200))
        self.assertTrue(matches(make_query("鄧紫棋", "喜歡你 (粵語版)", "", 200, "", {}), "邓紫棋", "喜欢你 粤语", 200))

    def test_a_long_wait_rests_the_source_instead_of_holding_the_song(self):
        lim = Limiter("網易雲", 0, [60], jobs.Ctx())

        def refuse():
            raise Retry()

        started = time.monotonic()
        with self.assertRaises(Busy):
            lim.call(refuse)
        self.assertLess(time.monotonic() - started, 1, "the song is not kept waiting a minute")
        with self.assertRaises(Paused):
            lim.call(lambda: "ok")
        self.assertGreater(lim.suspended_until - time.monotonic(), 55, "the source rests for the wait instead")

    def test_lrclib_searches_at_once_when_the_exact_lookup_is_refused(self):
        def reply(url, **headers):
            if "/api/get?" in url:
                raise Retry()  # what a 503 becomes
            return [{"artistName": "小野リサ", "trackName": "Tea For Two", "duration": 200, "syncedLyrics": LRC, "instrumental": False}]

        src = OnlineLrclib(jobs.Ctx())
        src.lim.delay = 0
        started = time.monotonic()
        with mock.patch("lyricstool.sources._get_json", side_effect=reply):
            hit = src.find(self.q)
        self.assertEqual((hit.lrc, src.lim.fails), (LRC, 0))
        self.assertLess(time.monotonic() - started, 1, "no waiting before trying search")

    def test_lrclib_plain_lyrics_only_when_no_match_has_synced_ones(self):
        exact = {"artistName": "小野リサ", "trackName": "Tea For Two", "duration": 200, "syncedLyrics": None, "plainLyrics": "a\nb\nc", "instrumental": False}
        src = OnlineLrclib(jobs.Ctx())
        src.lim.delay = 0
        for found, want in (([{**exact, "syncedLyrics": LRC}], LRC), ([exact], "a\nb\nc")):
            with mock.patch("lyricstool.sources._get_json", side_effect=lambda url, **h: exact if "/api/get?" in url else found):
                self.assertEqual(src.find(self.q).lrc, want)

    def test_lrclib_timed_lyrics_in_the_plain_field_have_to_pass_as_timed(self):
        src = OnlineLrclib(jobs.Ctx())
        src.lim.delay = 0
        for text, want in ((LRC, LRC), ("[offset:5000]\n" + LRC, None), (LRC + "\n[09:00.00]太晚", None)):
            entry = {"artistName": "小野リサ", "trackName": "Tea For Two", "duration": 200, "syncedLyrics": None, "plainLyrics": text}
            for exact, found in ((entry, []), (None, [entry])):
                with mock.patch("lyricstool.sources._get_json", side_effect=lambda url, **h: exact if "/api/get?" in url else found):
                    hit = src.find(self.q)
                self.assertEqual(hit and hit.lrc, want)

    def test_genius_finds_a_song_whose_own_title_says_translation(self):
        src = Genius(jobs.Ctx())
        src.lim.delay = 0
        hits = [{"title": t, "artist_names": "A", "url": t} for t in ("Lost in Translation (Romanized)", "Lost in Translation")]
        with mock.patch("lyricstool.sources._get_json", return_value={"response": {"sections": [{"hits": [{"result": r} for r in hits]}]}}), \
                mock.patch("lyricstool.sources._get_text", return_value='<div data-lyrics-container="true">a<br>b<br>c</div>'):
            self.assertEqual(src.find(make_query("A", "Lost in Translation", "", 30, "", {})).matched_title, "Lost in Translation")

    def test_genius_takes_the_closest_title_and_reads_only_the_lyrics(self):
        def search(url, **headers):
            title = urllib.parse.parse_qs(urllib.parse.urlparse(url).query)["q"][0]
            hits = [{"title": t, "artist_names": "Alex G", "url": t, **extra} for t, extra in
                    (("You Are Great", {}), ("You (English Translation)", {}), ("You", {"instrumental": True}), ("Paint", {}), ("Paint (Alternate Version)", {}))]
            return {"response": {"sections": [{"hits": [{"result": r} for r in hits if title.split()[-1].lower() in r["title"].lower()]}]}}

        page = ('<div data-lyrics-container="true"><div data-exclude-from-selection="true">3 Contributors<br><div>Paint Lyrics</div></div>[Verse 1]<br/>I never wanna<br>'
                '<a href="x"><span>do it again</span></a></div><div>You might also like</div><div data-lyrics-container="true">'
                '<span data-exclude-from-selection="true">Embed<br><span>Share</span></span>Danger<br/>Danger</div>')
        src = Genius(jobs.Ctx())
        src.lim.delay = 0
        with mock.patch("lyricstool.sources._get_json", side_effect=search), mock.patch("lyricstool.sources._get_text", return_value=page) as get_page:
            self.assertIsNone(src.find(make_query("Alex G", "You", "", 120, "", {})), "a longer title, a translation and an instrumental are not this song")
            get_page.assert_not_called()
            hit = src.find(make_query("Alex G", "Paint (Alternate Version)", "", 150, "", {}))
        self.assertEqual((get_page.call_args[0][0], hit.matched_title, hit.matched_length), ("Paint (Alternate Version)", "Paint (Alternate Version)", 0.0))
        self.assertEqual(hit.lrc, "[Verse 1]\nI never wanna\ndo it again\nDanger\nDanger")

    def test_genius_tries_the_plain_title_when_the_versions_page_has_no_lyrics_yet(self):
        hits = [{"title": "Fell (Live at The Headroom)", "artist_names": "Alex G", "url": "live"}, {"title": "Fell", "artist_names": "Alex G"},
                {"title": "Fell", "artist_names": "Alex G", "url": "studio"}]
        search = {"response": {"sections": [{"hits": [{"result": r} for r in hits]}]}}
        pages = {"live": '<div class="LyricsPlaceholder">Lyrics for this song have yet to be transcribed.</div>', "studio": '<div data-lyrics-container="true">a<br>b<br>c</div>'}
        src = Genius(jobs.Ctx())
        src.lim.delay = 0
        with mock.patch("lyricstool.sources._get_json", return_value=search), mock.patch("lyricstool.sources._get_text", side_effect=lambda url, **h: pages[url]) as get_page:
            hit = src.find(make_query("Alex G", "Fell (Live at The Headroom)", "", 150, "", {}))
        self.assertEqual(([c[0][0] for c in get_page.call_args_list], hit.lrc), (["live", "studio"], "a\nb\nc"), "a result without a page is passed over")

    def test_countdown_reaches_one_then_says_it_is_retrying(self):
        seen = []
        replies = iter([Retry(), "ok"])

        def ask():
            reply = next(replies)
            if isinstance(reply, Exception):
                raise reply
            return reply

        lim = Limiter("來源", 0, [2], jobs.Ctx(lambda kind, text: seen.append(text) if kind == "status" else None))
        self.assertEqual(lim.call(ask), "ok")
        self.assertEqual(seen, ["來源 暫時無法查詢（來源忙碌），2 秒後重試（第 1 次）", "來源 暫時無法查詢（來源忙碌），1 秒後重試（第 1 次）", "來源 重試中（第 1 次）…"])

    def test_qq_music_checks_length_before_taking_lyrics(self):
        def reply(url, **headers):
            if "smartbox" in url:
                return {"data": {"song": {"itemlist": [{"mid": "other", "singer": "別人", "name": "Tea For Two"}, {"mid": "short", "singer": "小野リサ", "name": "Tea For Two"},
                                                       {"mid": "right", "singer": "小野リサ", "name": "Tea For Two"}]}}}
            if "other" in url:
                raise AssertionError("a song by someone else must not cost a length request")
            if "play_single_song" in url:
                return {"data": [{"name": "Tea For Two", "singer": [{"name": "小野リサ"}], "interval": 150 if "short" in url else 200}]}
            return {"lyric": base64.b64encode(LRC.encode()).decode()} if "right" in url else {}

        src = QQMusic(jobs.Ctx())
        src.lim.delay = 0
        with mock.patch("lyricstool.sources._get_json", side_effect=reply):
            hit = src.find(self.q)
        self.assertEqual((hit.lrc, hit.matched_length), (LRC, 200))

    def test_netease_answering_result_as_text_is_a_refusal(self):
        def reply(url, **headers):
            if "search" in url:
                return {"code": 200, "result": songs}
            return {"code": 200, "lrc": {"lyric": LRC}}  # the lyric request has no `result` at all

        src = NetEase(jobs.Ctx())
        src.lim.delay = 0
        songs = "x"
        with mock.patch("lyricstool.sources._get_json", side_effect=reply):
            with self.assertRaises(Busy):
                src.find(self.q)
            self.assertGreater(src.lim.suspended_until, time.monotonic(), "it rests like after any refusal")
            src.lim.suspended_until = 0
            songs = {"songs": [{"id": 1, "name": "Tea For Two", "ar": [{"name": "小野リサ"}], "dt": 200000}]}
            self.assertEqual(src.find(self.q).lrc, LRC)

    def test_netease_asks_for_a_song_found_under_both_names_once(self):
        asked = []

        def reply(url, **headers):
            if "search" in url:
                return {"code": 200, "result": {"songs": [{"id": 1, "name": "Tea For Two", "ar": [{"name": "小野リサ"}], "dt": 200000}]}}
            asked.append(url)
            return {"code": 200, "lrc": {"lyric": ""}}

        src = NetEase(jobs.Ctx())
        src.lim.delay = 0
        self.assertGreater(len(self.q.names), 1)
        with mock.patch("lyricstool.sources._get_json", side_effect=reply):
            self.assertIsNone(src.find(self.q))
        self.assertEqual(len(asked), 1)

    def test_netease_asks_only_the_best_few_of_many_uploads(self):
        asked = []

        def reply(url, **headers):
            if "search" in url:
                return {"code": 200, "result": {"songs": [{"id": i, "name": "Tea For Two", "ar": [{"name": "小野リサ"}], "dt": 200000} for i in range(12)]}}
            asked.append(url)
            return {"code": 200, "lrc": {"lyric": ""}}

        src = NetEase(jobs.Ctx())
        src.lim.delay = 0
        with mock.patch("lyricstool.sources._get_json", side_effect=reply):
            self.assertIsNone(src.find(self.q))
        self.assertEqual(len(asked), NetEase.VERSIONS)

    def test_netease_finds_a_song_listed_under_another_title_by_its_album_and_length(self):
        asked = []

        def reply(url, **headers):
            asked.append(url)
            if "type=1&" in url:
                return {"code": 200, "result": {"songs": []}}
            if "type=10&" in url:
                return {"code": 200, "result": {"albums": [{"id": 1, "name": "Windswept Adan", "artists": [{"name": "青葉市子"}]},
                                                           {"id": 2, "name": "\"gift\" BGM", "artists": [{"name": "青葉市子"}]},
                                                           {"id": 3, "name": "\"gift\" at Sogetsu Hall (Live)", "artists": [{"name": "青葉市子"}]}]}}
            if "album/2" in url:
                return {"code": 200, "songs": [{"id": 20, "name": "gift BGM", "ar": [{"name": "青葉市子"}], "dt": 60000}]}
            if "album/3" in url:
                return {"code": 200, "songs": [{"id": 30, "name": "Tooi Akogare - \"gift\" live ver.", "ar": [{"name": "青葉市子"}], "dt": 346000},
                                               {"id": 31, "name": "A Hill of the Moon - \"gift\" live ver.", "ar": [{"name": "青葉市子"}], "dt": 269000}]}
            return {"code": 200, "lrc": {"lyric": LRC}}

        src = NetEase(jobs.Ctx())
        src.lim.delay = 0
        with mock.patch("lyricstool.sources._get_json", side_effect=reply):
            hit = src.find(make_query("青葉市子", "月の丘", "“gift”", 269.05, "", {}))
            self.assertEqual((hit.matched_title, hit.matched_length), ("A Hill of the Moon - \"gift\" live ver.", 269))
            self.assertFalse(any("album/1" in u for u in asked), "an album named otherwise is not asked for")
            asked.clear()
            self.assertEqual(src.find(make_query("青葉市子", "遠いあこがれ", "“gift”", 345.5, "", {})).matched_title, "Tooi Akogare - \"gift\" live ver.")
            self.assertFalse(any("type=10&" in u or "album/" in u for u in asked), "the album's songs are asked for once")

    def test_netease_takes_no_song_of_an_album_that_two_songs_are_as_long_as(self):
        def reply(url, **headers):
            if "type=1&" in url:
                return {"code": 200, "result": {"songs": []}}
            if "type=10&" in url:
                return {"code": 200, "result": {"albums": [{"id": 3, "name": "gift", "artists": [{"name": "青葉市子"}]}]}}
            if "album/3" in url:
                return {"code": 200, "songs": [{"id": i, "name": "x", "ar": [{"name": "青葉市子"}], "dt": 269000 + i * 1000} for i in range(2)]}
            raise AssertionError("no lyrics are asked for")

        src = NetEase(jobs.Ctx())
        src.lim.delay = 0
        with mock.patch("lyricstool.sources._get_json", side_effect=reply):
            self.assertIsNone(src.find(make_query("青葉市子", "月の丘", "gift", 269.5, "", {})))

    def test_alias_prompt_names_each_artist_without_an_alias_once(self):
        text, n = jobs.alias_prompt(["Lisa Ono", "陳綺貞", "方大同 (feat. 张靓颖)", "Lisa Ono & 陳綺貞"], {"lisa ono": ["小野リサ"]})
        prompt = i18n.tr(jobs.ALIAS_PROMPT)
        self.assertTrue(text.startswith(prompt))
        self.assertEqual((text[len(prompt):].split("\n"), n), (["张靓颖", "方大同", "陳綺貞"], 3))

    def test_sources_ask_netease_before_lrclib(self):
        cfg = {"sources": {"sidecar": True, "lrcget": True, "lrclib": True, "netease": True, "qq": True, "kugou": True, "petitlyrics": True}, "lrcget_db": "", "lrclib_db": ""}
        self.assertEqual([s.label for s in build_sources(cfg, jobs.Ctx())], [".lrc 外掛檔", "網易雲", "LRCLIB（線上）", "QQ 音樂", "酷狗", "PetitLyrics"])

    def test_petitlyrics_takes_the_version_as_long_as_the_song_and_times_each_line_by_its_first_character(self):
        def wsy(*lines):
            body = "".join(f"<line><linestring>{text}</linestring><wordnum>2</wordnum><word><starttime>{ms}</starttime><wordstring>{text[0]}</wordstring></word>"
                           f"<word><starttime>{ms + 400}</starttime><wordstring>{text[1:]}</wordstring></word></line>" for text, ms in lines)
            return base64.b64encode(f"<wsy><linenum>{len(lines)}</linenum>{body}</wsy>".encode()).decode()

        timed = wsy(("なぜ めぐり逢うのかを", 34535), ("私たちは 何も知らない", 60406), ("どこにいたの", 125000))
        asked = []

        def reply(url, form):
            asked.append(form)
            if "key_lyricsId" in form:
                return ET.fromstring(f"<response><songs><song><lyricsId>2</lyricsId><lyricsData>{timed}</lyricsData></song></songs></response>")
            # a search sends the lyrics of its first song only, here a version of another length
            return ET.fromstring(f"""<response><songs><song><lyricsId>1</lyricsId><title>糸</title><artist>中島 みゆき</artist><duration>306990</duration><lyricsData>{timed}</lyricsData></song>
                                     <song><lyricsId>2</lyricsId><title>糸</title><artist>中島 みゆき</artist><duration>241533</duration><lyricsData></lyricsData></song></songs></response>""")

        src = PetitLyrics(jobs.Ctx())
        src.lim.delay = 0
        with mock.patch("lyricstool.sources._post_xml", side_effect=reply):
            hit = src.find(make_query("中島みゆき", "糸", "", 241.0, "", {}))
        self.assertEqual(hit.lrc, "[00:34.54]なぜ めぐり逢うのかを\n[01:00.41]私たちは 何も知らない\n[02:05.00]どこにいたの")
        self.assertEqual((hit.matched_artist, hit.matched_length), ("中島 みゆき", 241.5))
        self.assertEqual(asked[-1]["key_lyricsId"], "2")

    def test_petitlyrics_untimed_lyrics_are_not_taken(self):
        plain = base64.b64encode("頼りない足で歩く\r\nいつか来た道を\r\n何度も 何度も 歩く".encode()).decode()
        src = PetitLyrics(jobs.Ctx())
        src.lim.delay = 0
        song = f"<response><songs><song><lyricsId>1</lyricsId><title>いりぐちでぐち</title><artist>青葉市子</artist><duration>200000</duration><lyricsData>{plain}</lyricsData></song></songs></response>"
        with mock.patch("lyricstool.sources._post_xml", side_effect=lambda url, form: ET.fromstring(song)):
            self.assertIsNone(src.find(make_query("青葉市子", "いりぐちでぐち", "", 200, "", {})))

    def test_multi_artist_tag(self):
        self.assertIn("蛋堡 Soft Lipa", names_for("黃玠/蛋堡 Soft Lipa", {}))

    def test_the_lead_is_searched_before_a_guest_with_an_alias(self):
        aliases = {"蛋堡": ["蛋堡", "Soft Lipa"], "simon & garfunkel": ["賽門與葛芬柯"], "leo王": ["Leo王", "LEO WANG"]}
        self.assertEqual(names_for("Leo王 (feat. 蛋堡)", {"蛋堡": aliases["蛋堡"]})[:3], ["Leo王", "蛋堡", "Soft Lipa"])
        self.assertEqual(names_for("Leo王 (feat. 蛋堡)", aliases)[:2], ["Leo王", "LEO WANG"])
        self.assertEqual(names_for("Simon & Garfunkel", aliases)[:3], ["賽門與葛芬柯", "Simon", "Garfunkel"])
        self.assertEqual(names_for("黃玠/蛋堡", {})[:3], ["黃玠", "蛋堡", "黄玠"])
        self.assertEqual(names_for("陳綺貞", {})[:2], ["陳綺貞", "陈绮贞"])

    def test_usable(self):
        self.assertTrue(usable(LRC, 100))
        self.assertFalse(usable(LRC, 10), "stamps past the end")
        self.assertFalse(usable("[00:01.00]纯音乐，请欣赏\n[00:02.00]b\n[00:03.00]c", 100))
        self.assertFalse(usable("[offset:500]\n" + LRC, 100))
        self.assertFalse(usable("[00:01.00]a", 100))


@unittest.skipUnless(shutil.which("ffmpeg"), "needs ffmpeg")
class Files(unittest.TestCase):
    """Real audio, because the promise is about real audio: it must decode to the same samples after every write."""

    @classmethod
    def setUpClass(cls):
        cls.src = tempfile.mkdtemp()
        for name, extra in (("a.flac", []), ("b.mp3", ["-b:a", "128k"]), ("c.mp3", ["-b:a", "128k", "-id3v2_version", "3"])):
            subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", "sine=frequency=440:duration=2", "-metadata", "artist=歌手", "-metadata", "title=歌名",
                            "-metadata", "lyrics=old words", *extra, os.path.join(cls.src, name)], check=True)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.src)

    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.lib = os.path.join(self.d, "music")
        shutil.copytree(self.src, self.lib)
        self.backup = audio.Backup(os.path.join(self.d, "bak", "one"))

    def tearDown(self):
        shutil.rmtree(self.d, ignore_errors=True)  # the test's sqlite connection may still hold its file

    def pcm(self, path):
        return hashlib.sha1(subprocess.run(["ffmpeg", "-v", "error", "-i", path, "-f", "s16le", "-"], check=True, capture_output=True).stdout).hexdigest()

    def test_write_then_restore_every_format(self):
        for name in os.listdir(self.lib):
            path = os.path.join(self.lib, name)
            before, pcm = open(path, "rb").read(), self.pcm(path)
            audio.write_lyrics(path, LRC, self.backup)
            self.assertEqual(audio.read_info(path)["lyrics"], LRC, name)
            self.assertEqual(audio.read_info(path)["artist"], "歌手", name)
            self.assertEqual(self.pcm(path), pcm, name)
            self.assertFalse(os.path.exists(path + audio.TMP_SUFFIX))
            row = audio.read_index(self.backup.folder)[path]
            self.assertEqual(row["result"], "ok")
            self.assertIsNone(audio.restore_file(self.backup.folder, row))
            self.assertEqual(open(path, "rb").read(), before, name)

    def test_long_lyrics_need_more_room(self):
        path = os.path.join(self.lib, "a.flac")
        pcm = self.pcm(path)
        big = "\n".join(f"[{i // 60:02d}:{i % 60:02d}.00]{'長' * 200}" for i in range(600))
        audio.write_lyrics(path, big, self.backup)
        self.assertEqual(audio.read_info(path)["lyrics"], big)
        self.assertEqual(self.pcm(path), pcm)

    def test_mp3_without_any_tag(self):
        path = os.path.join(self.lib, "plain.mp3")
        subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", "sine=duration=1", "-write_id3v2", "0", "-id3v2_version", "0", path], check=True)
        pcm = self.pcm(path)
        audio.write_lyrics(path, LRC, self.backup)
        self.assertEqual(audio.read_info(path)["lyrics"], LRC)
        self.assertEqual(self.pcm(path), pcm)

    def test_locked_file_keeps_original(self):
        path = os.path.join(self.lib, "a.flac")
        before = open(path, "rb").read()
        with open(path, "rb") as fh:  # what a player or an upload holding the file looks like on Windows
            with self.assertRaises(audio.WriteError):
                audio.write_lyrics(path, LRC, self.backup)
            self.assertEqual(fh.read(), before)
        self.assertEqual(open(path, "rb").read(), before)
        self.assertTrue(audio.read_index(self.backup.folder)[path]["result"].startswith("FAIL"))
        self.assertFalse(os.path.exists(path + audio.TMP_SUFFIX))

    def test_sidecar_encodings(self):
        path = os.path.join(self.lib, "a.flac")
        lrc_path = os.path.join(self.lib, "a.lrc")
        q = make_query("歌手", "歌名", "", 100, path, {})
        for encoding in ("utf-8-sig", "utf-16"):
            with open(lrc_path, "w", encoding=encoding, newline="") as fh:
                fh.write(LRC)
            self.assertEqual(Sidecar().find(q).lrc, LRC, encoding)
        with open(lrc_path, "wb") as fh:
            fh.write(LRC.encode("big5"))
        self.assertIsNone(Sidecar().find(q), "a guessed encoding could embed garbled text")

    def test_not_a_flac(self):
        path = os.path.join(self.lib, "fake.flac")
        open(path, "wb").write(b"not audio at all")
        with self.assertRaises(Exception):
            audio.write_lyrics(path, LRC, self.backup)
        self.assertEqual(open(path, "rb").read(), b"not audio at all")

    def test_restore_refuses_changed_audio(self):
        path = os.path.join(self.lib, "a.flac")
        audio.write_lyrics(path, LRC, self.backup)
        with open(path, "ab") as fh:
            fh.write(b"x")
        self.assertEqual(audio.restore_file(self.backup.folder, audio.read_index(self.backup.folder)[path]), "音訊與備份時不同")

    def config(self, **kw):
        return {"library": self.lib, "backup_root": os.path.join(self.d, "bak"), "excluded": ["tea"], "aliases": {"歌手": ["歌手", "Singer"]}, "to_traditional": True, "remove_credits": True, "two_digit_stamps": True, "backup_enabled": True, "skip_albums": False, "sources": {}, **kw}

    def test_whole_flow(self):
        os.makedirs(os.path.join(self.lib, "tea"))
        os.makedirs(os.path.join(self.lib, "teardrop"))
        shutil.copy(os.path.join(self.lib, "a.flac"), os.path.join(self.lib, "tea", "skip.flac"))
        shutil.copy(os.path.join(self.lib, "a.flac"), os.path.join(self.lib, "teardrop", "keep.flac"))
        open(os.path.join(self.lib, "broken.flac"), "wb").close()
        open(os.path.join(self.lib, "x.flac" + audio.TMP_SUFFIX), "wb").close()
        store, cfg, ctx = Store(os.path.join(self.d, "s.sqlite")), self.config(), jobs.Ctx()
        jobs.run_scan(store, cfg, ctx)
        self.assertEqual(store.counts(), {"plain": 2, "none": 2, "unreadable": 1})  # ffmpeg's lyrics tag only lands in FLAC
        self.assertIsNone(store.track(os.path.join(self.lib, "tea", "skip.flac")))
        self.assertFalse(os.path.exists(os.path.join(self.lib, "x.flac" + audio.TMP_SUFFIX)))

        target = os.path.join(self.lib, "a.flac")
        raw = "[00:00.50]歌名 - 歌手\n[00:10.00]后来\n[00:11.00]作曲 : 某人\n" + LRC
        t = store.db.execute("select *, 0 status from tracks where path=?", (target,)).fetchone()
        src = Fake(Hit("假來源", raw, matched_artist="歌手", matched_title="歌名", matched_length=2.0))
        self.assertEqual(jobs.lookup_one([src], t, cfg, store, ctx), "found")
        self.assertIn("Singer", src.q.names)
        item = store.pending_items()[0]
        self.assertNotIn("作曲", item["lrc"])
        self.assertIn("後來", item["lrc"])
        self.assertEqual(sorted(json.loads(item["removed"])), sorted(["歌名 - 歌手", "作曲 : 某人"]))
        self.assertIn(["replaces_plain"], json.loads(item["flags"]))
        self.assertEqual(jobs.action_text(item), "取代純文字歌詞")

        # The file was tagged by someone else while the list waited: it must be left alone.
        other = os.path.join(self.lib, "b.mp3")
        t2 = store.db.execute("select *, 0 status from tracks where path=?", (other,)).fetchone()
        jobs.lookup_one([Fake(Hit("假來源", LRC, matched_title="歌名", matched_length=2.0))], t2, cfg, store, ctx)
        audio.write_lyrics(other, LRC, audio.Backup(os.path.join(self.d, "bak", "other")))

        res = jobs.run_write(store, cfg, ctx)
        self.assertEqual(res["ok"], 1)
        self.assertEqual(res["stale"], [(other, "已經有同步歌詞")])
        self.assertEqual(store.track(target)["state"], "synced")
        self.assertEqual(jobs.run_write(store, cfg, ctx)["ok"], 0, "nothing is written twice")
        names = [b["name"] for b in jobs.list_backups(cfg["backup_root"])]
        self.assertIn(os.path.basename(res["folder"]), names)
        self.assertEqual(jobs.run_restore(store, cfg, ctx, res["folder"])["done"], 1)
        self.assertEqual(store.track(target)["state"], "plain")

    def test_scan_keeps_data_when_drive_is_gone(self):
        store, cfg, ctx = Store(os.path.join(self.d, "s.sqlite")), self.config(), jobs.Ctx()
        jobs.run_scan(store, cfg, ctx)
        n = sum(store.counts().values())
        for f in os.listdir(self.lib):
            os.remove(os.path.join(self.lib, f))
        with self.assertRaises(ValueError):
            jobs.run_scan(store, cfg, ctx)
        self.assertEqual(sum(store.counts().values()), n)

    def test_backup_inside_library_holds_nothing_that_looks_like_music(self):
        store, cfg, ctx = Store(os.path.join(self.d, "s.sqlite")), self.config(backup_root=os.path.join(self.lib, "bak")), jobs.Ctx()
        jobs.run_scan(store, cfg, ctx)
        before = sum(store.counts().values())
        target = os.path.join(self.lib, "a.flac")
        store.put_item(target, "new", "x", LRC, [], [], 15, "", 2, text_hash(store.track(target)["lyrics"]))
        self.assertEqual(jobs.run_write(store, cfg, ctx)["ok"], 1)
        self.assertEqual(len(jobs.list_backups(cfg["backup_root"])), 1)
        jobs.run_scan(store, cfg, ctx)
        self.assertEqual(sum(store.counts().values()), before)
        names = [f for _, _, files in os.walk(cfg["backup_root"]) for f in files]
        self.assertEqual([f for f in names if os.path.splitext(f)[1].lower() in audio.AUDIO], [], "music software would list these as duplicate songs")

    def test_writing_with_backups_off_keeps_every_other_safeguard(self):
        store, cfg, ctx = Store(os.path.join(self.d, "s.sqlite")), self.config(backup_enabled=False, backup_root=os.path.join(self.d, "unused")), jobs.Ctx()
        jobs.run_scan(store, cfg, ctx)
        target = os.path.join(self.lib, "a.flac")
        pcm = self.pcm(target)
        store.put_item(target, "new", "x", LRC, [], [], 15, "", 2, text_hash(store.track(target)["lyrics"]))
        self.assertEqual(jobs.run_write(store, cfg, ctx)["ok"], 1)
        self.assertEqual((audio.read_info(target)["lyrics"], self.pcm(target)), (LRC, pcm))
        self.assertFalse(os.path.exists(cfg["backup_root"]))
        before = open(target, "rb").read()
        with mock.patch.object(audio, "_replace", side_effect=OSError("被占用")):
            with self.assertRaises(audio.WriteError):
                audio.write_lyrics(target, LRC + "\n[00:40.00]多一行", None)
        self.assertEqual(open(target, "rb").read(), before)

    def test_quality_is_read_for_every_kind_of_file(self):
        flac, mp3, wav, broken = (os.path.join(self.lib, n) for n in ("a.flac", "b.mp3", "x.wav", "y.ogg"))
        self.assertEqual(audio.read_info(flac)["quality"], "16/44.1kHz")
        self.assertRegex(audio.read_info(mp3)["quality"], r"^\d+kbps/44\.1kHz$")
        with wave.open(wav, "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(3)
            w.setframerate(96000)
            w.writeframes(b"\0\0\0" * 960)
        open(broken, "wb").close()
        store = Store(os.path.join(self.d, "s.sqlite"))
        jobs.run_scan(store, self.config(), jobs.Ctx())
        self.assertEqual(store.track(flac)["quality"], "16/44.1kHz")
        self.assertEqual((store.track(wav)["quality"], store.track(wav)["state"]), ("24/96.0kHz", "unsupported"))
        self.assertEqual(store.track(broken)["quality"], "")

    def test_defaults_assume_nothing_about_the_computer(self):
        with mock.patch.dict(os.environ, {"LYRICSTOOL_DATA": self.d}):
            cfg = default_config()
        self.assertEqual((cfg["library"], cfg["excluded"], cfg["lrclib_db"], cfg["aliases"]), ("", [], "", {}))
        self.assertEqual(cfg["backup_root"], os.path.join(self.d, "backups"))
        self.assertTrue(cfg["backup_enabled"])

    def test_data_from_before_the_renames_carries_over(self):
        env = {k: v for k, v in os.environ.items() if k != "LYRICSTOOL_DATA"}
        for name in ("LyricsTool", "LyricsBox"):
            base = os.path.join(self.d, name + "_era")
            old = os.path.join(base, name)
            os.makedirs(old)
            open(os.path.join(old, "settings.json"), "w").close()
            with mock.patch.dict(os.environ, dict(env, LOCALAPPDATA=base), clear=True):
                self.assertEqual(data_dir(), os.path.join(base, "LyricNest"), name)
                os.makedirs(old)
                self.assertEqual(data_dir(), os.path.join(base, "LyricNest"), "an old folder made later is left alone")
            self.assertTrue(os.path.exists(os.path.join(base, "LyricNest", "settings.json")), name)

    def track(self, store, name):
        return store.db.execute("select *, 0 status from tracks where path=?", (os.path.join(self.lib, name),)).fetchone()

    def test_first_lyrics_found_win_without_waiting_for_a_slow_source(self):
        store, cfg, ctx = Store(os.path.join(self.d, "s.sqlite")), self.config(), jobs.Ctx()
        jobs.run_scan(store, cfg, ctx)
        asked = []

        class Slow:
            label = "慢"

            def find(self, q):
                asked.append(q.path)
                time.sleep(1)
                return None

        slow, fast = Slow(), Fake(Hit("快", LRC, matched_title="歌名", matched_length=2.0))
        lanes = {s: Lane(s) for s in (slow, fast)}
        started = time.monotonic()
        for name in ("a.flac", "b.mp3"):
            self.assertEqual(jobs.lookup_one([slow, fast], self.track(store, name), cfg, store, ctx, lanes=lanes), "found")
        self.assertLess(time.monotonic() - started, 0.9, "the slow source held nothing up")
        time.sleep(1.5)
        self.assertEqual([os.path.basename(p) for p in asked], ["a.flac"], "the second song was settled before the slow source got to it")
        for lane in lanes.values():
            lane.close()

    def test_one_source_saying_instrumental_is_not_final(self):
        store, cfg, ctx = Store(os.path.join(self.d, "s.sqlite")), self.config(), jobs.Ctx()
        jobs.run_scan(store, cfg, ctx)
        says_none = Fake(Hit("甲", instrumental=True))
        self.assertEqual(jobs.lookup_one([says_none, Fake(Hit("乙", LRC, matched_title="歌名", matched_length=2.0))], self.track(store, "a.flac"), cfg, store, ctx), "found")
        self.assertTrue(store.pending_items()[0]["source"].startswith("乙"))
        self.assertEqual(jobs.lookup_one([says_none, Fake(None)], self.track(store, "b.mp3"), cfg, store, ctx), "instrumental")

    def test_plain_lyrics_only_for_a_song_no_source_has_synced_lyrics_for(self):
        store, cfg, ctx = Store(os.path.join(self.d, "s.sqlite")), self.config(), jobs.Ctx()
        audio.write_lyrics(os.path.join(self.lib, "c.mp3"), "舊的\n純文字\n歌詞", self.backup)
        jobs.run_scan(store, cfg, ctx)
        words = "[Verse 1]\n作詞 : 某人\n第一句\n第二句\n\n[Chorus]\n第三句"
        plain = lambda label: Fake(Hit(label, words, matched_artist="歌手", matched_title="歌名"))
        synced = Fake(Hit("乙", LRC, matched_title="歌名", matched_length=2.0))
        self.assertEqual(jobs.lookup_one([plain("甲"), synced], self.track(store, "a.flac"), cfg, store, ctx), "found", "synced lyrics win, whoever answers first")
        self.assertTrue(store.pending_items()[0]["source"].startswith("乙"))

        self.assertEqual(jobs.lookup_one([Fake(None), plain("甲"), plain("丙")], self.track(store, "b.mp3"), cfg, store, ctx), "plain")
        it = [i for i in store.pending_items() if i["path"].endswith("b.mp3")][0]
        self.assertEqual((it["source"], it["lrc"], json.loads(it["removed"])), ("甲", "第一句\n第二句\n\n第三句", ["作詞 : 某人"]), "the earlier source in the list")
        self.assertEqual(jobs.action_text(it), "寫入新歌詞；純文字歌詞，沒有時間軸（會顯示但不會捲動）；沒有比對長度（來源沒有提供）；僅 3 行")
        self.assertEqual(store.db.execute("select status from lookups where path=?", (it["path"],)).fetchone()[0], "notfound", "asked again later for synced lyrics")
        store.set_item_state(it["id"], "dismissed")
        self.assertEqual(jobs.lookup_one([plain("甲")], self.track(store, "b.mp3"), cfg, store, ctx), "notfound", "removed from the list stays removed")

        self.assertEqual(jobs.lookup_one([plain("甲")], self.track(store, "c.mp3"), cfg, store, ctx), "notfound", "plain lyrics do not replace plain lyrics")
        self.assertEqual([i["path"] for i in store.pending_items()], [os.path.join(self.lib, "a.flac")])

    def test_removed_plain_lyrics_still_let_the_same_words_come_back_synced(self):
        store, cfg, ctx = Store(os.path.join(self.d, "s.sqlite")), self.config(), jobs.Ctx()
        jobs.run_scan(store, cfg, ctx)
        words = "\n".join(f"第 {i} 行" for i in range(10, 25))
        plain, synced = Fake(Hit("甲", words, matched_title="歌名")), Fake(Hit("乙", LRC, matched_title="歌名"))
        for name, first, then, want in (("b.mp3", plain, synced, "found"), ("c.mp3", synced, plain, "notfound")):  # neither has lyrics yet
            jobs.lookup_one([first], self.track(store, name), cfg, store, ctx)
            store.set_item_state(next(i["id"] for i in store.pending_items() if i["path"].endswith(name)), "dismissed")
            self.assertEqual(jobs.lookup_one([then], self.track(store, name), cfg, store, ctx), want, name)
        self.assertEqual([(os.path.basename(i["path"]), i["lrc"]) for i in store.pending_items()], [("b.mp3", LRC)], "removed synced lyrics keep their words out, plain or not")
        self.assertNotIn(["no_length"], json.loads(store.pending_items()[0]["flags"]), "synced lyrics were matched by length, given or not")

    def test_plain_lyrics_outweigh_a_source_saying_instrumental(self):
        store, cfg, ctx = Store(os.path.join(self.d, "s.sqlite")), self.config(), jobs.Ctx()
        jobs.run_scan(store, cfg, ctx)
        t = self.track(store, "b.mp3")
        self.assertEqual(jobs.lookup_one([Fake(Hit("甲", instrumental=True)), Fake(Hit("乙", "一\n二\n三", matched_title="歌名"))], t, cfg, store, ctx), "plain")
        self.assertEqual(store.db.execute("select status from lookups where path=?", (t["path"],)).fetchone()[0], "notfound")
        self.assertIn(["said_instrumental"], json.loads(store.pending_items()[0]["flags"]))

    def test_asking_a_busy_source_again_keeps_the_plain_lyrics_already_in_hand(self):
        cfg, ctx = self.config(), jobs.Ctx()
        by_length = Hit("甲", "一\n二\n三", matched_title="歌名", matched_length=2.0)
        no_length = Hit("乙", "四\n五\n六", matched_title="歌名")
        for name, first, then, want in (("the better one first", by_length, no_length, "甲"), ("the better one later", no_length, by_length, "甲"), ("nothing later", no_length, None, "乙")):
            store = Store(os.path.join(self.d, name + ".sqlite"))
            jobs.run_scan(store, cfg, ctx)
            t = self.track(store, "b.mp3")
            self.assertEqual(jobs.lookup_one([Fake(first), Fake(Busy())], t, cfg, store, ctx), "busy")
            self.assertEqual(jobs.lookup_one([Fake(then)], t, cfg, store, ctx), "plain", name)
            self.assertEqual([i["source"] for i in store.pending_items()], [want], name)
            self.assertEqual(store.db.execute("select status from lookups where path=?", (t["path"],)).fetchone()[0], "notfound")

    def test_a_file_with_several_stamps_to_a_line_is_synced(self):
        store, cfg, ctx = Store(os.path.join(self.d, "s.sqlite")), self.config(), jobs.Ctx()
        jobs.run_scan(store, cfg, ctx)
        hit = Hit("甲", "[00:01.00][00:03.00]啦啦啦\n[00:02.00]嘟嘟", matched_title="歌名", matched_length=2.0)
        self.assertEqual(jobs.lookup_one([Fake(hit)], self.track(store, "b.mp3"), cfg, store, ctx), "found")
        self.assertEqual(store.pending_items()[0]["lrc"], "[00:01.00]啦啦啦\n[00:02.00]嘟嘟\n[00:03.00]啦啦啦")

    def test_new_lyrics_take_the_place_of_a_cleanup_of_the_old_ones(self):
        store, cfg, ctx = Store(os.path.join(self.d, "s.sqlite")), self.config(), jobs.Ctx()
        path = os.path.join(self.lib, "b.mp3")
        audio.write_lyrics(path, "作詞 : 某人\n第一句\n第二句\n第三句", self.backup)
        jobs.run_scan(store, cfg, ctx)
        self.assertEqual([i["kind"] for i in store.pending_items()], ["cleanup"])
        jobs.lookup_one([Fake(Hit("乙", LRC, matched_title="歌名"))], self.track(store, "b.mp3"), cfg, store, ctx)
        self.assertEqual([i["kind"] for i in store.pending_items()], ["new"])
        jobs.run_scan(store, cfg, ctx)
        self.assertEqual([i["kind"] for i in store.pending_items()], ["new"], "nor does a scan bring it back")
        self.assertEqual(jobs.run_write(store, cfg, ctx)["ok"], 1)
        self.assertEqual(audio.read_info(path)["lyrics"], LRC)

    def test_a_plain_only_source_is_not_asked_about_songs_with_plain_lyrics(self):
        class PlainOnly(Fake):
            PLAIN_ONLY = True

        store, cfg, ctx = Store(os.path.join(self.d, "s.sqlite")), self.config(), jobs.Ctx()
        audio.write_lyrics(os.path.join(self.lib, "c.mp3"), "舊的\n純文字\n歌詞", self.backup)
        jobs.run_scan(store, cfg, ctx)
        for name, asked in (("c.mp3", False), ("b.mp3", True)):
            src = PlainOnly(None)
            jobs.lookup_one([src, Fake(None)], self.track(store, name), cfg, store, ctx)
            self.assertEqual(hasattr(src, "q"), asked, name)

    def test_written_plain_lyrics_are_read_back_as_plain(self):
        store, cfg, ctx = Store(os.path.join(self.d, "s.sqlite")), self.config(), jobs.Ctx()
        jobs.run_scan(store, cfg, ctx)
        path = os.path.join(self.lib, "b.mp3")
        jobs.lookup_one([Fake(Hit("甲", "第一句\n第二句\n第三句", matched_title="歌名"))], self.track(store, "b.mp3"), cfg, store, ctx)
        self.assertEqual(jobs.run_write(store, cfg, ctx)["ok"], 1)
        self.assertEqual(audio.read_info(path)["lyrics"], "第一句\n第二句\n第三句")
        self.assertEqual(store.track(path)["state"], "plain")

    def test_a_busy_source_is_asked_again_even_after_another_says_instrumental(self):
        class Refuses:
            label = "限流"

            def find(self, q):
                raise jobs.Busy("限流")

        store, cfg, ctx = Store(os.path.join(self.d, "s.sqlite")), self.config(), jobs.Ctx()
        jobs.run_scan(store, cfg, ctx)
        says_none = Fake(Hit("甲", instrumental=True))
        for name in ("a.flac", "b.mp3"):
            self.assertEqual(jobs.lookup_one([says_none, Refuses()], self.track(store, name), cfg, store, ctx), "busy")
        self.assertEqual(jobs.lookup_one([Fake(None)], self.track(store, "a.flac"), cfg, store, ctx), "instrumental", "the earlier answer still counts")
        self.assertEqual(jobs.lookup_one([Fake(Hit("乙", LRC, matched_title="歌名", matched_length=2.0))], self.track(store, "b.mp3"), cfg, store, ctx), "found")

    def test_throttled_source_means_ask_again_not_missing(self):
        class Refuses:
            label = "限流"

            def find(self, q):
                raise jobs.Busy("限流")

        store, cfg, ctx = Store(os.path.join(self.d, "s.sqlite")), self.config(), jobs.Ctx()
        jobs.run_scan(store, cfg, ctx)
        self.assertEqual(jobs.lookup_one([Refuses(), Fake(None)], self.track(store, "a.flac"), cfg, store, ctx), "busy")
        self.assertEqual(jobs.lookup_one([Fake(None)], self.track(store, "a.flac"), cfg, store, ctx), "notfound")

        class Resting:
            label = "休息"

            def find(self, q):
                lim = Limiter("休息", 0, [], ctx)
                lim.suspended_until = time.monotonic() + 60
                return lim.call(lambda: None)

        resting, failed = Resting(), {}
        self.assertEqual(jobs.lookup_one([resting, Fake(None)], self.track(store, "a.flac"), cfg, store, ctx, failed), "busy")
        self.assertEqual(failed, {resting: "paused"}, "a paused source is noted as paused, not as refusing")

    def test_retry_asks_only_the_source_that_failed(self):
        class Flaky:
            label = "時好時壞"
            calls = 0

            def find(self, q):
                self.calls += 1
                if self.calls <= 3:  # every track fails once: a.flac, b.mp3, c.mp3
                    raise jobs.Busy("限流")
                return Hit("時好時壞", LRC, matched_title="歌名", matched_length=2.0)

        class Counting(Fake):
            calls = 0

            def find(self, q):
                self.calls += 1
                return None

        class NoWait(jobs.Ctx):
            def wait(self, seconds, template):
                self.waited = seconds

        flaky, other = Flaky(), Counting(None)
        store, cfg, ctx = Store(os.path.join(self.d, "s.sqlite")), self.config(), NoWait()
        jobs.run_scan(store, cfg, ctx)
        with mock.patch.object(jobs, "build_sources", lambda c, x: [flaky, other]):
            counts = jobs.run_lookup(store, cfg, ctx)
        self.assertEqual(counts, {"found": 3})
        self.assertEqual(other.calls, 3, "it already answered in the first round")
        self.assertEqual(ctx.waited, 60)
        self.assertEqual(store.reasons(), {"found": 3})

    def test_an_album_nothing_has_lyrics_for_is_given_up(self):
        for name in ("d.flac", "e.flac"):
            shutil.copy(os.path.join(self.lib, "a.flac"), os.path.join(self.lib, name))
        asked = Fake(None)
        asked.calls = 0
        asked.find = lambda q: setattr(asked, "calls", asked.calls + 1)
        store, ctx = Store(os.path.join(self.d, "s.sqlite")), jobs.Ctx()
        cfg = self.config(skip_albums=True)
        jobs.run_scan(store, cfg, ctx)
        with mock.patch.object(jobs, "build_sources", lambda c, x: [asked]):
            self.assertEqual(jobs.run_lookup(store, cfg, ctx), {"notfound": 3, "skipped": 2})
        self.assertEqual(asked.calls, 3, "the last two songs were not asked")
        self.assertEqual(store.reasons(), {"notfound": 5})
        with mock.patch.object(jobs, "build_sources", lambda c, x: [Fake(None)]):
            off = self.config()
            store.db.execute("delete from lookups")
            self.assertEqual(jobs.run_lookup(store, off, ctx), {"notfound": 5}, "switched off, every song is asked")
        class FindsOnlyTheFirst:
            label = "只找到一首"
            replies = [Hit("乙", LRC, matched_title="歌名", matched_length=2.0)]

            def find(self, q):
                return self.replies.pop() if self.replies else None

        with mock.patch.object(jobs, "build_sources", lambda c, x: [FindsOnlyTheFirst()]):
            store.db.execute("delete from lookups")
            self.assertEqual(jobs.run_lookup(store, cfg, ctx), {"found": 1, "notfound": 4}, "one song found among the first three: the whole album is asked")

    def test_retries_give_up_and_stay_on_the_to_do_list(self):
        class Refuses:
            label = "一直限流"

            def find(self, q):
                raise jobs.Busy("限流")

        class NoWait(jobs.Ctx):
            def wait(self, seconds, template):
                pass

        store, cfg, ctx = Store(os.path.join(self.d, "s.sqlite")), self.config(), NoWait()
        jobs.run_scan(store, cfg, ctx)
        logs = []
        ctx.emit = lambda kind, payload: logs.append(payload[0]) if kind == "log" else None
        says_none = Fake(Hit("甲", instrumental=True))
        with mock.patch.object(jobs, "build_sources", lambda c, x: [Refuses(), says_none]):
            self.assertEqual(jobs.run_lookup(store, cfg, ctx), {"busy": 3})
        self.assertTrue(any(line.startswith("待重查（一直限流 忙碌）：") for line in logs), "the log says which source and why")
        targets = store.lookup_targets(("never", "busy"))
        self.assertEqual([t["source"] for t in targets], ["一直限流；純音樂：甲"] * 3, "which source is owed, and what the others said")

        class Answers:
            label = "一直限流"

            def find(self, q):
                return None

        class Counting(Fake):
            calls = 0

            def find(self, q):
                self.calls += 1

        other = Counting(None)
        with mock.patch.object(jobs, "build_sources", lambda c, x: [Answers(), other]):
            self.assertEqual(jobs.run_lookup(store, cfg, ctx), {"instrumental": 3}, "the next run settles them with the earlier answer")
        self.assertEqual(other.calls, 0, "a source that already answered is not asked again")

    def test_songs_without_tags_are_named(self):
        plain = os.path.join(self.lib, "plain.mp3")
        subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", "sine=duration=1", "-write_id3v2", "0", "-id3v2_version", "0", plain], check=True)
        store, cfg, ctx = Store(os.path.join(self.d, "s.sqlite")), self.config(), jobs.Ctx()
        jobs.run_scan(store, cfg, ctx)
        logs = []
        ctx.emit = lambda kind, payload: logs.append(payload[0]) if kind == "log" else None
        with mock.patch.object(jobs, "build_sources", lambda c, x: [Fake(None)]):
            jobs.run_lookup(store, cfg, ctx)
        self.assertEqual(logs[:2], ["1 首缺少歌手或歌名標籤，已略過：", "  " + plain])

    def test_stopping_counts_the_songs_still_to_ask_again(self):
        class Refuses:
            label = "一直限流"

            def find(self, q):
                raise jobs.Busy("限流")

        class StopsWhileWaiting(jobs.Ctx):
            def wait(self, seconds, template):
                self.cancel()

        store, cfg, ctx = Store(os.path.join(self.d, "s.sqlite")), self.config(), StopsWhileWaiting()
        jobs.run_scan(store, cfg, ctx)
        logs = []
        ctx.emit = lambda kind, payload: logs.append(payload[0]) if kind == "log" else None
        with mock.patch.object(jobs, "build_sources", lambda c, x: [Refuses()]):
            self.assertEqual(jobs.run_lookup(store, cfg, ctx), {"busy": 3})
        self.assertEqual(logs[-1], "已停止。查詢結果已儲存，下次會接續查詢：待重查 3 首")

    def test_a_round_of_asking_again_waits_out_a_short_rest_but_not_a_long_one(self):
        class Rests:
            label = "會休息"

            def __init__(self, rest):
                self.lim, self.rest = Limiter("會休息", 0, [], jobs.Ctx()), rest
                self.replies = ["refuse", "refuse"] + [Hit("會休息", LRC, matched_title="歌名", matched_length=2.0)] * 3

            def find(self, q):
                if self.lim.suspended_until > time.monotonic():
                    raise Paused(self.label)
                reply = self.replies.pop(0)
                if reply == "refuse":
                    self.lim.suspended_until = time.monotonic() + self.rest
                    raise Busy(self.label)
                return reply

        for rest in (60, 600):
            src = Rests(rest)

            class TimePasses(jobs.Ctx):
                def wait(self, seconds, template):
                    src.lim.suspended_until = 0

            store, cfg, ctx = Store(os.path.join(self.d, f"{rest}.sqlite")), self.config(), TimePasses()
            jobs.run_scan(store, cfg, ctx)
            logs = []
            ctx.emit = lambda kind, payload: logs.append(payload[0]) if kind == "log" else None
            with mock.patch.object(jobs, "build_sources", lambda c, x: [src]):
                self.assertEqual(jobs.run_lookup(store, cfg, ctx), {"found": 3})
            if rest == 60:
                rounds = [i for i, line in enumerate(logs) if "輪）" in line]
                self.assertEqual(sum(line.startswith("找到") for line in logs[rounds[0]:rounds[1]]), 2, "after the first song's refusal, the other two wait and are found")
                self.assertFalse(any("仍在休息" in line for line in logs))
            else:
                self.assertIn("會休息 仍在休息，剩下 2 首留到下一輪", logs, "a long rest ends the round instead of being waited out")
                src = Rests(rest)
                store = Store(os.path.join(self.d, "last.sqlite"))
                jobs.run_scan(store, cfg, ctx)
                logs.clear()
                with mock.patch.object(jobs, "build_sources", lambda c, x: [src]), mock.patch.object(jobs, "MAX_PASSES", 2):
                    self.assertEqual(jobs.run_lookup(store, cfg, ctx), {"busy": 3})
                self.assertIn("會休息 仍在休息，剩下 2 首留到下次查詢", logs, "the last round has no next round to leave them to")

    def test_exports_can_be_read_back(self):
        store, cfg, ctx = Store(os.path.join(self.d, "s.sqlite")), self.config(), jobs.Ctx()
        jobs.run_scan(store, cfg, ctx)
        jobs.lookup_one([Fake(Hit("乙", "[00:00.50]歌名 - 歌手\n" + LRC, matched_title="歌名", matched_length=2.0))], self.track(store, "a.flac"), cfg, store, ctx)
        review, missing = os.path.join(self.d, "r.csv"), os.path.join(self.d, "m.csv")
        jobs.export_review(store.pending_items(), review)
        jobs.export_missing(store.missing_rows(), missing)
        with open(review, encoding="utf-8-sig", newline="") as fh:
            rows = list(csv.DictReader(fh))
        self.assertEqual((len(rows), rows[0]["歌手"], rows[0]["刪除的內容"]), (1, "歌手", "歌名 - 歌手"))
        with open(missing, encoding="utf-8-sig", newline="") as fh:
            self.assertEqual(sorted(r["查詢結果"] for r in csv.DictReader(fh)), ["尚未查詢", "尚未查詢", "待審閱"])

    def test_censored_words_are_flagged(self):
        store, cfg, ctx = Store(os.path.join(self.d, "s.sqlite")), self.config(), jobs.Ctx()
        jobs.run_scan(store, cfg, ctx)
        jobs.lookup_one([Fake(Hit("乙", LRC + "\n[00:40.00]擦**最好的技術", matched_title="歌名", matched_length=2.0))], self.track(store, "a.flac"), cfg, store, ctx)
        self.assertIn(["masked"], json.loads(store.pending_items()[0]["flags"]))

    def test_a_source_crashing_does_not_lose_the_track(self):
        class Crashes:
            label = "壞掉"

            def find(self, q):
                raise KeyError("unexpected reply")

        store, cfg, ctx = Store(os.path.join(self.d, "s.sqlite")), self.config(), jobs.Ctx()
        jobs.run_scan(store, cfg, ctx)
        self.assertEqual(jobs.lookup_one([Crashes(), Fake(Hit("乙", LRC, matched_title="歌名", matched_length=2.0))], self.track(store, "a.flac"), cfg, store, ctx), "found")

    def test_dismissed_answer_stays_gone_but_a_different_one_returns(self):
        store, cfg, ctx = Store(os.path.join(self.d, "s.sqlite")), self.config(), jobs.Ctx()
        jobs.run_scan(store, cfg, ctx)
        same = Fake(Hit("乙", LRC, matched_title="歌名", matched_length=2.0))
        jobs.lookup_one([same], self.track(store, "a.flac"), cfg, store, ctx)
        store.set_item_state(store.pending_items()[0]["id"], "dismissed")
        self.assertEqual(jobs.lookup_one([same], self.track(store, "a.flac"), cfg, store, ctx), "dismissed")
        self.assertEqual(store.pending_items(), [])
        other = Fake(Hit("丙", LRC.replace("第", "另"), matched_title="歌名", matched_length=2.0))
        self.assertEqual(jobs.lookup_one([other], self.track(store, "a.flac"), cfg, store, ctx), "found")
        self.assertEqual(len(store.pending_items()), 1)

    def test_the_same_words_from_another_source_stay_dismissed(self):
        store, cfg, ctx = Store(os.path.join(self.d, "s.sqlite")), self.config(), jobs.Ctx()
        jobs.run_scan(store, cfg, ctx)
        jobs.lookup_one([Fake(Hit("乙", LRC, matched_title="歌名", matched_length=2.0))], self.track(store, "a.flac"), cfg, store, ctx)
        store.set_item_state(store.pending_items()[0]["id"], "dismissed")
        retimed = "[00:01.00]作曲 : 某人\n" + LRC.replace(".50]", ".80]").replace("第 24 行", "第 二十四 行")
        self.assertEqual(jobs.lookup_one([Fake(Hit("丙", retimed, matched_title="歌名", matched_length=2.0))], self.track(store, "a.flac"), cfg, store, ctx), "dismissed")
        self.assertEqual(store.pending_items(), [])

    def test_the_source_of_written_lyrics_is_remembered(self):
        store = Store(os.path.join(self.d, "s.sqlite"))
        store.put_item("a.flac", "new", "網易雲", LRC, [], [], 24, "", 0, "")
        store.put_item("a.flac", "cleanup", "現有歌詞", LRC, ["作曲 : 某人"], [], 24, "", 0, "")
        store.put_item("b.flac", "cleanup", "現有歌詞", LRC, ["作曲 : 某人"], [], 24, "", 0, "")
        self.assertEqual(store.written_source("a.flac"), None, "only suggested so far")
        for r in store.db.execute("select id from items").fetchall():
            store.set_item_state(r["id"], "written")
        self.assertEqual((store.written_source("a.flac"), store.written_source("b.flac")), ("網易雲", None), "a cleanup is not where lyrics came from")

    def test_a_title_that_says_instrumental_is_not_looked_up(self):
        store, cfg, ctx = Store(os.path.join(self.d, "s.sqlite")), self.config(), jobs.Ctx()
        jobs.run_scan(store, cfg, ctx)
        for title in ("慢靈魂 (演奏版)", "Luv(sic.) Part 4 (instrumental)", "Luv(sic) (Grand Finale instrumentals)", "Song (Inst.)", "Song - Off Vocal"):
            source = Fake(Hit("乙", LRC, matched_title=title, matched_length=2.0))
            track = dict(self.track(store, "a.flac"), title=title)
            self.assertEqual(jobs.lookup_one([source], track, cfg, store, ctx), "instrumental", title)
            self.assertFalse(hasattr(source, "q"), title)
        for title in ("Instrumental", "回憶 (現場演奏)", "Institute"):
            self.assertEqual(jobs.lookup_one([Fake(Hit("乙", LRC, matched_title=title, matched_length=2.0))], dict(self.track(store, "a.flac"), title=title), cfg, store, ctx), "found", title)

    def test_lyrics_for_a_song_called_instrumental_are_flagged(self):
        store, cfg, ctx = Store(os.path.join(self.d, "s.sqlite")), self.config(), jobs.Ctx()
        jobs.run_scan(store, cfg, ctx)
        found = Fake(Hit("乙", LRC, matched_title="歌名", matched_length=2.0))
        store.save_lookup(self.track(store, "a.flac")["path"], "instrumental", "舊紀錄")
        jobs.lookup_one([found], self.track(store, "a.flac"), cfg, store, ctx)
        jobs.lookup_one([found], self.track(store, "b.mp3"), cfg, store, ctx)
        flagged = {os.path.basename(r["path"]): ["said_instrumental"] in json.loads(r["flags"]) for r in store.pending_items()}
        self.assertEqual(flagged, {"a.flac": True, "b.mp3": False})

    def test_a_no_lyrics_notice_is_not_lyrics(self):
        self.assertFalse(usable("[00:04.96]Metallica------Orion----\n[00:33.97]旋律-----------\n[00:38.97]抱歉   沒歌詞------", 300))

    def test_rescan_keeps_unticked_rows(self):
        store, cfg, ctx = Store(os.path.join(self.d, "s.sqlite")), self.config(), jobs.Ctx()
        audio.write_lyrics(os.path.join(self.lib, "a.flac"), "[00:01.00]作曲 : 某人\n" + LRC, self.backup)
        jobs.run_scan(store, cfg, ctx)
        it = store.pending_items()[0]
        store.set_selected([it["id"]], False)
        jobs.run_scan(store, cfg, ctx)
        again = store.pending_items()[0]
        self.assertEqual((again["id"], again["selected"]), (it["id"], 0))
        self.assertEqual(store.selected_items(), [])

    def test_review_items_survive_a_drive_dropping_out(self):
        store, cfg, ctx = Store(os.path.join(self.d, "s.sqlite")), self.config(), jobs.Ctx()
        jobs.run_scan(store, cfg, ctx)
        path = os.path.join(self.lib, "a.flac")
        jobs.lookup_one([Fake(Hit("乙", LRC, matched_title="歌名", matched_length=2.0))], self.track(store, "a.flac"), cfg, store, ctx)
        away = os.path.join(self.d, "away.flac")
        os.replace(path, away)
        jobs.run_scan(store, cfg, ctx)
        self.assertEqual(store.pending_items(), [])
        self.assertEqual(jobs.run_write(store, cfg, ctx)["stale"], [], "a file that is gone is not even attempted")
        os.replace(away, path)
        jobs.run_scan(store, cfg, ctx)
        self.assertEqual(len(store.pending_items()), 1)
        self.assertEqual(jobs.run_write(store, cfg, ctx)["ok"], 1)

    def test_lyrics_edited_after_lookup_are_not_overwritten(self):
        store, cfg, ctx = Store(os.path.join(self.d, "s.sqlite")), self.config(), jobs.Ctx()
        jobs.run_scan(store, cfg, ctx)
        path = os.path.join(self.lib, "a.flac")
        jobs.lookup_one([Fake(Hit("乙", LRC, matched_title="歌名", matched_length=2.0))], self.track(store, "a.flac"), cfg, store, ctx)
        audio.write_lyrics(path, "我自己打的歌詞", self.backup)
        self.assertEqual(jobs.run_write(store, cfg, ctx)["stale"], [(path, "歌詞已被修改")])
        self.assertEqual(audio.read_info(path)["lyrics"], "我自己打的歌詞")

    def test_failed_write_stays_on_the_list(self):
        store, cfg, ctx = Store(os.path.join(self.d, "s.sqlite")), self.config(), jobs.Ctx()
        jobs.run_scan(store, cfg, ctx)
        path = os.path.join(self.lib, "a.flac")
        jobs.lookup_one([Fake(Hit("乙", LRC, matched_title="歌名", matched_length=2.0))], self.track(store, "a.flac"), cfg, store, ctx)
        with open(path, "rb"):
            res = jobs.run_write(store, cfg, ctx)
        self.assertEqual(len(res["failed"]), 1)
        self.assertEqual(len(store.pending_items()), 1)
        self.assertEqual(jobs.run_write(store, cfg, ctx)["ok"], 1)

    def test_stop_during_writing_is_clean(self):
        store, cfg, _ = Store(os.path.join(self.d, "s.sqlite")), self.config(), jobs.Ctx()
        jobs.run_scan(store, cfg, jobs.Ctx())
        for name in ("a.flac", "b.mp3", "c.mp3"):
            jobs.lookup_one([Fake(Hit("乙", LRC, matched_title="歌名", matched_length=2.0))], self.track(store, name), cfg, store, jobs.Ctx())
        ctx = jobs.Ctx()
        ctx.emit = lambda kind, p: ctx.cancel() if kind == "progress" and p[0] == 1 else None  # pressed while the second file is being written
        res = jobs.run_write(store, cfg, ctx)
        self.assertEqual(res["ok"], 2, "the file in hand is finished, nothing after it is started")
        self.assertEqual(len(store.pending_items()), 1)

    def test_cleanup_flow_and_dismiss_sticks(self):
        store, cfg, ctx = Store(os.path.join(self.d, "s.sqlite")), self.config(), jobs.Ctx()
        path = os.path.join(self.lib, "a.flac")
        audio.write_lyrics(path, "[00:01.00]作曲 : 某人\n" + LRC, self.backup)
        jobs.run_scan(store, cfg, ctx)
        it = store.pending_items()[0]
        self.assertEqual(it["kind"], "cleanup")
        store.set_item_state(it["id"], "dismissed")
        jobs.suggest_cleanups(store, True, True)
        self.assertEqual(store.pending_items(), [])
        store.db.execute("update items set state='pending' where id=?", (it["id"],))
        self.assertEqual(jobs.run_write(store, cfg, ctx)["ok"], 1)
        self.assertEqual(audio.read_info(path)["lyrics"], LRC)
        jobs.run_scan(store, cfg, ctx)
        self.assertEqual(store.pending_items(), [])

    def test_credit_switch(self):
        store, ctx = Store(os.path.join(self.d, "s.sqlite")), jobs.Ctx()
        on, off = self.config(), self.config(remove_credits=False)
        audio.write_lyrics(os.path.join(self.lib, "a.flac"), "[00:01.00]作曲 : 某人\n" + LRC, self.backup)
        jobs.run_scan(store, on, ctx)
        self.assertEqual(len(store.pending_items()), 1)
        self.assertEqual(store.pending_items()[0]["source"], "現有歌詞")
        jobs.run_scan(store, off, ctx)
        self.assertEqual(store.pending_items(), [], "off withdraws the suggestion")
        jobs.run_scan(store, on, ctx)
        self.assertEqual(len(store.pending_items()), 1, "on brings it back")
        jobs.run_scan(store, off, ctx)

        t = store.db.execute("select *, 0 status from tracks where path=?", (os.path.join(self.lib, "b.mp3"),)).fetchone()
        credits_only = "[00:01.00]作曲 : 甲\n[00:02.00]編曲 : 乙\n[00:03.00]混音 : 丙\n[00:04.00]母帶 : 丁"
        self.assertEqual(jobs.lookup_one([Fake(Hit("假來源", credits_only, matched_title="歌名", matched_length=2.0))], t, off, store, ctx), "notfound", "credits alone are not lyrics, kept or not")
        self.assertEqual(jobs.lookup_one([Fake(Hit("假來源", "[00:01.00]作曲 : 甲\n" + LRC, matched_title="歌名", matched_length=2.0))], t, off, store, ctx), "found")
        item = store.pending_items()[0]
        self.assertIn("作曲 : 甲", item["lrc"])
        self.assertEqual(json.loads(item["removed"]), [])

    def test_two_digit_stamps_change_only_the_stamps_that_open_a_line(self):
        raw = "[ti:歌名]\r\n[00:35.188]第一行 [01:02.345] 不是時間\r\n[0:36][00:40.1]第二行\r\n[offset:0]\r\n[00:41.50]第三行"
        self.assertEqual(two_digit_stamps(raw), "[ti:歌名]\r\n[00:35.18]第一行 [01:02.345] 不是時間\r\n[00:36.00][00:40.10]第二行\r\n[offset:0]\r\n[00:41.50]第三行")

    def test_three_digit_stamps_are_suggested_for_review_when_the_option_is_on(self):
        store, ctx = Store(os.path.join(self.d, "s.sqlite")), jobs.Ctx()
        path = os.path.join(self.lib, "a.flac")
        three = LRC.replace(".50]", ".505]")
        audio.write_lyrics(path, "[00:01.000]作曲 : 某人\n" + three, self.backup)
        jobs.run_scan(store, self.config(two_digit_stamps=False), ctx)
        self.assertEqual(store.pending_items()[0]["lrc"], three, "off: only the credit goes, the stamps stay")
        jobs.run_scan(store, self.config(remove_credits=False), ctx)
        it = store.pending_items()[0]
        self.assertEqual((it["lrc"], jobs.action_text(it)), ("[00:01.00]作曲 : 某人\n" + LRC, "時間標籤改成 2 位數（有些播放器只讀得到 2 位數）"))
        jobs.run_scan(store, self.config(), ctx)
        it = store.pending_items()[0]
        self.assertEqual((it["lrc"], jobs.action_text(it)), (LRC, "刪除 1 行製作名單；時間標籤改成 2 位數（有些播放器只讀得到 2 位數）"))
        self.assertEqual(jobs.run_write(store, self.config(), ctx)["ok"], 1)
        self.assertEqual(audio.read_info(path)["lyrics"], LRC)
        jobs.run_scan(store, self.config(), ctx)
        self.assertEqual(store.pending_items(), [])

    def test_two_digit_stamps_reach_the_first_line_after_a_byte_order_mark(self):
        self.assertEqual(two_digit_stamps("\ufeff[00:01.234]一\n[00:02.345]二"), "\ufeff[00:01.23]一\n[00:02.34]二")

    def test_removing_a_credit_cleanup_does_not_hide_the_stamps(self):
        store, ctx = Store(os.path.join(self.d, "s.sqlite")), jobs.Ctx()
        audio.write_lyrics(os.path.join(self.lib, "a.flac"), "[00:01.000]作曲 : 某人\n" + LRC.replace(".50]", ".505]"), self.backup)
        jobs.run_scan(store, self.config(two_digit_stamps=False), ctx)
        store.set_item_state(store.pending_items()[0]["id"], "dismissed")
        jobs.run_scan(store, self.config(two_digit_stamps=False), ctx)
        self.assertEqual(store.pending_items(), [], "the same again stays removed")
        for _ in range(2):
            jobs.run_scan(store, self.config(), ctx)
            self.assertEqual([i["selected"] for i in store.pending_items()], [0], "it takes the credits out too, which was turned down: listed, not ticked")
        jobs.run_scan(store, self.config(remove_credits=False), ctx)
        it = store.pending_items()[0]
        self.assertEqual((it["selected"], it["lrc"]), (1, "[00:01.00]作曲 : 某人\n" + LRC))
        store.set_item_state(it["id"], "dismissed")
        jobs.run_scan(store, self.config(remove_credits=False), ctx)
        self.assertEqual(store.pending_items(), [])

    def test_lyrics_with_nothing_to_clean_are_not_suggested_whatever_their_line_endings(self):
        store, ctx = Store(os.path.join(self.d, "s.sqlite")), jobs.Ctx()
        audio.write_lyrics(os.path.join(self.lib, "a.flac"), LRC.replace("\n", "\r\n") + "\r\n", self.backup)
        jobs.run_scan(store, self.config(), ctx)
        self.assertEqual(store.pending_items(), [])

    def test_credits_in_plain_lyrics_are_suggested_too(self):
        store, ctx = Store(os.path.join(self.d, "s.sqlite")), jobs.Ctx()
        path = os.path.join(self.lib, "a.flac")
        audio.write_lyrics(path, "作詞 : 이루리\n製作人 : 이루리\n어떻게 생각할까\n\n내 마음속까지\n어떻게 말을 할까", self.backup)
        jobs.run_scan(store, self.config(), ctx)
        it = store.pending_items()[0]
        self.assertEqual((it["lrc"], it["lines"], jobs.action_text(it)), ("어떻게 생각할까\n\n내 마음속까지\n어떻게 말을 할까", 3, "刪除 2 行製作名單"))
        self.assertEqual(jobs.run_write(store, self.config(), ctx)["ok"], 1)
        jobs.run_scan(store, self.config(), ctx)
        self.assertEqual((store.track(path)["state"], store.pending_items()), ("plain", []))

    def test_genres_write_then_restore_every_format(self):
        for name in os.listdir(self.lib):
            path = os.path.join(self.lib, name)
            before, pcm, tags = open(path, "rb").read(), self.pcm(path), audio.read_info(path)
            audio.write_genres(path, ["Hip Hop", "Jazz Rap"], self.backup)
            info = audio.read_info(path)
            self.assertEqual(info.pop("genre"), "Hip Hop/Jazz Rap" if name == "c.mp3" else "Hip Hop; Jazz Rap", name)  # ID3v2.3 has no separate values
            tags.pop("genre")
            self.assertEqual(info, tags, "every other tag as it was: " + name)
            self.assertEqual(self.pcm(path), pcm, name)
            self.assertIsNone(audio.restore_file(self.backup.folder, audio.read_index(self.backup.folder)[path]))
            self.assertEqual(open(path, "rb").read(), before, name)

    def tag_album(self, name, album, genre=""):
        path = os.path.join(self.lib, name)
        if name.endswith(".flac"):
            f = FLAC(path)
            f["ALBUM"] = album
            if genre:
                f["GENRE"] = genre
            f.save()
        else:
            t = ID3(path)
            t.add(TALB(encoding=1, text=album))
            if genre:
                t.add(TCON(encoding=1, text=genre))
            t.save(v2_version=t.version[1])

    def test_genres_are_looked_up_once_per_artist_and_written_only_where_missing(self):
        os.makedirs(os.path.join(self.lib, "other"))
        shutil.move(os.path.join(self.lib, "c.mp3"), os.path.join(self.lib, "other", "c.mp3"))
        self.tag_album("a.flac", "專輯")
        self.tag_album("b.mp3", "專輯", genre="Jazz")
        self.tag_album(os.path.join("other", "c.mp3"), "別張")
        store, cfg, ctx = Store(os.path.join(self.d, "s.sqlite")), self.config(), jobs.Ctx()
        jobs.run_scan(store, cfg, ctx)
        store.db.execute("insert into tracks(path,genre) values('elsewhere in the library','Hip-Hop')")
        asked = []

        class MusicBrainz:
            def __init__(self, ctx):
                pass

            def find(self, artist):
                asked.append(("MusicBrainz", artist))

        class Apple:
            def __init__(self, ctx):
                pass

            def find(self, artist):
                asked.append(("Apple", artist))
                return genres.Found(["hip hop", "jazz rap"], "Apple Music", artist)

        with mock.patch.object(genres, "MusicBrainz", MusicBrainz), mock.patch.object(genres, "AppleMusic", Apple):
            self.assertEqual(genres.run_lookup(store, cfg, ctx), {"found": 2})
            self.assertEqual(asked, [("MusicBrainz", "歌手"), ("Apple", "歌手")], "one artist, asked once, Apple Music only when MusicBrainz has nothing")
            self.assertEqual(genres.run_lookup(store, cfg, ctx), {}, "not asked again")
        found = store.albums(["found"])
        self.assertEqual(sorted(found), [self.lib, os.path.join(self.lib, "other")], "every album of the artist")
        self.assertEqual(json.loads(found[self.lib]["genres"]), ["Hip-Hop", "Jazz Rap"], "spelled as the library already spells it")
        logged = []
        result = genres.run_write(store, cfg, jobs.Ctx(lambda kind, payload: logged.append(payload[0]) if kind == "log" else None))
        self.assertEqual((result["ok"], result["failed"], result["stale"]), (2, [], []))
        self.assertEqual(len([line for line in logged if line.startswith("寫入 1/1 首：")]), 2, "a line per album, so a long write shows how it goes")
        self.assertEqual(audio.read_info(os.path.join(self.lib, "a.flac"))["genre"], "Hip-Hop; Jazz Rap")
        self.assertEqual(audio.read_info(os.path.join(self.lib, "b.mp3"))["genre"], "Jazz", "a genre already there is left alone")
        self.assertEqual((store.albums(["found"]), genres.targets(store), genres.targets(store, tagged=True)), ({}, {}, {}), "albums written here are not asked again")
        batch = audio.read_index(result["folder"])
        self.assertEqual(sorted(batch), [os.path.join(self.lib, "a.flac"), os.path.join(self.lib, "other", "c.mp3")], "backed up like lyrics, so Backups can restore it")

    def test_albums_that_have_genres_are_looked_up_again_and_replaced(self):
        for name, genre in (("a.flac", "Jazz"), ("b.mp3", "Rock"), ("c.mp3", "Jazz")):
            self.tag_album(name, "專輯", genre=genre)
        store, cfg, ctx = Store(os.path.join(self.d, "s.sqlite")), self.config(), jobs.Ctx()
        jobs.run_scan(store, cfg, ctx)
        self.assertEqual((len(genres.targets(store)), len(genres.targets(store, tagged=True))), (0, 1))

        class MusicBrainz:
            def __init__(self, ctx):
                pass

            def find(self, artist):
                return genres.Found(["rock"], "MusicBrainz", artist)

        with mock.patch.object(genres, "MusicBrainz", MusicBrainz):
            self.assertEqual(genres.run_lookup(store, cfg, ctx, tagged=True), {"found": 1})
        album = store.albums(["found"])[self.lib]
        self.assertEqual((json.loads(album["flags"]), album["selected"]), ([["replaces"]], 1))
        result = genres.run_write(store, cfg, ctx)
        self.assertEqual((result["ok"], result["stale"]), (2, []), "the song that already says Rock is left alone")
        self.assertEqual([audio.read_info(os.path.join(self.lib, n))["genre"] for n in ("a.flac", "b.mp3", "c.mp3")], ["Rock"] * 3)

    def test_a_song_given_a_genre_meanwhile_is_skipped(self):
        self.tag_album("a.flac", "專輯")
        store, cfg, ctx = Store(os.path.join(self.d, "s.sqlite")), self.config(), jobs.Ctx()
        jobs.run_scan(store, cfg, ctx)
        store.save_album(self.lib, "found", ["Pop"], "手動")
        self.tag_album("a.flac", "專輯", genre="Rock")
        result = genres.run_write(store, cfg, ctx)
        self.assertEqual((result["ok"], [os.path.basename(p) for p, _ in result["stale"]]), (2, ["a.flac"]))
        self.assertEqual(audio.read_info(os.path.join(self.lib, "a.flac"))["genre"], "Rock")

    def test_a_database_from_before_genres_reads_every_file_again(self):
        path = os.path.join(self.d, "old.sqlite")
        c = sqlite3.connect(path)
        c.execute("""create table tracks(path text primary key, ext text, size int, mtime real, artist text, album_artist text, title text, album text,
                     length real, state text, lyrics text, error text, quality text)""")
        c.execute("insert into tracks(path,size,mtime,state) values('a.flac',1,5.0,'none')")
        c.commit()
        c.close()
        store = Store(path)
        self.addCleanup(store.db.close)
        self.assertEqual(dict(store.db.execute("select mtime,genre from tracks").fetchone()), {"mtime": 0, "genre": ""})

    def test_genres_found_on_qq_music_and_not_written_are_looked_up_again(self):
        path = os.path.join(self.d, "s.sqlite")
        store = Store(path)
        store.save_album("a", "found", ["Pop"], "QQ 音樂")
        store.save_album("b", "written", ["Pop"], "QQ 音樂")
        store.save_album("c", "found", ["Rock"], "MusicBrainz")
        store.db.close()
        store = Store(path)
        self.addCleanup(store.db.close)
        self.assertEqual(sorted(store.albums(["found", "written"])), ["b", "c"])


class GenreSources(unittest.TestCase):
    def answers(self, replies):
        """Canned answers by a piece of the URL asked for."""
        def get(url, **headers):
            return next((r for part, r in replies.items() if part in urllib.parse.unquote(url)), None)
        return mock.patch.object(genres, "_get_json", get)

    def test_spelling(self):
        known = {"hip hop": "Hip-Hop"}
        self.assertEqual([genres.spell(g, known) for g in ("hip hop", "r&b", "children's music", "edm", "lo-fi", "singer-songwriter", "drum and bass", "Rock")],
                         ["Hip-Hop", "R&B", "Children's Music", "EDM", "Lo-Fi", "Singer-Songwriter", "Drum and Bass", "Rock"])

    def test_musicbrainz_by_artist(self):
        dua = {"name": "Dua Lipa", "sort-name": "Lipa, Dua", "tags": [{"name": "pop", "count": 10}]}
        egg = {"name": "蛋堡", "sort-name": "Soft Lipa", "aliases": [{"name": "Soft Lipa"}], "tags": [{"name": "seen live", "count": 3}, {"name": "hip hop", "count": 1}, {"name": "jazz rap", "count": 0}]}
        girl = {"name": "Girl", "sort-name": "Girl", "tags": [{"name": "rock", "count": 4}]}
        mb = genres.MusicBrainz(jobs.Ctx())
        mb.lim.delay = 0
        mb.genre_names = {"pop", "hip hop", "jazz rap", "rock"}
        with self.answers({"artist?": {"artists": [dua, egg, girl]}}):
            found = mb.find("蛋堡 Soft Lipa")
            self.assertIsNone(mb.find("TV Girl"), "every word of the tag has to be in the artist's names")
        self.assertEqual((found.genres, found.matched), (["hip hop"], "蛋堡"), "only tags that are genres, and none without a vote")
        egg["tags"] = [{"name": "seen live", "count": 3}]
        with self.answers({"artist?": {"artists": [egg]}}):
            self.assertIsNone(mb.find("蛋堡"))

    def test_apple_music_by_artist(self):
        apple = genres.AppleMusic(jobs.Ctx())
        apple.lim.delay = 0
        album = lambda artist, genre: {"artistName": artist, "primaryGenreName": genre}
        results = [album("deca joins", "Indie Rock"), album("deca joins", "Mandopop"), album("deca joins", "Mandopop"), album("deca joins", "Mandopop"),
                   album("deca joins & 陳嫺靜", "Indie Rock"), album("deca joins", "Rock & Roll"), album("Hue Thompson", "Country"), album("Hue Thompson", "Country"),
                   album("傷心欲絕", "Indie Rock"), album("傷心欲絕", "Chinese Alt"), album("陳綺貞", "Mandopop")]
        with self.answers({"itunes": {"results": results}}):
            self.assertEqual(apple.find("deca joins").genres, ["Indie Rock"], "most albums' genre; Mandopop says where, not how it sounds")
            self.assertEqual(apple.find("傷心欲絕").genres, ["Indie Rock", "Chinese Alt"], "a tie keeps both")
            self.assertIsNone(apple.find("陳綺貞"), "only Mandopop")
            self.assertIsNone(apple.find("hue"), "Hue Thompson is someone else")
        results = [album("Earth", "Metal"), album("Earth", "Metal"), album("Earth, Wind & Fire", "R&B/Soul"), album("蛋堡", "Hip-Hop")]
        with self.answers({"itunes": {"results": results}}):
            self.assertEqual(apple.find("Earth, Wind & Fire").genres, ["R&B/Soul"], "one act, not Earth and two others")
            self.assertEqual(apple.find("蛋堡 Soft Lipa").genres, ["Hip-Hop"], "tagged in two scripts, listed in one")
            self.assertEqual(apple.find("蛋堡; 某人").genres, ["Hip-Hop"], "the lead artist when the whole tag is no act")


if __name__ == "__main__":
    unittest.main()
