#!/usr/bin/env python3
# Lisans: GPL-3.0 (LICENSE dosyasına bak)
"""Bir hizmet ya da program yönetici izni isteyince şifreyi soran pencere (polkit onayı), 3.1 görünümünde.

  onay.py              oturum boyunca bekler; polkit sorunca pencereyi açar
  onay.py pencere      pencerenin kendisi (yukarıdaki açar; aralarında boru vardır)
  onay.py sor "yazı"   sudo -A gibi SUDO_ASKPASS isteyenler için: şifreyi standart çıktıya yazar

Şifre yalnız pencereden bekleyen sürece boruyla, oradan polkit'in kendi yardımcısına gider: dosyaya,
komut satırına ve kayda yazılmaz. Doğru olup olmadığına polkit karar verir.
"""
import ctypes
import json
import os
import pwd
import shutil
import subprocess
import sys
from pathlib import Path

BURASI = Path(__file__).resolve().parent
sys.path.insert(0, str(BURASI.parent))
YOL = "/org/zamandayolculuk/Onay"
AD = "org.freedesktop.PolicyKit1"
DENEME = 3
XML = """<node><interface name="org.freedesktop.PolicyKit1.AuthenticationAgent">
<method name="BeginAuthentication"><arg type="s" direction="in"/><arg type="s" direction="in"/><arg type="s" direction="in"/>
<arg type="a{ss}" direction="in"/><arg type="s" direction="in"/><arg type="a(sa{sv})" direction="in"/></method>
<method name="CancelAuthentication"><arg type="s" direction="in"/></method></interface></node>"""


def gizli():
    """Aynı kullanıcının öteki programları bu sürecin belleğini okuyamasın, çökerse dökümü çıkmasın."""
    ctypes.CDLL(None).prctl(4, 0, 0, 0, 0)


# ------------------------------------------------------------------ bekleyen süreç
def bekle(surec=0):
    import gi
    gi.require_version("PolkitAgent", "1.0")
    gi.require_version("Polkit", "1.0")
    from gi.repository import Gio, GLib, Polkit, PolkitAgent
    gizli()
    dongu, sira, durum = GLib.MainLoop(), [], {"is": None, "kod": 1, "sahip": ""}
    yol = Gio.bus_get_sync(Gio.BusType.SYSTEM, None)

    class Is:
        """Bir soru: pencere, polkit oturumu ve bekleyen cevap."""

        def __init__(self, eylem, mesaj, ayr, cerez, kimler, cagri):
            self.eylem, self.mesaj, self.ayr, self.cerez, self.cagri = eylem, mesaj, ayr, cerez, cagri
            self.uid = []
            for tur, d in kimler:
                if tur == "unix-user" and "uid" in d:
                    self.uid.append(int(d["uid"]))
            self.uid = list(dict.fromkeys(self.uid))
            # listede yalnız gerçek kullanıcılar: root ve giriş yapamayan hizmet hesapları, başka kimse yoksa görünür
            self.uid = [u for u in self.uid if insan(u)] or self.uid
            if os.getuid() in self.uid:  # önce oturumun sahibi
                self.uid.remove(os.getuid())
                self.uid.insert(0, os.getuid())
            self.kim, self.kalan, self.soru, self.sifre, self.ot, self.p, self.bitti = 0, DENEME, None, None, None, None, False

        def basla(self):
            if not self.uid:
                return self.bit("Failed", "Onay verecek kullanıcı yok.")
            try:
                self.p = subprocess.Popen([sys.executable, __file__, "pencere"], stdin=subprocess.PIPE, stdout=subprocess.PIPE)
            except OSError as h:
                return self.bit("Failed", str(h))
            self.tampon = b""
            os.set_blocking(self.p.stdout.fileno(), False)
            self.iz = GLib.io_add_watch(self.p.stdout.fileno(), GLib.PRIORITY_DEFAULT,
                                        GLib.IOCondition.IN | GLib.IOCondition.HUP, self.oku)
            self.yolla(mesaj=self.mesaj, eylem=self.eylem, komut=self.ayr.get("command_line") or self.ayr.get("program") or "",
                       kimler=[ad(u) for u in self.uid])
            self.ac()

        def yolla(self, **o):
            try:
                self.p.stdin.write(json.dumps(o).encode() + b"\n")
                self.p.stdin.flush()
            except OSError:
                pass

        def oku(self, *_):
            try:
                b = os.read(self.p.stdout.fileno(), 65536)
            except BlockingIOError:
                return True
            if not b:  # pencere kapatıldı
                self.iz = 0
                self.bit("Cancelled", "Vazgeçildi")
                return False
            self.tampon += b
            while b"\n" in self.tampon and not self.bitti:
                s, self.tampon = self.tampon.split(b"\n", 1)
                o = json.loads(s)
                if o.get("vaz"):
                    self.bit("Cancelled", "Vazgeçildi")
                    return False
                if o.get("kim", self.kim) != self.kim and 0 <= o["kim"] < len(self.uid):
                    self.kim = o["kim"]
                    self.ac()
                if "s" in o:
                    self.sifre = o["s"]
                    self.cevap()
            return not self.bitti

        def ac(self):
            """Seçilen kullanıcı için polkit'in şifre denetimini başlatır."""
            eski, self.ot, self.soru = self.ot, None, None
            if eski:
                eski.cancel()
            ot = self.ot = PolkitAgent.Session.new(Polkit.UnixUser.new(self.uid[self.kim]), self.cerez)
            ot.connect("request", self.sordu)
            ot.connect("show-info", lambda o, y: o is self.ot and self.yolla(bilgi=y))
            ot.connect("show-error", lambda o, y: o is self.ot and self.yolla(bilgi=y))
            ot.connect("completed", self.sonuc)
            ot.initiate()

        def sordu(self, ot, yazi, acik):
            if ot is not self.ot:
                return
            self.soru = True
            if acik or yazi.strip().rstrip(":").lower() not in ("password", "parola", "şifre"):
                self.yolla(soru=yazi, acik=acik)
            self.cevap()

        def cevap(self):
            if self.soru and self.sifre is not None:
                s, self.sifre, self.soru = self.sifre, None, None
                self.ot.response(s)

        def sonuc(self, ot, oldu):
            if ot is not self.ot or self.bitti:
                return
            self.ot = None
            if oldu:
                return self.bit()
            self.kalan -= 1
            if self.kalan <= 0:
                return self.bit("Failed", "Şifre yanlış.")
            self.yolla(yanlis=1)
            self.ac()

        def bit(self, hata="", yazi=""):
            if self.bitti:
                return
            self.bitti = True
            self.sifre = None
            if self.ot:
                self.ot.cancel()
            if self.p:
                self.yolla(bit=1)
                self.p.stdin.close()
                p = self.p
                GLib.timeout_add(1500, lambda: (p.poll() is None and p.kill(), p.poll())[1] is None)
            if hata:
                self.cagri.return_dbus_error(f"{AD}.Error.{hata}", yazi)
            else:
                self.cagri.return_value(None)
            durum["is"] = None
            GLib.idle_add(sonraki)

    def insan(u):
        try:
            q = pwd.getpwuid(u)
        except KeyError:
            return False
        return u >= 1000 and u != 65534 and not q.pw_shell.endswith(("nologin", "/false"))

    def ad(u):
        try:
            return pwd.getpwuid(u).pw_name
        except KeyError:
            return str(u)

    def sonraki():
        if not durum["is"] and sira:
            durum["is"] = sira.pop(0)
            durum["is"].basla()
        return False

    def cagri(_b, gonderen, _y, _a, metot, p, c):
        if gonderen != durum["sahip"]:  # yalnız polkit'in kendisi sorabilir
            return c.return_dbus_error(AD + ".Error.NotAuthorized", "Bu soruyu yalnız polkit sorabilir.")
        p = p.unpack()
        if metot == "BeginAuthentication":
            sira.append(Is(p[0], p[1], p[3], p[4], p[5], c))
            return sonraki()
        for i in [q for q in sira if q.cerez == p[0]]:
            sira.remove(i)
            i.bit("Cancelled", "Vazgeçildi")
        if durum["is"] and durum["is"].cerez == p[0]:
            durum["is"].bit("Cancelled", "Vazgeçildi")
        c.return_value(None)

    def konu():
        if surec:
            return "unix-process", {"pid": GLib.Variant("u", surec), "start-time": GLib.Variant("t", 0)}
        no = os.environ.get("XDG_SESSION_ID")
        if not no:
            y = yol.call_sync("org.freedesktop.login1", "/org/freedesktop/login1", "org.freedesktop.login1.Manager", "GetSessionByPID",
                              GLib.Variant("(u)", (os.getpid(),)), None, 0, 5000, None).unpack()[0]
            no = yol.call_sync("org.freedesktop.login1", y, "org.freedesktop.DBus.Properties", "Get",
                               GLib.Variant("(ss)", ("org.freedesktop.login1.Session", "Id")), None, 0, 5000, None).unpack()[0]
        return "unix-session", {"session-id": GLib.Variant("s", no)}

    def yazil(sahip):
        durum["sahip"] = sahip
        if not sahip:
            return
        dil = os.environ.get("LC_ALL") or os.environ.get("LC_MESSAGES") or os.environ.get("LANG") or "C"
        try:
            yol.call_sync(AD, "/org/freedesktop/PolicyKit1/Authority", AD + ".Authority", "RegisterAuthenticationAgent",
                          GLib.Variant("((sa{sv})ss)", (konu(), dil, YOL)), None, 0, 10000, None)
            print("Onay penceresi hazır.", flush=True)
        except GLib.Error as h:
            print("Onay penceresi açılamadı:", h.message, file=sys.stderr, flush=True)
            dongu.quit()

    yol.register_object(YOL, Gio.DBusNodeInfo.new_for_xml(XML).interfaces[0], cagri, None, None)
    # polkit yeniden başlarsa (güncelleme sonrası) yeniden yazılır; kapalıysa uyandırılır
    yol.call_sync("org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus", "StartServiceByName",
                  GLib.Variant("(su)", (AD, 0)), None, 0, 15000, None)
    Gio.bus_watch_name_on_connection(yol, AD, 0, lambda _b, _a, s: yazil(s), lambda *_: yazil(""))
    yol.set_exit_on_close(False)
    yol.connect("closed", lambda *_: dongu.quit())
    dongu.run()
    return durum["kod"]


# ------------------------------------------------------------------ pencere
def ses():
    for k in (os.environ.get("XDG_DATA_DIRS") or str(BURASI / "paylas")).split(":"):
        for d in sorted((Path(k) / "sounds/ZamandaYolculuk/stereo").glob("dialog-warning-auth.*")):
            for p in ("pw-play", "paplay"):
                if shutil.which(p):
                    subprocess.Popen([p, str(d)], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                    return


def pencere(sor=None):
    gizli()
    from PyQt6.QtCore import QEvent, QRect, QSocketNotifier, Qt, QTimer
    from PyQt6.QtGui import QBrush, QColor, QGuiApplication, QImage, QPainter, QPixmap
    from PyQt6.QtWidgets import (QApplication, QComboBox, QDialog, QGridLayout, QHBoxLayout, QLabel, QLineEdit, QPushButton,
                                 QVBoxLayout, QWidget)
    from dil import kod, t
    from kilit import govde, renkler
    from sistem import yazitipi
    uyg = QApplication(["zamanda-yolculuk"])
    uyg.setStyle("Fusion")
    QGuiApplication.setDesktopFileName("zamanda-yolculuk")
    if kod() in ("ar", "fa", "he", "ur"):
        uyg.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
    vurgu, gri = renkler()[3], govde(renkler())
    kabar = "border:2px solid #000;"
    uyg.setStyleSheet(f"""*{{font-family:"{yazitipi() or "Zaman Yazi"}","Zaman Yazi","DM Mono",monospace;font-size:15px;color:#000}}
        #baslik{{background:{vurgu};color:{"#000" if QColor(vurgu).lightness() > 150 else "#fff"};padding:4px 12px;font-family:"{yazitipi() or "Zaman Baslik"}","Zaman Baslik";font-size:19px;font-weight:bold}} #yanlis{{color:#a00000;font-weight:bold;font-size:14px}}
        #bilgi,#ayr{{font-size:13px}} QLineEdit,QComboBox{{background:#fff;{kabar}padding:5px 8px;min-height:22px;selection-background-color:{vurgu};
        selection-color:#fff;lineedit-password-character:42}} QLineEdit:disabled{{background:#dfdfdf}}
        QComboBox{{combobox-popup:0}} QComboBox QAbstractItemView{{background:#fff;{kabar}selection-background-color:{vurgu};selection-color:#fff}}
        QPushButton{{background:{gri};border:2px solid;border-color:#000;padding:0;min-height:0}}""")

    def kabart(p, r, bas):
        """3.1 kabartması: siyah çerçeve, ışıklı üst ve sol, gölgeli alt ve sağ kenar."""
        p.fillRect(r, QColor("#000"))
        r = r.adjusted(2, 2, -2, -2)
        p.fillRect(r, QColor(gri))
        a, b = ("#808080", gri) if bas else ("#fff", "#808080")
        for x, y, w, h, c in ((r.x(), r.bottom() - 1, r.width(), 2, b), (r.right() - 1, r.y(), 2, r.height(), b),
                              (r.x(), r.y(), r.width(), 2, a), (r.x(), r.y(), 2, r.height(), a)):
            p.fillRect(x, y, w, h, QColor(c))

    class Perde(QWidget):
        """Bütün ekranı kaplar: hangi program açık olursa olsun arkası Bilgisayarı Kapat'taki gibi yavaşça grileşip kararır."""

        def __init__(self, ekran):
            super().__init__(None, Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint)
            self.setWindowTitle("Karartma\u2060")  # labwc kuralı bu adı en önde ve çerçevesiz açar
            self.t, self.renkli, self.gri = 0.0, self.cek(ekran.name()), None
            if self.renkli.isNull():  # görüntü alınamadıysa yalnız karartılır
                self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
            else:
                self.gri = QPixmap.fromImage(self.renkli.convertToFormat(QImage.Format.Format_Grayscale8))
                self.renkli = QPixmap.fromImage(self.renkli)
            self.setScreen(ekran)
            self.setGeometry(ekran.geometry())
            self.saat = QTimer(self, interval=66)
            self.saat.timeout.connect(self.adim)

        @staticmethod
        def cek(ad):
            """Ekranın o anki görüntüsü; yalnız bellekte durur."""
            try:
                return QImage.fromData(subprocess.run(["grim", "-t", "ppm", "-o", ad, "-"], capture_output=True, timeout=4).stdout, "PPM")
            except (OSError, subprocess.SubprocessError):
                return QImage()

        def adim(self):
            self.t = min(1, self.t + 66 / 1600)
            if self.t >= 1:
                self.saat.stop()
            self.update()

        def paintEvent(self, _):
            q, a = QPainter(self), self.rect()
            if self.gri:
                q.drawPixmap(a, self.renkli)
                q.setOpacity(self.t)
                q.drawPixmap(a, self.gri)
            q.setOpacity(.62 * int(self.t * 8) / 8)
            q.fillRect(a, nokta)

        def keyPressEvent(self, e):  # öteki ekrandayken de yazılan şifre kutusuna gitsin
            if ana is not self and ana:
                ana.activateWindow()
                giris.setFocus()
                uyg.sendEvent(giris, e)

        def mousePressEvent(self, _):
            if ana:
                ana.activateWindow()
                giris.setFocus()

        def resizeEvent(self, _):
            if ana is self:
                ortala()

    ana, kare = None, QImage(4, 4, QImage.Format.Format_ARGB32)  # Kapat ekranındaki siyah noktalı doku
    kare.fill(Qt.GlobalColor.transparent)
    for y in range(4):
        for x in range(4):
            if (x < 2) != (y < 2):
                kare.setPixelColor(x, y, QColor("#000"))
    nokta = QBrush(kare)

    class Secme(QComboBox):
        """3.1 açılır listesi: beyaz kutu, ucunda oklu düğme."""

        def paintEvent(self, _):
            p, r = QPainter(self), self.rect()
            sag, en = self.layoutDirection() == Qt.LayoutDirection.RightToLeft, self.height()
            p.fillRect(r, QColor("#000"))
            p.fillRect(r.adjusted(2, 2, -2, -2), QColor("#fff"))
            d = QRect(0 if sag else r.width() - en, 0, en, r.height())
            kabart(p, d, self.view().isVisible())
            x, y = d.center().x() - 5, d.center().y() - 2
            for i in range(6):
                p.fillRect(x + i, y + i, 11 - 2 * i, 1, QColor("#000"))
            y = r.adjusted(en + 6 if sag else 10, 0, -10 if sag else -en - 6, 0)
            p.setPen(QColor("#000"))
            p.setFont(self.font())
            p.drawText(y, Qt.AlignmentFlag.AlignVCenter | (Qt.AlignmentFlag.AlignRight if sag else Qt.AlignmentFlag.AlignLeft),
                       self.fontMetrics().elidedText(self.currentText(), Qt.TextElideMode.ElideRight, y.width()))
            if self.hasFocus():
                k = p.pen()
                k.setStyle(Qt.PenStyle.DotLine)
                p.setPen(k)
                p.drawRect(y.adjusted(-4, 6, 3, -7))

    class Dugme(QPushButton):
        """Kabartmalı 3.1 düğmesi."""

        def paintEvent(self, _):
            p, r, bas = QPainter(self), self.rect(), self.isDown()
            kabart(p, r, bas)
            p.setPen(QColor("#000" if self.isEnabled() else "#808080"))
            p.setFont(self.font())
            p.drawText(r.translated(1, 1) if bas else r, Qt.AlignmentFlag.AlignCenter, self.text())
            if self.hasFocus():
                k = p.pen()
                k.setStyle(Qt.PenStyle.DotLine)
                p.setPen(k)
                p.drawRect(r.adjusted(7, 7, -8, -8))

        def sizeHint(self):
            q = self.fontMetrics().size(0, self.text())
            q.setWidth(max(104, q.width() + 34))
            q.setHeight(q.height() + 18)
            return q

    class Kutu(QDialog):
        """Pencerenin kendisi, karartılmış ekranın ortasında; başlığı giriş ekranındaki gibi."""

        def paintEvent(self, _):
            kabart(QPainter(self), self.rect(), False)

    d = Kutu()
    d.setWindowFlags(Qt.WindowType.Widget)

    def ortala():
        d.adjustSize()
        d.move((ana.width() - d.width()) // 2, (ana.height() - d.height()) // 2)

    def goster():
        nonlocal ana
        l = uyg.screens()
        l.sort(key=lambda e: e is uyg.primaryScreen())  # soru birinci ekranda, en son açılır ki yazılan ona gitsin
        perdeler.extend(Perde(e) for e in l)
        ana = perdeler[-1]
        d.setParent(ana)
        d.installEventFilter(ana)
        ana.eventFilter = lambda _o, e: (e.type() == QEvent.Type.Resize and ortala(), False)[1]
        for w in perdeler:
            w.showFullScreen()
            w.saat.start()
        d.show()
        ortala()
        ana.activateWindow()
        giris.setFocus()
        ses()

    perdeler = []
    resim, mesaj, kim, soru, giris = QLabel(), QLabel(), Secme(), QLabel(t("Şifre:")), QLineEdit()
    yanlis, bilgi, ayr = QLabel(t("Şifre yanlış, yeniden dene.")), QLabel(), QLabel()
    tamam, vaz, ay = Dugme(t("Tamam")), Dugme(t("Vazgeç")), Dugme(t("Ayrıntılar"))
    yanlis.setObjectName("yanlis")
    bilgi.setObjectName("bilgi")
    ayr.setObjectName("ayr")
    resim.setPixmap(QPixmap(str(BURASI / "paylas/kilit.png")))
    for y in (mesaj, bilgi, ayr, yanlis):
        y.setTextFormat(Qt.TextFormat.PlainText)  # soruyu soran program biçimli yazı sokamasın
        y.setWordWrap(True)
        y.setMinimumWidth(400)
        y.setMaximumWidth(460)
    ayr.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
    giris.setEchoMode(QLineEdit.EchoMode.Password)
    giris.setMaxLength(1000)
    for y in (yanlis, bilgi, ayr, ay):
        y.hide()
    g = QGridLayout()
    g.setHorizontalSpacing(12)
    g.setVerticalSpacing(9)
    kimy, tek = QLabel(t("Kullanıcı adı:")), QLabel()
    tek.setTextFormat(Qt.TextFormat.PlainText)
    g.addWidget(kimy, 0, 0)
    g.addWidget(tek, 0, 1)
    g.addWidget(kim, 0, 1)
    g.addWidget(soru, 1, 0)
    g.addWidget(giris, 1, 1)
    g.setColumnStretch(1, 1)
    alt = QHBoxLayout()
    alt.addWidget(ay)
    alt.addStretch(1)
    alt.addWidget(tamam)
    alt.addWidget(vaz)
    s = QVBoxLayout()
    s.setSpacing(12)
    for y in (mesaj, g, yanlis, bilgi, ayr, alt):
        s.addLayout(y) if not hasattr(y, "setText") else s.addWidget(y)
    baslik = QLabel(t("Şifre"))
    baslik.setObjectName("baslik")
    h = QHBoxLayout()
    h.setContentsMargins(18, 16, 18, 14)
    h.setSpacing(18)
    h.addWidget(resim, 0, Qt.AlignmentFlag.AlignTop)
    h.addLayout(s)
    b = QVBoxLayout(d)
    b.setContentsMargins(6, 6, 6, 6)
    b.setSpacing(0)
    b.addWidget(baslik)
    b.addLayout(h)
    b.setSizeConstraint(QVBoxLayout.SizeConstraint.SetFixedSize)
    tamam.setDefault(True)
    vaz.setAutoDefault(False)
    ay.setAutoDefault(False)
    son = {"bitti": False}

    def yaz(**o):
        try:
            os.write(1, json.dumps(o).encode() + b"\n")
        except OSError:
            pass

    def acik(a):
        for y in (giris, tamam, kim):
            y.setEnabled(a)
        if a:
            giris.setFocus()

    def gonder():
        if not giris.isEnabled():
            return
        p = giris.text()
        giris.clear()
        yanlis.hide()
        if sor is not None:
            son["bitti"] = True
            os.write(1, p.encode() + b"\n")
            return uyg.exit(0)
        acik(False)
        yaz(s=p, kim=kim.currentIndex())

    def kapat(*_):
        if not son["bitti"]:
            son["bitti"] = True
            if sor is None:
                yaz(vaz=1)
            uyg.exit(1)

    def al(o):
        if "mesaj" in o:
            mesaj.setText(o["mesaj"])
            kim.addItems(o["kimler"])
            tek.setText(o["kimler"][0])
            kim.setVisible(len(o["kimler"]) > 1)  # tek kullanıcı varsa seçilecek bir şey yok, yalnız adı yazar
            tek.setVisible(len(o["kimler"]) < 2)
            ayr.setText("\n".join(q for q in (o.get("komut"), o.get("eylem")) if q))
            ay.show()
            goster()
        elif o.get("yanlis"):
            bilgi.hide()
            yanlis.show()
            acik(True)
        elif "soru" in o:
            soru.setText(o["soru"])
            giris.setEchoMode(QLineEdit.EchoMode.Normal if o.get("acik") else QLineEdit.EchoMode.Password)
            acik(True)
        elif "bilgi" in o:
            bilgi.setText(o["bilgi"])
            bilgi.setVisible(bool(o["bilgi"].strip()))
        elif o.get("bit"):
            son["bitti"] = True
            uyg.exit(0)

    giris.returnPressed.connect(gonder)
    tamam.clicked.connect(gonder)
    vaz.clicked.connect(kapat)
    ay.clicked.connect(lambda: ayr.setVisible(not ayr.isVisible()))
    kim.activated.connect(lambda i: sor is None and yaz(kim=i))
    d.rejected.connect(kapat)
    if sor is not None:
        mesaj.setText(sor or t("Devam etmek için şifreni yaz."))
        kimy.hide()
        kim.hide()
        tek.hide()
        goster()
        return uyg.exec()
    tampon = [b""]

    def oku():
        b = os.read(0, 65536)
        if not b:
            son["bitti"] = True
            return uyg.exit(0)
        tampon[0] += b
        while b"\n" in tampon[0]:
            x, tampon[0] = tampon[0].split(b"\n", 1)
            al(json.loads(x))

    iz = QSocketNotifier(0, QSocketNotifier.Type.Read)
    iz.activated.connect(oku)
    return uyg.exec()


if __name__ == "__main__":
    a = sys.argv[1:]
    if a[:1] == ["pencere"]:
        sys.exit(pencere())
    if a[:1] == ["sor"]:
        sys.exit(pencere(" ".join(a[1:])))
    sys.exit(bekle(int(a[1]) if a[:1] == ["surec"] else 0))
