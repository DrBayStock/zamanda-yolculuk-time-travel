# Lisans: GPL-3.0 (LICENSE dosyasına bak)
"""Ses, Wi-Fi, Bluetooth, pil, parlaklık, güç modu ve kapatma. Linux'un kendi
araçlarını çağırır (wpctl, pactl, nmcli, bluetoothctl, busctl, systemctl)."""
import base64
import json
import os
import re
import shlex
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path
from urllib.parse import unquote

ORTAM = dict(os.environ)
CIKIS = "@DEFAULT_AUDIO_SINK@"
GUC = {"tasarruf": "power-saver", "denge": "balanced", "guclu": "performance"}


def calistir(*a, sure=4, girdi=None):
    """(kod, çıktı, hata) döndürür; komut yoksa kod 127."""
    try:
        c = subprocess.run(a, capture_output=True, text=True, timeout=sure, input=girdi,
                           env=ORTAM | {"LC_ALL": "C.UTF-8"})
        return c.returncode, c.stdout, c.stderr
    except FileNotFoundError:
        return 127, "", f"{a[0]} bulunamadı."
    except (OSError, subprocess.TimeoutExpired):
        return 1, "", "Yanıt gelmedi."


# ------------------------------------------------------------------ ses
# Sistemin kendi sayısı düşük yerde duyulmaz (%15'i -49 dB). Bizim %1'imiz sistemin %28'idir (-33 dB):
# kısık ama duyulur; %0 gerçekten sessiz, %100 ve üstü sistemle aynı.
SES_DIP = 0.28
_ses_son = [None, 0]  # son yazılan: wpctl'in iki basamakla geri okuduğu değer, bizim yüzdemiz
SES_IZIN = set()  # %100'ün üstü için uyarısı onaylanmış çıkışlar


def ses_ham(y):
    return 0.0 if y <= 0 else y / 100 if y >= 100 else SES_DIP + (1 - SES_DIP) * (y - 1) / 99


def ses_yuzde(v):
    if v <= 0:
        return 0
    return round(v * 100) if v >= 1 else max(1, min(100, round(1 + 99 * (v - SES_DIP) / (1 - SES_DIP))))


def ses_oku():
    k, c, _ = calistir("wpctl", "get-volume", CIKIS)
    m = re.search(r"([\d.]+)", c)
    if k or not m:
        return None
    v = float(m[1])
    return {"hacim": _ses_son[1] if _ses_son[0] == f"{v:.2f}" else ses_yuzde(v), "sessiz": "MUTED" in c}


def ses_cikis():
    """Seçili çıkış; aynı kartta kulaklıkla hoparlör ayrı sayılır."""
    return next(((q["id"], q["kulak"]) for q in aygitlar() if q["secili"]), None)


def ses(a):
    v = max(0, min(200, int(a["hacim"])))
    if v > 100:  # buraya ancak uyarı onaylanınca gelinir
        SES_IZIN.add(ses_cikis())
    ham = ses_ham(v)
    k, _, h = calistir("wpctl", "set-volume", CIKIS, f"{ham:.4f}")
    if not k:
        _ses_son[:] = [f"{ham:.2f}", v]
    calistir("wpctl", "set-mute", CIKIS, "1" if a.get("sessiz") else "0")
    return h.strip() if k else ""


def ses_adi(s):
    """pactl bazı kartlarda adı "(null)" verir; o zaman kartın ya da bağlantının adı kullanılır."""
    o = s.get("properties") or {}
    kapi = str(s.get("active_port") or "")
    tr = next((t for a, t in (("headphone", "Kulaklık"), ("headset", "Kulaklık"), ("speaker", "Hoparlör"),
                              ("hdmi", "HDMI"), ("internal-mic", "Dahili mikrofon"), ("mic", "Mikrofon"),
                              ("input", "Mikrofon")) if a in f'{kapi} {s.get("name", "")}'.lower()), "")
    for x in (s.get("description"), o.get("device.description"), o.get("node.nick"), o.get("alsa.card_name")):
        x = str(x or "").strip()
        if x and "(null)" not in x:
            return f"{tr} ({x})" if tr and x != s.get("description") else x
    return tr or str(s.get("name", ""))


def aygitlar():
    k, c, _ = calistir("pactl", "-f", "json", "list", "sinks")
    if k:
        return []
    _, sec, _ = calistir("pactl", "get-default-sink")
    try:
        l = json.loads(c)
    except ValueError:
        return []
    sonuc = []
    for s in l:
        ek = f'{s.get("name", "")} {s.get("description", "")} {s.get("active_port") or ""}'
        sonuc.append({"id": s.get("name", ""), "ad": ses_adi(s),
                      "secili": s.get("name") == sec.strip(),
                      "kulak": bool(re.search(r"head(phone|set)|kulakl|bluez|airpod|buds", ek, re.I))})
    return sonuc


def aygit(a):
    if a not in {q["id"] for q in aygitlar()}:
        return "Aygıt bulunamadı."
    k, _, h = calistir("pactl", "set-default-sink", a)
    return h.strip() if k else ""


# ------------------------------------------------------------------ pil, parlaklık, güç
def sayi(yol):
    try:
        return int(Path(yol).read_text())
    except (OSError, ValueError):
        return None


def pil():
    for p in sorted(Path("/sys/class/power_supply").glob("BAT*")):
        y = sayi(p / "capacity")
        if y is None:
            continue
        try:
            d = (p / "status").read_text().strip()
        except OSError:
            d = ""
        dolu = sayi(p / "energy_full") or sayi(p / "charge_full")
        simdi = sayi(p / "energy_now") or sayi(p / "charge_now")
        hiz = sayi(p / "power_now") or sayi(p / "current_now")
        kalan = None
        if dolu and simdi is not None and hiz and d in ("Charging", "Discharging"):
            kalan = round((dolu - simdi if d == "Charging" else simdi) / hiz * 3600)
        return {"y": min(100, y), "s": d in ("Charging", "Full", "Not charging"), "k": kalan}
    return None


def isik():
    l = sorted(Path("/sys/class/backlight").glob("*"))
    return l[0] if l else None


def parlaklik_oku():
    d = isik()
    b, s = (sayi(d / "max_brightness"), sayi(d / "brightness")) if d else (None, None)
    return round(s / b * 100) if b and s is not None else None


def parlaklik(v):
    d = isik()
    if not d:
        return "Ekran parlaklığı bu cihazda ayarlanamıyor."
    n = max(1, round(sayi(d / "max_brightness") * max(5, min(100, int(v))) / 100))
    k, _, h = calistir("busctl", "call", "org.freedesktop.login1",
                       "/org/freedesktop/login1/session/auto", "org.freedesktop.login1.Session",
                       "SetBrightness", "ssu", "backlight", d.name, str(n))
    return h.strip() if k else ""


PP = ("net.hadess.PowerProfiles", "/net/hadess/PowerProfiles", "net.hadess.PowerProfiles", "ActiveProfile")


def gucmodu_oku():
    k, c, _ = calistir("busctl", "get-property", *PP)
    return next((a for a, b in GUC.items() if b in c), None) if not k else None


def gucmodu(v):
    if v not in GUC:
        return "Bilinmeyen güç modu."
    k, _, h = calistir("busctl", "set-property", *PP, "s", GUC[v])
    return h.strip() if k else ""


# ------------------------------------------------------------------ Wi-Fi
def alanlar(satir):
    return [re.sub(r"\\(.)", r"\1", q) for q in re.split(r"(?<!\\):", satir)]


def wifi(_=None):
    k, c, h = calistir("nmcli", "-t", "-f", "WIFI-HW,WIFI", "radio")
    if k:
        return {"hata": "NetworkManager'a ulaşılamadı." if k != 127 else h}
    acik = c.strip().endswith("enabled") and not c.strip().endswith("missing")
    if not acik:
        return {"acik": False, "ag": []}
    _, kay, _ = calistir("nmcli", "-t", "-f", "NAME,TYPE", "connection", "show")
    kayitli = {a[0] for a in map(alanlar, kay.splitlines()) if len(a) > 1 and "wireless" in a[1]}
    k, c, h = calistir("nmcli", "-t", "-f", "IN-USE,SSID,SIGNAL,SECURITY", "device", "wifi", "list", sure=20)
    ag = {}
    for a in map(alanlar, c.splitlines()):
        if len(a) < 4 or not a[1]:
            continue
        g, bag = int(a[2] or 0), a[0] == "*"
        eski = ag.get(a[1])
        if eski and not bag and (eski["bagli"] or eski["guc"] >= g):
            continue
        ag[a[1]] = {"ad": a[1], "guc": g, "sifreli": a[3] not in ("", "--"),
                    "bagli": bag, "kayitli": a[1] in kayitli}
    return {"acik": True, "ag": sorted(ag.values(), key=lambda q: (not q["bagli"], -q["guc"]))}


def wifi_ac(v):
    k, _, h = calistir("nmcli", "radio", "wifi", "on" if v else "off")
    return h.strip() if k else ""


def wifi_baglan(a):
    """Şifre komut satırına yazılmaz, nmcli'ye girdi olarak verilir."""
    ad, sifre = str(a["ad"]), a.get("sifre")
    if ad.startswith("-"):
        return {"hata": "Bu ağ adı desteklenmiyor."}
    if a.get("kayitli"):
        k = ["connection", "up", "id", ad]
    else:
        k = ["device", "wifi", "connect", ad]
    kod, c, h = calistir("nmcli", *(["--ask"] if sifre else []), *k, sure=45,
                         girdi=sifre + "\n" if sifre else None)
    if not kod:
        return {}
    m = (h + c).strip()
    if re.search(r"[Ss]ecrets were required|password|802-11-wireless-security", m):
        return {"sifre": True, "hata": "Şifre yanlış olabilir." if sifre else ""}
    return {"hata": m.splitlines()[-1] if m else "Bağlanılamadı."}


def wifi_kes(ad):
    k, _, h = calistir("nmcli", "connection", "down", "id", str(ad), sure=15)
    return h.strip() if k else ""


# ------------------------------------------------------------------ Bluetooth
def bt(_=None):
    k, c, h = calistir("bluetoothctl", "show")
    if k or "Controller" not in c:
        return {"hata": "Bluetooth aygıtı bulunamadı."}
    if "Powered: yes" not in c:
        return {"acik": False, "cihaz": []}
    k, c, _ = calistir("bluetoothctl", "devices", "Paired")
    if k or "Invalid" in c:
        k, c, _ = calistir("bluetoothctl", "paired-devices")
    l = []
    for mac, ad in re.findall(r"^Device ([0-9A-F:]{17}) (.+)$", c, re.M):
        _, b, _ = calistir("bluetoothctl", "info", mac)
        p, t = re.search(r"Battery Percentage:.*\((\d+)\)", b), re.search(r"Icon: (\S+)", b)
        l.append({"mac": mac, "ad": ad, "bagli": "Connected: yes" in b,
                  "pil": int(p[1]) if p else None, "tur": t[1] if t else ""})
    return {"acik": True, "cihaz": sorted(l, key=lambda q: (not q["bagli"], q["ad"]))}


def bt_ac(v):
    if v:
        calistir("rfkill", "unblock", "bluetooth")
    k, c, h = calistir("bluetoothctl", "power", "on" if v else "off", sure=8)
    return (h or c).strip() if k else ""


def bt_bag(a):
    if not re.fullmatch(r"[0-9A-F:]{17}", a["mac"]):
        return "Bilinmeyen cihaz."
    k, c, _ = calistir("bluetoothctl", "connect" if a["bag"] else "disconnect", a["mac"], sure=20)
    return "Bağlanılamadı. Cihaz açık ve yakında mı?" if k or "Failed" in c else ""


def _calanlar():
    """Şu an çalan oynatıcıların D-Bus adları."""
    _, c, _ = calistir("busctl", "--user", "list", "--no-legend", "--acquired")
    l = [s.split()[0] for s in c.splitlines() if s.startswith("org.mpris.MediaPlayer2.")]
    return [a for a in l if "Playing" in calistir("busctl", "--user", "get-property", a, "/org/mpris/MediaPlayer2",
                                                  "org.mpris.MediaPlayer2.Player", "PlaybackStatus", sure=3)[1]]


def bt_guvenli(mac):
    """Cihaz ne olursa olsun yarım iş bırakmadan ayırır: ses ondan çıkıyorsa çalanı durdurur, dosyaları açıksa
    diske yazıp bağını çözer, interneti ondan geliyorsa kapatır; sonra bağlantıyı keser ve kesildiğine bakar."""
    if not re.fullmatch(r"[0-9A-F:]{17}", str(mac)):
        return "Bilinmeyen cihaz."
    alt = mac.replace(":", "_")
    if alt in calistir("pactl", "get-default-sink")[1]:  # kulaklık gidince ses birden hoparlörden çıkmasın
        for a in _calanlar():
            calistir("busctl", "--user", "call", a, "/org/mpris/MediaPlayer2", "org.mpris.MediaPlayer2.Player", "Pause", sure=3)
    for u in re.findall(r"-> (\S+://\S+)", calistir("gio", "mount", "-l")[1]):
        v = unquote(u).upper()
        if mac in v or alt in v:
            os.sync()
            k, _, h = calistir("gio", "mount", "-u", u, sure=60)
            if k and "not mounted" not in h.lower():
                return "Cihazdaki dosyalar kullanılıyor. Onları kapatıp yeniden dene."
    for s in calistir("nmcli", "-t", "-f", "UUID,TYPE", "connection", "show", "--active")[1].splitlines():
        no, _, tur = s.partition(":")
        if tur == "bluetooth" and mac in calistir("nmcli", "-g", "bluetooth.bdaddr", "connection", "show", no)[1].replace("\\", "").upper():
            calistir("nmcli", "connection", "down", no, sure=15)
    calistir("bluetoothctl", "disconnect", mac, sure=20)
    for _ in range(10):  # cihaz ayrılmasını bitirsin
        if "Connected: yes" not in calistir("bluetoothctl", "info", mac)[1]:
            return ""
        time.sleep(.5)
    return "Bağlantı kesilemedi. Yeniden dene."


# ------------------------------------------------------------------ oturum
def durum(_=None):
    s = ses_oku()
    return {"ses": s, "aygit": aygitlar() if s else [], "pil": pil(),
            "parlaklik": parlaklik_oku(), "guc": gucmodu_oku()}


def kedi_durum(_=None):
    """Gece ile Pamuk sorulunca bakar: disk, bellek, işlemci, sıcaklık, en çok yer tutanlar. Hiçbir şeyi değiştirmez."""
    d = {"pil": pil(), "ses": ses_oku(), "cekirdek": os.cpu_count() or 1}
    try:
        u = shutil.disk_usage(Path.home())
        d["disk"] = [u.free, u.total]
    except OSError:
        pass
    try:
        m = {k: int(v.split()[0]) * 1024 for k, v in (s.split(":", 1) for s in Path("/proc/meminfo").read_text().splitlines())}
        d["bellek"] = [m["MemAvailable"], m["MemTotal"]]
        d["yuk"] = float(Path("/proc/loadavg").read_text().split()[0])
        d["sure"] = float(Path("/proc/uptime").read_text().split()[0])
    except (OSError, ValueError, KeyError, IndexError):
        pass
    isi = [v / 1000 for y in Path("/sys/class/hwmon").glob("hwmon*") if _oku(y / "name") in ("coretemp", "k10temp", "zenpower", "cpu_thermal")
           for t in y.glob("temp*_input") if (v := sayi(t)) and 1000 < v < 130000]
    if isi:
        d["isi"] = round(max(isi))
    top, sayfa, ben = {}, os.sysconf("SC_PAGE_SIZE"), os.getuid()
    for y in Path("/proc").iterdir():
        if y.name.isdigit():
            try:
                if y.stat().st_uid == ben:
                    ad, rss = (y / "comm").read_text().strip(), int((y / "statm").read_text().split()[1]) * sayfa
                    top[ad] = top.get(ad, 0) + rss
            except (OSError, ValueError, IndexError):
                pass
    d["cok"] = sorted(top.items(), key=lambda q: -q[1])[:3]
    k, c, _ = calistir("nmcli", "networking", "connectivity", "check", sure=8)
    d["net"] = "" if k else c.strip()
    return d


def _oku(y):
    try:
        return y.read_text().strip()
    except OSError:
        return ""


def kilitle():
    if not shutil.which("gtklock") and not shutil.which("swaylock"):
        return "Kilit programı kurulu değil (gtklock)."
    k, _, h = calistir("bash", str(BURASI / "oturum/kilitle.sh"), sure=10)
    return h.strip() if k else ""


def oturum(t):
    """Yalnız gerçek Zamanda Yolculuk oturumunda çağrılır."""
    if t == "kilit":
        return kilitle()
    if t == "uyku":
        h = kilitle()
        if h:
            return h
    k = {"kapat": ("systemctl", "poweroff"), "yeniden": ("systemctl", "reboot"),
         "uyku": ("systemctl", "suspend"), "cik": ("labwc", "--exit")}.get(t)
    if not k:
        return "Bilinmeyen işlem."
    kod, c, h = calistir(*k, sure=15)
    return ((h or c).strip() or "Yapılamadı.") if kod else ""


# ------------------------------------------------------------------ kendi oturumumuzun ayarları
BURASI = Path(__file__).resolve().parent
VERI = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share") / "zamanda-yolculuk"


def oku(ad, yoksa=None):
    try:
        return json.loads((VERI / ad).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return yoksa


def sakla(ad, v):
    VERI.mkdir(parents=True, exist_ok=True)
    g = VERI / (ad + ".yeni")
    g.write_text(json.dumps(v, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(g, VERI / ad)


def eksik(p):
    import paket
    k = paket.kur_yaz(p)
    p = paket.ad(p)
    k = f"Kurmak için: {k}" if k else \
        "Kullandığın Linux'un paket yöneticisiyle kurabilirsin (adı biraz farklı olabilir)."
    return f"Bunun için {p} gerekli. {k}"


def tekil(ad, *komut):
    """Arka plan yardımcısını başlatır, eskisi varsa önce onu kapatır. Komut boşsa yalnız kapatır."""
    y = Path(os.environ.get("XDG_RUNTIME_DIR", "/tmp")) / f"zamanda-{ad}.pid"
    try:
        no, bas = y.read_text().split()
        if Path(f"/proc/{no}/stat").read_text().rsplit(")", 1)[1].split()[19] == bas:
            os.kill(int(no), signal.SIGTERM)
    except (OSError, ValueError, IndexError):
        pass
    if not komut:
        return ""
    if not shutil.which(komut[0]):
        return eksik({"wl-paste": "wl-clipboard"}.get(komut[0], komut[0]))
    p = subprocess.Popen(komut, env=ORTAM, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL, start_new_session=True)
    COCUK[ad] = p
    tekil_yaz(ad, p.pid)
    return ""


def tekil_yaz(ad, no):
    y = Path(os.environ.get("XDG_RUNTIME_DIR", "/tmp")) / f"zamanda-{ad}.pid"
    y.write_text(f"{no} " + Path(f"/proc/{no}/stat").read_text().rsplit(")", 1)[1].split()[19])


COCUK = {}


# --- ekranlar
DONUS = ("normal", "90", "180", "270")


def ekranlar(_=None):
    k, c, h = calistir("wlr-randr", "--json")
    if k:
        return {"hata": eksik("wlr-randr") if k == 127 else "Ekran bilgisi okunamadı."}
    l = []
    for e in json.loads(c):
        m = [[q["width"], q["height"], round(q["refresh"], 3)] for q in e.get("modes", [])]
        s = next((x for q, x in zip(e.get("modes", []), m) if q.get("current")), None)
        t = next((x for q, x in zip(e.get("modes", []), m) if q.get("preferred")), None)
        p = e.get("position") or {}
        tanim = " ".join(str(e.get(x) or "") for x in ("make", "model")).replace("Unknown", "").strip()
        l.append({"ad": e["name"], "tanim": ("Dizüstü ekranı" if e["name"].startswith(("eDP", "LVDS"))
                                              else tanim or e.get("description") or e["name"]),
                  "acik": bool(e.get("enabled")), "modlar": m or ([s] if s else []),
                  "mod": s or t or (m[0] if m else None), "x": p.get("x", 0), "y": p.get("y", 0),
                  "olcek": round(e.get("scale") or 1, 3), "donus": e.get("transform") or "normal"})
    return {"l": [q for q in l if q["mod"] or q["acik"]]}


def ekran_komut(l):
    a = []
    for e in l:
        a += ["--output", str(e["ad"])]
        if not e["acik"]:
            a.append("--off")
            continue
        g, y, hz = e["mod"]
        if e["donus"] not in DONUS:
            raise ValueError("dönüş")
        a += ["--on"]
        if any([g, y, hz] == m for m in e.get("modlar", [])) and len(e["modlar"]) > 1:
            a += ["--mode", f"{int(g)}x{int(y)}@{float(hz):.3f}Hz"]
        a += ["--pos", f'{int(e["x"])},{int(e["y"])}', "--transform", e["donus"],
              "--scale", f'{max(.5, min(4, float(e["olcek"]))):g}']
    return a


def ekran_yaz(l):
    if not any(e["acik"] for e in l):
        return "En az bir ekran açık kalmalı."
    k, c, h = calistir("wlr-randr", *ekran_komut(l), sure=10)
    return ((h or c).strip().splitlines() or ["Ekran bu ayarı kabul etmedi."])[-1] if k else ""


def ekran_sakla(l):
    sakla("ekran.json", l)
    return ""


def ekran_yukle():
    """Oturum açılırken: kayıt şimdi takılı ekranlarla aynıysa uygular."""
    k = oku("ekran.json")
    if not k:
        return
    simdi = ekranlar()
    if {e["ad"] for e in k} == {e["ad"] for e in simdi.get("l", [])}:
        h = ekran_yaz(k)
        if h:
            print("ekran:", h)


# --- klavye
def klavye(_=None):
    k = oku("klavye.json")
    if k:
        return k
    d = (os.environ.get("XKB_DEFAULT_LAYOUT") or "tr").split(",")
    v = (os.environ.get("XKB_DEFAULT_VARIANT") or "").split(",") + ["", ""]
    return {"duzen": d[0], "tur": v[0], "ikinci": d[1] if len(d) > 1 else "",
            "ikincitur": v[1] if len(d) > 1 else "", "hiz": 25, "gecikme": 600, "num": False}


def klavye_yaz(a):
    for x in ("duzen", "tur", "ikinci", "ikincitur"):
        if not re.fullmatch(r"[A-Za-z0-9_-]{0,30}", str(a.get(x) or "")):
            return "Geçersiz klavye düzeni."
    if not a.get("duzen"):
        return "Klavye düzeni boş olamaz."
    sakla("klavye.json", {"duzen": a["duzen"], "tur": a.get("tur") or "",
                          "ikinci": a.get("ikinci") or "", "ikincitur": a.get("ikincitur") or "",
                          "hiz": max(1, min(100, int(a["hiz"]))),
                          "gecikme": max(100, min(2000, int(a["gecikme"]))), "num": bool(a.get("num"))})
    labwc_yaz()
    k, _, h = calistir("labwc", "--reconfigure")
    return "Kaydedildi, oturumu kapatıp açınca geçerli olur." if k else ""


def duzen_acik(k):
    return (k["ikinci"], k.get("ikincitur") or "") if k.get("ikinci") and k.get("acik") == 2 else \
        (k["duzen"], k.get("tur") or "")


def duzen(_=None):
    """Açık klavye düzeni; ikinci düzen seçilmemişse boş."""
    k = oku("klavye.json") or {}
    if not k.get("ikinci"):
        return {"ad": ""}
    a, v = duzen_acik(k)
    return {"ad": a.upper() + (f" {v}" if v else "")}


def duzen_degis(_=None):
    k = oku("klavye.json") or {}
    if not k.get("ikinci"):
        return {"ad": ""}
    sakla("klavye.json", k | {"acik": 1 if k.get("acik") == 2 else 2})
    labwc_yaz()
    calistir("labwc", "--reconfigure")
    return duzen()


YERLER = {}  # masaüstü pencerelerinin açılacağı yer: başlık -> (x, y)


def labwc_yaz():
    """rc.xml ve environment dosyasını kayıtlı klavye ayarıyla hazırlar."""
    d, k = VERI / "labwc", oku("klavye.json")
    d.mkdir(parents=True, exist_ok=True)
    x = (BURASI / "oturum/labwc/rc.xml").read_text(encoding="utf-8")
    if k:
        x = x.replace("<keyboard>", f"""<keyboard>
    <repeatRate>{int(k["hiz"])}</repeatRate>
    <repeatDelay>{int(k["gecikme"])}</repeatDelay>
    <numlock>{"on" if k["num"] else "off"}</numlock>""", 1)
        # iki düzen varsa yalnız açık olan verilir, Alt+Shift bizim işimiz: böylece hangisinin açık olduğu bilinir
        a, v = duzen_acik(k)
        (d / "environment").write_text(f"XKB_DEFAULT_LAYOUT={a}\nXKB_DEFAULT_VARIANT={v}\nXKB_DEFAULT_OPTIONS=\n",
                                       encoding="utf-8")
        if k["ikinci"]:
            q = '"><action name="Execute" command="gdbus call --session -d tr.zamanda.Masaustu -o / -m tr.zamanda.Masaustu.Duzen"/></keybind>\n'
            x = x.replace("    <!--MAKRO-->\n", "".join(f'    <keybind key="{t}{q}' for t in (
                "A-Shift_L", "A-Shift_R", "S-Alt_L", "S-Meta_L")) + "    <!--MAKRO-->\n", 1)
    import gunluk
    x = x.replace("    <!--MAKRO-->\n", gunluk.makro_tuslar(), 1)
    f = {"hiz": 0, "ivme": True, "solak": False, "ters": False, "dhiz": 0, "dtik": True,
         "ddogal": False, "yasla": True, "masa": 1} | (oku("fare.json") or {})
    eh = lambda v: "yes" if v else "no"
    # başlık çubuğu: sol üst kutunun menüsü çift tıkı beklediği için süre ancak "Uzun" seçilince uzar
    c = 800 if f.get("cift") == 800 else 350
    x = x.replace("<doubleClickTime>350<", f"<doubleClickTime>{c}<", 1)
    try:
        Path(os.environ.get("XDG_RUNTIME_DIR", "/tmp"), "zamanda-cift").write_text(f"{(c + 10) / 1000:.2f}")
    except OSError:
        pass
    r, v = 8 if f["yasla"] else 0, re.search(r"(\d+)\.(\d+)", calistir("labwc", "--version")[1])
    # 0.9'dan sonra yazımı değişti
    ara = f'<range inner="{r}" outer="{r}"/>' if v and (int(v[1]), int(v[2])) >= (0, 9) else f"<range>{r}</range>"
    x = x.replace("<!--FARE-->", f"""<desktops number="{int(f["masa"])}"/>
  <snapping>{ara}<topMaximize>yes</topMaximize></snapping>""", 1)
    x = x.replace("<!--LIBINPUT-->", f"""<libinput>
    <device category="non-touch">
      <pointerSpeed>{int(f["hiz"]) / 10}</pointerSpeed>
      <accelProfile>{"adaptive" if f["ivme"] else "flat"}</accelProfile>
      <leftHanded>{eh(f["solak"])}</leftHanded>
      <naturalScroll>{eh(f["ters"])}</naturalScroll>
    </device>
    <device category="touchpad">
      <pointerSpeed>{int(f["dhiz"]) / 10}</pointerSpeed>
      <tap>{eh(f["dtik"])}</tap>
      <naturalScroll>{eh(f["ddogal"])}</naturalScroll>
    </device>
  </libinput>""", 1)
    from html import escape
    e = (0, 0) if v and (int(v[1]), int(v[2])) >= (0, 9) else (2, 30)  # eski sürüm yeri çerçevesiz sayar
    x = x.replace("    <!--YER-->\n", "".join(
        f'    <windowRule identifier="zamanda-yolculuk" title="{escape(re.sub(r"[][*?]", "?", t))}">'
        f'<action name="MoveTo" x="{int(a) + e[0]}" y="{int(b) + e[1]}"/></windowRule>\n' for t, (a, b) in YERLER.items()), 1)
    yt = yazitipi()
    if yt:
        x = re.sub(r"<name>Zaman (Baslik|Yazi), Sans</name>", lambda _: f"<name>{escape(yt)}, Sans</name>", x)
    (d / "rc.xml").write_text(x, encoding="utf-8")
    # sağ tık ve Ctrl+Alt+Delete menüleri seçili dilde
    import dil
    m = (BURASI / "oturum/labwc/menu.xml").read_text(encoding="utf-8")
    (d / "menu.xml").write_text(re.sub(r'(<item label=")([^"]*)', lambda q: q[1] + escape(dil.t(q[2])), m), encoding="utf-8")


# --- gece ışığı
def gece(a):
    """a: null (kapalı) ya da [yeşil, mavi] oranı. Yapılamazsa arayüz yalnız kendini ısıtır."""
    p = COCUK.get("gece")
    if a is None:
        if p and p.poll() is None:
            p.stdin.close()  # program biter, renkler eski hâline döner
            p.wait(3)
        COCUK.pop("gece", None)
        return ""
    if not p or p.poll() is not None:
        p = COCUK["gece"] = subprocess.Popen(
            ["python3", str(BURASI / "oturum/gece.py")], env=ORTAM, stdin=subprocess.PIPE,
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        if p.stdout.readline().strip() != b"tamam":
            p.stdin.close()
            return "yok"
    try:
        p.stdin.write(f"{float(a[0]):.3f} {float(a[1]):.3f}\n".encode())
        p.stdin.flush()
    except OSError:
        return "yok"
    return ""


# --- kilit ve uyku
def bekleme(a=None):
    a = a or oku("bekleme.json") or {"ekr": 10, "kil": 15, "uyku": 0}
    dk = {x: max(0, min(600, int(a.get(x) or 0))) for x in ("ekr", "kil", "uyku")}
    dk["gir"] = 0 if str(a.get("gir", 1)) == "0" else 1  # oturum açılınca şifre sorulsun mu (kilitle.sh okur)
    sakla("bekleme.json", dk)
    kilit = f"bash {shlex.quote(str(BURASI / 'oturum/kilitle.sh'))}"
    guc = f"python3 {shlex.quote(str(BURASI / 'oturum/ekranguc.py'))}"
    bosta = "gdbus call --session -d tr.zamanda.Masaustu -o / -m tr.zamanda.Masaustu.Bosta "
    k = ["swayidle", "-w", "timeout", "120", bosta + "1", "resume", bosta + "0"]
    if dk["ekr"]:
        k += ["timeout", str(dk["ekr"] * 60), guc + " kapat", "resume", guc + " ac"]
    if dk["kil"]:
        k += ["timeout", str(dk["kil"] * 60), kilit]
    if dk["uyku"]:
        k += ["timeout", str(dk["uyku"] * 60), "systemctl suspend"]
    k += ["after-resume", guc + " ac"]
    if shutil.which("gtklock") or shutil.which("swaylock"):
        k += ["before-sleep", kilit, "lock", kilit]
    return tekil("bekleme", *k)


# --- yazıcılar
def yazicilar(_=None):
    k, c, h = calistir("lpstat", "-l", "-p", sure=8)
    if k == 127:
        return {"hata": "Yazıcı sistemi (CUPS) kurulu değil. " + eksik("cups")}
    if k and not re.search(r"No destinations|no printers", h + c, re.I):
        return {"hata": "Yazıcı sistemine ulaşılamadı. Açmak için: sudo systemctl enable --now cups"}
    l = []
    for s in c.splitlines():
        if m := re.match(r"printer (\S+) (.*)", s):
            d = m[2]
            l.append({"ad": m[1], "aciklama": "", "var": False,
                      "durum": "Duraklatılmış" if d.startswith("disabled") else
                      "Yazdırıyor" if "now printing" in d else "Hazır"})
        elif l and s.strip().startswith("Description:"):
            l[-1]["aciklama"] = s.split(":", 1)[1].strip()
    _, c, _ = calistir("lpstat", "-d")
    var = c.split(":", 1)[1].strip() if "destination:" in c else ""
    for q in l:
        q["var"] = q["ad"] == var
        q["aciklama"] = q["aciklama"] or q["ad"].replace("_", " ")
    _, c, _ = calistir("lpstat", "-o", sure=8)
    is_ = []
    for s in c.splitlines():
        p = s.split(None, 3)
        if len(p) == 4 and "-" in p[0]:
            is_.append({"id": p[0], "yazici": p[0].rsplit("-", 1)[0],
                        "boy": int(p[2]) if p[2].isdigit() else 0, "tarih": p[3]})
    return {"l": l, "is": is_}


def yazici_var(ad):
    return any(q["ad"] == ad for q in yazicilar().get("l", []))


def yazici_sec(ad):
    if not yazici_var(ad):
        return "Yazıcı bulunamadı."
    k, _, h = calistir("lpoptions", "-d", ad)
    return h.strip() if k else ""


def yazici_dene(ad):
    if not yazici_var(ad):
        return "Yazıcı bulunamadı."
    k, c, h = calistir("lp", "-d", ad, "-t", "Deneme", sure=15, girdi="Zamanda Yolculuk\n\n"
                       "Yazici calisiyor.\nTurkce harfler: ğüşıöç ĞÜŞİÖÇ\n")
    return (h or c).strip() if k else ""


def yazici_iptal(no):
    if not re.fullmatch(r"[^\s-][^\s]*-\d+", str(no)):
        return "Geçersiz iş."
    k, c, h = calistir("cancel", str(no))
    return (h or c).strip() if k else ""


def yazdir(yol):
    y = Path(str(yol))
    if not y.is_absolute() or not y.is_file():
        return "Dosya bulunamadı."
    k, c, h = calistir("lp", "--", str(y), sure=30)
    if k == 127:
        return "Yazıcı sistemi (CUPS) kurulu değil."
    return ("Varsayılan yazıcı yok. Denetim Masası, Yazıcılar'dan seç." if "default destination" in h
            else (h or c).strip()) if k else ""


# --- medya tuşları (MPRIS: tarayıcı, Spotify, VLC...)
MEDYA = {"cal": "PlayPause", "dur": "Stop", "sonraki": "Next", "onceki": "Previous"}


def medya(tus, bizimki):
    """bizimki: kendi oynatıcımız 'cal', 'dur' ya da ''. True dönerse tuş bizimkine gider."""
    if bizimki == "cal":
        return True
    k, c, _ = calistir("busctl", "--user", "list", "--no-legend", "--acquired")
    l = [s.split()[0] for s in c.splitlines() if s.startswith("org.mpris.MediaPlayer2.")]
    M = ("/org/mpris/MediaPlayer2", "org.mpris.MediaPlayer2.Player")
    calan = [o for o in l if "Playing" in calistir("busctl", "--user", "get-property", o, *M,
                                                   "PlaybackStatus", sure=2)[1]]
    if not calan and bizimki:
        return True
    for o in (calan or l)[:1]:
        calistir("busctl", "--user", "call", o, *M, MEDYA[tus], sure=3)
    return False


def yazitipleri(_=None):
    """Bilgisayardaki yazı tipleri (içinde Latin harfleri olanlar)."""
    k, c, _ = calistir("fc-list", ":charset=41", "--format", "%{family[0]}\\n", sure=15)
    return sorted({q.strip() for q in c.splitlines() if q.strip() and not q.startswith((".", "Zaman "))}, key=str.casefold)


def duvar_oteki(_=None):
    """Öteki masaüstünün (KDE, GNOME…) duvar kağıdı, sayfaya verilecek küçük kopyası; bulunamazsa boş."""
    aday, ayar = [], Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
    try:
        y = (ayar / "plasma-org.kde.plasma.desktop-appletsrc").read_text(encoding="utf-8", errors="replace")
        aday += re.findall(r"^Image=(.+)$", y, re.M)
    except OSError:
        pass
    for sema, anahtar in (("org.gnome.desktop.background", "picture-uri"), ("org.cinnamon.desktop.background", "picture-uri"),
                          ("org.mate.background", "picture-filename")):
        aday.append(calistir("gsettings", "get", sema, anahtar)[1].strip().strip("'"))
    from urllib.parse import unquote, urlparse
    from PyQt6.QtCore import QBuffer, QIODevice, Qt
    from PyQt6.QtGui import QImageReader
    for a in aday:
        d = Path(unquote(urlparse(a).path) if a.startswith("file:") else a)
        if not a or not d.is_absolute():
            continue
        if d.is_dir():  # KDE paketi: içinden en büyüğü
            l = [q for q in d.glob("contents/images/*") if q.suffix.lower() in (".png", ".jpg", ".jpeg", ".webp", ".avif", ".jxl")]
            l.sort(key=lambda q: q.stat().st_size, reverse=True)
        else:
            l = [d] if d.is_file() else []
        for q in l:
            r = QImageReader(str(q))
            r.setAutoTransform(True)
            i = r.read()
            if i.isNull():
                continue
            if i.width() > 1920 or i.height() > 1200:
                i = i.scaled(1920, 1200, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
            b = QBuffer()
            b.open(QIODevice.OpenModeFlag.WriteOnly)
            if i.convertToFormat(i.Format.Format_RGB32).save(b, "JPEG", 82):
                return "data:image/jpeg;base64," + base64.b64encode(bytes(b.data())).decode()
    return ""


def yazitipi(yer="sistem"):
    """Seçilen yazı tipinin adı; seçilmediyse boş."""
    v = (oku("yazitipi.json") or {}).get(yer, "")
    v = {"duz": "Liberation Sans", "dak": "Zaman Yazi"}.get(v, v[2:] if str(v).startswith("f:") else "")
    return re.sub(r"[^\w .+&()-]", "", v)[:80]


def yazitipi_yaz(a):
    """Pencere başlıkları, menüler ve kilit ekranı da aynı yazı tipini kullansın."""
    y = {k: str(a.get(k, "piksel"))[:90] for k in ("sistem", "saat")}
    if y != oku("yazitipi.json"):
        sakla("yazitipi.json", y)
        if "--oturum" in sys.argv:
            labwc_yaz()
            calistir("labwc", "--reconfigure")
    return ""


# yalnız kendi oturumumuzda
OTURUM_ISLER = {"ekranlar": ekranlar, "ekran_yaz": ekran_yaz, "ekran_sakla": ekran_sakla,
                "klavye": klavye, "klavye_yaz": klavye_yaz, "duzen": duzen, "duzen_degis": duzen_degis, "bekleme": bekleme, "gece": gece}
ISLER = {"kedi_durum": kedi_durum, "duvar_oteki": duvar_oteki, "yazitipleri": yazitipleri, "yazitipi_yaz": yazitipi_yaz, "durum": durum, "ses": ses, "aygit": aygit, "parlaklik": parlaklik, "gucmodu": gucmodu,
         "wifi": wifi, "wifi_ac": wifi_ac, "wifi_baglan": wifi_baglan, "wifi_kes": wifi_kes,
         "yazici": yazicilar, "yazici_sec": yazici_sec, "yazici_dene": yazici_dene,
         "yazici_iptal": yazici_iptal, "yazdir": yazdir,
         "bt": bt, "bt_ac": bt_ac, "bt_bag": bt_bag, "bt_guvenli": bt_guvenli}
