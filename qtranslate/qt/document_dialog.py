"""Document translation dialog -- port of ui/swing/document/
DocumentTranslationDialog.kt.

Input file / output file pickers, a PDF-mode row (visible only for
.pdf), a progress bar with percent, and Translate -> Open once the
run completes. Language pair and translator come from the main
window's current selection, like upstream's translationContextChanged.
"""
import os

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog,
                               QFileDialog, QHBoxLayout, QLabel,
                               QLineEdit, QProgressBar, QPushButton,
                               QVBoxLayout, QWidget)

from qtranslate import document as DOC


class DocumentTranslationDialog(QDialog):
    """Modal-free dialog owned by the main app (upstream keeps one
    instance and re-opens it)."""

    def __init__(self, app):
        super().__init__(app.win if hasattr(app, "win") else None)
        self.app = app
        self.setWindowTitle("Translate document")
        self.setModal(False)
        # #34: the dialog opened at its bare minimum (~360px), clipping
        # the placeholders and the PDF-mode combo. Give paths room.
        self.setMinimumSize(580, 280)
        self.resize(580, 280)
        self._input = None
        self._output = None
        self._fmt = None
        self._running = False
        self._cancel = False

        lay = QVBoxLayout(self)
        lay.setContentsMargins(12, 12, 12, 12)
        lay.setSpacing(8)

        self.in_field = QLineEdit()
        self.in_field.setPlaceholderText("Choose input file…")
        self.in_field.setReadOnly(True)
        self.out_field = QLineEdit()
        self.out_field.setPlaceholderText("Choose output file…")
        self.out_field.setReadOnly(True)

        def row(title, field, btn_text, pick):
            box = QWidget()
            h = QHBoxLayout(box)
            h.setContentsMargins(0, 0, 0, 0)
            lab = QLabel(title)
            lab.setFixedWidth(52)
            h.addWidget(lab)
            field.setMinimumWidth(320)
            h.addWidget(field, 1)
            b = QPushButton(btn_text)
            b.clicked.connect(pick)
            h.addWidget(b)
            return box

        lay.addWidget(row("Input:", self.in_field, "Browse…",
                          self._choose_input))
        self.out_row = row("Output:", self.out_field, "Browse…",
                           self._choose_output)
        self.out_btn = self.out_row.findChild(QPushButton)
        self.out_btn.setEnabled(False)
        lay.addWidget(self.out_row)

        # PDF mode row -- only meaningful for .pdf inputs, like the
        # upstream pdfOptionsPanel.
        self.pdf_row = QWidget()
        ph = QHBoxLayout(self.pdf_row)
        ph.setContentsMargins(0, 0, 0, 0)
        ph.addWidget(QLabel("PDF mode:"))
        self.pdf_mode = QComboBox()
        # Layout-aware is live (qtranslate/pdf_layout.py); odd-angle
        # pages or missing optional deps still fail honestly.
        self.pdf_mode.addItem("Layout-aware")
        self.pdf_mode.addItem("Text-only")
        self.pdf_mode.setCurrentIndex(1)
        ph.addWidget(self.pdf_mode, 1)
        # OCR fallback for scanned pages (text-only mode). Default
        # on: a scanned PDF is the case the user brings here, and
        # the core default stays off so the refusal tests keep
        # passing. Ticking it with Layout-aware selected falls back
        # to text-only + OCR -- a scanned page has no text blocks to
        # overlay, so layout-aware keeps its honest refusal.
        self.ocr_box = QCheckBox("OCR scanned pages")
        self.ocr_box.setChecked(True)
        self.ocr_box.setToolTip(
            "Run OCR on pages without selectable text. Layout-aware "
            "mode falls back to text-only when this is on.")
        self.ocr_box.toggled.connect(self._suggest_output)
        ph.addWidget(self.ocr_box)
        self.pdf_row.hide()
        lay.addWidget(self.pdf_row)

        prog = QWidget()
        pv = QHBoxLayout(prog)
        pv.setContentsMargins(0, 0, 0, 0)
        self.progress = QProgressBar()
        self.progress.setRange(0, 100)
        self.progress.setValue(0)
        self.progress.setTextVisible(False)
        self.pct = QLabel("0%")
        pv.addWidget(self.progress, 1)
        pv.addWidget(self.pct)
        lay.addWidget(prog)
        self.status = QLabel("Choose a document to translate.")
        self.status.setWordWrap(True)
        lay.addWidget(self.status)

        btns = QHBoxLayout()
        btns.addStretch(1)
        self.close_btn = QPushButton("Close")
        self.close_btn.clicked.connect(self.reject)
        self.primary = QPushButton("Translate")
        self.primary.setDefault(True)
        self.primary.setEnabled(False)
        self.primary.clicked.connect(self._primary_clicked)
        btns.addWidget(self.close_btn)
        btns.addWidget(self.primary)
        lay.addLayout(btns)

    # -- picking ---------------------------------------------------------
    def _choose_input(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "Choose document",
            "", "Documents (*.docx *.pdf *.txt *.srt *.vtt);;"
                 "All files (*)")
        if path:
            self.open_with(path)

    def _choose_output(self):
        path, _ = QFileDialog.getSaveFileName(
            self, "Choose output file", self.out_field.text() or "",
            "All files (*)")
        if path:
            self.out_field.setText(path)
            self._output = path
            self._refresh_validity()

    def open_with(self, path):
        """openWith(file): prefill input, suggest output, show."""
        self._input = path
        self._fmt = DOC.format_of(path)
        self.in_field.setText(path)
        self.pdf_row.setVisible(self._fmt == "pdf")
        self._suggest_output()
        self.show()
        self.raise_()
        self.activateWindow()

    def open(self):
        self.show()
        self.raise_()
        self.activateWindow()

    def _effective_mode(self):
        """The mode the run will actually use: layout-aware only
        when it is selected AND OCR is off, otherwise text-only
        (a scanned page has no blocks to overlay)."""
        if self._fmt != "pdf":
            return "text_only"
        if self.pdf_mode.currentIndex() == 1:
            return "text_only"
        if getattr(self, "ocr_box", None) is not None \
                and self.ocr_box.isChecked():
            return "text_only"
        return "layout_aware"

    def _refresh_validity(self):
        """Translate is enabled only with a real input file and a
        distinct, writable-directory output path (#34)."""
        ok = False
        why = "Choose a document to translate."
        if self._input and os.path.isfile(self._input):
            if not self._output:
                why = "Choose an output file."
            elif os.path.abspath(self._output) == \
                    os.path.abspath(self._input):
                why = "Output must differ from the input file."
            elif not os.path.isdir(
                    os.path.dirname(os.path.abspath(self._output))):
                why = "Output folder does not exist."
            else:
                ok = True
                why = "Ready."
        elif self._input:
            why = "Input file does not exist."
        if not self._running:
            self.primary.setEnabled(ok)
            if not getattr(self, "_done_output", None):
                self.status.setText(why)
        return ok

    def _suggest_output(self):
        if not self._input:
            return
        mode = self._effective_mode()
        self._output = DOC.default_output(self._input, self._fmt, mode)
        self.out_field.setText(self._output)
        self.out_btn.setEnabled(True)
        self.primary.setText("Translate")
        self._refresh_validity()

    def closeEvent(self, event):
        # Upstream windowClosing -> cancelOrClose: closing mid-run
        # cancels the translation instead of letting it finish.
        if self._running:
            self._cancel = True
        super().closeEvent(event)

    def _primary_clicked(self):
        if self._running:
            self._cancel = True
            return
        if getattr(self, "_done_output", None):
            self._open_output()
            return
        self._start()

    def _open_output(self):
        path = getattr(self, "_done_output", None)
        if not path:
            return
        try:
            from PySide6.QtCore import QUrl
            from PySide6.QtGui import QDesktopServices
            QDesktopServices.openUrl(QUrl.fromLocalFile(path))
        except Exception:
            pass

    # -- run ---------------------------------------------------------------
    def _start(self):
        if not self._input or not self._output:
            return
        from qtranslate import engine
        service = getattr(self.app, "service", "google") or "google"
        try:
            enabled = self.app.ordered_services()
            if enabled and service not in enabled:
                service = enabled[0]
        except Exception:
            pass
        sl = getattr(self.app, "source", "auto") or "auto"
        tl = getattr(self.app, "target", "vi") or "vi"
        translator = self._engine_translator(service)
        mode = self._effective_mode()
        ocr = bool(self._fmt == "pdf" and self.ocr_box.isChecked())
        ocr_key, ocr_lang = "helloworld", "eng"
        if ocr:
            # Core document.py stays config-free: the dialog reads
            # the OCR key/language (app._ocr_settings) and passes
            # them in as parameters.
            try:
                settings = getattr(self.app, "_ocr_settings", None)
                if callable(settings):
                    k, c = settings()
                    if k:
                        ocr_key = k
                    if c:
                        ocr_lang = c
            except Exception:
                pass
            try:
                from qtranslate.services.ocr import ocr_language
                ocr_lang = ocr_language(ocr_lang)
            except Exception:
                ocr_lang = "eng"
        # Issue #36: explicit opt-in before page images may be
        # uploaded to cloud OCR (first time only, persisted).
        consent = None
        if ocr:
            try:
                from qtranslate.services.ocr import ensure_cloud_consent
                consent = ensure_cloud_consent(self, ocr_key)
            except Exception:
                consent = False
        self._running = True
        self._cancel = False
        self._done_output = None
        self.primary.setText("Cancel")
        self.primary.setEnabled(True)
        self.close_btn.setEnabled(False)
        import threading
        self._report = {}
        threading.Thread(target=self._worker,
                         args=(translator, sl, tl, mode, ocr, ocr_key,
                               ocr_lang, consent),
                         daemon=True).start()

    def _engine_translator(self, service):
        """fn(text, sl, tl) -> str through engine.translate so the
        provider fallback chain applies per segment."""
        from qtranslate import engine, registry as _RG

        def call(text, sl, tl):
            res = engine.translate(service, text, tl, sl)
            if not getattr(res, "ok", False):
                raise RuntimeError(
                    getattr(res, "text", "")
                    or "translation failed for a document segment")
            if getattr(res, "truncated", False):
                # Never write a prefix-only translation into the
                # document as if it were the whole segment.
                raise RuntimeError(
                    getattr(res, "note", "")
                    or "segment truncated by provider limit")
            return getattr(res, "text", "") or ""
        # .tmp SegmentTranslation.translateIndexed: when the resolved
        # translator is also a BatchTranslator its segments pack into
        # batch requests. The engine wrapper hides the registry
        # callable's batch contract, so carry translate_batch/
        # batch_caps across when the provider has one (LibreTranslate).
        # The batch leg goes straight to the provider -- upstream
        # resolves ONE translator for documents and has no fallback
        # chain inside them either.
        fn = _RG.TRANSLATORS.get(service)
        try:
            from qtranslate.reliability import provider_text_limit
            call.text_limit = provider_text_limit(service)
        except Exception:
            pass
        batch = getattr(fn, "translate_batch", None)
        if batch is not None:
            call.translate_batch = batch
            call.batch_caps = getattr(fn, "batch_caps", None)
        return call

    def _progress(self, done, total, current):
        pct = 100 if not total else int(done * 100 / total)
        self.progress.setValue(pct)
        self.pct.setText("%d%%" % pct)
        self.status.setText(
            "Translating %d/%d%s" % (
                done, total,
                (" — " + current) if current else ""))

    def _worker(self, translator, sl, tl, mode, ocr=False,
                ocr_api_key="helloworld", ocr_lang="eng",
                consent=None):
        try:
            out = DOC.translate_document(
                self._input, self._output, sl, tl, translator,
                pdf_mode=mode, ocr_fallback=ocr,
                ocr_api_key=ocr_api_key, ocr_lang=ocr_lang,
                on_progress=lambda d, t, c: self.app._on_ui(
                    lambda: self._progress(d, t, c)),
                is_cancelled=lambda: self._cancel,
                report=getattr(self, "_report", None),
                cloud_consent=consent)
            self.app._on_ui(lambda: self._finished(out, None))
        except DOC.DocumentCancelled:
            self.app._on_ui(lambda: self._finished(None, "cancelled"))
        except Exception as exc:
            self.app._on_ui(lambda err=exc: self._finished(None, err))

    def _finished(self, out, err):
        self._running = False
        self.close_btn.setEnabled(True)
        if err == "cancelled":
            self.primary.setText("Translate")
            self.status.setText("Cancelled.")
            return
        if err is None and not out:
            err = "translation produced no output file"
        if err is not None:
            self.primary.setText("Translate")
            self.status.setText("Failed: %s" % err)
            # The dialog's status line dies with the dialog; the
            # notification bus is what still reaches the user after it
            # closes (the .tmp NotificationBus role).
            try:
                self.app.notify("error", "Document translation failed",
                                str(err), code="document.failed",
                                source="document")
            except Exception:
                pass
            return
        self._done_output = out
        self.progress.setValue(100)
        self.pct.setText("100%")
        self.primary.setText("Open")
        partial = ""
        try:
            partial = DOC.partial_summary(
                getattr(self, "_report", None))
        except Exception:
            partial = ""
        done_msg = "Completed: %s" % os.path.basename(out)
        if partial:
            done_msg += " — " + partial
        self.status.setText(done_msg)
        try:
            self.app.notify("info", "Document translation",
                            done_msg,
                            code="document.completed",
                            source="document")
        except Exception:
            pass

    def translation_context_changed(self):
        """Mirror upstream: a finished/failed run resets to READY when
        the language pair changes."""
        if not self._running and getattr(self, "_done_output", None):
            self._done_output = None
            self.primary.setText("Translate")
            self.status.setText("Ready.")
