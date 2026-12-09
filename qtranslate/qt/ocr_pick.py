"""Pick a rectangle on the screen, for the OCR flow.

Native's "Text recognition" opens a full-screen region selector and
OCRs whatever the user drags out of it. This is the same thing on
PySide6: a frameless, translucent window over the whole screen, a
rubber band for the selection, and the grabbed PNG of the rectangle.

The overlay keys are native's own (FUN_004377CB): S saves the grab to a
PNG file, C copies it to the clipboard, Enter sends to OCR like a
release does, the arrows adjust the selection, Esc/Delete close. They
share ONE capture path (``_grab_png``), exactly as the native builder
does, so a fix to the capture fixes all three consumers.

The capture itself is the OS's -- ``QScreen.grabWindow`` -- so the
pixels are the screen's, exactly as native's are.
"""
from __future__ import annotations

from PySide6.QtCore import QBuffer, QByteArray, QPoint, QRect, Qt, QTimer
from PySide6.QtGui import QColor, QGuiApplication, QPainter, QPen
from PySide6.QtWidgets import QApplication, QWidget

# B13: ms to wait after hiding the overlay before grabbing the screen.
# A synchronous grab right after hide() captured the still-mapped
# overlay as a 100%-black frame; 200 ms is one repaint several times
# over, even on a composited desktop, and imperceptible to the user.
_GRAB_DELAY_MS = 200


def _safe_call(fn, rect):
    try:
        fn(rect)
    except Exception:
        pass
class RegionPicker(QWidget):
    """A full-screen overlay that returns the rectangle the user drags.

    ``picked`` is called with the rectangle in SCREEN coordinates (the
    coordinates the grab is taken in) when the selection is made, and
    with None when the user cancels -- or when a key (S/C) terminates
    the pick early, because that key has already consumed the grab.
    """

    def __init__(self, picked, actions=None):
        super().__init__(None, Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint
                         | Qt.Tool)
        self._picked = picked
        # .tmp snipping tool: a floating button row over the selection
        # (Translate / Copy Text / Copy Image / Save Image). ``actions``
        # maps label -> callable(screen_rect); None keeps the legacy
        # release-to-pick behaviour.
        self._actions = actions or {}
        self._action_btns = []
        self._origin = QPoint()
        self._current = QPoint()
        self._dragging = False
        self.setWindowState(Qt.WindowActive)
        self.setCursor(Qt.CrossCursor)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setFocusPolicy(Qt.StrongFocus)

    # ---------------------------------------------------------------- events
    def mousePressEvent(self, e):
        if e.button() == Qt.RightButton:
            self._cancel()
            return
        self._origin = e.globalPosition().toPoint()
        self._current = self._origin
        self._dragging = True
        self.update()

    def mouseMoveEvent(self, e):
        if self._dragging:
            self._current = e.globalPosition().toPoint()
            self.update()

    def mouseReleaseEvent(self, e):
        if not self._dragging:
            return
        self._dragging = False
        rect = self._rect()
        if rect.width() < 4 or rect.height() < 4:
            self.hide()
            self._picked(None)
        elif self._actions:
            self._show_actions(rect)
        else:
            # B13: hide first, grab later -- grabbing synchronously
            # here captured the still-mapped overlay as a black frame.
            self.hide()
            QTimer.singleShot(_GRAB_DELAY_MS,
                              lambda r=rect: self._picked(r))

    def keyPressEvent(self, e):
        k = e.key()
        if k == Qt.Key_Escape or k == Qt.Key_Delete:
            self._cancel()
        elif k in (Qt.Key_Return, Qt.Key_Enter):
            self._dragging = False
            rect = self._rect()
            if self._actions:
                if rect.width() >= 4:
                    self._run_action("Translate", rect)
                else:
                    self.hide()
                    self._picked(None)
            else:
                # B13: same hide-then-grab race as the release path.
                self.hide()
                QTimer.singleShot(
                    _GRAB_DELAY_MS,
                    lambda r=rect: self._picked(
                        r if r.width() >= 4 else None))
        elif k in (Qt.Key_S, Qt.Key_C):
            pm = self._grab()
            data = self._png_of(pm) if pm is not None else None
            self.hide()
            self._picked(None)
            if not data:
                return
            if k == Qt.Key_S:
                try:
                    import datetime as _dt
                    import os as _o
                    _dir = _o.path.expanduser("~")
                    try:
                        from qtranslate import config as _C
                        _dir = _C.load().get(
                            "Ocr", {}).get("SaveImagePath", "") or _dir
                    except Exception:
                        pass
                    _fn = "ocr_%s.png" % _dt.datetime.now().strftime(
                        "%Y%m%d_%H%M%S")
                    with open(_o.path.join(_dir, _fn), "wb") as _fh:
                        _fh.write(data)
                except Exception as ex:
                    print("[ocr save] %s" % ex)
            else:
                try:
                    QApplication.clipboard().setPixmap(pm)
                except Exception:
                    pass
        elif k in (Qt.Key_Left, Qt.Key_Right, Qt.Key_Up, Qt.Key_Down):
            if self._dragging:
                dx, dy = {Qt.Key_Left: (-1, 0), Qt.Key_Right: (1, 0),
                          Qt.Key_Up: (0, -1), Qt.Key_Down: (0, 1)}[k]
                self._origin += QPoint(dx, dy)
                self._current += QPoint(dx, dy)
                self.update()

    def _png_of(self, pm) -> bytes | None:
        try:
            ba = QByteArray()
            buf = QBuffer(ba)
            buf.open(QBuffer.WriteOnly)
            pm.save(buf, "PNG")
            buf.close()
            return bytes(ba)
        except Exception:
            return None

    def _cancel(self):
        self._dragging = False
        self._clear_actions()
        self.hide()
        self._picked(None)

    # ------------------------------------------------------- action toolbar
    def _show_actions(self, rect):
        """Float the .tmp button row under the selection (above when the
        selection sits at the screen's bottom edge)."""
        self._clear_actions()
        from PySide6.QtWidgets import QToolButton
        order = ["Translate", "Copy Text", "Copy Image", "Save Image"]
        labels = {k: v for k, v in self._actions.items()}
        btns = [k for k in order if k in labels] + \
               [k for k in labels if k not in order]
        w = sum(92 for _ in btns) + 8
        h = 26
        x = rect.center().x() - w // 2
        y = rect.bottom() + 8
        if y + h > self.geometry().bottom():
            y = rect.top() - h - 8
        x = max(self.geometry().left() + 4,
                min(x, self.geometry().right() - w - 4))
        y = max(self.geometry().top() + 4,
                min(y, self.geometry().bottom() - h - 4))
        for i, name in enumerate(btns):
            b = QToolButton(self)
            b.setText(name)
            b.setStyleSheet(
                "QToolButton{background:#2d2d30;color:#fff;border:1px "
                "solid #555;padding:2px 10px;font-size:12px;}"
                "QToolButton:hover{background:#3e3e42;}")
            b.move(x + 4 + i * 92, y)
            b.resize(88, h)
            b.setAttribute(Qt.WA_TransparentForMouseEvents, False)
            b.clicked.connect(
                lambda _c=False, n=name, r=rect: self._run_action(n, r))
            b.show()
            self._action_btns.append(b)

    def _run_action(self, name, rect):
        fn = self._actions.get(name)
        self._clear_actions()
        self._dragging = False
        self.hide()
        self._picked(None)
        if fn is not None:
            # B13: the action grabs the screen (Translate/Copy Text/
            # Copy Image/Save Image all call grab_rect) -- defer it
            # until X has unmapped this overlay and repainted the
            # desktop, or the grab is a black frame.
            QTimer.singleShot(_GRAB_DELAY_MS, lambda: _safe_call(fn, rect))

    def _clear_actions(self):
        for b in self._action_btns:
            try:
                b.deleteLater()
            except Exception:
                pass
        self._action_btns = []

    # ------------------------------------------------------------- capture
    def _grab(self):
        """The current rubber-band rect as a pixmap (None when too thin).

        Shared by the OCR send, the S save and the C copy -- one capture
        path, as the native overlay's own _grab_png is.
        """
        try:
            r = self._rect()
            if r.width() < 5 or r.height() < 5:
                return None
            # Multi-monitor: the rect can land on a secondary display.
            # grabWindow(0, ...) captures the screen it is called on in
            # THAT screen's local coordinates, so translate the global
            # rect into the containing screen's frame (the OCR audit's
            # primary-screen-only grab).
            screen = QGuiApplication.screenAt(r.center()) \
                or QGuiApplication.primaryScreen()
            off = screen.geometry().topLeft()
            # winId 0 = the screen itself. self.winId() would capture
            # the picker's own translucent dim layer, not the desktop.
            return screen.grabWindow(0,
                                     r.x() - off.x(), r.y() - off.y(),
                                     r.width(), r.height())
        except Exception:
            return None

    def _grab_png(self) -> bytes | None:
        try:
            pm = self._grab()
            if pm is None:
                return None
            ba = QByteArray()
            buf = QBuffer(ba)
            buf.open(QBuffer.WriteOnly)
            pm.save(buf, "PNG")
            buf.close()
            return bytes(ba)
        except Exception:
            return None

    # ------------------------------------------------------------- painting
    def _rect(self) -> QRect:
        return QRect(self._origin, self._current).normalized()

    def paintEvent(self, _e):
        p = QPainter(self)
        p.fillRect(self.rect(), QColor(0, 0, 0, 60))
        if self._dragging:
            r = self._rect()
            p.setPen(QPen(QColor(0, 120, 215), 2))
            p.drawRect(r)
            p.fillRect(r, QColor(0, 120, 215, 40))

    # ----------------------------------------------------------------- usage
    @staticmethod
    def pick(actions=None):
        """Show the picker and return (picker, result).

        ``actions`` (optional) maps button label -> callable(screen
        rect); with it, releasing a valid selection floats the .tmp
        action toolbar instead of finishing immediately. The caller
        runs this on the UI thread; the result arrives through the
        ``picked`` callback, because a modal dialog would block the
        event loop the picker needs.
        """
        result = {"rect": None, "done": False}

        def _picked(rect):
            result["rect"] = rect
            result["done"] = True

        picker = RegionPicker(_picked, actions=actions)
        # virtualGeometry bounds EVERY screen, so the overlay covers
        # secondary displays too -- primaryScreen().geometry() left
        # them unpickable (the OCR audit).
        vg = QGuiApplication.primaryScreen().virtualGeometry()
        picker.setGeometry(vg)
        picker.show()
        picker.raise_()
        picker.activateWindow()
        # The caller polls ``result`` on its own cadence; a modal dialog
        # would block the event loop the picker needs.
        return picker, result


def grab_pixmap(rect: QRect):
    """The screen rectangle as a QPixmap (multi-monitor aware)."""
    screen = QGuiApplication.screenAt(rect.center()) \
        or QGuiApplication.primaryScreen()
    off = screen.geometry().topLeft()
    return screen.grabWindow(0, rect.x() - off.x(), rect.y() - off.y(),
                             rect.width(), rect.height())


def grab_rect(rect: QRect) -> bytes:
    """The PNG bytes of a screen rectangle."""
    pm = grab_pixmap(rect)
    ba = QByteArray()
    buf = QBuffer(ba)
    buf.open(QBuffer.WriteOnly)
    pm.save(buf, "PNG")
    buf.close()
    return bytes(ba)
