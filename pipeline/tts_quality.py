"""
TTS quality loop for Tigel (/api/speak) — on by default, disable with TTS_QUALITY_LOOP=false.

Replaces "tell Claude which word is wrong" with a closed loop that only uses
services we already run on Nexus (Qwen chat + Whisper STT):

  1. rewrite_phonetic(): Qwen sees the whole sentence (not one word) and respells
     only the words a Persian TTS front-end is likely to misread. Cached by hash.
  2. synthesize_chunk(): synthesize -> Whisper transcribes the audio -> compare with
     what we asked for. Bad chunk => retry with a Qwen respelling that is told which
     words were misheard, then with a plain re-roll. Best attempt wins.
  3. Self-learning lexicon: when a retry fixes a chunk (verified by Whisper), the
     word-level change is persisted in tts_lexicon.json and applied automatically
     on every later run.

Everything fails open: if Qwen or Whisper is unreachable the original text/audio
is used, so the loop can never make generation worse than the flagless path.
"""
import os
import re
import json
import uuid
import time
import hashlib
import tempfile
import difflib
import urllib.error
import urllib.request
from pathlib import Path
from typing import Callable, Dict, List, Optional, Tuple

from .config import (
    NEXUSLLM_API_KEY,
    NEXUSLLM_BASE_URL,
    NEXUSLLM_MODEL,
    PIPELINE_DATA_DIR,
)

_HARAKAT_RE = re.compile(r"[ً-ٰٟ]")
_LATIN_RE = re.compile(r"[A-Za-z]")
_PUNCT_RE = re.compile(r"[^\w\s]", re.UNICODE)

REWRITE_CACHE_FILE = "tts_rewrite_cache.json"
LEXICON_FILE = "tts_lexicon.json"
LOG_FILE = "tts_quality_log.jsonl"
CANDIDATES_FILE = "tts_rule_candidates.json"


# --------------------------------------------------------------------------- #
# Settings (read at call time so the flag can be flipped without a reimport)
# --------------------------------------------------------------------------- #

def is_enabled() -> bool:
    """On by default for Shirpala; set TTS_QUALITY_LOOP=false to fall back to plain Tigel calls."""
    return os.getenv("TTS_QUALITY_LOOP", "true").strip().lower() in ("1", "true", "yes")


def _cer_threshold() -> float:
    try:
        return float(os.getenv("TTS_QUALITY_CER_THRESHOLD", "0.25"))
    except ValueError:
        return 0.25


def _min_similarity() -> float:
    """A heard word counts as misread when its similarity to the asked word is below this."""
    try:
        return min(1.0, max(0.0, float(os.getenv("TTS_QUALITY_MIN_SIMILARITY", "0.75"))))
    except ValueError:
        return 0.75


def _rewrite_first() -> bool:
    """Qwen respelling on the first attempt. Off by default: on real posts it barely changed
    anything and could undo deliberate fixes; the retry (told which words were misheard) still uses it."""
    return os.getenv("TTS_QUALITY_REWRITE_FIRST", "false").strip().lower() in ("1", "true", "yes")


def _max_bad_words() -> int:
    """Chunk passes when it has at most this many clearly misread words."""
    try:
        return max(0, int(os.getenv("TTS_QUALITY_MAX_BAD_WORDS", "0")))
    except ValueError:
        return 0


def _max_retries() -> int:
    try:
        return max(0, int(os.getenv("TTS_QUALITY_MAX_RETRIES", "2")))
    except ValueError:
        return 2


def _whisper_model() -> str:
    return os.getenv("WHISPER_MODEL", "tigel-whisper-fa-v1")


def _whisper_fallback() -> str:
    return os.getenv("WHISPER_FALLBACK_MODEL", "whisper-large-v3")


def _data_dir() -> Path:
    return Path(os.getenv("PIPELINE_DATA_DIR", str(PIPELINE_DATA_DIR)))


# --------------------------------------------------------------------------- #
# Small JSON stores
# --------------------------------------------------------------------------- #

def _load_json(name: str) -> Dict[str, str]:
    try:
        with open(_data_dir() / name, "r", encoding="utf-8") as f:
            data = json.load(f)
            return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _save_json(name: str, data: Dict[str, str]) -> None:
    try:
        d = _data_dir()
        d.mkdir(parents=True, exist_ok=True)
        with open(d / name, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2, sort_keys=True)
    except Exception as e:
        print(f"[TTSQuality] could not save {name}: {e}")


def _log_event(event: dict) -> None:
    try:
        d = _data_dir()
        d.mkdir(parents=True, exist_ok=True)
        with open(d / LOG_FILE, "a", encoding="utf-8") as f:
            f.write(json.dumps(event, ensure_ascii=False) + "\n")
    except Exception:
        pass


# --------------------------------------------------------------------------- #
# Text comparison
# --------------------------------------------------------------------------- #

_DIGIT_MAP = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")


def normalize_for_compare(text: str) -> str:
    """Strip everything Whisper and the TTS input legitimately differ on."""
    if not text:
        return ""
    t = text.translate(_DIGIT_MAP)
    t = _HARAKAT_RE.sub("", t)
    t = t.replace("ك", "ک").replace("ي", "ی").replace("ۀ", "ه").replace("ة", "ه")
    t = t.replace("‌", " ").replace("‏", " ").replace("ـ", "")
    t = t.replace("آ", "ا")
    t = _PUNCT_RE.sub(" ", t.lower())
    return re.sub(r"\s+", " ", t).strip()


def edit_distance(a: str, b: str) -> int:
    if a == b:
        return 0
    if not a:
        return len(b)
    if not b:
        return len(a)
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        for j, cb in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb)))
        prev = cur
    return prev[-1]


def char_error_rate(reference: str, hypothesis: str) -> float:
    ref = normalize_for_compare(reference)
    hyp = normalize_for_compare(hypothesis)
    if not ref:
        return 0.0
    return edit_distance(ref, hyp) / max(len(ref), 1)


# Persian letters that are pronounced identically; Whisper picks among them by spelling
# habit, so a swap is a transcription artefact, not a TTS mistake.
_HOMOPHONE_FOLD = str.maketrans({
    "ث": "س", "ص": "س",
    "ذ": "ز", "ض": "ز", "ظ": "ز",
    "ح": "ه",
    "ط": "ت",
    "غ": "ق",
    "ع": "ا", "ئ": "ا", "أ": "ا", "إ": "ا", "ؤ": "و",
})
# Colloquial vs formal forms Whisper often substitutes for each other.
_FORMAL_COLLOQUIAL = {"هست": "است", "هستن": "هستند", "میشه": "میشود", "نمیشه": "نمیشود"}


def fold_homophones(word: str) -> str:
    w = word.translate(_HOMOPHONE_FOLD)
    return _FORMAL_COLLOQUIAL.get(w, w)


def _word_similarity(a: str, b: str) -> float:
    return difflib.SequenceMatcher(
        a=fold_homophones(a.replace(" ", "")), b=fold_homophones(b.replace(" ", "")), autojunk=False
    ).ratio()


def suspect_word_pairs(reference: str, hypothesis: str, min_similarity: float = 0.6) -> List[Tuple[str, str]]:
    """
    (asked, heard) pairs where Whisper clearly disagreed with the text.

    Chunk-level CER dilutes a single misread word in a long chunk, so the pass/fail
    decision is word-level: a replaced span only counts when it is dissimilar
    (< min_similarity; spaces ignored so «پر ترافیک» == «پرترافیک», and homophone
    letters folded so «توزیع» == «توضیح»), and a vanished word only counts when it
    has >= 3 letters. Returned words keep their original letters (not folded).
    """
    ref_w = normalize_for_compare(reference).split()
    hyp_w = normalize_for_compare(hypothesis).split()
    ref_f = [fold_homophones(w) for w in ref_w]
    hyp_f = [fold_homophones(w) for w in hyp_w]
    pairs: List[Tuple[str, str]] = []
    sm = difflib.SequenceMatcher(a=ref_f, b=hyp_f, autojunk=False)
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if i2 <= i1 or tag not in ("replace", "delete"):
            continue
        asked, heard = " ".join(ref_w[i1:i2]), " ".join(hyp_w[j1:j2])
        if tag == "delete":
            if len(asked.replace(" ", "")) >= 3:
                pairs.append((asked, heard))
        elif _LATIN_RE.search(heard):
            # Whisper wrote an acronym/English term in Latin («ای پی وی اس» -> «ipvas»):
            # not comparable with our Persian spelling, so it is unverifiable, not wrong.
            continue
        elif _word_similarity(asked, heard) < min_similarity:
            pairs.append((asked, heard))
    return pairs


# --------------------------------------------------------------------------- #
# Lexicon (self-learning, verified by Whisper)
# --------------------------------------------------------------------------- #

def apply_lexicon(text: str, lexicon: Optional[Dict[str, str]] = None) -> str:
    lex = _load_json(LEXICON_FILE) if lexicon is None else lexicon
    if not lex or not text:
        return text
    keys = sorted(lex.keys(), key=len, reverse=True)
    pattern = re.compile(
        r"(?<![؀-ۿ\w])(" + "|".join(re.escape(k) for k in keys) + r")(?![؀-ۿ\w])"
    )
    return pattern.sub(lambda m: lex[m.group(1)], text)


def learn_from_fix(failed_text: str, fixed_text: str, suspects: List[Tuple[str, str]]) -> int:
    """Persist word-level changes that turned a failing attempt into a passing one."""
    suspect_asked = {a for a, _ in suspects}
    a_words = failed_text.split()
    b_words = fixed_text.split()
    sm = difflib.SequenceMatcher(a=a_words, b=b_words, autojunk=False)
    lex = _load_json(LEXICON_FILE)
    added = 0
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag != "replace" or (i2 - i1) != (j2 - j1) or (i2 - i1) > 3:
            continue
        old = " ".join(a_words[i1:i2]).strip("،.!?؟:؛")
        new = " ".join(b_words[j1:j2]).strip("،.!?؟:؛")
        if not old or not new or old == new or len(old) < 3:
            continue
        # Only learn words Whisper actually flagged (guards against LLM drift).
        if normalize_for_compare(old) not in suspect_asked and not any(
            normalize_for_compare(old) in s.split() for s in suspect_asked
        ):
            continue
        if lex.get(old) != new:
            lex[old] = new
            added += 1
    if added:
        _save_json(LEXICON_FILE, lex)
        print(f"[TTSQuality] learned {added} verified respelling(s) -> {LEXICON_FILE}")
    return added


# --------------------------------------------------------------------------- #
# Critical words: fragile words that must be heard in an accepted form
# --------------------------------------------------------------------------- #
# Letter-level similarity cannot see «کالبوتش کافی» for «کالبد شکافی» (one letter off, but the
# word boundary moved and the sound is wrong). For words we know are shaky, say once what
# Whisper may write when the audio is right; a chunk that sends the word but does not
# produce an accepted form counts as a misread and is regenerated. No ear needed per run.
# key: how the word appears in the (compare-normalized) text sent to TTS.
# value: regex that the compare-normalized Whisper output must match.
CRITICAL_WORDS: Dict[str, str] = {
    "کالبد شکافی": r"کال ?بو?[دت] ?ش[کگ]ا?فی",
    "ایپیسود": r"ای ?پی ?سود",
}
CRITICAL_FILE = "tts_critical_words.json"   # optional extra entries in PIPELINE_DATA_DIR


def critical_words() -> Dict[str, str]:
    merged = dict(CRITICAL_WORDS)
    merged.update({k: v for k, v in _load_json(CRITICAL_FILE).items() if isinstance(v, str)})
    return merged


def accepted_critical_tokens(sent_text: str, heard: str) -> set:
    """Tokens of critical words that were sent AND heard in an accepted form.

    Their expected sound differs from the asked letters («کالبد» is heard as «کالبوت» because
    the engine renders damma as a long u), so word-level suspect pairs on them are exempt.
    """
    sent_n = normalize_for_compare(sent_text)
    heard_n = normalize_for_compare(heard)
    tokens: set = set()
    for key, accepted in critical_words().items():
        key_n = normalize_for_compare(key)
        if key_n in sent_n and re.search(accepted, heard_n):
            tokens.update(key_n.split())
    return tokens


def critical_failures(sent_text: str, heard: str) -> List[Tuple[str, str]]:
    """Critical words present in what we sent but not heard in an accepted form."""
    sent_n = normalize_for_compare(sent_text)
    heard_n = normalize_for_compare(heard)
    out: List[Tuple[str, str]] = []
    for key, accepted in critical_words().items():
        key_n = normalize_for_compare(key)
        if key_n in sent_n and not re.search(accepted, heard_n):
            m = re.search(re.escape(key_n.split()[0][:3]) + r"\S*(?: \S+)?", heard_n)
            out.append((key_n, m.group(0) if m else ""))
    return out


# --------------------------------------------------------------------------- #
# Qwen: sentence-level phonetic rewrite
# --------------------------------------------------------------------------- #

_REWRITE_SYSTEM = (
    "تو یک ویراستار آوایی برای سیستم تبدیل متن به گفتار فارسی هستی. "
    "متن فارسی که می‌گیری باید طوری بازنویسی شود که موتور TTS آن را درست بخواند.\n"
    "قوانین:\n"
    "۱. فقط کلماتی را تغییر بده که احتمال دارد اشتباه خوانده شوند (کلمه‌های فنی و بیگانه، "
    "کلمه‌هایی که تلفظشان به بافت بستگی دارد، ترکیب‌های اضافه). بقیهٔ متن را دقیقاً نگه دار.\n"
    "۲. معنی، ترتیب و تعداد کلمه‌ها را عوض نکن؛ چیزی اضافه یا حذف نکن.\n"
    "۳. فقط از حروف فارسی استفاده کن؛ هیچ حرف لاتین و هیچ اعراب (حرکت) ننویس.\n"
    "۴. کلمهٔ مشکل‌دار را با املایی بنویس که خوانده‌شدنش همان تلفظ درست باشد "
    "(مثلاً واکه‌های بلند را با حروف مشخص کن).\n"
    "۵. فقط متن بازنویسی‌شده را برگردان، بدون توضیح و بدون علامت نقل‌قول."
)


def _chat(messages: List[dict], max_tokens: int = 1200, timeout: int = 40) -> Optional[str]:
    if not NEXUSLLM_API_KEY:
        return None
    payload = {
        "model": NEXUSLLM_MODEL,
        "messages": messages,
        "max_tokens": max_tokens,
        "temperature": 0.1,
        "chat_template_kwargs": {"enable_thinking": False},
    }
    req = urllib.request.Request(
        f"{NEXUSLLM_BASE_URL}/chat/completions",
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Authorization": f"Bearer {NEXUSLLM_API_KEY}",
            "Content-Type": "application/json",
        },
    )
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        return (data["choices"][0]["message"].get("content") or "").strip()
    except Exception as e:
        print(f"[TTSQuality] Qwen call failed: {e}")
        return None


def _clean_llm_output(text: str) -> str:
    text = re.sub(r"^```(?:\w+)?\s*|\s*```$", "", text.strip())
    text = text.strip().strip("«»\"'")
    return _HARAKAT_RE.sub("", text).strip()


def _protected_spans(chunk: str) -> List[str]:
    """Exact substrings of `chunk` that earlier, deliberate fixes produced (critical words)."""
    spans: List[str] = []
    for key in critical_words():
        words = [re.escape(w) for w in normalize_for_compare(key).split()]
        if not words:
            continue
        spans += [m.group(0) for m in re.finditer(r"[\u200c ]?".join(words), chunk)]
    return spans


def _valid_rewrite(original: str, rewritten: str) -> bool:
    if not rewritten or _LATIN_RE.search(rewritten):
        return False
    # The LLM must not undo deliberate respellings (it restored «اپیزود» and dropped the ZWNJ in
    # «کالبد‌شکافی»): keep every protected span byte-for-byte, otherwise discard the rewrite.
    if any(span not in rewritten for span in _protected_spans(original)):
        return False
    o_n, r_n = len(original.split()), len(rewritten.split())
    if o_n == 0 or not (0.85 * o_n <= r_n <= 1.15 * o_n + 1):
        return False
    if not (0.7 <= len(rewritten) / max(len(original), 1) <= 1.4):
        return False
    return True


def rewrite_phonetic(
    chunk: str,
    misheard: Optional[List[Tuple[str, str]]] = None,
    chat: Optional[Callable[..., Optional[str]]] = None,
) -> str:
    """Sentence-aware respelling via Qwen. Always returns usable text (fails open)."""
    chat = chat or _chat
    cache = _load_json(REWRITE_CACHE_FILE)
    key_src = chunk + ("||" + json.dumps(misheard, ensure_ascii=False) if misheard else "")
    key = hashlib.sha1(key_src.encode("utf-8")).hexdigest()
    if key in cache:
        return apply_lexicon(cache[key])

    user = chunk
    if misheard:
        hints = "؛ ".join(f"«{a}» شنیده شد «{b or '(حذف شد)'}»" for a, b in misheard[:8])
        user = (
            f"{chunk}\n\n"
            f"توجه: در تلاش قبلی این کلمه‌ها اشتباه خوانده شدند: {hints}. "
            "این بار فقط املای همین کلمه‌ها را آوایی‌تر و روشن‌تر بنویس."
        )
    out = chat([
        {"role": "system", "content": _REWRITE_SYSTEM},
        {"role": "user", "content": user},
    ])
    result = _clean_llm_output(out) if out else ""
    if not _valid_rewrite(chunk, result):
        result = chunk
    else:
        cache[key] = result
        _save_json(REWRITE_CACHE_FILE, cache)
    return apply_lexicon(result)


# --------------------------------------------------------------------------- #
# Whisper
# --------------------------------------------------------------------------- #

def _transcribe_with(audio: bytes, model: str) -> str:
    suffix = ".wav" if audio[:4] == b"RIFF" else ".mp3"
    boundary = f"----tq{uuid.uuid4().hex}"
    body = bytearray()

    def field(name: str, value: str) -> None:
        body.extend(f"--{boundary}\r\n".encode())
        body.extend(f'Content-Disposition: form-data; name="{name}"\r\n\r\n{value}\r\n'.encode())

    field("model", model)
    field("language", "fa")
    field("vad_filter", "true")
    body.extend(f"--{boundary}\r\n".encode())
    body.extend(
        f'Content-Disposition: form-data; name="file"; filename="chunk{suffix}"\r\n'
        f"Content-Type: {'audio/wav' if suffix == '.wav' else 'audio/mpeg'}\r\n\r\n".encode()
    )
    body.extend(audio)
    body.extend(f"\r\n--{boundary}--\r\n".encode())
    req = urllib.request.Request(
        f"{NEXUSLLM_BASE_URL}/audio/transcriptions",
        data=bytes(body),
        headers={
            "Authorization": f"Bearer {NEXUSLLM_API_KEY}",
            "Content-Type": f"multipart/form-data; boundary={boundary}",
        },
    )
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    with opener.open(req, timeout=90) as resp:
        return json.loads(resp.read().decode("utf-8")).get("text", "")


def transcribe_audio_bytes(audio: bytes) -> Optional[str]:
    """Whisper on Nexus (tigel-whisper-fa-v1, falling back to whisper-large-v3 when the gateway
    refuses it). Returns None when STT is unavailable (loop then fails open)."""
    if not NEXUSLLM_API_KEY or not audio:
        return None
    model, fallback = _whisper_model(), _whisper_fallback()
    try:
        return _transcribe_with(audio, model)
    except urllib.error.HTTPError as e:
        if e.code in (400, 403, 404) and fallback and fallback != model:
            print(f"[TTSQuality] STT model {model} refused (HTTP {e.code}); using {fallback}")
            try:
                return _transcribe_with(audio, fallback)
            except Exception as e2:
                print(f"[TTSQuality] Whisper call failed: {e2}")
                return None
        print(f"[TTSQuality] Whisper call failed: {e}")
        return None
    except Exception as e:
        print(f"[TTSQuality] Whisper call failed: {e}")
        return None


# --------------------------------------------------------------------------- #
# Rule candidates for Tigel's tts_context_rules.json (human-in-the-loop)
# --------------------------------------------------------------------------- #
# Retrying cannot fix a word the TTS model itself mispronounces. Such words fail the
# same way again and again, so we count them and let a person confirm by ear which
# short vowel mark to put in Tigel's rules. Nothing here edits Tigel's files.

def record_candidates(
    run_suspects: Dict[str, Dict[str, str]],
    sentence: str,
) -> None:
    """run_suspects: {asked_word: {"heard": heard_text}} collected over one chunk's attempts."""
    single = {w: v for w, v in run_suspects.items() if " " not in w and len(w) >= 3 and not _LATIN_RE.search(w)}
    if not single:
        return
    try:
        path = _data_dir() / CANDIDATES_FILE
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            if not isinstance(data, dict):
                data = {}
        except Exception:
            data = {}
        for word, info in single.items():
            e = data.setdefault(word, {"count": 0, "heard": {}, "examples": [], "last_seen": 0})
            e["count"] += 1
            heard = info.get("heard", "") or "(missing)"
            e["heard"][heard] = e["heard"].get(heard, 0) + 1
            snippet = sentence[:140]
            if snippet not in e["examples"] and len(e["examples"]) < 3:
                e["examples"].append(snippet)
            e["last_seen"] = int(time.time())
        _data_dir().mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data, ensure_ascii=False, indent=2, sort_keys=True), encoding="utf-8")
    except Exception as e:
        print(f"[TTSQuality] could not save rule candidates: {e}")


def _tigel_rules_file() -> Optional[Path]:
    env = os.getenv("TIGEL_RULES_FILE", "").strip()
    cands = [Path(env)] if env else [Path(__file__).resolve().parents[2] / "tigel" / "data" / "tts_context_rules.json"]
    return next((c for c in cands if c.exists()), None)


def _covered_by_existing_rule(word: str, rules: List[dict]) -> bool:
    for r in rules:
        try:
            if re.search(r["pattern"], word):
                return True
        except Exception:
            continue
    return False


def candidates_report(min_count: int = 2) -> List[dict]:
    """Words that failed in >= min_count separate chunk runs, most frequent first."""
    data = _load_json(CANDIDATES_FILE)
    rules: List[dict] = []
    rf = _tigel_rules_file()
    if rf:
        try:
            rules = json.loads(rf.read_text(encoding="utf-8")).get("rules", [])
        except Exception:
            rules = []
    out = []
    for word, e in data.items():
        if not isinstance(e, dict) or e.get("count", 0) < min_count:
            continue
        heard = sorted(e.get("heard", {}).items(), key=lambda kv: -kv[1])
        out.append({
            "word": word,
            "count": e["count"],
            "usually_heard_as": heard[0][0] if heard else "",
            "examples": e.get("examples", []),
            "already_covered_by_tigel_rule": _covered_by_existing_rule(word, rules),
            # Fill "replace" by ear (one short vowel mark), then paste into tts_context_rules.json.
            "rule_skeleton": {
                "id": f"auto-{word}",
                "pattern": f"(?<![\\u0600-\\u06FF]){word}(?![\\u0600-\\u06FF])",
                "replace": "",
                "examples": [{"in": word, "out": ""}],
                "keep": [],
            },
        })
    out.sort(key=lambda r: -r["count"])
    return out


# --------------------------------------------------------------------------- #
# The loop
# --------------------------------------------------------------------------- #

STATS: Dict[str, int] = {"chunks": 0, "passed_first": 0, "fixed_by_retry": 0, "gave_up": 0, "unchecked": 0}


def reset_stats() -> None:
    for k in STATS:
        STATS[k] = 0


def stats_summary() -> str:
    return (
        f"chunks={STATS['chunks']} ok_first_try={STATS['passed_first']} "
        f"fixed_by_retry={STATS['fixed_by_retry']} gave_up={STATS['gave_up']} "
        f"unchecked(stt_down)={STATS['unchecked']}"
    )


def synthesize_chunk(
    chunk: str,
    call_tts: Callable[[str], Optional[bytes]],
    transcribe: Optional[Callable[[bytes], Optional[str]]] = None,
    chat: Optional[Callable[..., Optional[str]]] = None,
) -> Optional[bytes]:
    """
    call_tts(text) -> audio bytes | None   (a closure over voice etc.)
    Returns the best audio found, or None only if TTS itself never produced audio.
    """
    transcribe = transcribe or transcribe_audio_bytes
    threshold = _cer_threshold()
    max_bad = _max_bad_words()
    retries = _max_retries()
    STATS["chunks"] += 1

    texts: List[str] = [rewrite_phonetic(chunk, chat=chat) if _rewrite_first() else apply_lexicon(chunk)]
    best: Optional[Tuple[Tuple[int, float], bytes, str]] = None
    first_failed_text: Optional[str] = None
    suspects: List[Tuple[str, str]] = []
    run_suspects: Dict[str, Dict[str, str]] = {}

    for attempt in range(retries + 1):
        if attempt >= len(texts):
            if attempt == 1:
                texts.append(rewrite_phonetic(chunk, misheard=suspects or None, chat=chat))
            else:
                texts.append(texts[0])  # plain re-roll: TTS sampling is stochastic
        text = texts[attempt]

        audio = call_tts(text)
        if not audio:
            continue
        heard = transcribe(audio)
        if heard is None:
            STATS["unchecked"] += 1
            record_candidates(run_suspects, chunk)
            return audio  # STT down: fail open
        cer = char_error_rate(text, heard)
        bad = suspect_word_pairs(text, heard, min_similarity=_min_similarity())
        exempt = accepted_critical_tokens(text, heard)
        bad = [pair for pair in bad if not all(w in exempt for w in pair[0].split())]
        bad += [p for p in critical_failures(text, heard) if p not in bad]
        score = (len(bad), cer)

        if best is None or score < best[0]:
            best = (score, audio, text)
        if len(bad) <= max_bad and cer <= threshold:
            if attempt == 0:
                STATS["passed_first"] += 1
            else:
                STATS["fixed_by_retry"] += 1
                if first_failed_text:
                    learn_from_fix(first_failed_text, text, suspects)
            record_candidates(run_suspects, chunk)
            return audio

        if first_failed_text is None:
            first_failed_text = text
        suspects = bad
        for asked, heard_w in bad:
            run_suspects.setdefault(asked, {"heard": heard_w})
        _log_event({
            "ts": int(time.time()), "attempt": attempt, "cer": round(cer, 3), "bad_words": len(bad),
            "text": text, "heard": heard, "suspects": suspects,
        })
        print(f"[TTSQuality] attempt {attempt + 1}/{retries + 1} bad_words={len(bad)} CER={cer:.2f}; "
              f"suspects={suspects[:4]}")

    STATS["gave_up"] += 1
    record_candidates(run_suspects, chunk)
    if best is not None:
        print(f"[TTSQuality] keeping best attempt (bad_words={best[0][0]}, CER={best[0][1]:.2f}): {chunk[:60]}…")
        return best[1]
    return None


if __name__ == "__main__":
    import sys

    if len(sys.argv) >= 2 and sys.argv[1] == "report":
        n = int(sys.argv[2]) if len(sys.argv) > 2 else 2
        rows = candidates_report(min_count=n)
        if not rows:
            print(f"No word failed in {n}+ chunk runs yet ({_data_dir() / CANDIDATES_FILE}).")
        for r in rows:
            tag = "  [already covered by a Tigel rule]" if r["already_covered_by_tigel_rule"] else ""
            print(f"{r['count']:>3}x  {r['word']}  ->  heard as: {r['usually_heard_as']}{tag}")
            for ex in r["examples"][:1]:
                print(f"       «{ex}»")
        if rows and "--json" in sys.argv:
            print(json.dumps([r["rule_skeleton"] for r in rows if not r["already_covered_by_tigel_rule"]],
                             ensure_ascii=False, indent=2))
    else:
        print("usage: python -m pipeline.tts_quality report [min_count] [--json]")
