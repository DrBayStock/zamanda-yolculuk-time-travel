# Lisans: GPL-3.0 (LICENSE dosyasına bak)
"""Dosyaları başka programlara (tarayıcı, WhatsApp Web, Discord…) sürükleme ve onlardan alma."""
import re
import shutil
import tempfile
import time
from pathlib import Path

from PyQt6.QtCore import QEvent, QMimeData, QObject, QPoint, QPointF, QRect, Qt, QTimer, QUrl
from PyQt6.QtGui import QColor, QDrag, QFont, QFontMetrics, QMouseEvent, QPainter, QPixmap
from PyQt6.QtWidgets import QApplication


def resim(yollar):
    """İmlecin yanında giden küçük etiket: 3.1 görünümünde ad ya da öğe sayısı."""
    ad = yollar[0].name if len(yollar) == 1 else f"{yollar[0].name}  +{len(yollar) - 1}"
    y = QFont(["Zaman Yazi", "DM Mono", "monospace"])
    y.setPixelSize(13)
    o = QFontMetrics(y)
    ad = o.elidedText(ad, Qt.TextElideMode.ElideMiddle, 240)
    r = QPixmap(o.horizontalAdvance(ad) + 40, 30)
    r.fill(QColor("#fff"))
    p = QPainter(r)
    p.setFont(y)
    p.drawRect(0, 0, r.width() - 1, r.height() - 1)
    p.drawRect(1, 1, r.width() - 3, r.height() - 3)
    p.fillRect(9, 6, 13, 18, QColor("#000"))
    p.fillRect(11, 8, 9, 14, QColor("#fff"))
    for k in (11, 14, 17):
        p.fillRect(13, k, 5, 1, QColor("#000080"))
    p.drawText(QRect(30, 0, r.width() - 34, 30), Qt.AlignmentFlag.AlignVCenter, ad)
    p.end()
    return r


class Surukle(QObject):
    def __init__(self, pencere):
        super().__init__(pencere)
        self.p, self.surer, self.son = pencere, False, None
        self.gecici = None

    def izle(self, gorunum):
        """Bu görünüme bırakılan dosyaların yerini sayfaya söyleyebilmek için bırakmayı izler."""
        gorunum.installEventFilter(self)

    def eventFilter(self, _, olay):
        if olay.type() == QEvent.Type.Drop:
            try:
                self.son = (time.monotonic(), self.al(olay.mimeData()), olay.source() is not None or self.surer)
            except (OSError, RuntimeError, ValueError):
                self.son = None
        return False

    def al(self, m):
        """Bırakılanın dosya yolları. Yol yoksa (tarayıcıdaki resim gibi) içeriği geçici dosyaya yazar."""
        l = [u.toLocalFile() for u in m.urls() if u.isLocalFile()]
        l = [y for y in l if Path(y).exists()]
        if l:
            return l
        for b in m.formats():
            if b.startswith("application/octet-stream"):
                ad = re.search(r'name="?([^";]+)', b)
                return self.yaz(QUrl.fromPercentEncoding((ad[1] if ad else "Dosya").encode()), bytes(m.data(b)))
        for b, uz in (("image/png", "png"), ("image/jpeg", "jpg"), ("image/webp", "webp"), ("image/gif", "gif")):
            if m.hasFormat(b):
                return self.yaz(time.strftime("Resim %Y-%m-%d %H.%M.%S.") + uz, bytes(m.data(b)))
        return []

    def yaz(self, ad, veri):
        if not veri:
            return []
        self.sil()
        self.gecici = tempfile.mkdtemp(prefix="zaman-birak-")
        y = Path(self.gecici) / (re.sub(r"[/\0]", "_", ad).strip(". ") or "Dosya")[:120]
        y.write_bytes(veri)
        return [str(y)]

    def sil(self):
        if self.gecici:
            shutil.rmtree(self.gecici, ignore_errors=True)
            self.gecici = None

    def birakilan(self):
        s, self.son = self.son, None
        if not s or time.monotonic() - s[0] > 5:
            return {"l": [], "ic": False}
        return {"l": s[1], "ic": s[2]}

    def basla(self, gorunum, yollar):
        l = [Path(y) for y in yollar if Path(y).exists()]
        if self.surer or not l or not QApplication.mouseButtons() & Qt.MouseButton.LeftButton:
            return False
        self.surer = True
        QTimer.singleShot(0, lambda: self.git(gorunum, l))
        return True

    def git(self, gorunum, l):
        try:
            d, m = QDrag(gorunum), QMimeData()
            m.setUrls([QUrl.fromLocalFile(str(y)) for y in l])
            d.setMimeData(m)
            d.setPixmap(resim(l))
            d.setHotSpot(QPoint(-12, -10))
            d.exec(Qt.DropAction.CopyAction)  # yalnız kopya: alan program asıl dosyayı silemesin
            # bırakma olayını sürükleme yuttu; sayfa düğmeyi hâlâ basılı sanmasın
            h, n = gorunum.focusProxy() or gorunum, QPointF(-20, -20)
            QApplication.postEvent(h, QMouseEvent(QEvent.Type.MouseButtonRelease, n, h.mapToGlobal(n), Qt.MouseButton.LeftButton,
                                                  Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier))
        except RuntimeError:  # pencere bu arada kapanmış
            pass
        finally:
            QTimer.singleShot(150, self.bitti)

    def bitti(self):
        self.surer = False
