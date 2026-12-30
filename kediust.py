# Lisans: GPL-3.0 (LICENSE dosyasına bak)
"""Evcil hayvanları açık programların önünde gezdirir (wlr-layer-shell).

Ekranı kaplayan saydam bir katmandır; yalnız hayvanların, mama kabının ve oyuncağın olduğu yerler
tıklanır, gerisinde tıklama arkadaki programa geçer. Tam ekran oyun ve videonun önüne çıkmaz, klavyeyi almaz.
Ne çizileceğini masaüstü sayfası söyler; burası yalnız çizer ve tıklamaları geri bildirir.
"""
import base64
import mmap
import os
import select
import socket
import struct
import sys
import time

from PyQt6.QtCore import QObject, QPointF, QRect, QRectF, QSocketNotifier, Qt, QTimer
from PyQt6.QtGui import QColor, QFont, QImage, QPainter, QPainterPath, QPen, QPolygonF, QRegion, QTransform

import katman


class Cam(katman.Katman):
    """Ekranı kaplayan saydam yüzey: iki tampon, tıklama bölgesi ve fare."""

    def __init__(self, ekran, olcek, fare, sure=0.6, kat_no=2):
        self.olcek, self.fare = olcek, fare
        self.son, self.tampon, self.kalan, self.var = 1, b"", [], {}
        self.hazir = self.kapandi = self.bitti = False
        self.boyut, self.kareler, self.sira, self.eski, self.eski2 = (0, 0), [], 0, [], []
        self.isaretci = self.bicim = self.oturak = 0
        self.yer, self.adlar, self.ekranlar = (0, 0), {}, []
        yol = os.environ.get("WAYLAND_DISPLAY") or "wayland-0"
        if not yol.startswith("/"):
            yol = os.path.join(os.environ.get("XDG_RUNTIME_DIR", ""), yol)
        self.s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM | socket.SOCK_CLOEXEC)
        try:
            self.s.settimeout(sure)
            self.s.connect(yol)
            self.kayit = self.yeni()
            self.yolla(1, 1, "I", self.kayit)
            self.es(sure)
            self.yuzeyler = self.bagla("wl_compositor", 4)
            self.shm = self.bagla("wl_shm", 1)
            kat = self.bagla("zwlr_layer_shell_v1", 1)
            self.oturak = self.bagla("wl_seat", 1)
            for no in self.ekranlar:
                n = self.yeni()
                self.yolla(self.kayit, 0, "IsII", no, "wl_output", 4, n)
                self.adlar[n] = ""
            self.es(sure)
            cikis = next((n for n, a in self.adlar.items() if a == ekran), 0)
            self.yuzey = self.yeni()
            self.yolla(self.yuzeyler, 0, "I", self.yuzey)
            self.kat = self.yeni()
            self.yolla(kat, 0, "IIIIs", self.kat, self.yuzey, cikis, kat_no, "zaman-hayvan")
            self.yolla(self.kat, 0, "II", 0, 0)
            self.yolla(self.kat, 1, "I", 15)  # dört kenara yapışık: bütün ekran
            self.yolla(self.kat, 2, "i", -1)
            self.yolla(self.kat, 4, "I", 0)
            self.bolge([])
            self.yolla(self.yuzey, 8, "i", olcek)
            self.yolla(self.yuzey, 6, "")
            self.bekle(lambda: self.hazir, sure)
            self.tamponlar()
        except BaseException:
            self.kapat()
            raise

    def es(self, sure):
        """Şimdiye kadarki isteklerin yanıtını bekler."""
        self.tamam, self.bitti = self.yeni(), False
        self.yolla(1, 0, "I", self.tamam)
        self.bekle(lambda: self.bitti, sure)

    def oku(self):
        g = self.s.recv(65536)
        if not g:
            raise OSError("Wayland bağlantısı kapandı")
        self.tampon += g
        while len(self.tampon) >= 8:
            nesne, b = struct.unpack_from("=II", self.tampon)
            boy, olay = b >> 16, b & 0xffff
            if boy < 8 or len(self.tampon) < boy:
                break
            v, self.tampon = self.tampon[8:boy], self.tampon[boy:]
            self.olay(nesne, olay, v)

    def olay(self, nesne, olay, v):
        if nesne == 1 and olay == 0:
            raise OSError("Wayland: " + v[12:].split(b"\0")[0].decode(errors="replace"))
        if nesne == self.kayit and olay == 0:
            no, uz = struct.unpack_from("=II", v)
            surum = struct.unpack_from("=I", v, 8 + uz + (-uz % 4))[0]
            ad = v[8:8 + uz - 1].decode()
            if ad == "wl_output" and surum >= 4:
                self.ekranlar.append(no)
            self.var[ad] = (no, surum)
        elif nesne == getattr(self, "tamam", 0):
            self.bitti = True
        elif nesne == self.oturak and nesne and olay == 0:
            if struct.unpack_from("=I", v)[0] & 1 and not self.isaretci:  # fare var (sonradan da takılabilir)
                self.fare_bagla()
        elif nesne in self.adlar and olay == 4:
            self.adlar[nesne] = v[4:].split(b"\0")[0].decode(errors="replace")
        elif nesne == getattr(self, "kat", 0):
            if olay == 0:
                no, w, h = struct.unpack_from("=III", v)
                self.yolla(self.kat, 6, "I", no)
                yeni = self.hazir and (w, h) != self.boyut
                self.boyut, self.hazir = (w, h), True
                if yeni:
                    self.tamponlar()
            else:
                self.kapandi = True
        elif nesne == self.isaretci and nesne:
            if olay == 0:  # girdi
                no, _, x, y = struct.unpack_from("=IIii", v)
                self.yer = (x / 256, y / 256)
                if self.bicim:
                    self.yolla(self.bicim, 1, "II", no, 4)  # el
            elif olay == 2:
                _, x, y = struct.unpack_from("=Iii", v)
                self.yer = (x / 256, y / 256)
                self.fare("git", *self.yer, 0)
            elif olay == 3:
                _, _, dugme, basili = struct.unpack_from("=IIII", v)
                if dugme in (0x110, 0x111):
                    self.fare("bas" if basili else "birak", *self.yer, 0 if dugme == 0x110 else 2)

    def fare_bagla(self):
        self.isaretci = self.yeni()
        self.yolla(self.oturak, 0, "I", self.isaretci)
        if "wp_cursor_shape_manager_v1" in self.var:
            b = self.bagla("wp_cursor_shape_manager_v1", 1)
            self.bicim = self.yeni()
            self.yolla(b, 1, "II", self.bicim, self.isaretci)

    def tamponlar(self):
        w, h = self.boyut[0] * self.olcek, self.boyut[1] * self.olcek
        if not 0 < w * h < 1 << 27:
            raise OSError("Ekranın boyu okunamadı")
        for _, resim in self.kareler:
            self.yolla(resim, 0, "")
        self.kareler = []
        self.eski = self.eski2 = [QRect(0, 0, w, h)]
        for _ in range(2):
            fd = os.memfd_create("zaman-hayvan", os.MFD_CLOEXEC)
            try:
                os.ftruncate(fd, w * h * 4)
                m = mmap.mmap(fd, w * h * 4)
                havuz, resim = self.yeni(), self.yeni()
                self.yolla(self.shm, 0, "Ii", havuz, w * h * 4, fd=fd)
            finally:
                os.close(fd)
            self.yolla(havuz, 0, "IiiiiI", resim, 0, w, h, w * 4, 0)
            self.yolla(havuz, 1, "")
            self.kareler.append((m, resim))
        self.tuval = QImage(w, h, QImage.Format.Format_ARGB32_Premultiplied)
        self.tuval.fill(Qt.GlobalColor.transparent)

    def bolge(self, l):
        """Yalnız bu dikdörtgenler tıklanır."""
        b = self.yeni()
        self.yolla(self.yuzeyler, 1, "I", b)
        for x, y, w, h in l:
            self.yolla(b, 1, "iiii", int(x), int(y), int(w), int(h))
        self.yolla(self.yuzey, 5, "I", b)
        self.yolla(b, 0, "")

    def cizim(self, boya, alan, tik):
        """alan: bu karede dolu dikdörtgenler (tampon pikseli). Öncekiyle birlikte yalnız oralar yenilenir."""
        if self.kapandi:
            raise OSError("Katman kapandı")
        m, resim = self.kareler[self.sira]
        q = self.tuval
        self.sira ^= 1
        # arka tampon iki kare geride: son iki karenin yeri de temizlenir
        kirli = [r for r in (r.intersected(q.rect()) for r in (*alan, *self.eski, *self.eski2)) if not r.isEmpty()]
        yer = QRegion()
        for r in kirli:
            yer = yer.united(r)
        p = QPainter(q)
        p.setClipRegion(yer)
        p.setCompositionMode(QPainter.CompositionMode.CompositionMode_Clear)
        p.fillRect(q.rect(), Qt.GlobalColor.transparent)
        p.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceOver)
        p.scale(self.olcek, self.olcek)
        boya(p)
        p.end()
        bit, satir = q.constBits(), q.bytesPerLine()
        bit.setsize(satir * q.height())
        bit = memoryview(bit)
        for r in kirli:  # yalnız değişen satır parçaları ortak belleğe geçer
            for y in range(r.top(), r.bottom() + 1):
                a = y * satir + r.left() * 4
                m[a:a + r.width() * 4] = bit[a:a + r.width() * 4]
        self.eski2, self.eski = self.eski, alan
        self.yolla(self.yuzey, 1, "Iii", resim, 0, 0)
        for r in kirli:
            self.yolla(self.yuzey, 9, "iiii", r.x(), r.y(), r.width(), r.height())
        self.bolge(tik)
        self.yolla(self.yuzey, 6, "")


class Hayvanlar(QObject):
    """Sayfadan gelen listeyi çizer. Öğe: {i, x, y, w, h, t: [aşağı, en, boy, açı], r: resim, d: tıklanır}
    ya da {i, yazi…}, {i, kalp…}, {i, yol…}."""

    def __init__(self, pencere, ekran=None):
        super().__init__(pencere)
        self.ekran, self.ek = ekran or pencere.screen, 1 if ekran else 0
        self.p, self.cam, self.resim, self.l, self.yer = pencere, None, {}, [], {}
        self.don = QTimer(self, interval=33)
        self.don.timeout.connect(self.ciz)

    def fare(self, tur, x, y, dugme):
        self.p.kopru.yap.emit('{"is":"kedust","t":"%s","x":%.1f,"y":%.1f,"b":%d,"ek":%d}' % (tur, x / self.k, y / self.k, dugme, self.ek))

    def ac(self, en):
        e = self.ekran()
        self.cam = Cam(e.name(), max(1, min(3, -int(-e.devicePixelRatio() // 1))), self.fare,
                       kat_no=3 if self.ustte() else 2)
        self.k = self.cam.boyut[0] / max(1, en)  # sayfa pikseli → ekran noktası
        self.dinle = QSocketNotifier(self.cam.s.fileno(), QSocketNotifier.Type.Read, self)
        self.dinle.activated.connect(self.geldi)

    def ustte(self):
        """İkinci masaüstü tam ekran kaldıysa önüne yalnız en üst katman çıkar."""
        if self.oy and any(w.uygulama == "oyunm" for w in self.p.tekler.values()):
            return True  # oyun ekranı bütün ekranı kaplar; hayvanlar onun önünde istendi
        w = next(iter(self.p.ikinci.values()), None) if self.ek else None
        return bool(w and w.isFullScreen())

    def geldi(self):
        try:
            while self.cam and select.select([self.cam.s], [], [], 0)[0]:
                self.cam.oku()
        except Exception as h:
            self.hata(h)

    def hata(self, h):
        try:  # asıl neden kuyrukta bekliyor olabilir
            while self.cam and select.select([self.cam.s], [], [], 0)[0]:
                self.cam.oku()
        except Exception as h2:
            h = h2
        print(f"[hayvanlar] {h}", file=sys.stderr, flush=True)
        self.kapat()
        self.p.kopru.yap.emit('{"is":"kedust","t":"koptu","ek":%d}' % self.ek)

    def kapat(self):
        self.don.stop()
        if self.cam:
            self.dinle.setEnabled(False)
            self.cam.kapat()
            self.cam = None
        self.l, self.yer, self.resim = [], {}, {}

    def al(self, o):
        """Sayfanın her karede çağırdığı iş. Olmazsa False: sayfa hayvanları kendi içinde gösterir."""
        if not o:
            self.kapat()
            return True
        self.oy = bool(o.get("oy"))
        try:
            if self.cam and self.kat != self.ustte():
                self.kapat()
                return {"eksik": [q["r"] for q in o["l"] if "r" in q]}
            if not self.cam:
                self.resim, self.yer = {}, {}
                self.kat = self.ustte()
                self.ac(o["en"])
            for ad, (w, h, v) in o.get("r", {}).items():
                if len(self.resim) > 600:
                    self.resim.clear()
                b = base64.b64decode(v)
                self.resim[ad] = QImage(b, w, h, w * 4, QImage.Format.Format_RGBA8888).copy()
        except Exception as h:  # süs yüzünden masaüstü kapanmasın
            print(f"[hayvanlar] {h}", file=sys.stderr, flush=True)
            self.kapat()
            return False
        s = time.monotonic()
        for q in o["l"]:
            if "t" in q:  # yumuşak geçiş: hayvan bir adımda sıçramasın
                y = (q["x"], q["y"], *q["t"])
                e = self.yer.get(q["i"])
                if e and q.get("g") and abs(e[1][0] - y[0]) + abs(e[1][1] - y[1]) < 200:
                    b = self.simdi(q["i"], s)
                    if b[3] * y[3] < 0:  # yön değişince ezilmeden döner
                        b = (*b[:3], y[3], b[4], y[5])
                    self.yer[q["i"]] = (b, y, s) if y != e[1] else e
                else:
                    self.yer[q["i"]] = (y, y, 0)
        self.l = o["l"]
        eksik = [q["r"] for q in self.l if "r" in q and q["r"] not in self.resim]
        if not self.don.isActive():
            self.don.start()
        self.ciz()
        return {"eksik": eksik} if eksik else True

    def simdi(self, i, s):
        a, b, t = self.yer[i]
        u = min(1, (s - t) / .1)
        return tuple(x + (y - x) * u for x, y in zip(a, b))

    def ciz(self):
        if not self.cam:
            return self.don.stop()
        s, isler, alan, tik, suren = time.monotonic(), [], [], [], False
        o = self.cam.olcek
        gizli = any(w.uygulama in ("koru", "kapat") or w.uygulama == "oyunm" and not self.oy for w in self.p.tekler.values())
        gizli = gizli or any(q["app"] == "zamanda-yolculuk" and q["ad"].startswith("Karartma") for q in self.p.acik_l)  # şifre soruluyor
        if self.ustte():  # en üst katman tam ekran oyun ve videonun da önüne geçerdi: onlar açıkken gizlenir
            gizli = gizli or bool(getattr(self.p, "acik_menu", None)) or any(q["tam"] and not q["kucuk"] and not q["ad"].startswith("Zamanda Yolculuk") and q["app"] != "zamanda-yolculuk" for q in self.p.acik_l)

        def ekle(r, f):
            r = QTransform.fromScale(self.k, self.k).mapRect(r)
            alan.append(QRectF(r.x() * o, r.y() * o, r.width() * o, r.height() * o).toAlignedRect().adjusted(-3, -3, 3, 3))
            isler.append(f)

        for q in () if gizli else self.l:
            if "t" in q:
                x, y, asagi, en, boy, aci = self.simdi(q["i"], s)
                suren |= s - self.yer[q["i"]][2] < .1
                w, h = q["w"], q["h"]
                d = QTransform().translate(x + w / 2, y + h / 2 + asagi).scale(en, boy).rotate(aci)
                kutu, resim = QRectF(-w / 2, -h / 2, w, h), self.resim.get(q["r"])
                if not resim:
                    continue
                r = d.mapRect(kutu)
                ekle(r, lambda p, d=d, k=kutu, m=resim: (p.setTransform(d, True), p.drawImage(k, m)))
                if q.get("d"):
                    tik.append((r.x() * self.k, r.y() * self.k, r.width() * self.k + 1, r.height() * self.k + 1))
            elif "yazi" in q:
                r = QRectF(q["x"], q["y"], q["w"], q["h"])

                def f(p, q=q, r=r):
                    p.fillRect(r, QColor(q["z"]))
                    p.setPen(QPen(QColor(q["c"]), 2, join=Qt.PenJoinStyle.MiterJoin))
                    p.drawRect(r.adjusted(1, 1, -1, -1))
                    y = QFont([*q["f"], "DM Mono", "monospace"])
                    y.setPixelSize(q.get("b", 13))
                    p.setFont(y)
                    p.drawText(r.adjusted(8, 4, -6, -4), Qt.TextFlag.TextWordWrap | Qt.AlignmentFlag.AlignVCenter, q["yazi"])
                ekle(r, f)
            elif "kalp" in q:
                def f(p, q=q):
                    p.setOpacity(q["o"])
                    y = QFont(["DM Mono", "monospace"])
                    y.setPixelSize(q.get("b", 16))
                    p.setFont(y)
                    p.setPen(QColor(q["c"]))
                    if q["kalp"] == "\u25a0":  # vurma parçacığı: küçük kare
                        p.fillRect(QRectF(q["x"], q["y"], 5, 5), QColor(q["c"]))
                    else:
                        p.drawText(QRectF(q["x"], q["y"], 20, 20), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop, q["kalp"])
                ekle(QRectF(q["x"], q["y"], 20, 22), f)
            elif "yol" in q:
                n = QPainterPath()
                n.addPolygon(QPolygonF([QPointF(*a) for a in q["yol"]]))

                def f(p, n=n, q=q):
                    p.setPen(QPen(QColor(q["c"]), q["k"]))
                    p.drawPath(n)
                ekle(n.boundingRect().adjusted(-2, -2, 2, 2), f)

        def boya(p):
            p.scale(self.k, self.k)
            for f in isler:
                p.save()
                f(p)
                p.restore()
        try:
            self.cam.cizim(boya, alan, tik)
        except Exception as h:
            return self.hata(h)
        if not suren and not gizli:
            self.don.stop()
