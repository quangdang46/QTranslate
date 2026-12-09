"""Pin the global hotkey action table — 20/20 global names, no drift.

The native HOTKEY_NAMES list (17 entries) is the authority for the
native keys; the port-added globals (HotKeyShowImages,
HotKeyReplaceWithRewrite, HotKeyReplaceWithSummary) extend it, and the
LOCAL actions live in a separate table that install() must never
register (a global registration plus the window shortcut would fire
twice). A missing entry silently unbinds a real hotkey. This is the
functional equivalent of native's `FUN_00405A17` RegisterHotKey loop
and needs no GUI.

Offline: source parse only.
"""
import io
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _view_src import view_source

fails = []
n = [0]


def ck(name, cond, detail=""):
    n[0] += 1
    if not cond:
        fails.append("%s -- %s" % (name, detail))


from qtranslate import config as C

src = view_source()
_m = re.search(r"ACTIONS = \{(.*?)\n\}", src, re.S)
ck("the ACTIONS table located", _m is not None)
keys = re.findall(r'"(HotKey\w+)":', _m.group(1)) if _m else []

want_global = list(C.HOTKEY_NAMES) + list(C.HOTKEY_GLOBAL_EXTRA_NAMES)
ck("20 global actions registered", len(keys) == 20, str(len(keys)))
ck("covers every global HotKey* name",
   set(keys) == set(want_global),
   "missing=%r extra=%r" % (sorted(set(want_global) - set(keys)),
                            sorted(set(keys) - set(want_global))))
ck("no duplicate entries", len(keys) == len(set(keys)),
   str([k for k in keys if keys.count(k) > 1]))

_m2 = re.search(r"LOCAL_ACTIONS = \{(.*?)\n\}", src, re.S)
ck("the LOCAL_ACTIONS table located", _m2 is not None)
local_keys = re.findall(r'"(HotKey\w+)":', _m2.group(1)) if _m2 else []
ck("9 local actions registered", len(local_keys) == 9, str(len(local_keys)))
ck("covers every HOTKEY_LOCAL_NAMES entry",
   set(local_keys) == set(C.HOTKEY_LOCAL_NAMES),
   "missing=%r extra=%r"
   % (sorted(set(C.HOTKEY_LOCAL_NAMES) - set(local_keys)),
      sorted(set(local_keys) - set(C.HOTKEY_LOCAL_NAMES))))
ck("global and local tables are disjoint",
   not (set(keys) & set(local_keys)),
   str(set(keys) & set(local_keys)))
ck("global + local cover every ALL_HOTKEY_NAMES entry",
   set(keys) | set(local_keys) == set(C.ALL_HOTKEY_NAMES),
   "missing=%r"
   % sorted(set(C.ALL_HOTKEY_NAMES) - (set(keys) | set(local_keys))))

# --- the label on the button claims the same set -------------------------
m2 = re.search(r"_register_native_hotkeys", src)
m2 = re.search(r"def install\(", src)
ck("the view registers through hotkeys.install()", m2 is not None)
ck("registration uses the shared combo decoder",
   "config.hotkey_combo" in src.split("def install(", 1)[1])

if fails:
    print("FAIL %d" % len(fails))
    for f in fails:
        print("  -", f)
    raise SystemExit(1)
print("regress_hotkey_coverage: all checks ok (%d assertions)" % n[0])
