"""ElevenLabs integration (official `elevenlabs` SDK; REST fallback if it isn't installed).
Narration for the runner. The page decides WHAT to say (from ledger/job transitions);
this module turns a line into cached audio. No key → 503, and the page falls back to the browser's
own speech synthesis, so the demo is never silent.

Env: ELEVENLABS_API_KEY, ELEVENLABS_VOICE_ID (default: "George"), ELEVENLABS_MODEL (default flash v2.5,
~75 ms latency so unscripted lines keep up with the ledger)."""
import hashlib
import json
import os
import re
import threading
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FutTimeout
from pathlib import Path

import requests

CACHE = Path(__file__).resolve().parent / "static" / "voice"
DEFAULT_VOICE = "JBFqnCBsd6RMkjVDRZzb"          # ElevenLabs stock voice "George"
_lock = threading.Lock()
_client = None


def client():
    """Official ElevenLabs SDK client (reads ELEVENLABS_API_KEY). None if the package isn't installed."""
    global _client
    if _client is None:
        try:
            from elevenlabs.client import ElevenLabs
            _client = ElevenLabs(api_key=os.environ["ELEVENLABS_API_KEY"])
        except ImportError:
            _client = False
    return _client or None


def enabled():
    return bool(os.environ.get("ELEVENLABS_API_KEY"))


def normalise(text):
    """Stable cache key: collapse whitespace, trim, cap length (hashes/numbers stay as-is)."""
    return re.sub(r"\s+", " ", text).strip()[:400]


def cache_path(text):
    return CACHE / (hashlib.sha1(normalise(text).encode()).hexdigest() + ".mp3")


def synthesize(text):
    """Return the path of an mp3 for `text`, synthesizing on first use. Raises on API errors."""
    text = normalise(text)
    if not text:
        raise ValueError("empty text")
    p = cache_path(text)
    if p.exists():
        return p
    with _lock:                                  # don't pay twice for the same line in a race
        if p.exists():
            return p
        voice = os.environ.get("ELEVENLABS_VOICE_ID", DEFAULT_VOICE)
        model = os.environ.get("ELEVENLABS_MODEL", "eleven_flash_v2_5")
        settings = {"stability": 0.5, "similarity_boost": 0.75, "speed": 1.05}
        c = client()
        if c is not None:                        # SDK path
            from elevenlabs import VoiceSettings
            audio = b"".join(c.text_to_speech.convert(
                voice_id=voice, text=text, model_id=model, output_format="mp3_44100_128",
                voice_settings=VoiceSettings(**settings)))
        else:                                    # REST fallback
            r = requests.post(
                f"https://api.elevenlabs.io/v1/text-to-speech/{voice}",
                params={"output_format": "mp3_44100_128"},
                headers={"xi-api-key": os.environ["ELEVENLABS_API_KEY"], "accept": "audio/mpeg"},
                json={"text": text, "model_id": model, "voice_settings": settings}, timeout=20)
            r.raise_for_status()
            audio = r.content
        CACHE.mkdir(parents=True, exist_ok=True)
        tmp = p.with_suffix(".part")
        tmp.write_bytes(audio)
        tmp.replace(p)
        return p


# Lines that are fixed for the demo: pre-render them so the stage never waits on the network.
SCRIPTED = [
    "Gadget Forge runner online. Watching the job queue in MongoDB Atlas.",
    "Job queued. Three gates to prove: Physics, Electrical, and merge review.",
    "Physics gate running. The Physics agent is writing calcs and assumptions.",
    "Physics gate verified by code. Commit landed on the job branch.",
    "Electrical gate running. The Electrical agent is drawing the schematic in KiCad over MCP.",
    "Electrical gate verified. KiCad rule check is clean. Schematic and bill of materials committed.",
    "Runner process killed. Nothing is lost: the checkpoint and every verified ledger row are in Atlas.",
    "New runner resumed the job from its Atlas checkpoint. Verified gates were not re-run.",
    "Re-verify requested. Checking which gates the change invalidates.",
    "Method changed. Only the Electrical gate re-verifies; Physics still holds.",
    "A past failure was recalled from experience memory and applied to this attempt.",
    "All gates verified. Awaiting your merge decision.",
    "Merged to main. Verified design published.",
    "Job cancelled before the next gate.",
]


# ---- summarization layer -----------------------------------------------------------------------
# The page sends the ledger/job transitions it observed in one poll (structured, not prose). The
# runner's model turns them into ONE short spoken sentence; a template does it if the model is slow.
GATE_NAMES = {"physics_calcs": "Physics", "electrical_drc": "Electrical", "mechanical_fit": "3D model",
              "merge_review": "merge review"}
_pool = ThreadPoolExecutor(max_workers=2)
_llm = None

NARRATOR_PROMPT = """You are the voice of Gadget Forge's headless runner, reporting to engineers watching a demo.
Summarize the ledger events below as ONE spoken sentence, at most 22 words. Present tense. Plain facts,
no filler, no greetings, no adjectives like "successfully". Prefer what took effect (verified, committed,
resumed, skipped) over what was attempted. Round numbers to 2 significant figures and say units in words.
Use gate names Physics, Electrical, merge review. Mention commit hashes only as 7 characters, never twice.
If the events include a runner kill, say what is preserved in Atlas. If a gate re-verifies while others
stay verified, say which were skipped and why. Output the sentence only."""


def _model():
    global _llm
    if _llm is None:
        from langchain.chat_models import init_chat_model
        _llm = init_chat_model(os.environ["MODEL"], temperature=0, max_tokens=80)
    return _llm


def template(events, ctx):
    """Deterministic fallback: readable even with no model at all."""
    out = []
    for e in events:
        k, g = e.get("kind"), GATE_NAMES.get(e.get("gate"), e.get("gate", ""))
        if k == "runner_killed":
            out.append(f"Runner killed; checkpoint and {e.get('verifiedRows', 0)} verified rows stay in Atlas")
        elif k == "runner_resumed":
            out.append(f"New runner pid {e.get('pid')} resumed from the Atlas checkpoint")
        elif k == "job_queued":
            out.append(f"Job queued with {len(e.get('gates', []))} gates")
        elif k == "reverify":
            out.append("Re-verify requested")
        elif k == "gate_running":
            held = [GATE_NAMES.get(h, h) for h in e.get("held", [])]
            out.append(f"{g} gate {'re-verifying' if e.get('again') else 'running'}"
                       + (f", {' and '.join(held)} skipped, hashes unchanged" if e.get("again") and held else ""))
        elif k == "gate_verified":
            out.append(f"{g} gate verified" + (f" ({e['summary']})" if e.get("summary") else ""))
        elif k == "gate_failed":
            out.append(f"{g} gate failed, lesson written to memory, retrying")
        elif k == "commit":
            out.append(f"commit {str(e.get('sha', ''))[:7]} landed for {g}")
        elif k == "note":
            out.append(str(e.get("text", "")).rstrip("."))
        elif k == "status":
            out.append({"awaiting_merge": "all gates verified, awaiting merge decision",
                        "done": "merged to main, design published", "cancel": "job cancelled",
                        "failed": "job failed"}.get(e.get("to"), f"job {e.get('to')}"))
    text = "; ".join(x for x in out if x)
    return (text[0].upper() + text[1:] + ".") if text else ""


def summarize(events, ctx, timeout_s=4.0):
    """One sentence for a batch of events. Model first (bounded), template if it is slow or absent."""
    fallback = template(events, ctx)
    if not events or not os.environ.get("MODEL"):
        return fallback, "template"
    payload = json.dumps({"events": events, "job": ctx}, default=str)

    def call():
        r = _model().invoke([("system", NARRATOR_PROMPT), ("human", payload)])
        return (r.content if isinstance(r.content, str) else str(r.content)).strip().strip('"')
    try:
        text = _pool.submit(call).result(timeout=timeout_s)
        if 3 < len(text) < 260:
            return text, "model"
    except (FutTimeout, Exception):
        pass
    return fallback, "template"


# ---- speech-to-text (ElevenLabs Scribe) ---------------------------------------------------------
def transcribe(audio_bytes, mime="audio/webm"):
    """Return the transcript of a short voice clip. Raises on API errors."""
    model = os.environ.get("ELEVENLABS_STT_MODEL", "scribe_v1")
    lang = os.environ.get("ELEVENLABS_STT_LANG", "eng")
    name = "clip" + (".webm" if "webm" in mime else ".m4a" if "mp4" in mime else ".wav")
    c = client()
    if c is not None:                            # SDK path
        import io
        res = c.speech_to_text.convert(file=(name, io.BytesIO(audio_bytes), mime), model_id=model,
                                       tag_audio_events=False, language_code=lang)
        return (getattr(res, "text", "") or "").strip()
    r = requests.post(                           # REST fallback
        "https://api.elevenlabs.io/v1/speech-to-text",
        headers={"xi-api-key": os.environ["ELEVENLABS_API_KEY"]},
        files={"file": (name, audio_bytes, mime)},
        data={"model_id": model, "tag_audio_events": "false", "language_code": lang}, timeout=30)
    r.raise_for_status()
    return r.json().get("text", "").strip()
