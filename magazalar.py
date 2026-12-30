# Lisans: GPL-3.0 (LICENSE dosyasına bak)
"""Oyun Modu: oyun platformlarını tek tıkla kurar. Yalnız kullanıcının seçtiği kurulur.

Kullanıcı iki yoldan birini seçer: "resmi" yapımcının kendi sunucusundan iner (DOGRUDAN), "flathub" Flatpak deposundan.
Biri olmazsa kendiliğinden ötekine geçilmez. Bottles'ın yapımcısı yalnız Flathub'da, GeForce NOW yalnız NVIDIA deposunda yayımlar.
resmi=False: Flathub paketini topluluk hazırlıyor, ekranda da yazar.
Hepsi kullanıcının kendi klasörüne kurulur. Parola yalnız Steam'in ya da Lutris'in istediği sistem paketleri eksikse sorulur.
Adresler buradan başka yerden alınmaz.
"""
import base64
import ctypes
import ctypes.util
import hashlib
import json
import os
import platform
import pty
import re
import select
import shutil
import subprocess
import tarfile
import tempfile
import threading
import time
import urllib.error
import urllib.request
import zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import paket
import sistem
from sistem import VERI

FLATHUB = "https://dl.flathub.org/repo/flathub.flatpakrepo"
GFN = "https://international.download.nvidia.com/GFNLinux/flatpak/geforcenow.flatpakrepo"
L = {
    "steam": ("Steam", "com.valvesoftware.Steam", False, "https://store.steampowered.com/about/", ("steam",)),
    "heroic": ("Heroic (Epic Games, GOG, Amazon)", "com.heroicgameslauncher.hgl", True, "https://heroicgameslauncher.com/downloads", ("heroic",)),
    "lutris": ("Lutris", "net.lutris.Lutris", True, "https://lutris.net/downloads", ("lutris",)),
    "bottles": ("Bottles", "com.usebottles.bottles", True, "https://usebottles.com", ("bottles",)),
    "itch": ("itch.io", "io.itch.itch", False, "https://itch.io/app", ("itch",)),
    "prism": ("Prism Launcher (Minecraft)", "org.prismlauncher.PrismLauncher", True, "https://prismlauncher.org/download/", ("prismlauncher",)),
    "retroarch": ("RetroArch", "org.libretro.RetroArch", True, "https://www.retroarch.com", ("retroarch",)),
    "gfn": ("GeForce NOW", "com.nvidia.geforcenow", True, "https://www.nvidia.com/geforce-now/", ()),
}
STEAM = "https://repo.steampowered.com/steam/archive/stable/"
ITCH = "https://broth.itch.zone/itch-setup/linux-amd64/LATEST/archive/default"
HEROIC = "https://api.github.com/repos/Heroic-Games-Launcher/HeroicGamesLauncher/releases/latest"
PRISM = "https://api.github.com/repos/PrismLauncher/PrismLauncher/releases/latest"
LUTRIS = "https://lutris.net/downloads"
RETRO = "https://buildbot.libretro.com/stable/"
DOGRUDAN = {"steam": "Valve", "itch": "itch.io", "heroic": "Heroic", "lutris": "lutris.net", "prism": "Prism Launcher", "retroarch": "libretro"}
YER, KAYIT = VERI / "platform", VERI / "platform.json"
KUT32 = {
    "dnf": ["dnf", "install", "-y", "glibc.i686", "libstdc++.i686", "mesa-libGL.i686", "mesa-dri-drivers.i686", "mesa-vulkan-drivers.i686"],
    "apt": ["/bin/sh", "-c", "dpkg --add-architecture i386 && apt-get update && apt-get install -y libc6:i386 libstdc++6:i386 libgl1:i386 libgl1-mesa-dri:i386 mesa-vulkan-drivers:i386"],
    "pacman": ["pacman", "-S", "--needed", "--noconfirm", "lib32-glibc", "lib32-gcc-libs", "lib32-libglvnd", "lib32-mesa"],
    "zypper": ["zypper", "--non-interactive", "install", "glibc-32bit", "libstdc++6-32bit", "Mesa-libGL1-32bit", "Mesa-dri-32bit"],
}
LUT = {
    "dnf": ["dnf", "install", "-y", *"python3-gobject python3-pyyaml python3-requests python3-pillow python3-lxml python3-distro python3-cairo python3-dbus gtk3 webkit2gtk4.1 psmisc cabextract".split()],
    "apt": ["apt-get", "install", "-y", *"python3-gi python3-gi-cairo python3-yaml python3-requests python3-pil python3-lxml python3-distro python3-dbus gir1.2-gtk-3.0 gir1.2-webkit2-4.1 gir1.2-notify-0.7 psmisc cabextract".split()],
    "pacman": ["pacman", "-S", "--needed", "--noconfirm", *"python-gobject python-yaml python-requests python-pillow python-lxml python-distro python-cairo python-dbus gtk3 webkit2gtk-4.1 psmisc cabextract".split()],
    "zypper": ["zypper", "--non-interactive", "install", *"python3-gobject python3-gobject-Gdk python3-PyYAML python3-requests python3-Pillow python3-lxml python3-distro python3-pycairo python3-dbus-python typelib-1_0-Gtk-3_0 typelib-1_0-WebKit2-4_1 psmisc cabextract".split()],
}
YERGB = {"steam": 1.5, "itch": .7, "heroic": .8, "lutris": .2, "prism": .6, "retroarch": .8}  # kurulum için gereken boş yer; ötekiler 2 GB
DOLU = "Diskte yer kalmadığı için dosya kaydedilemedi.\nÇöp kutusunu boşaltıp yeniden dene."
YUZDE = re.compile(rb"(\d{1,3})%")
SIRA = re.compile(rb"(\d+)/(\d+)")


KIMLIK = re.compile(r"[A-Za-z][A-Za-z0-9_-]*(\.[A-Za-z0-9_-]+){2,}")
DOSYA = {  # kurulum dosyası uzantısı: (paket yöneticisi, komut)
    ".rpm": {"dnf": ["dnf", "install", "-y"], "zypper": ["zypper", "--non-interactive", "install"]},
    ".deb": {"apt": ["apt-get", "install", "-y"]},
    ".zst": {"pacman": ["pacman", "-U", "--noconfirm"]},
}


def ara(q, prog):
    """Flathub'da program arar; simgeler sayfaya gömülü gelir."""
    try:
        i = urllib.request.Request("https://flathub.org/api/v2/search", json.dumps({"query": q[:80]}).encode(),
                                   {"Content-Type": "application/json", "User-Agent": "ZamandaYolculuk/1"})
        with urllib.request.urlopen(i, timeout=15) as c:
            h = json.loads(c.read(8_000_000)).get("hits", [])
    except (OSError, ValueError):
        return {"hata": "İnternete ulaşılamadı."}
    # paketle ya da resmî siteden kurulanın kimliği başkadır, adı aynıdır
    adlar = {p["ad"].casefold() for p in prog.values()}
    l = [{"id": x["app_id"], "ad": str(x.get("name"))[:80], "ozet": str(x.get("summary") or "")[:120], "ikon": str(x.get("icon") or ""),
          "resmi": bool(x.get("verification_verified")), "yuklu": x["app_id"] in prog or str(x.get("name")).casefold() in adlar}
         for x in h if x.get("type") in ("desktop-application", "desktop") and KIMLIK.fullmatch(str(x.get("app_id")))][:24]

    def simge(x):
        u = x.pop("ikon")
        if not u.startswith("https://dl.flathub.org/"):
            return
        try:
            with urllib.request.urlopen(u, timeout=8) as c:
                b = c.read(300_000)
            if b[:4] == b"\x89PNG":
                x["img"] = "data:image/png;base64," + base64.b64encode(b).decode()
        except (OSError, ValueError):
            pass
    with ThreadPoolExecutor(8) as p:
        list(p.map(simge, l))
    return {"l": l}


def ORTAM():
    return sistem.ORTAM | {"LC_ALL": "C.UTF-8", "TERM": "xterm"}


class Durdu(Exception):
    """Kullanıcı kurulumdan vazgeçti."""


class Olmaz(Exception):
    """Resmî paket bu bilgisayara kurulamıyor; kullanıcıya Flathub önerilir."""


def bul(ad):
    """Programın yolu; ~/.local/bin PATH'te olmasa da bulunur."""
    y = Path.home() / ".local/bin" / ad
    return shutil.which(ad) or (str(y) if os.access(y, os.X_OK) else "")


def _kutuphaneler():
    try:
        return subprocess.run([shutil.which("ldconfig") or "/sbin/ldconfig", "-p"], capture_output=True, text=True, timeout=20).stdout
    except (OSError, subprocess.SubprocessError):
        return ""


def _kum_havuzu():
    """Tarayıcı tabanlı programların korumalı alanı açılabiliyor mu (yeni Ubuntu paketsiz programlara kapatır)."""
    try:
        return Path("/proc/sys/kernel/apparmor_restrict_unprivileged_userns").read_text().strip() != "1"
    except OSError:
        return True


def dogrudan(k):
    if k not in DOGRUDAN or platform.machine() != "x86_64" or paket.yon() == "ostree" and k == "steam":
        return False
    if k == "retroarch":
        return bool(ctypes.util.find_library("archive"))
    return k not in ("itch", "heroic") or _kum_havuzu() and (k != "itch" or "libgtk-3.so.0" in _kutuphaneler())


def _ac(u):
    c = urllib.request.urlopen(urllib.request.Request(u, headers={"User-Agent": "ZamandaYolculuk/1"}), timeout=30)
    if not c.geturl().startswith("https://"):
        c.close()
        raise OSError("İndirilemedi.")
    return c


def _oku(u):
    with _ac(u) as c:
        return c.read(4_000_000).decode("utf-8", "replace")


def steam_son():
    t = _oku(STEAM + "steam_latest.dsc")
    v = re.search(r"^Version: (?:\d+:)?([\w.+~-]+)$", t, re.M)
    d = re.search(r"^Checksums-Sha256:\s*\n(?: .*\n)*? ([0-9a-f]{64}) \d+ (steam_[\w.+~-]+\.tar\.gz)$", t, re.M)
    if not v or not d:
        raise Olmaz
    return v[1], STEAM + d[2], d[1]


def _github(api, kalip):
    j = json.loads(_oku(api))
    q = next((q for q in j.get("assets", []) if re.fullmatch(kalip, q.get("name", ""))), None)
    u, d = (q or {}).get("browser_download_url", ""), (q or {}).get("digest") or ""
    if not u.startswith("https://github.com/" + api.split("/repos/")[1].split("/")[0] + "/") or not d.startswith("sha256:"):
        raise Olmaz
    return str(j["tag_name"]).lstrip("v"), u, d[7:]


def heroic_son():
    return _github(HEROIC, r"Heroic-[\w.-]+-linux-x64\.tar\.xz")


def prism_son():
    return _github(PRISM, r"PrismLauncher-Linux-x86_64\.AppImage")


def _enyeni(l):
    if not l:
        raise Olmaz
    return max(l, key=lambda v: tuple(map(int, v.split("."))))


def lutris_son():
    v = _enyeni(re.findall(r"https://lutris\.net/releases/lutris_(\d+(?:\.\d+)+)\.tar\.xz", _oku(LUTRIS)))
    return v, f"https://lutris.net/releases/lutris_{v}.tar.xz", ""


def retro_son():
    v = _enyeni(re.findall(r"stable/(\d+(?:\.\d+)+)/", _oku(RETRO)))
    return v, f"{RETRO}{v}/linux/x86_64/RetroArch.7z", ""


SON = {"steam": steam_son, "heroic": heroic_son, "lutris": lutris_son, "prism": prism_son, "retroarch": retro_son}
# kurulan klasörde çalıştırılacak dosya ve sistemdeki adı
CALIS = {"steam": "steam", "heroic": "heroic", "lutris": "bin/lutris", "prism": "AppRun", "retroarch": "AppRun"}
KISA = {"prism": "prismlauncher"}


def _yedizip(yol, uzanti, hedef):
    """7z arşivinden adı uzanti ile biten ilk dosyayı çıkarır; her masaüstünde bulunan libarchive ile."""
    a = ctypes.CDLL(ctypes.util.find_library("archive"))
    v = ctypes.c_void_p
    a.archive_read_new.restype = v
    a.archive_entry_pathname.restype = ctypes.c_char_p
    a.archive_read_data.restype = ctypes.c_ssize_t
    for ad, t in (("archive_read_support_filter_all", [v]), ("archive_read_support_format_all", [v]), ("archive_read_open_filename", [v, ctypes.c_char_p, ctypes.c_size_t]),
                  ("archive_read_next_header", [v, ctypes.POINTER(v)]), ("archive_entry_pathname", [v]), ("archive_read_data", [v, v, ctypes.c_size_t]), ("archive_read_free", [v])):
        getattr(a, ad).argtypes = t
    h, e, t = a.archive_read_new(), v(), ctypes.create_string_buffer(1 << 20)
    try:
        a.archive_read_support_filter_all(h)
        a.archive_read_support_format_all(h)
        if a.archive_read_open_filename(h, os.fsencode(yol), 1 << 20):
            raise OSError("İnen dosya bozuk, kurulmadı.")
        while a.archive_read_next_header(h, ctypes.byref(e)) in (0, -20):
            if (a.archive_entry_pathname(e) or b"").endswith(uzanti):
                with open(hedef, "wb") as f:
                    while (n := a.archive_read_data(h, t, len(t))) > 0:
                        f.write(t.raw[:n])
                if n < 0:
                    raise OSError("İnen dosya bozuk, kurulmadı.")
                return
        raise Olmaz
    finally:
        a.archive_read_free(h)


def _calisiyor(yer):
    for p in Path("/proc").glob("[0-9]*/exe"):
        try:
            if os.readlink(p).startswith(str(yer) + "/"):
                return True
        except OSError:
            pass
    return False


def _kisayol(ad, hedef):
    y = Path.home() / ".local/bin" / ad
    y.parent.mkdir(parents=True, exist_ok=True)
    if y.is_symlink():
        y.unlink()
    if not y.exists():  # kullanıcının kendi dosyasına dokunulmaz
        y.symlink_to(hedef)


def _masaustu(ad, metin):
    y = _uygulamalar()
    y.mkdir(parents=True, exist_ok=True)
    (y / ad).write_text(metin, encoding="utf-8")
    if shutil.which("update-desktop-database"):
        subprocess.run(["update-desktop-database", str(y)], capture_output=True, timeout=30)


def _uygulamalar():
    return Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share") / "applications"


def bizim(yol):
    """Bu .desktop dosyası buradan doğrudan kurulan bir platformunsa kodu, değilse boş."""
    yol = Path(yol)
    if yol.parent != _uygulamalar():
        return ""
    if yol.name == "io.itch.itch.desktop" and (Path.home() / ".itch/itch-setup").exists():
        return "itch"
    if yol.stem.startswith("zaman-") and (YER / "appimage" / yol.stem[6:]).is_dir():
        return "appimage/" + yol.stem[6:]
    k = next((k for k in SON if KISA.get(k, k) == yol.stem), "")
    return k if k and (YER / k).is_dir() else ""


def kaldir(k):
    """Buradan kurulan platformu kaldırır; kullanıcının oyunları ve ayarları kalır."""
    if not k:
        return "Program bulunamadı."
    if any(map(_calisiyor, (YER / k, *{"itch": [Path.home() / ".itch"], "steam": [Path.home() / ".local/share/Steam"]}.get(k, [])))):
        return "Bu program şu an açık. Önce kapat."
    if k == "itch":
        c = subprocess.run([str(Path.home() / ".itch/itch-setup"), "--uninstall", "--silent"], env=ORTAM(), capture_output=True, text=True, timeout=120)
        if c.returncode:
            return (c.stderr or c.stdout).strip()[-200:] or "Kaldırılamadı."
    elif k.startswith("appimage/"):
        shutil.rmtree(YER / k, ignore_errors=True)
        (_uygulamalar() / f"zaman-{k[9:]}.desktop").unlink(missing_ok=True)
        return ""
    else:
        shutil.rmtree(YER / k, ignore_errors=True)
        (_uygulamalar() / f"{KISA.get(k, k)}.desktop").unlink(missing_ok=True)
    y = Path.home() / ".local/bin" / KISA.get(k, k)
    if y.is_symlink() and not y.exists():
        y.unlink()
    return ""


class Kurucu:
    def __init__(self, bitti=lambda: None):
        self.d, self.bitti, self.kilit = {}, bitti, threading.Lock()  # d: {kod: {"yuz": 0-100} ya da {"hata": yazı}}
        self.yol, self.gun = {}, False  # yol: {kod: son seçilen kaynak}
        try:
            self.k = json.loads(KAYIT.read_text())
            assert isinstance(self.k["surum"], dict)
        except (OSError, ValueError, KeyError, TypeError, AssertionError):
            self.k = {"surum": {}, "oto": True, "son": 0}
        self.dog = {k: dogrudan(k) for k in L}
        self.vaz, self.surec = set(), {}
        for y in YER.glob(".iniyor-*"):  # bilgisayar kurulum sırasında kapanmışsa yarım kalanlar
            shutil.rmtree(y, ignore_errors=True)

    def yaz(self):
        KAYIT.parent.mkdir(parents=True, exist_ok=True)
        g = KAYIT.with_suffix(".yeni")
        g.write_text(json.dumps(self.k))
        g.replace(KAYIT)


    @staticmethod
    def program(prog, k):
        """Kurulu programlar içinde bu platformun kimliği."""
        _, no, _, _, kom = L[k]
        return next((i for i in prog if i == no or i.lower().removesuffix(".desktop") in (no.lower(), *kom)), "")

    def liste(self, prog):
        s = []
        for k, (ad, no, resmi, site, kom) in L.items():
            p = self.program(prog, k)
            # kaynak: resmî paketi yayımlayan; dr: resmî paket, fh: Flathub seçilebilir; resmi: Flathub'daki de yapımcının mı
            s.append({"k": k, "ad": ad, "resmi": resmi, "site": re.sub(r"^https://(www\.)?|/.*$", "", site),
                      "kaynak": "NVIDIA" if k == "gfn" else DOGRUDAN.get(k, "Flathub"), "dr": self.dog[k], "fh": k != "gfn", "prog": p,
                      "yuklu": bool(p or any(map(bul, kom))), **self.d.get(k, {})})
        return {"l": s, "oto": bool(self.k.get("oto", True)), "gun": self.gun}

    def kur(self, k, yol="flathub"):
        """yol: "resmi" ya da "flathub"."""
        dosya = k.startswith("/")
        if not self.gecer(k) or yol not in ("resmi", "flathub"):
            return "Bulunamadı."
        self.yol[k] = yol = yol if self.dog.get(k) else "flathub"
        if dosya and k.lower().endswith((".rpm", ".deb", ".zst")) and paket.yon() not in DOSYA[Path(k).suffix.lower()]:
            return "Bu dosya bu Linux'a kurulamaz."
        if yol == "flathub" and (not dosya or k.lower().endswith((".flatpakref", ".flatpak"))) and not shutil.which("flatpak"):
            return "Flatpak kurulu değil. Dağıtımının paket yöneticisiyle flatpak paketini kur."
        if shutil.disk_usage(Path.home()).free < YERGB.get(k, 2) * 1e9:
            return DOLU
        with self.kilit:
            if "yuz" in self.d.get(k, {}):
                return ""
            self.d[k] = {"yuz": 0}
            self.vaz.discard(k)
        threading.Thread(target=self.calis, args=(k, yol), daemon=True).start()
        return ""

    @staticmethod
    def gecer(k):
        """Platform kodu, Flathub kimliği ya da var olan bir kurulum dosyası."""
        return k in L or bool(KIMLIK.fullmatch(k)) or k.startswith("/") and Path(k).is_file() \
            and Path(k).suffix.lower() in (".flatpakref", ".flatpak", ".appimage", *DOSYA)

    def dosya_kur(self, k):
        y, u = Path(k), Path(k).suffix.lower()
        if u in (".flatpakref", ".flatpak"):
            return self.flatpak_kur(k)
        if u in DOSYA:
            if not shutil.which("pkexec"):
                raise OSError("Yönetici onayı penceresi açılamadı (pkexec yok).")
            c = subprocess.run(["pkexec", *DOSYA[u][paket.yon()], str(y)], stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=1800)
            if c.returncode in (126, 127):
                raise OSError("Onay verilmedi, bir şey değişmedi.")
            if c.returncode:
                raise OSError((c.stderr or c.stdout).strip()[-250:] or "Kurulamadı.")
            return None
        ad = re.sub(r"[^a-z0-9]+", "-", re.sub(r"[-_.]?(v?\d[\w.]*|x86_64|amd64|linux)(?=[-_.]|$)", "", y.stem, flags=re.I).lower()).strip("-") or "program"
        (YER / "appimage").mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix=".iniyor-", dir=YER) as t:
            t = Path(t)
            shutil.copyfile(y, t / "p")
            try:
                ic = self.ac_arsiv("prism", t, k)
            except (OSError, subprocess.SubprocessError):
                self.bak(k)
                raise OSError("Bu dosya bu Linux'a kurulamaz.") from None
            self.bak(k)
            yer = YER / "appimage" / ad
            shutil.rmtree(yer, ignore_errors=True)
            ic.rename(yer)
        self.masaustune(k, yer, f"zaman-{ad}", y.stem)
        return None

    def dur(self, k):
        """Süren kurulumdan vazgeçer."""
        if "yuz" in self.d.get(k, {}):
            self.vaz.add(k)
            s = self.surec.get(k)
            if s and s.poll() is None:
                s.terminate()
        return ""

    def temizle(self, k):
        """Bozulan kurulumun artıklarını siler ve aynı yerden baştan başlatır. Kurulu programlara dokunmaz."""
        if not self.gecer(k) or "yuz" in self.d.get(k, {}):
            return ""
        self.d.pop(k, None)
        self.artik(k)
        return self.kur(k, self.yol.get(k, "flathub"))

    def artik(self, k):
        """Yarım kalan kurulumun indirdiği dosyaları siler."""
        if not any("yuz" in q for a, q in self.d.items() if a != k):  # başka kurulum sürmüyorsa ortak yerler de temizlenir
            for y in YER.glob(".iniyor-*"):
                shutil.rmtree(y, ignore_errors=True)
            if not subprocess.run(["pgrep", "-x", "flatpak"], capture_output=True).stdout:
                for y in (_uygulamalar().parent / "flatpak/repo/tmp").glob("*"):
                    if y.is_dir() and not y.is_symlink():
                        shutil.rmtree(y, ignore_errors=True)
                    else:
                        y.unlink(missing_ok=True)
        i = Path.home() / ".itch"
        if k == "itch" and i.is_dir() and not (i / "itch").exists():
            shutil.rmtree(i, ignore_errors=True)

    def bak(self, k):
        if k in self.vaz:
            raise Durdu

    def calis(self, k, yol):
        try:
            self.dosya_kur(k) if k.startswith("/") else self.dogrudan_kur(k) if yol == "resmi" else self.flatpak_kur(k)
            self.d.pop(k, None)
        except Durdu:  # vazgeçildi: inenler silinir, kullanıcı yeniden isteyene dek kurulmaz
            self.artik(k)
            self.d.pop(k, None)
        except (Olmaz, urllib.error.HTTPError):
            self.d[k] = {"hata": "Resmî paket bu bilgisayara kurulamıyor."}
        except urllib.error.URLError:
            self.d[k] = {"hata": "İnternete ulaşılamadı."}
        except (OSError, subprocess.SubprocessError, ValueError, KeyError, tarfile.TarError, zipfile.BadZipFile) as h:
            self.d[k] = {"hata": str(h)[-300:] or "Kurulamadı."}
        self.bitti()

    # ------------------------------------------------ yapımcının kendi sunucusundan
    def cek(self, k, u, hedef, sha=""):
        """Dosyayı indirir; yapımcının yayımladığı SHA-256 varsa karşılaştırır."""
        o = hashlib.sha256()
        with _ac(u) as c, open(hedef, "wb") as f:
            top, al = int(c.headers.get("Content-Length") or 0), 0
            while g := c.read(1 << 18):
                self.bak(k)
                f.write(g)
                o.update(g)
                al += len(g)
                if al > 2_000_000_000:
                    raise OSError("İndirilemedi.")
                if top:
                    self.d[k] = {"yuz": min(90, al * 90 // top)}
        if top and al != top or sha and o.hexdigest() != sha:
            raise OSError("İnen dosya bozuk, kurulmadı.")

    def dogrudan_kur(self, k):
        if k == "steam":
            self.kut32()
        elif k == "lutris":
            self.lutris_gerek()
        YER.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix=".iniyor-", dir=YER) as t:
            t = Path(t)
            if k == "itch":
                self.itch_kur(t)
                return
            v, u, sha = SON[k]()
            self.cek(k, u, t / "p", sha)
            ic = self.ac_arsiv(k, t)
            if not (ic / CALIS[k]).exists():
                raise Olmaz
            self.bak(k)
            yer = YER / k
            shutil.rmtree(YER / (k + ".eski"), ignore_errors=True)
            if yer.exists():
                yer.rename(YER / (k + ".eski"))
            ic.rename(yer)
            shutil.rmtree(YER / (k + ".eski"), ignore_errors=True)
        self.masaustune(k, yer)
        self.k["surum"][k] = v
        self.yaz()

    @staticmethod
    def masaustune(k, yer, dosya="", adi=""):
        """Kurulan klasörü programlar arasına koyar: komut, simge ve .desktop kaydı."""
        kom = yer / CALIS.get(k, "AppRun")
        if kom.name == "AppRun":  # AppRun kendi klasörünü kısayoldan bulamayabilir
            kom = yer / "zaman-baslat"
            kom.write_text(f'#!/bin/sh\nexec "{yer}/AppRun" "$@"\n')
            kom.chmod(0o755)
        if not dosya:
            _kisayol(KISA.get(k, k), kom)
        if k == "heroic":
            ik = next(iter(sorted((yer / "resources").rglob("icon.png"), key=lambda y: -y.stat().st_size)), "applications-games")
            m = (f'[Desktop Entry]\nType=Application\nName=Heroic Games Launcher\nExec=heroic %U\nIcon={ik}\n'
                 "Categories=Game;\nMimeType=x-scheme-handler/heroic;\nStartupWMClass=heroic\nTerminal=false\n")
        else:
            d = {"steam": yer / "steam.desktop", "lutris": yer / "share/applications/net.lutris.Lutris.desktop"}.get(k) or next(iter(sorted(yer.glob("*.desktop"))), None)
            m = d.read_text(encoding="utf-8") if d and d.exists() else f"[Desktop Entry]\nType=Application\nName={adi or L[k][0].split(' (')[0]}\nExec={k}\nIcon=\nCategories=Game;\n"
            ik = {"steam": yer / "icons/256/steam.png", "lutris": yer / "share/icons/hicolor/128x128/apps/net.lutris.Lutris.png"}.get(k)
            if not ik:  # AppImage'ın kökündeki simge
                ad = re.search(r"(?m)^Icon=(.+)$", m)
                ik = next((y.resolve() for y in ([yer / f"{ad[1]}{u}" for u in (".svg", ".png")] if ad else []) + [yer / ".DirIcon"] if y.exists()), None)
            m = re.sub(r"(?m)^(?:TryExec|X-AppImage-[\w-]+)=.*\n", "", m)
            m = re.sub(r"(?m)^Icon=.*$", lambda _: f"Icon={ik or 'applications-games'}", m, count=1)
        m = re.sub(r"(?m)^Exec=(\S+)", lambda _: f'Exec="{kom}"', m)
        _masaustu(f"{dosya or KISA.get(k, k)}.desktop", m)

    def ac_arsiv(self, k, t, ad=None):
        """İnen t/p dosyasını açar, programın klasörünü döndürür."""
        if k in ("prism", "retroarch"):
            p = t / "p"
            if k == "retroarch":
                _yedizip(t / "p", b".AppImage", t / "a")
                p = t / "a"
            p.chmod(0o755)
            self.d[ad or k] = {"yuz": 94}
            c = subprocess.run([str(p), "--appimage-extract"], cwd=t, env=ORTAM(), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True, timeout=600)
            ic = next((y.parent for y in t.glob("*/AppRun")), None)
            if c.returncode or ic is None:
                raise OSError(c.stderr.strip()[-200:] or "Kurulamadı.")
            return ic
        with tarfile.open(t / "p") as a:
            a.extractall(t / "ic", filter="data") if hasattr(tarfile, "data_filter") else a.extractall(t / "ic")
        ic = next((y for y in (t / "ic").iterdir() if y.is_dir()), None)
        if ic is None:
            raise Olmaz
        return ic

    def itch_kur(self, t):
        """itch'in kendi kurucusu; bundan sonra kendini açılışta günceller."""
        self.cek("itch", ITCH, t / "p")
        with zipfile.ZipFile(t / "p") as z:
            (t / "itch-setup").write_bytes(z.read("itch-setup"))
        (t / "itch-setup").chmod(0o755)
        self.d["itch"] = {"yuz": 5}
        s = subprocess.Popen([str(t / "itch-setup"), "--silent"], env=ORTAM(), stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        self.surec["itch"] = s
        sure = threading.Timer(1800, s.kill)
        sure.start()
        son = b""
        try:
            while g := s.stdout.read1(4096):
                son = (son + g)[-1500:]
                y = YUZDE.findall(g)
                self.d["itch"] = {"yuz": max(self.d["itch"]["yuz"], min(99, int(y[-1]) if y else 0))}
        finally:
            sure.cancel()
        k = s.wait()
        self.bak("itch")
        if k:
            raise OSError(son.decode("utf-8", "replace").strip().split("\n")[-1] or "Kurulamadı.")
        y = Path.home() / ".itch/itch"
        if not y.exists():
            raise Olmaz
        _kisayol("itch", y)

    def kut32(self):
        """Steam 32 bit kütüphaneler ister; eksikse sistemin kendi deposundan, kullanıcının onayıyla kurulur."""
        def tam():
            return any("libGL.so.1 " in x and "x86-64" not in x for x in _kutuphaneler().splitlines())
        self.sistem_kur("steam", KUT32, tam)

    def lutris_gerek(self):
        """Lutris'in kullandığı Python paketleri; eksikse sistemin kendi deposundan, onayla kurulur."""
        def tam():
            return not subprocess.run(["/usr/bin/python3", "-c", "import gi,yaml,requests,PIL,lxml,distro,cairo;gi.require_version('Gtk','3.0');from gi.repository import Gtk"],
                                      env=ORTAM(), capture_output=True, timeout=60).returncode
        self.sistem_kur("lutris", LUT, tam)

    def sistem_kur(self, k, komut, tam):
        if tam():
            return
        if paket.yon() not in komut or not shutil.which("pkexec"):
            raise Olmaz
        c = subprocess.run(["pkexec", *komut[paket.yon()]], stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=1800)
        if c.returncode in (126, 127):
            raise OSError("Onay verilmedi, bir şey değişmedi.")
        self.bak(k)
        if not tam():
            raise Olmaz

    # ------------------------------------------------ güncelleme
    def ayar(self, oto):
        self.k["oto"] = bool(oto)
        self.yaz()

    def zamani(self):
        """Kendiliğinden güncelleme günde bir; ölçülü bağlantıda (telefon interneti) yapılmaz."""
        if not self.k.get("oto", True) or self.gun or 0 <= time.time() - self.k.get("son", 0) < 86400:
            return False
        try:
            c = subprocess.run(["nmcli", "-g", "GENERAL.METERED", "device", "show"], capture_output=True, text=True, timeout=10).stdout
            return "yes" not in c
        except (OSError, subprocess.SubprocessError):
            return True

    def guncelle(self, el=False):
        with self.kilit:
            if self.gun or any("yuz" in q for q in self.d.values()):
                return
            self.gun = True
        threading.Thread(target=self._guncelle, args=(el,), daemon=True).start()

    def _guncelle(self, el):
        def dene(k, f):
            try:
                f()
                self.d.pop(k, None)
            except Exception as h:  # güncelleme olmazsa eldeki sürüm çalışmaya devam eder
                self.d.pop(k, None)
                if el:
                    self.d[k] = {"hata": "İnternete ulaşılamadı." if isinstance(h, urllib.error.URLError) else str(h)[-300:] or "Kurulamadı."}
        try:
            for k, f in SON.items():
                if k in self.k["surum"] and (YER / k).is_dir() and not _calisiyor(YER / k):
                    dene(k, lambda: f()[0] != self.k["surum"][k] and self.dogrudan_kur(k))
            if shutil.which("flatpak"):
                c = subprocess.run(["flatpak", "list", "--user", "--app", "--columns=application"], capture_output=True, text=True, timeout=60)
                ku = set(c.stdout.split())
                for k, q in L.items():
                    if q[1] in ku:
                        dene(k, lambda: self.indir(k, ["flatpak", "update", "--user", "-y", q[1]], ORTAM()))
            self.k["son"] = time.time()
            self.yaz()
        except (OSError, subprocess.SubprocessError) as h:
            print("Platformlar güncellenemedi:", h)
        finally:
            self.gun = False
            self.bitti()

    # ------------------------------------------------ Flatpak
    def flatpak_kur(self, k):
        if not shutil.which("flatpak"):
            raise OSError("Flatpak kurulu değil. Dağıtımının paket yöneticisiyle flatpak paketini kur.")
        ortam = ORTAM()
        for ad, adres in (("flathub", FLATHUB), *((("GeForceNOW", GFN),) if k == "gfn" else ())):
            c = subprocess.run(["flatpak", "remote-add", "--user", "--if-not-exists", ad, adres], env=ortam, capture_output=True, text=True, timeout=120)
            if c.returncode:
                raise OSError(c.stderr.strip()[-300:] or "Depo eklenemedi.")
            self.bak(k)
        if k.startswith("/"):
            ne = ["--from" if k.lower().endswith("ref") else "--bundle", k]
        else:
            ne = ["GeForceNOW" if k == "gfn" else "flathub", L[k][1] if k in L else k]
        self.indir(k, ["flatpak", "install", "--user", "-y", *ne], ortam)

    def indir(self, k, kom, ortam):
        """flatpak ilerlemeyi yalnız uçbirimde gösterir; sahte uçbirimden okunur."""
        a, b = pty.openpty()
        try:
            s = subprocess.Popen(kom, env=ortam, stdin=subprocess.DEVNULL, stdout=b, stderr=b, start_new_session=True)
            self.surec[k] = s
        except OSError:
            os.close(a)
            raise
        finally:
            os.close(b)
        son, sirada, t0 = b"", (1, 1), time.monotonic()
        try:
            while True:
                if select.select([a], [], [], 1)[0]:
                    try:
                        g = os.read(a, 8192)
                    except OSError:  # süreç bitti
                        break
                    if not g:
                        break
                    son, t0 = (son + g)[-4000:], time.monotonic()
                    for m in SIRA.finditer(g):
                        if 0 < int(m[1]) <= int(m[2]) < 100:
                            sirada = int(m[1]), int(m[2])
                    y = YUZDE.findall(g)
                    if y:
                        self.d[k] = {"yuz": max(self.d.get(k, {}).get("yuz", 0), min(99, int((sirada[0] - 1 + min(100, int(y[-1])) / 100) / sirada[1] * 100)))}
                elif time.monotonic() - t0 > 900:
                    s.terminate()
                    raise OSError("İndirme uzun süre ilerlemedi.")
            kod = s.wait(60)
            self.bak(k)
            if kod:
                t = re.sub(rb"\x1b\[[0-9;?]*[A-Za-z]", b"", son).decode("utf-8", "replace")
                l = [x.strip() for x in re.split(r"[\r\n]+", t) if x.strip()]
                raise OSError(next((x for x in reversed(l) if "error" in x.lower()), l[-1] if l else "Kurulamadı."))
        finally:
            os.close(a)
