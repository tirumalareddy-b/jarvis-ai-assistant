"""Quick voice test, no HUD needed.

    python voice_check.py                 English speaker test + microphone test
    python voice_check.py telugu          say the Telugu test sentence and show which voice read it
    python voice_check.py all             test every supported language one after another
    python voice_check.py elevenlabs      check your ElevenLabs key + voice IDs, then say a real sentence
                                          in English and Telugu (uses about 100 characters of your quota)

This is the only check that uses the REAL Microsoft voices (needs internet) and your real speakers.
The automatic tests use a recorder instead of Microsoft's service."""
import sys

from services import voice_prefs as vp
from services.voice_service import Listener, Speaker, VoiceError


def test_language(language: str) -> None:
    info = vp.LANGUAGES[language]
    problems: list[str] = []
    speaker = Speaker(on_problem=problems.append)
    print(f"- {info['name']}: {info['sample']}")
    speaker.speak(info["sample"], wait=True, language=language)
    for line in speaker.last_report:
        print("    voice used :", line)
    for line in problems:
        print("    PROBLEM    :", line)
    if not speaker.last_report and not problems:
        print("    nothing was spoken (is this Windows?)")


def test_elevenlabs() -> None:
    from services import elevenlabs_service as el
    print(el.status_text(vp.get()))
    for language in ("english", "telugu"):
        ok, message = el.check(language)
        print(f"- {language}: {'OK' if ok else 'PROBLEM'} - {message}")
    problems: list[str] = []
    speaker = Speaker(on_problem=problems.append)
    for language in ("english", "telugu"):
        print(f"- speaking the {language} test sentence...")
        speaker.speak(vp.LANGUAGES[language]["sample"], wait=True, language=language)
        for line in speaker.last_report:
            print("    voice used :", line)
        for line in problems:
            print("    PROBLEM    :", line)
        problems.clear()


args = [a.lower() for a in sys.argv[1:]]
if args == ["elevenlabs"]:
    test_elevenlabs()
    sys.exit(0)
if args:
    wanted = list(vp.LANGUAGES) if args == ["all"] else args
    for name in wanted:
        key = vp.language_key(name)
        if key is None:
            print(f"- '{name}' is not a supported language. Choose from: {', '.join(vp.LANGUAGES)}")
        else:
            test_language(key)
    sys.exit(0)

print("1) Speaker test - you should hear a sentence...")
Speaker().speak("Hello, I am Jarvis. Voice output is working.", wait=True)

print("2) Microphones found:")
try:
    import sounddevice as sd
    for i, d in enumerate(sd.query_devices()):
        if d["max_input_channels"] > 0:
            print(f"   [{i}] {d['name']}")
except ImportError:
    print("   sounddevice missing: pip install -r requirements.txt")

print("3) Say something now (e.g. 'open chrome')...")
try:
    listener = Listener()
    print("   (loading speech model, first time downloads ~140 MB)")
    listener.load_model()
    audio = listener.record(wait_seconds=8)
    print("   Heard:", repr(listener.transcribe(audio)) if audio is not None else "nothing")
except VoiceError as exc:
    print("   Problem:", exc)
