"""Offline SAPI TTS fallback — port of FUN_00448BEC (SpVoice via COM).

Native: CoCreateInstance({29333BF9-7B36-11D2-B20E-00C04F983E60}) -> OleRun
-> ISpVoice::Speak. Used by TaskListenText when online mp3 fails.

Requires: pip install comtypes   (pure-CTypes IDispatch late-binding is
possible but fragile; comtypes is the maintained path.)
"""
import subprocess


def speak(text: str, rate: int = 0) -> None:
    """Speak with system SAPI voices (offline, no network).

    Empty/whitespace text is a no-op: there is nothing to say, and
    SpVoice.Speak("") is not a harmless call everywhere -- through
    the PowerShell fallback it raises a COM error on machines whose
    voices probe fine (Windows CI), which would turn "nothing to
    speak" into a caller-visible failure.
    """
    if not (text or "").strip():
        return
    try:
        import comtypes.client  # type: ignore
    except ImportError:
        # No-dependency fallback: PowerShell SAPI via stdin (same engine).
        import base64
        ps = (
            "$v=New-Object -ComObject SAPI.SpVoice;"
            f"$v.Rate={int(rate)};"
            # stdin arrives as UTF-8 bytes, but [Console]::In decodes
            # per InputEncoding -- the OEM codepage on a bare
            # powershell.exe -- so non-ASCII text (Vietnamese, CJK)
            # would reach Speak() mojibake'd without this. Guarded:
            # with stdin redirected and no console attached (CI,
            # services) the setter itself throws, and losing the
            # encoding hint must not lose the speech with it.
            "try{[Console]::InputEncoding=[Text.Encoding]::UTF8}"
            "catch{};"
            "[void]$v.Speak([Console]::In.ReadToEnd())"
        )
        enc = base64.b64encode(ps.encode("utf-16-le")).decode()
        try:
            r = subprocess.run(
                ["powershell", "-NoProfile", "-EncodedCommand", enc],
                input=text.encode("utf-8"), capture_output=True, timeout=60)
        except OSError:
            # No PowerShell on this machine at all (macOS/Linux): the
            # contract is "never raise into the caller", so an absent
            # backend is silence, not a crash.
            return
        if r.returncode:
            raise RuntimeError(
                "SAPI unavailable (pip install comtypes, or enable "
                "Windows speech voices). stderr: "
                + r.stderr.decode(errors="replace")[:200])
        return
    voice = comtypes.client.CreateObject("SAPI.SpVoice")
    voice.Rate = rate
    voice.Speak(text)


if __name__ == "__main__":
    speak("Hello")
