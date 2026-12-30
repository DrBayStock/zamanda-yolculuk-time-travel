# Lisans: GPL-3.0 (LICENSE dosyasına bak)
"""Oyun Modu için kurulu oyunları bulur: Steam, Heroic (Epic Games, GOG, Amazon), Lutris ve kısayolu olan oyunlar.

Kitaplıkta olup henüz yüklenmemiş oyunları ("yuklu": False), Steam'e elle eklenen Steam dışı oyunları, itch ve Bottles oyunlarını da gösterir.
Yalnız okur, oyunların ve mağazaların hiçbir dosyasını değiştirmez, internete çıkmaz.
Denemek için:  python3 oyunlar.py
"""
import hashlib
import json
import os
import re
import shutil
import sqlite3
import struct
from pathlib import Path

import magazalar

# Steam'in oyun olmayan parçaları
ARAC = re.compile(r"^(Proton\b|Steam Linux Runtime|Steamworks Common|SteamVR$|Steam Controller)", re.I)
MAGAZA = re.compile(r"\b(steam|heroic|lutris|bottles|epic ?games|itch|gog galaxy|battle\.net|ubisoft connect|ea app|ea desktop|"
                    r"rockstar games launcher|minecraft launcher|prism ?launcher|retroarch|gamehub|cartridges|playnite)\b", re.I)
HEROIC = {"legendary": "Epic Games", "gog": "GOG", "nile": "Amazon Games", "sideload": "Heroic"}


def _metin(y):
    try:
        return Path(y).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


def _json(y):
    try:
        return json.loads(_metin(y) or "null")
    except ValueError:
        return None


def _vdf(metin, ad):
    m = re.search(r'"%s"\s+"((?:[^"\\]|\\.)*)"' % re.escape(ad), metin, re.I)
    return m[1].replace('\\"', '"').replace("\\\\", "\\") if m else ""


def _sayi(x):
    try:
        return max(0, int(float(x or 0)))
    except (TypeError, ValueError):
        return 0


def steam_kokleri(ev):
    l = []
    for k in (ev / ".local/share/Steam", ev / ".steam/steam", ev / ".var/app/com.valvesoftware.Steam/.local/share/Steam",
              ev / "snap/steam/common/.local/share/Steam"):
        if (k / "steamapps").is_dir() and k.resolve() not in [x.resolve() for x in l]:
            l.append(k)
    return l


def _steam_kapak(kok, no):
    d = kok / "appcache/librarycache"
    l = [d / f"{no}_library_600x900.jpg", d / str(no) / "library_600x900.jpg"]
    if (d / str(no)).is_dir():  # yeni düzende kapak alt klasörde durabilir
        l += sorted((d / str(no)).glob("*/library_600x900.jpg")) + sorted((d / str(no)).glob("*/library_capsule.jpg"))
    l += [d / f"{no}_header.jpg", d / str(no) / "header.jpg", d / str(no) / "library_header.jpg"]
    return next((str(y) for y in l if y.is_file()), "")


def _steam_genis(kok, no):
    """Arka planda gösterilen yatay resim."""
    d = kok / "appcache/librarycache"
    l = [d / f"{no}_library_hero.jpg", d / str(no) / "library_hero.jpg"]
    if (d / str(no)).is_dir():
        l += sorted((d / str(no)).glob("*/library_hero.jpg"))
    return next((str(y) for y in l if y.is_file()), "")


def _ikili(v, i, ad):
    """Steam'in ikili VDF'si. ad(v, i) -> (anahtar, yeni yer). Sözlük ve yeni yer döner."""
    s = {}
    while i < len(v):
        t = v[i]
        i += 1
        if t == 8:
            break
        k, i = ad(v, i)
        if t == 0:
            s[k], i = _ikili(v, i, ad)
        elif t == 1:
            j = v.index(b"\0", i)
            s[k], i = v[i:j].decode("utf-8", "replace"), j + 1
        elif t in (2, 3, 4, 6):
            s[k], i = struct.unpack_from("<I", v, i)[0], i + 4
        elif t in (7, 10):
            s[k], i = struct.unpack_from("<Q", v, i)[0], i + 8
        elif t == 5:
            j = i
            while v[j:j + 2] != b"\0\0":
                j += 2
            s[k], i = v[i:j].decode("utf-16-le", "replace"), j + 2
        else:
            raise ValueError("bilinmeyen VDF türü")
    return s, i


def _duz_ad(v, i):
    j = v.index(b"\0", i)
    return v[i:j].decode("utf-8", "replace"), j + 1


def _appinfo(yol, istenen):
    """{no: (ad, tür)}: Steam'in uygulama bilgisi. Büyük dosyadır, yalnız istenen uygulamalar okunur."""
    s = {}
    try:
        with open(yol, "rb") as f:
            sihir, _ = struct.unpack("<II", f.read(8))
            surum = sihir & 0xff
            if sihir >> 8 != 0x075644 or surum not in (0x27, 0x28, 0x29):
                return s
            ad = _duz_ad
            if surum == 0x29:  # anahtarlar dosyanın sonundaki tabloda
                yer = struct.unpack("<q", f.read(8))[0]
                don = f.tell()
                f.seek(yer)
                n = struct.unpack("<I", f.read(4))[0]
                T = f.read().split(b"\0")[:n]
                f.seek(don)

                def ad(v, i):
                    return T[struct.unpack_from("<I", v, i)[0]].decode("utf-8", "replace"), i + 4
            bas = 40 if surum == 0x27 else 60
            while len(b := f.read(8)) == 8:
                no, boy = struct.unpack("<II", b)
                if not no:
                    break
                if no not in istenen:
                    f.seek(boy, 1)
                    continue
                v = f.read(boy)
                try:
                    q = _ikili(v, bas, ad)[0].get("appinfo", {}).get("common", {})
                    s[no] = str(q.get("name") or ""), str(q.get("type") or "").lower()
                except (ValueError, IndexError, struct.error, AttributeError):
                    pass
    except (OSError, struct.error):
        pass
    return s


def _steam_kitaplik(kok, oy):
    """Yüklü olmayan ama kitaplıkta görünen oyunların numaraları: kapağı indirilmiş ya da daha önce oynanmış olanlar."""
    s = {int(k) for k in oy}
    try:
        for y in (kok / "appcache/librarycache").iterdir():
            m = re.match(r"(\d{1,10})(?:_library_600x900\.jpg)?$", y.name)
            if m:
                s.add(int(m[1]))
    except OSError:
        pass
    return s


def _steam_disi(kok):
    """Steam'e elle eklenen Steam dışı oyunlar."""
    s = {}
    for y in sorted(kok.glob("userdata/*/config/shortcuts.vdf")):
        try:
            l = _ikili(y.read_bytes(), 0, _duz_ad)[0]
        except (OSError, ValueError, IndexError, struct.error):
            continue
        l = {k.lower(): v for k, v in l.items()}.get("shortcuts")
        for q in (l.values() if isinstance(l, dict) else ()):
            if not isinstance(q, dict):
                continue
            q = {k.lower(): v for k, v in q.items()}
            no, ad = _sayi(q.get("appid")), str(q.get("appname") or "").strip()
            if not no or not ad or q.get("ishidden"):
                continue
            g = y.parent / "grid"
            bul = lambda son: next((str(g / f"{no}{son}.{u}") for u in ("png", "jpg", "jpeg") if (g / f"{no}{son}.{u}").is_file()), "")
            s[f"steamdisi-{no}"] = {"ad": ad, "kay": "Steam", "kapak": bul("p") or bul(""), "genis": bul("_hero"), "son": _sayi(q.get("lastplaytime")), "dk": 0,
                                    "ac": ["steam", f"steam://rungameid/{no << 32 | 0x02000000}"], "pencere": f"steam_app_{no}"}
    return s


def _steam_oynama(kok):
    """{oyun: (son oynama, dakika)}: Steam'in kendi kaydından."""
    s = {}
    for y in sorted(kok.glob("userdata/*/config/localconfig.vdf")):
        for m in re.finditer(r'"(\d{1,10})"\s*\{([^{}]*)', _metin(y)):
            son, dk = _sayi(_vdf(m[2], "LastPlayed")), _sayi(_vdf(m[2], "Playtime"))
            if son or dk:
                e = s.get(m[1], (0, 0))
                s[m[1]] = (max(son, e[0]), max(dk, e[1]))
    return s


def steam(ev):
    sonuc = {}
    for kok in steam_kokleri(ev):
        kitaplik = [kok]
        for ad in ("steamapps/libraryfolders.vdf", "config/libraryfolders.vdf"):
            for y in re.findall(r'"path"\s+"((?:[^"\\]|\\.)*)"', _metin(kok / ad)):
                y = Path(y.replace("\\\\", "\\"))
                if y not in kitaplik:
                    kitaplik.append(y)
        oy = _steam_oynama(kok)
        for k in kitaplik:
            try:
                l = sorted((k / "steamapps").glob("appmanifest_*.acf"))
            except OSError:
                continue
            for y in l:
                t = _metin(y)
                no, ad = _vdf(t, "appid"), _vdf(t, "name")
                if not no.isdigit() or not ad or ARAC.search(ad) or not _sayi(_vdf(t, "StateFlags")) & 4:
                    continue  # 4: bütünüyle inmiş
                son, dk = oy.get(no, (0, 0))
                sonuc["steam-" + no] = {"ad": ad, "kay": "Steam", "kapak": _steam_kapak(kok, no), "genis": _steam_genis(kok, no),
                                        "son": max(son, _sayi(_vdf(t, "LastPlayed"))), "dk": dk,
                                        "ac": ["steam", "steam://rungameid/" + no], "pencere": "steam_app_" + no,
                                        "flatpak": "com.valvesoftware.Steam" if ".var/app" in str(kok) else ""}
        fp = "com.valvesoftware.Steam" if ".var/app" in str(kok) else ""
        for k, q in _steam_disi(kok).items():
            sonuc[k] = q | {"flatpak": fp}
        var = {int(k[6:]) for k in sonuc if k.startswith("steam-")}
        for no, (ad, tur) in _appinfo(kok / "appcache/appinfo.vdf", _steam_kitaplik(kok, oy) - var).items():
            if ad and tur == "game" and not ARAC.search(ad):
                son, dk = oy.get(str(no), (0, 0))
                sonuc[f"steam-{no}"] = {"ad": ad, "kay": "Steam", "kapak": _steam_kapak(kok, no), "genis": _steam_genis(kok, no), "son": son, "dk": dk,
                                        "ac": ["steam", f"steam://install/{no}"], "pencere": "", "flatpak": fp, "yuklu": False}
    return sonuc


def heroic(ev):
    sonuc = {}
    for kok, fp in ((ev / ".config/heroic", ""), (ev / ".var/app/com.heroicgameslauncher.hgl/config/heroic", "com.heroicgameslauncher.hgl")):
        if not kok.is_dir():
            continue
        sure = _json(kok / "store/timestamp.json") or {}
        bas, uz, resim = {}, [], {}
        for d in ("store_cache", "lib-cache"):
            for y in (kok / d).glob("*_library.json"):
                v = _json(y) or {}
                for q in v.get("library") or v.get("games") or [] if isinstance(v, dict) else []:
                    if isinstance(q, dict) and q.get("app_name"):
                        bas[str(q["app_name"])] = str(q.get("title") or "")
                        i = q.get("install") if isinstance(q.get("install"), dict) else {}
                        if not q.get("is_installed") and not i.get("is_dlc") and not q.get("is_dlc") and q.get("title"):
                            uz.append((str(q.get("runner") or y.name.split("_")[0]), str(q["app_name"]), str(q["title"]), str(q.get("art_square") or "")))
                        resim[str(q["app_name"])] = str(q.get("art_square") or "")
        l = []
        v = _json(kok / "legendaryConfig/legendary/installed.json")
        if isinstance(v, dict):
            l += [("legendary", k, q.get("title")) for k, q in v.items() if isinstance(q, dict) and not q.get("is_dlc")]
        for ad, yol in (("gog", "gog_store/installed.json"), ("nile", "nile_config/nile/installed.json")):
            v = _json(kok / yol)
            v = v.get("installed") if isinstance(v, dict) else v
            l += [(ad, q.get("appName") or q.get("id"), q.get("title")) for q in v or [] if isinstance(q, dict) and not q.get("is_dlc")]
        v = _json(kok / "sideload_apps/library.json")
        l += [("sideload", q.get("app_name"), q.get("title")) for q in (v or {}).get("games", []) if isinstance(q, dict)] if isinstance(v, dict) else []
        for tur, no, ad in l:
            no = str(no or "")
            if not re.fullmatch(r"[\w.-]{1,80}", no):
                continue
            s = sure.get(no) if isinstance(sure, dict) else None
            s = s if isinstance(s, dict) else {}
            sonuc[f"heroic-{tur}-{no}"] = {"ad": str(ad or bas.get(no) or no), "kay": HEROIC[tur], "kapak": _heroic_kapak(kok, resim.get(no)), "son": _tarih(s.get("lastPlayed")),
                                           "dk": _sayi(s.get("totalPlayed")), "ac": ["heroic", f"heroic://launch/{tur}/{no}"], "pencere": "", "flatpak": fp}
        for tur, no, ad, r in uz:  # Heroic yüklü olmayan oyunu açarken kurmayı önerir
            if tur in HEROIC and re.fullmatch(r"[\w.-]{1,80}", no) and f"heroic-{tur}-{no}" not in sonuc:
                sonuc[f"heroic-{tur}-{no}"] = {"ad": ad, "kay": HEROIC[tur], "kapak": _heroic_kapak(kok, r), "son": 0, "dk": 0,
                                               "ac": ["heroic", f"heroic://launch/{tur}/{no}"], "pencere": "", "flatpak": fp, "yuklu": False}
    return sonuc


def _heroic_kapak(kok, adres):
    """Heroic indirdiği kapakları adresinin özetiyle saklar."""
    for a in (adres, f"{adres}?h=400&resize=1&w=300") if adres else ():
        y = kok / "images-cache" / hashlib.sha256(a.encode()).hexdigest()
        if y.is_file():
            return str(y)
    return ""


def _tarih(s):
    from datetime import datetime
    try:
        return int(datetime.fromisoformat(str(s).replace("Z", "+00:00")).timestamp())
    except ValueError:
        return 0


def lutris(ev):
    sonuc = {}
    for kok, fp in ((ev / ".local/share/lutris", ""), (ev / ".var/app/net.lutris.Lutris/data/lutris", "net.lutris.Lutris")):
        vt = kok / "pga.db"
        if not vt.is_file():
            continue
        try:
            b = sqlite3.connect(f"file:{vt}?mode=ro", uri=True, timeout=1)
            try:
                b.row_factory = sqlite3.Row
                satir = [dict(r) for r in b.execute("select * from games")]
            finally:
                b.close()
        except sqlite3.Error:
            continue
        for q in satir:
            slug = str(q.get("slug") or "")
            kapak = next((str(y) for d in ("coverart", "banners") for u in ("jpg", "png")
                          for y in (kok / d / f"{slug}.{u}", ev / ".cache/lutris" / d / f"{slug}.{u}") if slug and y.is_file()), "")
            sonuc[f"lutris-{q['id']}"] = {"ad": str(q.get("name") or slug), "kay": "Lutris", "kapak": kapak, "son": _sayi(q.get("lastplayed")),
                                          "dk": int(float(q.get("playtime") or 0) * 60) if str(q.get("playtime") or "0").replace(".", "", 1).isdigit() else 0,
                                          "ac": ["lutris", f"lutris:rungameid/{q['id']}"], "pencere": "", "flatpak": fp}
            if not q.get("installed"):
                if slug:
                    sonuc[f"lutris-{q['id']}"] |= {"ac": ["lutris", f"lutris:{slug}"], "yuklu": False}
                else:
                    del sonuc[f"lutris-{q['id']}"]
    return sonuc


def itch(ev):
    sonuc = {}
    for kok, fp in ((ev / ".config/itch", ""), (ev / ".var/app/io.itch.itch/config/itch", "io.itch.itch")):
        vt = kok / "db/butler.db"
        if not vt.is_file():
            continue
        try:
            b = sqlite3.connect(f"file:{vt}?mode=ro", uri=True, timeout=1)
            try:
                b.row_factory = sqlite3.Row
                var = set()
                for q in map(dict, b.execute("select c.*, g.title as oyun_adi from caves c join games g on g.id=c.game_id")):
                    var.add(q["game_id"])
                    sonuc[f"itch-{q['id']}"] = {"ad": str(q["oyun_adi"]), "kay": "itch.io", "kapak": "", "son": _tarih(q.get("last_touched_at")), "dk": _sayi(q.get("seconds_run")) // 60,
                                                "ac": ["itch", f"itch://caves/{q['id']}/launch"], "pencere": "", "flatpak": fp}
                for q in map(dict, b.execute("select distinct g.id, g.title from download_keys d join games g on g.id=d.game_id")):
                    if q["id"] not in var:
                        sonuc[f"itch-oyun-{q['id']}"] = {"ad": str(q["title"]), "kay": "itch.io", "kapak": "", "son": 0, "dk": 0,
                                                         "ac": ["itch", f"itch://games/{q['id']}"], "pencere": "", "flatpak": fp, "yuklu": False}
            finally:
                b.close()
        except sqlite3.Error:
            continue
    return sonuc


def bottles(ev):
    """Bottles kitaplığına eklenen Windows programları."""
    sonuc = {}
    for kok, fp in ((ev / ".var/app/com.usebottles.bottles/data/bottles", "com.usebottles.bottles"), (ev / ".local/share/bottles", "")):
        m = _metin(kok / "library.yml")
        for no, b in re.findall(r"(?m)^(['\"]?[\w-]+['\"]?):[ ]*\n((?:[ ]+.*\n?)+)", m):
            al = lambda ad, metin: next((x.strip().strip("'\"") for x in re.findall(rf"(?m)^[ ]+{ad}:[ ]*(.+)$", metin)), "")
            sise = re.search(r"(?m)^([ ]+)bottle:[ ]*\n((?:\1[ ]+.*\n?)+)", b)
            kb = al("name", sise[2]) if sise else ""
            ad = al("name", b.replace(sise[0], "") if sise else b)
            if kb and ad and not (kb + ad).startswith("-"):
                sonuc["bottles-" + no.strip("'\"")] = {"ad": ad, "kay": "Bottles", "kapak": "", "son": 0, "dk": 0, "pencere": "", "flatpak": fp,
                                                     "komut": (["flatpak", "run", "--command=bottles-cli", fp] if fp else ["bottles-cli"]) + ["run", "-b", kb, "-p", ad]}
    return sonuc


def ekli(l):
    """Kullanıcının kendi eklediği programlar ve dosyalar."""
    s = {}
    for q in l if isinstance(l, list) else ():
        if isinstance(q, dict) and q.get("k") and q.get("ad") and (q.get("prog") or q.get("yol")):
            s[str(q["k"])] = {"tur": "oyun", "ad": str(q["ad"])[:120], "kay": "", "kapak": "", "son": _sayi(q.get("son")), "dk": 0, "ekli": True,
                              "prog": str(q.get("prog") or ""), **({"yol": str(q["yol"])} if q.get("yol") else {})}
    return s


def dosya_komut(yol):
    """(komut, hata): eklenen dosya nasıl açılır."""
    y = Path(yol)
    if not y.is_file():
        return None, "Bulunamadı, silinmiş ya da taşınmış olabilir."
    u = y.suffix.lower()
    if u in (".exe", ".msi", ".bat"):
        w = shutil.which("wine")
        return ([w, "start", "/unix", str(y)], "") if w else (None, "Wine kurulu değil.")
    if u == ".desktop":
        return ["gio", "launch", str(y)], ""
    if os.access(y, os.X_OK):
        return [str(y)], ""
    if u == ".sh":
        return ["bash", str(y)], ""
    return None, "Dosyanın çalıştırma izni yok."


def _sade(s):
    return re.sub(r"[^\w]", "", s.casefold())


def tara(prog, ev=None, eklenen=()):
    """prog: programlar.tara() sonucu. {anahtar: oyun} döndürür; "tur" oyun ya da magaza."""
    ev = Path(ev or Path.home())
    s = {}
    for f in (steam, heroic, lutris, itch, bottles):
        try:
            s |= f(ev)
        except Exception as h:  # bir kaynağın kaydı bozuksa ötekiler yine görünsün
            print("Oyunlar okunamadı:", f.__name__, h)
    pen, adlar = {q["pencere"] for q in s.values() if q["pencere"]}, {_sade(q["ad"]) for q in s.values() if q.get("yuklu", True)}
    # bir mağazada yüklü olan oyun ötekinde "yüklenebilir" diye bir daha çıkmasın
    s = {k: q for k, q in s.items() if q.get("yuklu", True) or _sade(q["ad"]) not in adlar}
    for q in s.values():
        q["tur"] = "oyun"
    for p in prog.values():
        mag = bool(MAGAZA.search(p["ad"]) or re.search(r"heroicgameslauncher|valvesoftware\.Steam$|net\.lutris|usebottles", p["id"], re.I))
        if mag and not p.get("pencere", "").startswith("steam_app_"):
            s["prog-" + p["id"]] = {"tur": "magaza", "ad": p["ad"], "kay": "", "kapak": "", "son": 0, "dk": 0, "prog": p["id"]}
        elif (p.get("oyun") or p["grup"] == "Oyunlar") and p.get("pencere") not in pen and _sade(p["ad"]) not in adlar:
            s["prog-" + p["id"]] = {"tur": "oyun", "ad": p["ad"], "kay": "", "kapak": "", "son": 0, "dk": 0, "prog": p["id"]}
    e = ekli(eklenen)
    ep = {q["prog"] for q in e.values() if q["prog"]}
    return {k: q for k, q in s.items() if not (q["tur"] == "oyun" and q.get("prog") in ep)} | e


def komut(q):
    """Oyunu kendi mağazası üzerinden açan komut; mağaza bulunamazsa boş."""
    if q.get("komut"):
        return q["komut"] if shutil.which(q["komut"][0]) else []
    ad, adres = q["ac"]
    if q["flatpak"] and shutil.which("flatpak"):
        return ["flatpak", "run", q["flatpak"], adres]
    if magazalar.bul(ad):
        return [magazalar.bul(ad), adres]
    return ["xdg-open", adres] if shutil.which("xdg-open") else []


if __name__ == "__main__":
    import programlar
    for k, q in sorted(tara(programlar.tara()).items(), key=lambda x: (x[1]["tur"], x[1]["ad"].casefold())):
        print(f'{q["tur"]:7} {q["ad"]}  [{q["kay"] or k}]  {q["dk"]} dk  {"kapaklı" if q["kapak"] else ""}{"" if q.get("yuklu", True) else "  (yüklü değil)"}')
