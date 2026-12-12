"""#35 P0 core: document errors, save races, replace-selection safety."""
import json
import os
import sys
import tempfile
import threading

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
TMP = tempfile.mkdtemp(prefix="qt-p0-core-")
from qtranslate import config as _C
_C.DEFAULT_PATH = os.path.join(TMP, "Options.json")

from qtranslate import document as DOC, secrets, sendkeys

fails = []
def check(name, cond):
    print(("ok  " if cond else "FAIL"), name)
    if not cond:
        fails.append(name)

# 1. Document: empty/error segment never written, no output file.
src = os.path.join(TMP, "in.txt"); out = os.path.join(TMP, "out.txt")
open(src, "w").write("hello\nworld\n")
for label, fn in (("empty", lambda t, s, d: ""),
                  ("none", lambda t, s, d: None),
                  ("raise", lambda t, s, d: (_ for _ in ()).throw(
                      RuntimeError("[provider down]")))):
    try:
        DOC.translate_document(src, out, "en", "vi", fn)
        check("document %s segment fails" % label, False)
    except Exception:
        check("document %s segment fails" % label, True)
    check("document %s writes no output" % label, not os.path.exists(out))
DOC.translate_document(src, out, "en", "vi", lambda t, s, d: "X" + t)
check("document ok writes", open(out).read() == "Xhello\nXworld\n")
# dialog translator checks res.ok (source pin; Qt-free check)
dlg = open(os.path.join(os.path.dirname(__file__), "..", "qtranslate",
                        "qt", "document_dialog.py"),
           encoding="utf-8").read()
check("dialog checks res.ok", 'getattr(res, "ok", False)' in dlg)

# 2. Config race: 8 threads x 50 locked updates, no loss/corrupt.
_C.save({"General": {}})
def cfg_worker(n):
    for i in range(50):
        _C.update(lambda c, n=n, i=i: c.setdefault("T%d" % n, {})
                  .__setitem__("k%d" % i, i))
threads = [threading.Thread(target=cfg_worker, args=(n,))
           for n in range(8)]
[t.start() for t in threads]; [t.join() for t in threads]
cfg = json.load(open(_C.DEFAULT_PATH))
check("config 8x50 no loss", all(
    len(cfg.get("T%d" % n, {})) == 50 for n in range(8)))
check("config no tmp litter", not [f for f in os.listdir(TMP)
                                   if ".tmp." in f])
# concurrent whole saves never corrupt
def save_worker(n):
    for i in range(50):
        _C.save({"n": n, "i": i, "pad": "x" * 5000})
threads = [threading.Thread(target=save_worker, args=(n,))
           for n in range(8)]
[t.start() for t in threads]; [t.join() for t in threads]
check("config concurrent saves parse",
      isinstance(json.load(open(_C.DEFAULT_PATH)), dict))
# secrets race
spath = os.path.join(TMP, "secrets.json")
def sec_worker(n):
    for i in range(50):
        secrets.set("k%d_%d" % (n, i), "v", path=spath)
threads = [threading.Thread(target=sec_worker, args=(n,))
           for n in range(8)]
[t.start() for t in threads]; [t.join() for t in threads]
check("secrets 8x50 no loss", len(json.load(open(spath))) == 400)

# 3. Replace: chunking, no truncation.
class FakeKB:
    def __init__(self): self.parts = []
    def write(self, text): self.parts.append(text)
kb = FakeKB()
payload = "a" * 4500
check("write_text long ok", sendkeys.write_text(payload, backend=kb))
check("write_text no truncation", "".join(kb.parts) == payload
      and len(kb.parts) == 3)
# encoding pinned: app.py is UTF-8, Windows default cp1252 cannot
# decode it (this crashed the suite on windows-latest after the
# write_text checks, before FAILURES could print).
app_src = open(os.path.join(os.path.dirname(__file__), "..", "qtranslate",
                            "qt", "app.py"), encoding="utf-8").read()
check("replace accepts [ payload",
      'payload.startswith("[")' not in app_src)
check("replace revalidates foreground",
      "foreground changed" in app_src
      and "foreground_identity" in app_src)

print("FAILURES", fails)
sys.exit(1 if fails else 0)
