"""Crop-then-re-OCR editor for the OCR result window's "Edit image".

A rubber-band selection over the grabbed pixmap; "OCR selection" hands
the cropped PNG back to ``app.ocr_bytes`` so the pipeline re-runs on
just the region the user kept. Deliberately minimal -- the .tmp OCR
workspace has no image editor either, and the native menu item's job
is fixing a bad grab without re-picking the screen region.
"""
from __future__ import annotations

from PySide6.QtCore import QRect, Qt
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (QDialog, QDialogButtonBox, QLabel,
                               QVBoxLayout, QRubberBand)


class _CropLabel(QLabel):
    """The grabbed image, aspect-fit, with a rubber-band selector."""

    def __init__(self, pixmap: QPixmap, parent=None):
        super().__init__(parent)
        self._pm = pixmap
        self._band = QRubberBand(QRubberBand.Rectangle, self)
        self._origin = None
        self.sel_label = None          # selection in LABEL coords
        self.setMinimumSize(420, 300)
        self.setAlignment(Qt.AlignCenter)
        self.setStyleSheet("background:#1e1e1e;")

    # -- display ------------------------------------------------------
    def resizeEvent(self, event):                    # noqa: N802
        super().resizeEvent(event)
        if self._pm is not None and not self._pm.isNull():
            self.setPixmap(self._pm.scaled(
                self.size(), Qt.KeepAspectRatio,
                Qt.SmoothTransformation))

    def _fit(self):
        """(offset_x, offset_y, scale) mapping label coords -> pixmap
        coords for the currently displayed (aspect-fit) pixmap."""
        if self._pm is None or self._pm.isNull():
            return 0, 0, 1.0
        sp = self._pm.scaled(self.size(), Qt.KeepAspectRatio,
                             Qt.SmoothTransformation)
        if sp.isNull():
            return 0, 0, 1.0
        sx = sp.width() / max(1, self._pm.width())
        ox = (self.width() - sp.width()) // 2
        oy = (self.height() - sp.height()) // 2
        return ox, oy, sx

    # -- rubber band ---------------------------------------------------
    def mousePressEvent(self, event):                # noqa: N802
        if event.button() == Qt.LeftButton:
            self._origin = event.position().toPoint()
            self.sel_label = QRect(self._origin, self._origin)
            self._band.setGeometry(self.sel_label)
            self._band.show()
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):                 # noqa: N802
        if self._origin is not None:
            self.sel_label = QRect(self._origin,
                                   event.position().toPoint()
                                   ).normalized()
            self._band.setGeometry(self.sel_label)
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):              # noqa: N802
        if event.button() == Qt.LeftButton:
            if self.sel_label is not None \
                    and self.sel_label.width() > 3 \
                    and self.sel_label.height() > 3:
                self.sel_label = self.sel_label.intersected(self.rect())
            else:
                self.sel_label = None
                self._band.hide()
            self._origin = None
        super().mouseReleaseEvent(event)


class CropDialog(QDialog):
    """Modal crop picker; ``crop_png`` returns PNG bytes or None."""

    def __init__(self, parent, pixmap: QPixmap, owner=None):
        super().__init__(owner or parent)
        self.setWindowTitle("Edit image")
        self.resize(560, 460)
        self._pm = pixmap
        self._label = _CropLabel(pixmap, self)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(8, 8, 8, 8)
        lay.addWidget(self._label, 1)
        hint = QLabel("Drag to select the region to recognise.", self)
        hint.setStyleSheet("color:#888;")
        lay.addWidget(hint)
        box = QDialogButtonBox(
            QDialogButtonBox.Ok | QDialogButtonBox.Cancel, self)
        box.button(QDialogButtonBox.Ok).setText("OCR selection")
        box.accepted.connect(self._accept_if_sel)
        box.rejected.connect(self.reject)
        lay.addWidget(box)
        self._box = box

    # -- geometry ------------------------------------------------------
    @staticmethod
    def _map_rect(sel, fit, pm_size):
        """Label-coord rect -> pixmap-pixel rect (clamped)."""
        ox, oy, s = fit
        r = QRect(int((sel.x() - ox) / s), int((sel.y() - oy) / s),
                  int(sel.width() / s), int(sel.height() / s))
        return r.intersected(QRect(0, 0, pm_size.width(),
                                   pm_size.height()))

    def _accept_if_sel(self):
        if self._label.sel_label is not None:
            self.accept()

    # -- result ---------------------------------------------------------
    def crop_rect(self):
        """The selection in SOURCE pixmap pixels, or None."""
        sel = self._label.sel_label
        if sel is None or self._pm is None or self._pm.isNull():
            return None
        return self._map_rect(sel, self._label._fit(),
                              self._pm.size())

    def crop_png(self):
        """PNG bytes of the cropped region, or None."""
        r = self.crop_rect()
        if r is None or r.isEmpty():
            return None
        img = self._pm.toImage().copy(r)
        from PySide6.QtCore import QBuffer, QIODevice
        bio = QBuffer()
        bio.open(QIODevice.WriteOnly)
        img.save(bio, "PNG")
        bio.close()
        return bytes(bio.data()) or None
