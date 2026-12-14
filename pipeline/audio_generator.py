import os
import re
import io
import time
import wave
import json
import random
import shutil
import tempfile
import subprocess
import urllib.request
import urllib.error
import concurrent.futures
from pathlib import Path
from typing import Dict, Any, Optional, List, Tuple
from .config import (
    NEXUSLLM_BASE_URL,
    NEXUSLLM_API_KEY,
    TIGEL_TTS_URL,
    TIGEL_TTS_API_KEY,
    TIGEL_TTS_VOICES,
    TTS_ENABLED,
    TTS_MODEL,
    TTS_FALLBACK_MODEL,
    TTS_VOICE,
    TTS_VOICE_PIPER,
    TTS_VOICE_EN,
    TTS_VOICE_EN_PIPER,
    TTS_PROVIDER,
    AUDIO_OUTPUT_DIR,
)
from . import tts_quality
from .text_normalizer import (
    EN_SPEAK_MARKER_RE,
    normalize_for_latin_g2p,
    normalize_for_tigel_tts,
    normalize_mixed_persian_english_text,
    split_hybrid_speech_segments,
)


def clean_persian_tts_script(text: str) -> str:
    """Prepare Persian text for clean, human-sounding speech synthesis using the auto-learning normalizer."""
    return normalize_mixed_persian_english_text(text, enable_auto_learning=True)


def clean_persian_tts_for_tigel(text: str) -> str:
    """Prepare Persian+English text for Tigel (/api/speak) without Piper-only harakat.

    With TTS_KEEP_LATIN=true on the Nexus route (voice-pipeline has its own Latin-aware G2P),
    English terms stay in Latin script instead of being respelled in Persian letters."""
    if _keep_latin():
        return normalize_for_latin_g2p(text)
    return normalize_for_tigel_tts(text)


_DIALOGUE_TURN_RE = re.compile(
    r"^\s*\[(HOST_A|HOST_B|HOST\s*A|HOST\s*B|گوینده\s*[1۱]|گوینده\s*[2۲])\]\s*:\s*(.+)$",
    re.IGNORECASE,
)


def parse_dialogue_turns(script: str) -> List[Tuple[str, str]]:
    """Parse [HOST_A]: / [HOST_B]: dialogue turns from an audio_script."""
    if not script:
        return []
    turns: List[Tuple[str, str]] = []
    current_speaker: Optional[str] = None
    current_lines: List[str] = []

    for line in script.splitlines():
        m = _DIALOGUE_TURN_RE.match(line)
        if m:
            if current_speaker and current_lines:
                turns.append((current_speaker, " ".join(current_lines).strip()))
            raw_tag = m.group(1).upper().replace(" ", "_")
            speaker = "HOST_B" if ("B" in raw_tag or "2" in raw_tag or "۲" in raw_tag) else "HOST_A"
            current_speaker = speaker
            current_lines = [m.group(2).strip()]
        elif current_speaker and line.strip():
            current_lines.append(line.strip())

    if current_speaker and current_lines:
        turns.append((current_speaker, " ".join(current_lines).strip()))

    return turns if len(turns) >= 2 else []


def strip_dialogue_labels(script: str) -> str:
    """Remove [HOST_A]: / [HOST_B]: prefixes for single-voice fallback engines."""
    if not script:
        return ""
    return re.sub(
        r"(?im)^\s*\[(HOST_A|HOST_B|HOST\s*A|HOST\s*B|گوینده\s*[1۱]|گوینده\s*[2۲])\]\s*:\s*",
        "",
        script,
    ).strip()


def _flatten_en_speak_markers(script: str) -> str:
    """Replace ⟦EN:word⟧ with the bare English word (fallback / browser-friendly)."""
    out = script or ""
    while EN_SPEAK_MARKER_RE.search(out):
        out = EN_SPEAK_MARKER_RE.sub(lambda m: m.group(1).strip(), out)
    return out


def _script_has_en_segments(script: str) -> bool:
    return bool(script and EN_SPEAK_MARKER_RE.search(script))


def clean_english_tts_script(text: str) -> str:
    """Prepare English text for clean speech synthesis."""
    if not text:
        return ""
    text = re.sub(r'```[\s\S]*?```', '', text)
    text = re.sub(r'`[^`]*`', '', text)
    text = re.sub(r'\[([^\]]+)\]\([^\)]+\)', r'\1', text)
    text = re.sub(r'https?://\S+', '', text)
    text = re.sub(r'[#*_\(\)\[\]\{\}<>"\']', ' ', text)
    text = re.sub(r'[ \t]+', ' ', text)
    text = re.sub(r'\n+', ' ', text)
    return text.strip()


def _tigel_family(provider: Optional[str] = None) -> bool:
    """True when the narration goes through Tigel's TTS model: the Tigel API (provider "tigel") or
    the same model served by the Nexus gateway (provider "nexus" with a tigel-* TTS_MODEL).
    Both want Tigel-style text, voice rotation, 2-host dialogue and the quality loop."""
    p = (provider or os.getenv("TTS_PROVIDER", TTS_PROVIDER)).lower()
    return p == "tigel" or (p == "nexus" and _nexus_is_tigel_model())


def _nexus_is_tigel_model() -> bool:
    return "tigel" in os.getenv("TTS_MODEL", TTS_MODEL).lower()


def _keep_latin() -> bool:
    """True when English terms should reach the speech server in Latin script (opt-in).

    Only for the Nexus route with a tigel-* model (voice-pipeline, which has its own Latin-aware
    G2P). The Tigel /api/speak route keeps the Persian-respelling cleaner. Default: off."""
    if os.getenv("TTS_KEEP_LATIN", "false").strip().lower() not in ("1", "true", "yes"):
        return False
    return os.getenv("TTS_PROVIDER", TTS_PROVIDER).lower() == "nexus" and _nexus_is_tigel_model()


def prepare_audio_script(
    post_data: Dict[str, Any],
    lang: str = "fa",
    provider: Optional[str] = None,
) -> str:
    """
    Prepare an extensive, natural podcast speech narration script (~2 to 3 minutes).
    Uses the dedicated LLM-authored audio_script when available, or expands
    the article body into a rich spoken technical narrative.
    """
    active_provider = (provider or os.getenv("TTS_PROVIDER", TTS_PROVIDER)).lower()
    fa_cleaner = clean_persian_tts_for_tigel if _tigel_family(active_provider) else clean_persian_tts_script

    script_candidate = post_data.get("audio_script", "").strip()
    if script_candidate and len(script_candidate) > 120:
        clean_candidate = strip_dialogue_labels(script_candidate)
        if lang == "fa":
            return fa_cleaner(clean_candidate)[:8000]
        return clean_english_tts_script(clean_candidate)[:8000]

    title = post_data.get("title", "").strip()
    description = post_data.get("description", "").strip()
    content_body = post_data.get("content_markdown", "").strip()

    if lang == "fa":
        title_clean = fa_cleaner(title)
        desc_clean = fa_cleaner(description)

        body_paras = []
        for p in content_body.split("\n\n"):
            p_strip = p.strip()
            if not p_strip.startswith(("#", "```", "|", "- ", "1. ", "http")):
                # Skip paragraphs that are predominantly English (e.g. untranslated source
                # summary leaking from the mock-fallback path). Phonetizing raw English
                # paragraphs produces garbage speech; better to omit than to mangle.
                eng_word_count = len(re.findall(r'\b[A-Za-z]{3,}\b', p_strip))
                total_words = len(p_strip.split())
                if total_words > 0 and eng_word_count / max(total_words, 1) > 0.5:
                    continue  # skip English-heavy paragraph
                cleaned_p = fa_cleaner(p_strip)
                if len(cleaned_p) > 60:
                    body_paras.append(cleaned_p)
            if len(body_paras) >= 3:
                break

        body_summary = " ".join(body_paras)
        parts = [
            "سلام و درود، به پادکست فنی Knowly خوش آمدید.",
            f"در این اپیزود، به بررسی و تحلیل گزارش {title_clean} می‌پردازیم.",
            desc_clean,
            body_summary,
            "از کلیدی‌ترین توصیه‌های عملیاتی برای مهندسان زیرساخت، توجه ویژه به پایش مستمر متریک‌ها، تنظیم دقیق منابع و ارتقای تاب‌آوری سیستم است.",
            "از اینکه همراه پادکست فنی Knowly در وب‌سایت بلاگ Knowly بودید سپاسگزاریم.",
        ]
        full_script = " ".join([p for p in parts if p]).strip()
        return fa_cleaner(full_script)[:8000]

    title_clean = clean_english_tts_script(title)
    desc_clean = clean_english_tts_script(description)

    body_paras = []
    for p in content_body.split("\n\n"):
        p_strip = p.strip()
        if not p_strip.startswith(("#", "```", "|", "- ", "1. ", "http")):
            cleaned_p = clean_english_tts_script(p_strip)
            if len(cleaned_p) > 60:
                body_paras.append(cleaned_p)
        if len(body_paras) >= 3:
            break

    body_summary = " ".join(body_paras)
    parts = [
        "Welcome to the Knowly technical audio podcast.",
        f"In today's engineering breakdown, we investigate {title_clean}.",
        desc_clean,
        body_summary,
        "Key operational recommendations emphasize hardened boundaries, granular telemetry, and proactive capacity planning.",
        "Thank you for listening to Knowly at blog.knowly.ir.",
    ]
    full_script = " ".join([p for p in parts if p]).strip()
    return clean_english_tts_script(full_script)[:8000]


def _split_into_chunks(text: str, max_chunk_chars: int = 180) -> List[str]:
    """Split long text into natural sentence-based chunks to prevent Nexus TTS timeout."""
    if len(text) <= max_chunk_chars:
        return [text]

    chunks = []
    delimiters = re.split(r'([\.!\?،]+)', text)
    current = ""

    for item in delimiters:
        if not item:
            continue
        if len(current) + len(item) <= max_chunk_chars:
            current += item
        else:
            if current.strip():
                chunks.append(current.strip())
            current = item

    if current.strip():
        chunks.append(current.strip())

    return [c for c in chunks if len(c.strip()) > 3]


def _resample_wav_frames(
    frames: bytes,
    n_channels: int,
    sampwidth: int,
    from_rate: int,
    to_rate: int,
) -> bytes:
    """Resample PCM frames when FA/EN Piper voices use different sample rates."""
    if from_rate == to_rate or not frames:
        return frames
    try:
        import audioop  # stdlib; deprecated in 3.13 but fine on 3.11/3.12

        converted, _ = audioop.ratecv(
            frames, sampwidth, n_channels, from_rate, to_rate, None
        )
        return converted
    except Exception as e:
        print(f"[AudioTTS] WAV resample warning: {e}")
        return frames


def _stitch_wav_buffers(wav_bytes_list: List[bytes]) -> Optional[bytes]:
    """Seamlessly stitch multiple WAV buffers into a single continuous WAV."""
    valid_wavs = [w for w in wav_bytes_list if w and w.startswith(b"RIFF")]
    if not valid_wavs:
        return None
    if len(valid_wavs) == 1:
        return valid_wavs[0]

    out_buf = io.BytesIO()
    try:
        with wave.open(io.BytesIO(valid_wavs[0]), "rb") as w0:
            nchannels = w0.getnchannels()
            sampwidth = w0.getsampwidth()
            framerate = w0.getframerate()
            comptype = w0.getcomptype()
            compname = w0.getcompname()

        with wave.open(out_buf, "wb") as out_w:
            out_w.setnchannels(nchannels)
            out_w.setsampwidth(sampwidth)
            out_w.setframerate(framerate)
            out_w.setcomptype(comptype, compname)
            for wb in valid_wavs:
                try:
                    with wave.open(io.BytesIO(wb), "rb") as w:
                        frames = w.readframes(w.getnframes())
                        if (
                            w.getnchannels() != nchannels
                            or w.getsampwidth() != sampwidth
                        ):
                            print(
                                "[AudioTTS] Skipping WAV segment with incompatible "
                                f"channels/width ({w.getnchannels()}/{w.getsampwidth()})"
                            )
                            continue
                        if w.getframerate() != framerate:
                            frames = _resample_wav_frames(
                                frames,
                                nchannels,
                                sampwidth,
                                w.getframerate(),
                                framerate,
                            )
                        out_w.writeframes(frames)
                except Exception:
                    pass
        return out_buf.getvalue()
    except Exception as e:
        print(f"[AudioTTS] WAV stitching warning: {e}")
        return valid_wavs[0]


def _is_audio_bytes(data: bytes) -> bool:
    if not data or len(data) < 100:
        return False
    if data[:1] in (b"{", b"[") or data.startswith((b'{"', b'{"detail"', b'{"error"')):
        return False
    return (
        data.startswith(b"RIFF")
        or data.startswith(b"ID3")
        or data.startswith(b"\xff\xfb")
        or data.startswith(b"\xff\xf3")
        or data.startswith(b"\xff\xf2")
        or data[4:8] == b"ftyp"
        or b"LAME" in data[:200]
        or b"Xing" in data[:200]
    )


def _nexus_voice_for_model(model: str, lang: str = "fa") -> str:
    """Pick a voice id compatible with the selected Nexus speech model."""
    model_l = (model or "").lower()
    if "tigel" in model_l:
        # Tigel voices: arman, mehdi, sahar, razieh. Anything else (edge/piper/"default") -> sahar.
        v = (TTS_VOICE or "").strip().lower()
        return v if v in ("arman", "mehdi", "sahar", "razieh") else "sahar"
    if "fish" in model_l:
        # Edge Neural voice names are invalid for fish-speech.
        if TTS_VOICE and ("Farid" in TTS_VOICE or "Dilara" in TTS_VOICE or "Neural" in TTS_VOICE):
            return "default"
        return TTS_VOICE or "default"
    if lang == "en":
        return TTS_VOICE_EN_PIPER
    if TTS_VOICE and ("fa_IR" in TTS_VOICE or "amir" in TTS_VOICE.lower()):
        return TTS_VOICE
    return TTS_VOICE_PIPER


def _call_nexus_single_chunk(
    chunk: str,
    model: str,
    voice: str,
    response_format: Optional[str] = None,
    timeout: Optional[int] = None,
) -> Optional[bytes]:
    """Call Nexus /v1/audio/speech for a single chunk (piper WAV or fish-speech MP3)."""
    endpoint = f"{NEXUSLLM_BASE_URL}/audio/speech"
    payload: Dict[str, Any] = {
        "model": model,
        "input": chunk,
        "voice": voice or "default",
    }
    if response_format:
        payload["response_format"] = response_format
    elif "fish" in (model or "").lower():
        payload["response_format"] = "mp3"
    elif "tigel" in (model or "").lower():
        payload["response_format"] = "wav"

    # fish-speech can hang when the manual container is unhealthy; fail fast to piper.
    if timeout is None:
        timeout = 25 if "fish" in (model or "").lower() else 45

    req = urllib.request.Request(
        endpoint,
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Authorization": f"Bearer {NEXUSLLM_API_KEY}",
            "Content-Type": "application/json",
        },
    )
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(req, timeout=timeout) as resp:
            audio_bytes = resp.read()
            if not _is_audio_bytes(audio_bytes):
                preview = audio_bytes[:180].decode("utf-8", errors="replace")
                print(f"[AudioTTS] Nexus non-audio response ({model}): {preview}")
                return None
            return audio_bytes
    except urllib.error.HTTPError as e:
        body = ""
        try:
            body = e.read()[:240].decode("utf-8", errors="replace")
        except Exception:
            pass
        print(f"[AudioTTS] Nexus HTTP {e.code} ({model}): {body}")
        return None
    except Exception as e:
        print(f"[AudioTTS] Nexus chunk call error ({model}): {e}")
        return None


def _call_nexus_tts_chunked(script: str, model: str, voice: str) -> Optional[bytes]:
    """
    Call Nexus TTS in sentence chunks.
    fish-speech handles longer chunks; piper needs short ones to avoid timeouts.
    """
    if not NEXUSLLM_API_KEY:
        return None

    is_fish = "fish" in (model or "").lower()
    max_chars = 420 if is_fish else 180
    chunks = _split_into_chunks(script, max_chunk_chars=max_chars)
    print(f"[AudioTTS] Processing {len(chunks)} speech chunk(s) via Nexus ({model}, voice={voice})...")

    audio_buffers: List[Optional[bytes]] = [None] * len(chunks)

    def _fetch_chunk(idx: int, ch: str):
        wb = _call_nexus_single_chunk(ch, model, voice)
        # Retry once for piper; fish-speech already uses a short timeout so skip slow double-wait.
        if not wb and not is_fish:
            time.sleep(0.4)
            wb = _call_nexus_single_chunk(ch, model, voice)
        return idx, wb

    workers = 1 if is_fish else 3
    with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as executor:
        futures = [executor.submit(_fetch_chunk, i, ch) for i, ch in enumerate(chunks)]
        for fut in concurrent.futures.as_completed(futures):
            idx, wb = fut.result()
            if wb:
                audio_buffers[idx] = wb
            else:
                print(f"[AudioTTS] Warning: Chunk {idx + 1}/{len(chunks)} failed on Nexus ({model}).")

    valid = [w for w in audio_buffers if w is not None]
    if not valid:
        return None

    if all(w.startswith(b"RIFF") for w in valid):
        return _stitch_wav_buffers(valid)
    if len(valid) == 1:
        return valid[0]
    return b"".join(valid)


def _convert_to_mp3(raw_bytes: bytes, output_mp3: Path) -> bool:
    """Save audio bytes as MP3, converting with ffmpeg when source is WAV."""
    ffmpeg_bin = shutil.which("ffmpeg")
    is_wav = raw_bytes.startswith(b"RIFF")

    if not is_wav or not ffmpeg_bin:
        with open(output_mp3, "wb") as f:
            f.write(raw_bytes)
        return True

    with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as tmp_wav:
        tmp_wav.write(raw_bytes)
        tmp_wav_path = tmp_wav.name

    try:
        cmd = [
            ffmpeg_bin, "-y",
            "-i", tmp_wav_path,
            "-codec:a", "libmp3lame",
            "-b:a", "128k",
            str(output_mp3),
        ]
        res = subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)
        return res.returncode == 0
    finally:
        try:
            os.remove(tmp_wav_path)
        except OSError:
            pass


def _nexus_model_chain() -> List[str]:
    """Ordered Nexus speech models: preferred → fallback → piper safety net."""
    chain: List[str] = []
    for model in (TTS_MODEL, TTS_FALLBACK_MODEL, "piper"):
        if model and model not in chain:
            chain.append(model)
    return chain


def _audio_bytes_to_wav(raw: bytes) -> Optional[bytes]:
    """Normalize Nexus audio (WAV or MP3) to WAV bytes for hybrid stitching."""
    if not raw:
        return None
    if raw.startswith(b"RIFF"):
        return raw

    ffmpeg_bin = shutil.which("ffmpeg")
    if not ffmpeg_bin:
        print("[AudioTTS] ffmpeg missing; cannot convert EN segment to WAV")
        return None

    suffix = ".mp3"
    if raw.startswith(b"ID3") or raw[:2] in (b"\xff\xfb", b"\xff\xf3", b"\xff\xf2"):
        suffix = ".mp3"
    elif raw[4:8] == b"ftyp":
        suffix = ".m4a"

    in_path = out_path = None
    try:
        with tempfile.NamedTemporaryFile(suffix=suffix, delete=False) as tmp_in:
            tmp_in.write(raw)
            in_path = tmp_in.name
        out_path = in_path + ".wav"
        cmd = [ffmpeg_bin, "-y", "-i", in_path, "-acodec", "pcm_s16le", "-ar", "24000", out_path]
        res = subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)
        if res.returncode != 0 or not os.path.exists(out_path):
            return None
        with open(out_path, "rb") as f:
            return f.read()
    except Exception as e:
        print(f"[AudioTTS] EN→WAV convert warning: {e}")
        return None
    finally:
        for p in (in_path, out_path):
            if p:
                try:
                    os.remove(p)
                except OSError:
                    pass


def _synthesize_hybrid_piper(script: str) -> Optional[bytes]:
    """
    Synthesize FA narration with English loanword inserts (podcast, Knowly, …).

    FA segments → piper fa_IR-amir-medium (WAV)
    EN markers  → piper en_US-lessac-medium (often MP3 from Nexus → convert to WAV)
    Then stitch WAVs (with resample if rates differ).
    """
    segments = split_hybrid_speech_segments(script)
    if not any(lang == "en" for lang, _ in segments):
        return None

    print(
        f"[AudioTTS] Hybrid FA/EN synthesis: {len(segments)} segment(s) "
        f"({sum(1 for l, _ in segments if l == 'en')} EN loanword(s))..."
    )
    wav_buffers: List[bytes] = []
    fa_voice = TTS_VOICE_PIPER
    en_voice = TTS_VOICE_EN_PIPER

    for lang, text in segments:
        piece = (text or "").strip()
        if not piece:
            continue
        if lang == "en":
            wb = _call_nexus_single_chunk(piece, "piper", en_voice)
            if not wb:
                time.sleep(0.3)
                wb = _call_nexus_single_chunk(piece, "piper", en_voice)
        else:
            wb = _call_nexus_tts_chunked(piece, "piper", fa_voice)

        wav = _audio_bytes_to_wav(wb) if wb else None
        if wav:
            wav_buffers.append(wav)
        else:
            print(
                f"[AudioTTS] Hybrid segment failed ({lang}): "
                f"{piece[:60]!r}..."
            )
            return None

    return _stitch_wav_buffers(wav_buffers)


def pick_tigel_voice(voices: Optional[List[str]] = None) -> str:
    """Randomly select a speaker voice from configured Tigel TTS voices."""
    if voices is not None:
        pool = [v.strip() for v in voices if v and v.strip()]
    else:
        raw_env = os.getenv("TIGEL_TTS_VOICES", "")
        pool = [v.strip() for v in raw_env.split(",") if v.strip()] if raw_env else list(TIGEL_TTS_VOICES)
    if not pool:
        pool = ["arman", "mehdi", "sahar", "razieh"]
    return random.choice(pool)


def pick_tigel_dialogue_pair(voices: Optional[List[str]] = None) -> Tuple[str, str]:
    """Pick two distinct voices (preferring male+female contrast) for 2-host podcasts."""
    if voices is not None:
        pool = [v.strip() for v in voices if v and v.strip()]
    else:
        raw_env = os.getenv("TIGEL_TTS_VOICES", "")
        pool = [v.strip() for v in raw_env.split(",") if v.strip()] if raw_env else list(TIGEL_TTS_VOICES)
    if len(pool) < 2:
        v = pool[0] if pool else "arman"
        return (v, v)

    males = [v for v in pool if v.lower() in ("arman", "mehdi")]
    females = [v for v in pool if v.lower() in ("sahar", "razieh")]
    if males and females:
        pair = [random.choice(males), random.choice(females)]
        random.shuffle(pair)
        return (pair[0], pair[1])
    chosen = random.sample(pool, 2)
    return (chosen[0], chosen[1])


def _make_silence_wav(duration_ms: int = 240, framerate: int = 24000) -> bytes:
    """Generate a short PCM silence WAV buffer between dialogue speaker turns."""
    n_frames = max(1, int(framerate * duration_ms / 1000))
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(framerate)
        w.writeframes(b"\x00\x00" * n_frames)
    return buf.getvalue()


def _synthesize_tigel_dialogue(
    turns: List[Tuple[str, str]],
    voice_pair: Tuple[str, str],
) -> Optional[bytes]:
    """Synthesize a 2-host dialogue using two distinct Tigel voices stitched with pauses."""
    host_a_voice, host_b_voice = voice_pair
    print(f"[AudioTTS] Synthesizing 2-host dialogue via Tigel ({host_a_voice} & {host_b_voice}, {len(turns)} turns)...")
    wav_buffers: List[bytes] = []
    silence = _make_silence_wav(duration_ms=240)

    for idx, (speaker, raw_text) in enumerate(turns):
        cleaned_turn = clean_persian_tts_for_tigel(raw_text)
        if not cleaned_turn:
            continue
        voice = host_a_voice if speaker == "HOST_A" else host_b_voice
        audio_bytes = _synthesize_tigel_tts(cleaned_turn, voice=voice)
        if not audio_bytes:
            return None
        wav = _audio_bytes_to_wav(audio_bytes)
        if not wav:
            return None
        if wav_buffers:
            wav_buffers.append(silence)
        wav_buffers.append(wav)

    if not wav_buffers:
        return None
    return _stitch_wav_buffers(wav_buffers)


def _call_tigel_single_chunk(
    chunk: str,
    voice: str,
    timeout: int = 45,
) -> Optional[bytes]:
    """One speech chunk with the Tigel model: Tigel POST /api/speak, or the Nexus gateway when
    TTS_PROVIDER=nexus (same model, same voices, WAV out)."""
    if os.getenv("TTS_PROVIDER", TTS_PROVIDER).lower() == "nexus" and _nexus_is_tigel_model():
        if not NEXUSLLM_API_KEY:
            return None
        return _call_nexus_single_chunk(
            chunk, os.getenv("TTS_MODEL", TTS_MODEL), voice, timeout=timeout
        )
    base_url = os.getenv("TIGEL_TTS_URL", TIGEL_TTS_URL).rstrip("/")
    api_key = os.getenv("TIGEL_TTS_API_KEY", TIGEL_TTS_API_KEY).strip()
    if not base_url or not api_key:
        return None

    endpoint = f"{base_url}/api/speak"
    payload = {
        "text": chunk,
        "voice": voice,
    }
    req = urllib.request.Request(
        endpoint,
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "X-API-Key": api_key,
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        },
    )
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(req, timeout=timeout) as resp:
            audio_bytes = resp.read()
            if not _is_audio_bytes(audio_bytes):
                preview = audio_bytes[:180].decode("utf-8", errors="replace")
                print(f"[AudioTTS] Tigel non-audio response (voice={voice}): {preview}")
                return None
            return audio_bytes
    except urllib.error.HTTPError as e:
        body = ""
        try:
            body = e.read()[:240].decode("utf-8", errors="replace")
        except Exception:
            pass
        print(f"[AudioTTS] Tigel HTTP {e.code} (voice={voice}): {body}")
        return None
    except Exception as e:
        print(f"[AudioTTS] Tigel chunk call error (voice={voice}): {e}")
        return None


def _synthesize_tigel_tts(script: str, voice: Optional[str] = None) -> Optional[bytes]:
    """Synthesize Persian speech via Tigel /api/speak using a randomly chosen voice."""
    via_nexus = os.getenv("TTS_PROVIDER", TTS_PROVIDER).lower() == "nexus"
    api_key = os.getenv("TIGEL_TTS_API_KEY", TIGEL_TTS_API_KEY).strip()
    if not via_nexus and not api_key:
        print("[AudioTTS] TIGEL_TTS_API_KEY is not set; skipping Tigel TTS.")
        return None

    chosen_voice = voice or pick_tigel_voice()
    chunks = _split_into_chunks(script, max_chunk_chars=360)
    print(f"[AudioTTS] Processing {len(chunks)} speech chunk(s) via {'Nexus' if via_nexus else 'Tigel /api/speak'} (voice={chosen_voice})...")

    # The quality loop compares the text we sent with what Whisper heard, and its Qwen rewrite
    # respells words phonetically. Both would flag/undo Latin terms, so it is skipped in Latin mode.
    quality_loop = tts_quality.is_enabled() and not _keep_latin()
    if tts_quality.is_enabled() and _keep_latin():
        print("[AudioTTS] TTS_KEEP_LATIN on: quality loop skipped (Latin terms are not respelled).")
    if quality_loop:
        print("[AudioTTS] TTS_QUALITY_LOOP on: Qwen phonetic rewrite + Whisper verification per chunk.")
        tts_quality.reset_stats()

    def _tigel_call(text: str) -> Optional[bytes]:
        wb_ = _call_tigel_single_chunk(text, voice=chosen_voice)
        if not wb_:
            time.sleep(0.4)
            wb_ = _call_tigel_single_chunk(text, voice=chosen_voice)
        return wb_

    audio_buffers: List[Optional[bytes]] = [None] * len(chunks)
    for idx, ch in enumerate(chunks):
        if quality_loop:
            wb = tts_quality.synthesize_chunk(ch, call_tts=_tigel_call)
        else:
            wb = _call_tigel_single_chunk(ch, voice=chosen_voice)
            if not wb:
                time.sleep(0.4)
                wb = _call_tigel_single_chunk(ch, voice=chosen_voice)
        if not wb:
            print(f"[AudioTTS] Warning: Chunk {idx + 1}/{len(chunks)} failed on Tigel (voice={chosen_voice}).")
            return None
        audio_buffers[idx] = wb

    if quality_loop:
        print(f"[AudioTTS] Quality loop summary: {tts_quality.stats_summary()}")

    if len(audio_buffers) == 1:
        return audio_buffers[0]

    if all(w.startswith(b"RIFF") for w in audio_buffers):
        return _stitch_wav_buffers(audio_buffers)

    wav_buffers = []
    for w in audio_buffers:
        wav = _audio_bytes_to_wav(w)
        if not wav:
            return None
        wav_buffers.append(wav)
    return _stitch_wav_buffers(wav_buffers)


def _synthesize_edge_tts(script: str, output_mp3: Path, lang: str = "fa", voice: Optional[str] = None) -> bool:
    """Synthesize speech using Microsoft Azure Neural voices for studio-grade human quality."""
    try:
        import asyncio
        import edge_tts

        if not voice:
            voice = "fa-IR-FaridNeural" if lang == "fa" else TTS_VOICE_EN

        async def _synthesize():
            comm = edge_tts.Communicate(script, voice)
            await comm.save(str(output_mp3))

        asyncio.run(_synthesize())
        return output_mp3.exists() and output_mp3.stat().st_size > 0
    except Exception as e:
        print(f"[AudioTTS] Edge Neural synthesis warning ({lang}): {e}")
        return False


def generate_post_audio(
    post_data: Dict[str, Any],
    lang: str = "fa",
    output_dir: Path = AUDIO_OUTPUT_DIR,
) -> Optional[str]:
    """
    Generate an audio version (MP3) of the post.

    Persian default (production Nexus):
      1) fish-speech (better Persian pronunciation when healthy)
      2) piper (fa_IR-amir-medium)
      3) edge FaridNeural fallback

    Set TTS_PROVIDER=edge to force studio Neural voices.
    """
    if not TTS_ENABLED:
        return None

    slug = post_data.get("slug", "post")
    output_dir.mkdir(parents=True, exist_ok=True)
    audio_file = output_dir / f"{slug}-{lang}.mp3"

    preferred_provider = os.getenv("TTS_PROVIDER", TTS_PROVIDER).lower()
    preferred_voice = os.getenv("TTS_VOICE", TTS_VOICE)

    script = prepare_audio_script(post_data, lang=lang, provider=preferred_provider)
    word_count = len(script.split())
    print(f"[AudioTTS] Synthesizing [{lang.upper()}] podcast audio for '{slug}' ({word_count} words)...")

    if lang == "fa":
        force_edge = preferred_provider == "edge" or "Farid" in preferred_voice or "Dilara" in preferred_voice
        has_en_loanwords = _script_has_en_segments(script)
        # Edge/fish cannot switch voices mid-script; flatten markers for those paths.
        flat_script = _flatten_en_speak_markers(script) if has_en_loanwords else script

        if force_edge:
            edge_voice = preferred_voice if ("Farid" in preferred_voice or "Dilara" in preferred_voice) else "fa-IR-FaridNeural"
            print(f"[AudioTTS] Using studio Neural voice ({edge_voice}) for Persian narration...")
            if _synthesize_edge_tts(flat_script, audio_file, lang="fa", voice=edge_voice):
                size_kb = audio_file.stat().st_size // 1024
                print(f"[AudioTTS] FA Studio Audio generated: {audio_file.name} ({size_kb} KB)")
                return f"/audio/posts/{slug}-fa.mp3"

        if _tigel_family(preferred_provider):
            dialogue_turns = parse_dialogue_turns(post_data.get("audio_script", ""))
            if dialogue_turns:
                voice_pair = pick_tigel_dialogue_pair()
                audio_bytes = _synthesize_tigel_dialogue(dialogue_turns, voice_pair=voice_pair)
                if audio_bytes:
                    success = _convert_to_mp3(audio_bytes, audio_file)
                    if success and audio_file.exists() and audio_file.stat().st_size > 1000:
                        size_kb = audio_file.stat().st_size // 1024
                        print(
                            f"[AudioTTS] FA 2-Host Dialogue Audio generated via Tigel "
                            f"({voice_pair[0]} & {voice_pair[1]}): {audio_file.name} ({size_kb} KB)"
                        )
                        return f"/audio/posts/{slug}-fa.mp3"
            else:
                tigel_voice = pick_tigel_voice()
                audio_bytes = _synthesize_tigel_tts(flat_script, voice=tigel_voice)
                if audio_bytes:
                    success = _convert_to_mp3(audio_bytes, audio_file)
                    if success and audio_file.exists() and audio_file.stat().st_size > 1000:
                        size_kb = audio_file.stat().st_size // 1024
                        print(
                            f"[AudioTTS] FA Audio generated via Tigel /api/speak "
                            f"(voice={tigel_voice}): {audio_file.name} ({size_kb} KB)"
                        )
                        return f"/audio/posts/{slug}-fa.mp3"
            print("[AudioTTS] Tigel /api/speak failed; falling back to hybrid piper / Nexus...")
            # Re-prepare script with Piper-optimized normalizer for fallback engines
            script = prepare_audio_script(post_data, lang=lang, provider="piper")
            has_en_loanwords = _script_has_en_segments(script)
            flat_script = _flatten_en_speak_markers(script) if has_en_loanwords else script

        # Preferred: hybrid piper stitches EN loanwords with English voice
        if has_en_loanwords:
            audio_bytes = _synthesize_hybrid_piper(script)
            if audio_bytes:
                success = _convert_to_mp3(audio_bytes, audio_file)
                if success and audio_file.exists() and audio_file.stat().st_size > 1000:
                    size_kb = audio_file.stat().st_size // 1024
                    print(
                        f"[AudioTTS] FA Audio generated via hybrid piper "
                        f"(FA+EN): {audio_file.name} ({size_kb} KB)"
                    )
                    return f"/audio/posts/{slug}-fa.mp3"
            print("[AudioTTS] Hybrid piper failed; trying mono Nexus models with flattened EN words...")

        for model in _nexus_model_chain():
            # Markers are FA/EN hybrid-only; mono models get flattened English words
            model_script = flat_script if has_en_loanwords else script
            voice = _nexus_voice_for_model(model, lang="fa")
            print(f"[AudioTTS] Trying Nexus model={model} voice={voice} ...")
            audio_bytes = _call_nexus_tts_chunked(model_script, model=model, voice=voice)
            if not audio_bytes:
                continue
            success = _convert_to_mp3(audio_bytes, audio_file)
            if success and audio_file.exists() and audio_file.stat().st_size > 1000:
                size_kb = audio_file.stat().st_size // 1024
                print(f"[AudioTTS] FA Audio generated via Nexus/{model}: {audio_file.name} ({size_kb} KB)")
                return f"/audio/posts/{slug}-fa.mp3"

        print("[AudioTTS] Nexus speech models failed; falling back to studio FaridNeural voice...")
        if _synthesize_edge_tts(flat_script, audio_file, lang="fa", voice="fa-IR-FaridNeural"):
            size_kb = audio_file.stat().st_size // 1024
            print(f"[AudioTTS] FA Audio generated via Neural fallback: {audio_file.name} ({size_kb} KB)")
            return f"/audio/posts/{slug}-fa.mp3"

    else:
        if _synthesize_edge_tts(script, audio_file, lang="en", voice=TTS_VOICE_EN):
            size_kb = audio_file.stat().st_size // 1024
            print(f"[AudioTTS] EN Audio generated via edge-tts: {audio_file.name} ({size_kb} KB)")
            return f"/audio/posts/{slug}-en.mp3"

        for model in _nexus_model_chain():
            voice = _nexus_voice_for_model(model, lang="en")
            audio_bytes = _call_nexus_single_chunk(script[:500], model=model, voice=voice)
            if not audio_bytes:
                continue
            success = _convert_to_mp3(audio_bytes, audio_file)
            if success and audio_file.exists() and audio_file.stat().st_size > 1000:
                size_kb = audio_file.stat().st_size // 1024
                print(f"[AudioTTS] EN Audio generated via Nexus/{model}: {audio_file.name} ({size_kb} KB)")
                return f"/audio/posts/{slug}-en.mp3"

    print(f"[AudioTTS] Could not generate audio for '{slug}' ({lang}).")
    return None
