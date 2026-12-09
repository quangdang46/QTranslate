"""QTranslate-re: clean-room Python/PySide6 port of QTranslate.

``__version__`` is the port's own version -- the single source of truth
for it. The native version this port replicates (6.10.0) is a different
number and lives in ``qtranslate.update_check.NATIVE_VERSION``; the two
must never be conflated, or the updater compares port releases against
the native version and reports "up to date" forever.
"""

__version__ = "0.1.0"
