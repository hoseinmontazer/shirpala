import os
from pathlib import Path

# Base Paths
BASE_DIR = Path(__file__).resolve().parent.parent
PIPELINE_DIR = BASE_DIR / "pipeline"

# Load .env file if available
try:
    from dotenv import load_dotenv
    load_dotenv(BASE_DIR / ".env")
except ImportError:
    pass

# LLM Provider Configuration
# Supported: "nexusllm", "gemini", "mock"
DEFAULT_NEXUS_KEY = "nxs_24d0db882c2ae12c0cecb761f9f2c91e71816c12db887a1e816d2b131c9c7077"
NEXUSLLM_API_KEY = os.getenv("NEXUSLLM_API_KEY", DEFAULT_NEXUS_KEY).strip()
NEXUSLLM_BASE_URL = os.getenv("NEXUSLLM_BASE_URL", "https://api-nexusllm.dariasystem.com/v1").rstrip("/")
NEXUSLLM_MODEL = os.getenv("NEXUSLLM_MODEL", "qwen")

GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "").strip()
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-3.8-flash")

# Determine active provider
if os.getenv("LLM_PROVIDER"):
    LLM_PROVIDER = os.getenv("LLM_PROVIDER").lower()
elif NEXUSLLM_API_KEY:
    LLM_PROVIDER = "nexusllm"
elif GEMINI_API_KEY:
    LLM_PROVIDER = "gemini"
else:
    LLM_PROVIDER = "mock"

# Audio & TTS Configuration
# Primary path on production: Tigel (/api/speak) with random voice rotation,
# falling back to NexusLLM (/v1/audio/speech) and Edge Neural.
TTS_ENABLED = os.getenv("TTS_ENABLED", "true").lower() in ("true", "1", "yes")
TTS_PROVIDER = os.getenv("TTS_PROVIDER", "tigel").lower()  # "tigel" | "nexus" | "edge"
TIGEL_TTS_URL = os.getenv("TIGEL_TTS_URL", "https://api.tigen.ir").rstrip("/")
TIGEL_TTS_API_KEY = os.getenv("TIGEL_TTS_API_KEY", "").strip()
_raw_tigel_voices = os.getenv("TIGEL_TTS_VOICES", "arman,mehdi,sahar,razieh")
TIGEL_TTS_VOICES = [v.strip() for v in _raw_tigel_voices.split(",") if v.strip()] or ["arman", "mehdi", "sahar", "razieh"]
# Nexus speech chain: Tigel's own model first, then piper as the reliable FA safety net.
TTS_MODEL = os.getenv("TTS_MODEL", "tigel-tts-fa-v1")
TTS_FALLBACK_MODEL = os.getenv("TTS_FALLBACK_MODEL", "piper")
TTS_VOICE = os.getenv("TTS_VOICE", "default")  # "default" -> sahar on tigel-tts; piper uses fa_IR-amir-medium
TTS_VOICE_PIPER = os.getenv("TTS_VOICE_PIPER", "fa_IR-amir-medium")
TTS_VOICE_EN = os.getenv("TTS_VOICE_EN", "en-US-AndrewMultilingualNeural")
TTS_VOICE_EN_PIPER = os.getenv("TTS_VOICE_EN_PIPER", "en_US-lessac-medium")
AUDIO_OUTPUT_DIR = Path(os.getenv("AUDIO_OUTPUT_DIR", str(BASE_DIR / "blog" / "static" / "audio" / "posts")))

# Whisper STT Configuration
WHISPER_MODEL = os.getenv("WHISPER_MODEL", "tigel-whisper-fa-v1")
# Used automatically when the gateway refuses WHISPER_MODEL (e.g. not in its allow-list yet).
WHISPER_FALLBACK_MODEL = os.getenv("WHISPER_FALLBACK_MODEL", "whisper-large-v3")

# Pipeline Configuration
SOURCES_FILE = Path(os.getenv("SOURCES_FILE", str(PIPELINE_DIR / "sources.yaml")))
# Local default: ./pipeline_data ; Docker should set PIPELINE_DATA_DIR=/app/data
PIPELINE_DATA_DIR = Path(os.getenv("PIPELINE_DATA_DIR", str(BASE_DIR / "pipeline_data")))
DB_PATH = Path(os.getenv("DB_PATH", str(BASE_DIR / "pipeline.db")))
POSTS_FA_DIR = Path(os.getenv("POSTS_FA_DIR", str(BASE_DIR / "blog" / "content" / "fa" / "posts")))
POSTS_EN_DIR = Path(os.getenv("POSTS_EN_DIR", str(BASE_DIR / "blog" / "content" / "en" / "posts")))
POSTS_OUTPUT_DIR = POSTS_FA_DIR
DAILY_MAX_POSTS = int(os.getenv("DAILY_MAX_POSTS", "3"))
ORIGINAL_POSTS_PER_RUN = int(os.getenv("ORIGINAL_POSTS_PER_RUN", "1"))
AUDIT_MIN_SCORE = int(os.getenv("AUDIT_MIN_SCORE", "75"))
SCHEDULE_TIME = os.getenv("SCHEDULE_TIME", "07:00")  # HH:MM UTC (legacy single-slot)
SCHEDULE_TIMES = [s.strip() for s in os.getenv("SCHEDULE_TIMES", "").split(",") if s.strip()]  # HH:MM UTC list; empty = legacy. Original post in first slot, quiz in last.
RUN_ON_STARTUP = os.getenv("RUN_ON_STARTUP", "true").lower() in ("true", "1", "yes")  # one-post warm-up run when container starts
SLOT_CATCHUP_MAX_HOURS = int(os.getenv("SLOT_CATCHUP_MAX_HOURS", "4"))  # missed slots older than this are dropped, not replayed

# Hugo Configuration
HUGO_SITE_DIR = BASE_DIR / "blog"
HUGO_REBUILD_ON_PUBLISH = os.getenv("HUGO_REBUILD_ON_PUBLISH", "true").lower() in ("true", "1", "yes")

# Quality & Audit Rules
MIN_BODY_WORD_COUNT = int(os.getenv("MIN_BODY_WORD_COUNT", "250"))
AUTO_PUBLISH_APPROVED = os.getenv("AUTO_PUBLISH_APPROVED", "true").lower() in ("true", "1", "yes")

# Telegram & Outbound Proxy Configuration
TELEGRAM_ENABLED = os.getenv("TELEGRAM_ENABLED", "false").lower() in ("true", "1", "yes")
TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
TELEGRAM_CHANNEL_ID = os.getenv("TELEGRAM_CHANNEL_ID", "").strip()
TELEGRAM_SEND_AUDIO = os.getenv("TELEGRAM_SEND_AUDIO", "true").lower() in ("true", "1", "yes")
TELEGRAM_SEND_QUIZ = os.getenv("TELEGRAM_SEND_QUIZ", "true").lower() in ("true", "1", "yes")
TELEGRAM_PROXY = os.getenv("TELEGRAM_PROXY", "").strip()
OUTBOUND_PROXY = (
    os.getenv("OUTBOUND_PROXY", "").strip()
    or os.getenv("HTTPS_PROXY", "").strip()
    or os.getenv("HTTP_PROXY", "").strip()
    or os.getenv("ALL_PROXY", "").strip()
    or TELEGRAM_PROXY
)
SITE_BASE_URL = os.getenv("SITE_BASE_URL", "https://blog.knowly.ir").rstrip("/")


def get_outbound_proxies():
    """Return requests-compatible proxies dict when OUTBOUND_PROXY is configured."""
    if OUTBOUND_PROXY:
        return {"http": OUTBOUND_PROXY, "https": OUTBOUND_PROXY}
    return None
