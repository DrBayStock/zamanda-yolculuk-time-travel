# Lisans: GPL-3.0 (LICENSE dosyasına bak)
"""Oyun kolunun çubuğuyla imleç: sağ çubuk gezdirir, R2 tıklar, L2 sağ tıklar, sol çubuk sayfayı kaydırır.

Kolun touchpad'i varsa onu sistem zaten touchpad olarak tanır, burada bir şey yapılmaz.
"Analog çubuk" seçilmedikçe kol dinlenmez. Kol yalnız okunur; imleç Wayland'ın sanal faresiyle (wlr-virtual-pointer) oynatılır.
"""
import fcntl
import os
import select
import socket
import struct
import threading
import time
from pathlib import Path

import katman

KOK = Path("/sys/class/input")
AYGIT = Path("/dev/input")
OLAY = struct.Struct("llHHi")
X, Y, Z, RX, RY, RZ = range(6)
GAZ, FREN = 9, 10
GUNEY, TL2, TR2, THUMBR, DOKUN = 304, 312, 313, 318, 330
DUGME = {304: "a", 305: "b", 307: "x", 308: "y", 310: "lb", 311: "rb", 544: "ust", 545: "alt", 546: "sol", 547: "sag"}
HX, HY = 16, 17
YON = ("sag", "sol", "alt", "ust")
SOL, SAG = 272, 273
HIZ = {1: 700, 2: 1200, 3: 2000}


def _bit(yol):
    try:
        l = yol.read_text().split()
    except OSError:
        return 0
    b = struct.calcsize("l") * 8
    return sum(int(q, 16) << b * i for i, q in enumerate(reversed(l)))


def _sony(ad):
    try:
        return (KOK / ad / "device/id/vendor").read_text().strip().lower() == "054c"
    except OSError:
        return False


def kollar():
    """[(event adı, kolun adı, touchpad'i var mı, eksenler)]"""
    l, d = [], []
    for k in sorted(KOK.glob("event*")):
        tus, eks = _bit(k / "device/capabilities/key"), _bit(k / "device/capabilities/abs")
        try:
            ad = (k / "device/name").read_text().strip()
        except OSError:
            continue
        if tus >> GUNEY & 1 and eks & 3 == 3:
            l.append((k.name, ad, eks))
        elif tus >> DOKUN & 1 and eks & 3 == 3:
            d.append(ad)
    return [(n, ad, any(q.startswith(ad) for q in d), eks) for n, ad, eks in l]


class Fare(katman.Katman):
    """Sanal fare."""

    def __init__(self, sure=1):
        self.son, self.tampon, self.kalan, self.var = 1, b"", [], {}
        self.hazir = self.kapandi = self.bitti = False
        yol = os.environ.get("WAYLAND_DISPLAY") or "wayland-0"
        if not yol.startswith("/"):
            yol = os.path.join(os.environ.get("XDG_RUNTIME_DIR", ""), yol)
        self.s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM | socket.SOCK_CLOEXEC)
        try:
            self.s.settimeout(sure)
            self.s.connect(yol)
            self.kayit = self.yeni()
            self.yolla(1, 1, "I", self.kayit)
            self.tamam = self.yeni()
            self.yolla(1, 0, "I", self.tamam)
            self.bekle(lambda: self.bitti, sure)
            m = self.bagla("zwlr_virtual_pointer_manager_v1", 1)
            self.f = self.yeni()
            self.yolla(m, 0, "II", 0, self.f)
        except BaseException:
            self.s.close()
            raise

    @staticmethod
    def an():
        return int(time.monotonic() * 1000) & 0xffffffff

    def git(self, dx, dy):
        self.yolla(self.f, 0, "Iii", self.an(), int(dx * 256), int(dy * 256))
        self.yolla(self.f, 4, "")

    def tus(self, b, basik):
        self.yolla(self.f, 2, "III", self.an(), b, int(basik))
        self.yolla(self.f, 4, "")

    def kaydir(self, dy):
        self.yolla(self.f, 5, "I", 2)  # sürekli kaydırma: parmakla kaydırma gibi
        self.yolla(self.f, 3, "IIi", self.an(), 0, int(dy * 256))
        self.yolla(self.f, 4, "")


class Acik:
    """Açılmış bir kol."""

    def __init__(self, ad, eks):
        # çekirdek PlayStation'da üçgen ile kareyi Xbox'takinin tersi numarayla bildirir
        self.dug = DUGME | ({307: "y", 308: "x"} if _sony(ad) else {})
        self.fd = os.open(AYGIT / ad, os.O_RDONLY | os.O_NONBLOCK | os.O_CLOEXEC)
        self.sag = (RX, RY) if eks >> RX & 1 and eks >> RY & 1 else (Z, RZ)
        self.tet = {RZ: SOL, Z: SAG} if self.sag[0] == RX else {}
        self.tet |= {GAZ: SOL, FREN: SAG}
        self.ara, self.e, self.t, self.yon = {}, {}, {}, None
        self.yeni = set()  # bilgisayar meşgulken basıp bırakma birlikte gelirse tıklama kaybolmasın
        for k in (*range(11), HX, HY):
            if eks >> k & 1 and k in (HX, HY):
                self.e[k] = 0
            elif eks >> k & 1:
                try:
                    v = struct.unpack("6i", fcntl.ioctl(self.fd, 0x80184540 + k, bytes(24)))
                except OSError:
                    v = (0, 0, 255, 0, 0, 0) if k in self.tet else (0, -32768, 32767, 0, 0, 0)
                self.ara[k] = v[1], v[2]
                self.e[k] = v[0] if k in self.tet or v[1] < 0 or v[0] else (v[1] + v[2]) // 2

    def oku(self):
        g = os.read(self.fd, OLAY.size * 64)
        if not g:
            raise OSError("kol çıktı")
        for i in range(0, len(g) - OLAY.size + 1, OLAY.size):
            _, _, tur, k, v = OLAY.unpack_from(g, i)
            if tur == 3 and k in self.e:
                self.e[k] = v
            elif tur == 1:
                self.t[k] = bool(v)
                if v:
                    self.yeni.add(k)

    def oran(self, k):
        a, b = self.ara.get(k, (0, 0))
        return max(-1, min(1, (self.e[k] - a) / (b - a) * 2 - 1)) if b > a else 0

    def tuslar(self, cubuk):
        """Basılı düğmeler; cubuk: sol çubuk da yön sayılsın mı"""
        s = {self.dug[k] for k in {k for k, v in self.t.items() if v} | self.yeni if k in self.dug}
        x, y = self.e.get(HX, 0), self.e.get(HY, 0)
        if x and y:  # ok tuşunda çapraz: ilk basılan yön sürer
            x, y = (x, 0) if self.yon in YON[:2] else (0, y)
        if not (x or y) and cubuk:
            x, y = self.cubuk(self.oran(X), self.oran(Y))
        self.yon = next((a for a, b in zip(YON, (x > .5, x < -.5, y > .5, y < -.5)) if b), None)
        return s | {a for a, b in zip(YON, (x > .6, x < -.6, y > .6, y < -.6)) if b}

    def cubuk(self, x, y):
        """Çubuk aynı anda tek yön verir: baskın eksen; sınırda titreme ve çapraz kaçış yön değiştirmez."""
        r, b, k = (x * x + y * y) ** .5, max(abs(x), abs(y)), min(abs(x), abs(y))
        if r < .35:
            return 0, 0
        q = YON[(0 if x > 0 else 1) if abs(x) >= abs(y) else (2 if y > 0 else 3)]
        if not self.yon:
            q = q if r > .55 and b > k * 1.25 else None
        elif q != self.yon and not (r > .55 and b > k * 1.7):
            q = self.yon
        return {YON[0]: (1, 0), YON[1]: (-1, 0), YON[2]: (0, 1), YON[3]: (0, -1)}.get(q, (0, 0))

    def basik(self, d):
        """d: SOL (R2 ya da sağ çubuğa basma) / SAG (L2)"""
        t = (TR2, THUMBR) if d == SOL else (TL2,)
        return any(self.t.get(k) or k in self.yeni for k in t) \
            or any(self.oran(k) > -.1 for k, q in self.tet.items() if q == d and k in self.ara)

    def kapat(self):
        os.close(self.fd)


def egri(x, y, olu=.16):
    """Çubuğun ortadaki boşluğu atılır, az itince yavaş, çok itince hızlı gider."""
    m = (x * x + y * y) ** .5
    if m < olu:
        return 0, 0
    k = min(1, (m - olu) / (1 - olu)) ** 1.9 / m
    # düz itilirken yana kaçış sayılmaz: imleç dümdüz gider
    d = lambda a, b: max(0, abs(a) - abs(b) * .16) * (1 if a > 0 else -1)  # noqa: E731
    return d(x, y) * k, d(y, x) * k


class Kol:
    def __init__(self):
        self.analog, self.hiz = False, 2
        self.oyunda = False   # öndeki pencere bir oyun: imleç karışmaz
        self.kay = True       # sol çubuk kaydırır (oyun ekranında kutular arasında gezer)
        self.klavye = False   # Ekran Klavyesi açık: düğmeler ve sol çubuk onun
        self.tus = None       # tus(ad): düğmeye basılınca başka iş parçacığından çağrılır
        self.uyan = threading.Event()
        self.is_ = None

    def ayarla(self, analog, hiz):
        self.analog, self.hiz = analog, hiz if hiz in HIZ else 2
        self.uyan.set()
        if analog and not self.is_:
            self.is_ = threading.Thread(target=self.dongu, daemon=True)
            self.is_.start()

    def dongu(self):
        while True:
            if not self.analog:
                self.uyan.clear()
                self.uyan.wait()
                continue
            try:
                self.calis()
            except (OSError, ValueError, struct.error):
                time.sleep(3)  # masaüstü kapanıyor ya da sanal fare yok

    def calis(self):
        f, ac, tara, basik = Fare(), {}, 0, {SOL: False, SAG: False}
        f.s.settimeout(1)
        once = time.monotonic()
        gider, once_t = False, {}
        try:
            while self.analog:
                an = time.monotonic()
                if an >= tara:
                    tara = an + 3
                    for n, _, _, eks in kollar():
                        if n not in ac:
                            try:
                                ac[n] = Acik(n, eks)
                            except OSError:
                                pass
                haz = select.select([f.s, *(q.fd for q in ac.values())], [], [], .01 if gider else 1)[0]
                if f.s in haz:
                    f.oku()
                for n, q in list(ac.items()):
                    if q.fd in haz:
                        try:
                            q.oku()
                        except BlockingIOError:
                            pass
                        except OSError:
                            q.kapat()
                            del ac[n]
                an = time.monotonic()
                dt, once = min(.03, an - once) if gider else .01, an
                # Steam aynı kolu bir de sanal kol olarak gösterebilir: en çok itilen sayılır, toplanmaz
                en = lambda l: max(l, key=lambda q: abs(q[0]) + abs(q[1]), default=(0, 0))
                x, y = en([egri(q.oran(q.sag[0]), q.oran(q.sag[1])) for q in ac.values()])
                # yana itilirken kaydırmaz: düz giden bir seçim altından kaymasın
                _, w = en([egri(0, q.oran(Y)) for q in ac.values() if abs(q.oran(Y)) > abs(q.oran(X)) * 1.2])
                if self.oyunda:
                    x = y = w = 0
                if not self.kay or self.klavye:
                    w = 0
                bas = set() if self.oyunda or not self.kay else set().union(*(q.tuslar(self.klavye) for q in ac.values()))
                for t in list(once_t):
                    if t not in bas:
                        del once_t[t]
                for t in bas:  # yönler ve silme basılı tutunca yinelenir
                    if t not in once_t or an >= once_t[t] and self.klavye and (t in YON or t == "x"):
                        once_t[t] = an + (.13 if t in once_t else .42)
                        if self.tus:
                            self.tus(t)
                if x or y:
                    f.git(x * HIZ[self.hiz] * dt, y * HIZ[self.hiz] * dt)
                if w:
                    f.kaydir(w * 1100 * dt)
                for d in basik:
                    b = not self.oyunda and any(q.basik(d) for q in ac.values())
                    if b != basik[d]:
                        basik[d] = b
                        f.tus(d, b)
                gider = bool(x or y or w or bas or any(q.yeni for q in ac.values()))
                for q in ac.values():
                    q.yeni.clear()
        finally:
            for d, b in basik.items():
                if b:
                    try:
                        f.tus(d, False)
                    except OSError:
                        pass
            for q in ac.values():
                q.kapat()
            f.s.close()
