import os
import re
import json
from pathlib import Path
from typing import Dict, List, Optional
from .config import PIPELINE_DATA_DIR, NEXUSLLM_API_KEY, NEXUSLLM_BASE_URL, NEXUSLLM_MODEL

# Persistent auto-learning cache (honors PIPELINE_DATA_DIR for Docker /app/data)
CACHE_DIR = PIPELINE_DATA_DIR
CACHE_FILE = CACHE_DIR / "phonetic_cache.json"

# Phonetic Persian sounds for English alphabet letters
LETTER_SOUNDS: Dict[str, str] = {
    "A": "ای", "B": "بی", "C": "سی", "D": "دی", "E": "ای", "F": "اف",
    "G": "جی", "H": "اچ", "I": "آی", "J": "جی", "K": "کی", "L": "ال",
    "M": "ام", "N": "ان", "O": "او", "P": "پی", "Q": "کیو", "R": "آر",
    "S": "اس", "T": "تی", "U": "یو", "V": "وی", "W": "دبلیو", "X": "ایکس",
    "Y": "وای", "Z": "زد"
}

# Core Seed Technical Dictionary: English -> Persian Phonetic
BASE_TECHNICAL_DICTIONARY: Dict[str, str] = {
    # Organizations & Communities
    "Kubernetes": "کوبرنتیز",
    "k8s": "کوبرنتیز",
    "CNCF": "سی‌ان‌سی‌اف",
    "Cloud Native": "کلود نیتیو",
    "Cloudflare": "کلودفلر",
    "Grafana Labs": "گرافانا لبز",
    "Grafana": "گرافانا",
    "Prometheus": "پرومتئوس",
    "OpenTelemetry": "اوپن‌تله‌متری",
    "Linux Foundation": "بنیاد لینوکس",

    # Brand — vocalized «نُولی» so Piper says no-li (not na-va-li / navali)
    "Knowly": "نُولی",
    "knowly": "نُولی",

    # Core Roles & Practices
    # Vocalized form: plain «دوآپس/دواپس» is often misread by TTS engines.
    "DevOps": "دِواپس",
    "SREs": "مهندسان اس‌آر‌ای",
    "SRE": "اس‌آر‌ای",
    "Site Reliability Engineering": "مهندسی قابلیت اطمینان سایت",
    "CI/CD": "سی‌آی‌سی‌دی",
    "GitOps": "گیت‌اپس",
    "FinOps": "فین‌اپس",
    "SysAdmin": "سیس‌ادمین",
    "Bare-metal": "بِیرمِتل",
    "Bare Metal": "بِیرمِتل",
    "bare-metal": "بِیرمِتل",

    # Architecture & Patterns
    "Microservices": "میکروسرویس‌ها",
    "Microservice": "میکروسرویس",
    "Monolith": "مونولیت",
    "Distributed Systems": "سیستم‌های توزیع‌شده",
    "High Availability": "دسترسی‌پذیری بالا",
    "HA": "اچ‌ای",
    "Failover": "فیل‌اور",
    "Zero-downtime": "زیرو داون‌تایم",
    "Rolling Update": "رولینگ آپدیت",
    "Canary": "کاناری",
    "Blue-Green": "بلو گرین",
    "Service Mesh": "سرویس مش",
    "Sidecar": "سایدکار",
    "Self-healing": "خودترمیمی",
    "Rootless": "روت‌لس",
    "Multi-tenant": "چندمستاجره",
    "Sandbox": "سندباکس",
    "Agentic": "ایجنتیک",
    "Agent": "ایجنت",
    "AI": "هوش مصنوعی",
    "LLM": "ال‌ال‌ام",
    "LLMs": "ال‌ال‌ام‌ها",
    "Machine Learning": "یادگیری ماشین",
    "ML": "ام‌ال",

    # Kubernetes Objects & Controllers
    "Deployments": "دیپلوی‌منت‌ها",
    "Deployment": "دیپلوی‌منت",
    "StatefulSets": "استیت‌فول‌ست‌ها",
    "StatefulSet": "استیت‌فول‌ست",
    "DaemonSets": "دیمن‌ست‌ها",
    "DaemonSet": "دیمن‌ست",
    "ReplicaSets": "رپلیکا‌ست‌ها",
    "ReplicaSet": "رپلیکا‌ست",
    "JobSets": "جاب‌ست‌ها",
    "JobSet": "جاب‌ست",
    "CronJobs": "کران‌جاب‌ها",
    "CronJob": "کران‌جاب",
    "Jobs": "جاب‌ها",
    "Job": "جاب",
    "Pods": "پادها",
    "Pod": "پاد",
    "Nodes": "نودها",
    "Node": "نود",
    "Clusters": "کلاسترها",
    "Cluster": "کلاستر",
    "Namespaces": "نیم‌اسپیس‌ها",
    "Namespace": "نیم‌اسپیس",
    "ConfigMaps": "کانفیگ‌مپ‌ها",
    "ConfigMap": "کانفیگ‌مپ",
    "Secrets": "سیکرت‌ها",
    "Secret": "سیکرت",
    "Ingress Controller": "اینگرس کنترلر",
    "Ingress": "اینگرس",
    "Egress": "ایگرس",
    "Services": "سرویس‌ها",
    "Service": "سرویس",
    "CRDs": "سی‌آردی‌ها",
    "CRD": "سی‌آردی",
    "Custom Resource Definition": "تعریف منبع سفارشی",
    "Kubelet": "کیوب‌لِت",
    "Kubeadm": "کیوب‌اَدمین",
    "Kubectl": "کیوب‌سی‌تی‌ال",
    "etcd": "ای‌تی‌سی‌دی",
    "CoreDNS": "کور دی‌ان‌اس",
    "SIG Apps": "سیگ اپس",
    "SIG Node": "سیگ نود",
    "SIG": "سیگ",
    "Node Lifecycle": "چرخه حیات نود",
    "Workload": "بار کاری",
    "Workloads": "بارهای کاری",

    # Linux & OS Internals
    "Linux": "لینوکس",
    "Kernel": "کرنل",
    "cgroup v2": "سی‌گروپ دو",
    "cgroup v1": "سی‌گروپ یک",
    "cgroups": "سی‌گروپ‌ها",
    "cgroup": "سی‌گروپ",
    "systemd": "سیستم‌دی",
    "eBPF": "ای‌بی‌پی‌اف",
    "BPF": "بی‌پی‌اف",
    "XDP": "ایکس‌دی‌پی",
    "VFS": "وی‌اف‌اس",
    "sysfs": "سیس‌اف‌اس",
    "procfs": "پراک‌اف‌اس",
    "User Namespaces": "یوزر نیم‌اسپیس‌ها",
    "User Namespace": "یوزر نیم‌اسپیس",
    "File Capabilities": "قابلیت‌های فایل",
    "Capabilities": "قابلیت‌ها",
    "Capability": "قابلیت",
    "OOM Killer": "او‌او‌ام کیلر",
    "OOM": "او‌او‌ام",
    "Out of Memory": "کمبود حافظه",
    "Memory QoS": "کیفیت خدمات حافظه",
    "QoS": "کیو‌او‌اس",
    "CPU": "سی‌پی‌یو",
    "RAM": "رم",
    "GPU": "جی‌پی‌یو",
    "TPU": "تی‌پی‌یو",
    "I/O": "آی‌او",
    "IOPS": "آی‌او‌پی‌اس",
    "SSD": "اس‌اس‌دی",
    "HDD": "هارد دیسک",
    "OS": "سیستم‌عامل",
    "xattrs": "اکستندد اتریبیوت‌ها",
    "Syscall": "سیستم کال",
    "Syscalls": "سیستم کال‌ها",

    # Networking & Protocols
    "IP Address Management": "مدیریت آدرس‌های آی‌پی",
    "IPAM": "آی‌پی‌ام",
    "IP Addresses": "آدرس‌های آی‌پی",
    "IP Address": "آدرس آی‌پی",
    "IP": "آی‌پی",
    "CIDR": "سایدر",
    "DNS": "دی‌ان‌اس",
    "TLS 1.3": "تی‌ال‌اس یک ممیز سه",
    "TLS": "تی‌ال‌اس",
    "SSL": "اس‌اس‌ال",
    "HTTP/2": "اچ‌تی‌تی‌پی دو",
    "HTTP/3": "اچ‌تی‌تی‌پی سه",
    "HTTPS": "اچ‌تی‌تی‌پی‌اس",
    "HTTP": "اچ‌تی‌تی‌پی",
    "TCP": "تی‌سی‌پی",
    "UDP": "یو‌دی‌پی",
    "BGP": "بی‌جی‌پی",
    "VPC": "وی‌پی‌سی",
    "NAT": "نت",
    "VPN": "وی‌پی‌ان",
    "WireGuard": "وایرگارد",
    "OpenSSL": "اوپن‌اس‌اس‌ال",
    "Cilium": "سیلیوم",
    "Calico": "کالیکو",
    "Envoy": "انوی",
    "Istio": "ایستیو",
    "Linkerd": "لینکردی",
    "Traefik": "ترافیک",
    "Nginx": "انجین‌ایکس",
    "HAProxy": "اچ‌ای‌پراکسی",

    # Observability & Monitoring
    "Observability": "مشاهده‌پذیری",
    "Telemetry": "تله‌متری",
    "Metrics": "متریک‌ها",
    "Metric": "متریک",
    "Logs": "لاگ‌ها",
    "Log": "لاگ",
    "Logging": "ثبت لاگ",
    "Tracing": "ردیابی",
    "Traces": "تریس‌ها",
    "Alerting": "هشداردهی",
    "Alerts": "هشدارها",
    "Loki": "لوکی",
    "Tempo": "تمپو",
    "Jaeger": "یگر",
    "Thanos": "تانوس",
    "Datadog": "دیتاداگ",

    # Databases & Storage
    "PostgreSQL": "پستگرس‌کیو‌ال",
    "Postgres": "پستگرس",
    "MySQL": "مای‌اس‌کیو‌ال",
    "SQLite": "اس‌کیولایت",
    "Redis": "ردیس",
    "Kafka": "کافکا",
    "RabbitMQ": "ربیت‌ام‌کیو",
    "NATS": "نتس",
    "Elasticsearch": "الاستیک‌سرچ",
    "OpenSearch": "اوپن‌سرچ",
    "SQL": "اس‌کیو‌ال",
    "NoSQL": "نو‌اس‌کیو‌ال",
    "DB": "دیتابیس",

    # Containers & Tools
    "Docker": "داکر",
    "Podman": "پادمن",
    "Containerd": "کانتینردی",
    "CRI-O": "سی‌آر‌آی‌او",
    "Helm": "هلم",
    "Kustomize": "کاستومایز",
    "ArgoCD": "آرگوسی‌دی",
    "Terraform": "ترافورم",
    "Ansible": "انسیبل",
    "GitHub": "گیت‌هاب",
    "GitLab": "گیت‌لب",
    "Git": "گیت",

    # Formats & Standards
    "YAML": "یمل",
    "JSON": "جیسون",
    "XML": "ایکس‌ام‌ال",
    "REST API": "رست ای‌پی‌آی",
    "REST": "رست",
    "gRPC": "جی‌آر‌پی‌سی",
    "API": "ای‌پی‌آی",
    "CLI": "سی‌ال‌آی",
    "UI": "یو‌آی",
    "UX": "یو‌ایکس",
    "CVE": "سی‌وی‌ای",
    "PR": "پی‌آر",
    "Pull Request": "پول ریکوئست",
    "Issue": "ایشو",

    # Media & Platforms — spoken via English TTS segment (see mark_english_loanwords)
    "podcast": "⟦EN:podcast⟧",
    "podcasts": "⟦EN:podcasts⟧",
    "blog": "بلاگ",
    "post": "پست",

    # Cloud Providers
    "AWS": "ای‌دبلیواس",
    "GCP": "جی‌سی‌پی",
    "Azure": "آژور",

    # Languages
    "Golang": "زبان گو",
    "Go": "گو",
    "Rust": "راست",
    "Python": "پایتون",
    "Bash": "بش",

    # Frequent English leftovers inside FA article bodies / parentheses
    # Prefer spoken Persian meaning when clear; else phonetic form for Piper.
    "cgroup": "سی‌گروپ",
    "Cgroup": "سی‌گروپ",
    "CGroup": "سی‌گروپ",
    "kubelet": "کیوب‌لِت",
    "kubectl": "کیوب‌سی‌تی‌ال",
    "kubeadm": "کیوب‌اَدمین",
    "Memory": "حافظه",
    "memory": "حافظه",
    "User": "کاربر",
    "File": "فایل",
    "Files": "فایل‌ها",
    "Capabilities": "قابلیت‌ها",
    "Capability": "قابلیت",
    "Lifecycle": "چرخه حیات",
    "Lifecycles": "چرخه‌های حیات",
    "Resilience": "تاب‌آوری",
    "Batch": "بَچ",
    "Request": "ریکئوست",
    "Requests": "ریکئوست‌ها",
    "Limit": "لیمیت",
    "Limits": "لیمیت‌ها",
    "Root": "روت",
    "Hard": "هارد",
    "Soft": "سافت",
    "Stateless": "بدون حالت",
    "Stateful": "با حالت",
    "Isolation": "ایزوله‌سازی",
    "Hierarchy": "سلسله‌مراتب",
    "Unified": "یکپارچه",
    "Maintenance": "نگهداری",
    "Production": "پروداکشن",
    "Warning": "هشدار",
    "Error": "خطا",
    "Guaranteed": "گَرَنتید",
    "Burstable": "بِرستِبِل",
    "BestEffort": "بِست اِفِرت",
    "Ordering": "ترتیب",
    "Serving": "سروینگ",
    "Working Group": "گروه کاری",
    "Workload Lifecycles": "چرخه حیات بار کاری",
    "Update Strategy": "استراتژی آپدیت",
    "Rollout": "رول‌آوت",
    "Evict": "اِویکت",
    "Eviction": "اخراج پاد",
    "Overcommitting": "اُورکِمیت",
    "Overcommit": "اُورکِمیت",
    "TieredReservation": "رزرو لایه‌ای",
    "singleProcessOOMKill": "سینگل پراسس او‌او‌ام کیل",
    "failCgroupV1": "فیل سی‌گروپ یک",
    "SystemVerification": "سیستم وریفیکیشن",
    "init": "اِینیت",
    "join": "جُوین",
    "upgrade": "آپگرید",
    "active_file": "اکتیو فایل",
    "memory.oom.group": "مموری او‌او‌ام گروپ",
    "memory.events": "مموری ایونتس",
    "ipam": "آی‌پی‌ام",
    "IPAM": "آی‌پی‌ام",
    "LXC": "ال‌ایکس‌سی",
    "VFS": "وی‌اف‌اس",
    "Wider System": "سیستم وسیع‌تر",
    "Parent": "والد",
    "Mode": "حالت",
}

# Runtime Dynamic Cache (Auto-Learning)
DYNAMIC_CACHE: Dict[str, str] = {}

def _load_persistent_cache():
    """Load previously learned transliterations from disk."""
    global DYNAMIC_CACHE
    if CACHE_FILE.exists():
        try:
            with open(CACHE_FILE, "r", encoding="utf-8") as f:
                DYNAMIC_CACHE = json.load(f)
        except Exception:
            DYNAMIC_CACHE = {}

def _save_persistent_cache():
    """Save newly learned transliterations to disk for future runs."""
    try:
        CACHE_DIR.mkdir(parents=True, exist_ok=True)
        with open(CACHE_FILE, "w", encoding="utf-8") as f:
            json.dump(DYNAMIC_CACHE, f, ensure_ascii=False, indent=2)
    except Exception as e:
        print(f"[TextNormalizer] Cache save warning: {e}")

# Load cache on module import
_load_persistent_cache()

# English loanwords Piper cannot pronounce — emit markers for hybrid EN TTS segments.
# Format: ⟦EN:english word⟧  (stripped from Latin purge; synthesized with en voice)
# Note: markers use U+27E6/U+27E7 (⟦ ⟧), not ASCII brackets — never use [^\]] here.
EN_SPEAK_MARKER_RE = re.compile(r"⟦EN:([^⟧]+)⟧")


def en_speak_marker(english: str) -> str:
    return f"⟦EN:{english.strip()}⟧"


KNOWLY_SPOKEN = en_speak_marker("Knowly")
PODCAST_SPOKEN = en_speak_marker("podcast")
PODCASTS_SPOKEN = en_speak_marker("podcasts")

_DICTIONARY_OVERRIDES: Dict[str, str] = {
    "Knowly": KNOWLY_SPOKEN,
    "knowly": KNOWLY_SPOKEN,
    "DevOps": "دِواپس",
    "Kubelet": "کیوب‌لِت",
}


# Common English leftovers from article bodies — never persist as "tech phonetics".
_CACHE_BLOCKLIST = {
    "ir", "io", "com", "org", "www", "http", "https",
    "error", "warning", "mode", "memory", "system", "parent", "wider",
    "root", "hard", "soft", "true", "false", "null", "none", "type",
    "file", "user", "name", "data", "code", "test", "info", "debug",
    "guaranteed", "burstable", "besteffort", "production", "maintenance",
    "isolation", "hierarchy", "unified", "ordering", "batch", "serving",
}


def _is_safe_cache_entry(key: str, value: str) -> bool:
    """Reject fragile auto-learned entries that cause systemic mispronunciation."""
    if not key or not value:
        return False
    if len(key) < 3:
        return False
    if len(value.strip()) < 2:
        return False
    if key.lower() in _CACHE_BLOCKLIST:
        return False
    # Person-like Titlecase single tokens with no digits (Josef, Bacik, …)
    if key.isalpha() and key[0].isupper() and key[1:].islower() and len(key) <= 8:
        # Allow known tech brands already in seed; block the rest from cache.
        if key not in BASE_TECHNICAL_DICTIONARY and key.lower() not in {
            k.lower() for k in BASE_TECHNICAL_DICTIONARY
        }:
            return False
    # Must contain at least one Persian letter in the pronunciation
    if not re.search(r'[\u0600-\u06FF]', value):
        return False
    return True


def get_merged_dictionary() -> Dict[str, str]:
    """Return base technical terms combined with auto-learned terms."""
    merged = dict(BASE_TECHNICAL_DICTIONARY)
    for key, value in DYNAMIC_CACHE.items():
        if _is_safe_cache_entry(key, value):
            merged[key] = value
    # Hard overrides always win (brand names, known fragile terms)
    merged.update(_DICTIONARY_OVERRIDES)
    return merged

def phonetize_acronym(acronym: str) -> str:
    """
    Automatically phonetize any all-caps English acronym into Persian sounds.
    e.g. HPA -> اچ‌پی‌ای, CSI -> سی‌اس‌آی, DRA -> دی‌آر‌ای, RBAC -> آر‌بی‌ای‌سی
    """
    parts = [LETTER_SOUNDS.get(ch, ch) for ch in acronym.upper()]
    return "\u200c".join(parts)


# Digraph/trigraph map for offline English→Persian phonetic fallback (Piper cannot read Latin).
_EN_PHONEME_RULES = [
    ("tion", "شِن"), ("sion", "ژِن"), ("ture", "چِر"), ("cious", "شِس"),
    ("ough", "اَف"), ("augh", "آف"), ("eigh", "ای"),
    ("sch", "ش"), ("chr", "کر"), (" thr", " ثر"),
    ("oo", "و"), ("ee", "ی"), ("ea", "ی"), ("oa", "و"), ("ai", "ای"), ("ay", "ای"),
    ("oy", "وی"), ("oi", "وی"), ("au", "آ"), ("aw", "آ"), ("ow", "او"), ("ou", "او"),
    ("ph", "ف"), ("wh", "و"), ("ch", "چ"), ("sh", "ش"), ("th", "ث"), ("ck", "ک"),
    ("qu", "کيو"), ("ng", "نگ"), ("kn", "ن"), ("wr", "ر"),
    ("a", "اَ"), ("e", "اِ"), ("i", "ای"), ("o", "اُ"), ("u", "اَ"),
    ("b", "ب"), ("c", "ک"), ("d", "د"), ("f", "ف"), ("g", "گ"), ("h", "ه"),
    ("j", "ج"), ("k", "ک"), ("l", "ل"), ("m", "م"), ("n", "ن"), ("p", "پ"),
    ("q", "کيو"), ("r", "ر"), ("s", "س"), ("t", "ت"), ("v", "و"), ("w", "و"),
    ("x", "کس"), ("y", "ی"), ("z", "ز"),
]


def approx_english_to_persian_phonetics(word: str) -> str:
    """
    Best-effort Latin→Persian phonetic spelling when dictionary/LLM miss a word.
    Goal: never send raw English letters to Persian Piper/fish-speech.
    """
    if not word:
        return ""
    raw = word.strip()
    # Pure acronyms / short all-caps
    letters_only = re.sub(r"[^A-Za-z]", "", raw)
    if letters_only.isupper() and 2 <= len(letters_only) <= 6:
        return phonetize_acronym(letters_only)

    s = letters_only.lower()
    out: List[str] = []
    i = 0
    while i < len(s):
        matched = False
        for eng, fa in _EN_PHONEME_RULES:
            if s.startswith(eng, i):
                out.append(fa)
                i += len(eng)
                matched = True
                break
        if not matched:
            i += 1
    spoken = "".join(out)
    # Soft separators for long compounds help Piper breathe
    if len(letters_only) >= 8 and "-" not in raw and "_" not in raw:
        # insert ZWNJ roughly mid-ish for readability: kubelet-like already handled
        pass
    return spoken or phonetize_acronym(letters_only[:6] or "X")


def strip_english_parentheticals(text: str) -> str:
    """
    FA posts often write «ایزوله‌سازی (Isolation)».
    Piper then tries to read the Latin inside parentheses and fails.
    Keep the Persian, drop Latin-only / Latin-heavy parentheses.
    """
    def _paren_repl(m: re.Match) -> str:
        inner = m.group(1).strip()
        # Preserve big-O / complexity notation like O(n^2), O(1), O(n log n)
        if m.start() > 0 and text[m.start() - 1] in ("O", "o") and (
            m.start() == 1 or not text[m.start() - 2].isalnum()
        ):
            return m.group(0)
        if re.fullmatch(r"(?:n\^?\d*|n²|1|log\s*n|n\s*log\s*n)", inner, re.I):
            return m.group(0)
        latin = len(re.findall(r"[A-Za-z]", inner))
        arabic = len(re.findall(r"[\u0600-\u06FF]", inner))
        if latin > 0 and latin >= arabic:
            return " "
        return m.group(0)

    text = re.sub(r"\(([^)]{1,120})\)", _paren_repl, text)
    # Also drop bracketed Latin leftovers
    text = re.sub(r"\[([A-Za-z0-9 _./+\-]{1,80})\]", " ", text)
    return text


_ONES = [
    "صفر", "یک", "دو", "سه", "چهار", "پنج", "شش", "هفت", "هشت", "نه", "ده",
    "یازده", "دوازده", "سیزده", "چهارده", "پانزده", "شانزده", "هفده", "هجده", "نوزده",
]
_TENS = ["", "", "بیست", "سی", "چهل", "پنجاه", "شصت", "هفتاد", "هشتاد", "نود"]
_HUNDREDS = [
    "", "صد", "دویست", "سیصد", "چهارصد", "پانصد", "ششصد", "هفتصد", "هشتصد", "نهصد",
]


def int_to_persian_words(n: int) -> str:
    """Convert a non-negative integer to spoken Persian words (Piper-friendly)."""
    if n < 0:
        return "منفی " + int_to_persian_words(-n)
    if n < 20:
        return _ONES[n]
    if n < 100:
        tens, ones = divmod(n, 10)
        return _TENS[tens] if ones == 0 else f"{_TENS[tens]} و {_ONES[ones]}"
    if n < 1000:
        hundreds, rest = divmod(n, 100)
        return _HUNDREDS[hundreds] if rest == 0 else f"{_HUNDREDS[hundreds]} و {int_to_persian_words(rest)}"
    if n < 1000000:
        thousands, rest = divmod(n, 1000)
        head = "هزار" if thousands == 1 else f"{int_to_persian_words(thousands)} هزار"
        return head if rest == 0 else f"{head} و {int_to_persian_words(rest)}"
    return str(n)


def normalize_digits_for_speech(text: str) -> str:
    """
    Turn remaining ASCII/Persian digits into spoken Persian words.
    Piper often reads bare digits in an English-like or broken way.
    """
    trans = str.maketrans("۰۱۲۳۴۵۶۷۸۹", "0123456789")
    text = text.translate(trans)

    def _dec(m: re.Match) -> str:
        whole, frac = int(m.group(1)), int(m.group(2))
        return f"{int_to_persian_words(whole)} ممیز {int_to_persian_words(frac)}"

    text = re.sub(r'\b(\d+)[.\u066B٫](\d+)\b', _dec, text)
    text = re.sub(r'\b(\d+)\b', lambda m: int_to_persian_words(int(m.group(1))), text)
    return text


def normalize_numbers_versions_and_units(text: str) -> str:
    """Normalize versions, percentiles, percentages, and metrics to Persian words."""
    # Unify Persian/Arabic digits first so version/unit regexes handle ۱.۳۷, v۱.۳۷, etc.
    text = text.translate(str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789"))

    # Kubernetes API versions: v1alpha2 -> وی 1 آلفا 2, v1beta1 -> وی 1 بتا 1
    text = re.sub(
        r'\bv(\d+)(alpha|beta)(\d+)\b',
        lambda m: f" وی {m.group(1)} {'آلفا' if m.group(2).lower() == 'alpha' else 'بتا'} {m.group(3)} ",
        text,
        flags=re.IGNORECASE,
    )

    # Leading space in replacements prevents gluing onto the previous Persian word
    # e.g. «محدودیت‌های v1» must become «محدودیت‌های ورژن 1», never «محدودیت‌هایورژن 1».
    text = re.sub(
        r'(?:نسخه|ورژن)?\s*v(\d+)\.(\d+)(?:\.(\d+))?\b',
        lambda m: (
            f" نسخه {m.group(1)} ممیز {m.group(2)}"
            + (f" ممیز {m.group(3)}" if m.group(3) else "")
        ),
        text,
        flags=re.IGNORECASE,
    )
    text = re.sub(
        r'(?:نسخه|ورژن)?\s*v(\d+)\b',
        r' ورژن \1',
        text,
        flags=re.IGNORECASE,
    )
    # Bare «نسخه 1.35» (Persian label + ASCII decimal) — before punctuation can split it
    text = re.sub(
        r'(نسخه|ورژن)\s+(\d+)\.(\d+)(?:\.(\d+))?\b',
        lambda m: (
            f"{m.group(1)} {m.group(2)} ممیز {m.group(3)}"
            + (f" ممیز {m.group(4)}" if m.group(4) else "")
        ),
        text,
    )

    # Percentiles: p99 -> پی نود و نه, p95 -> پی نود و پنج
    text = re.sub(r'\bp99\b', 'پی نود و نه', text, flags=re.IGNORECASE)
    text = re.sub(r'\bp95\b', 'پی نود و پنج', text, flags=re.IGNORECASE)
    text = re.sub(r'\bp50\b', 'پی پنجاه', text, flags=re.IGNORECASE)
    text = re.sub(r'\bp(\d+)\b', r'پی \1', text, flags=re.IGNORECASE)

    # Percentages: 99.9% -> 99.9 درصد
    text = re.sub(r'(\d+(?:\.\d+)?)\s*%', r'\1 درصد', text)

    # Units of measurement
    text = re.sub(r'(\d+)\s*(?:ms|millisec)\b', r'\1 میلی‌ثانیه', text, flags=re.IGNORECASE)
    text = re.sub(r'(\d+)\s*(?:sec|seconds?)\b', r'\1 ثانیه', text, flags=re.IGNORECASE)
    text = re.sub(r'(\d+)\s*(?:Gbps|gbps)\b', r'\1 گیگابیت بر ثانیه', text)
    text = re.sub(r'(\d+)\s*(?:Mbps|mbps)\b', r'\1 مگابیت بر ثانیه', text)
    text = re.sub(r'(\d+)\s*(?:GB|GiB)\b', r'\1 گیگابایت', text)
    text = re.sub(r'(\d+)\s*(?:MB|MiB)\b', r'\1 مگابایت', text)
    text = re.sub(r'(\d+)\s*(?:KB|KiB)\b', r'\1 کیلوبایت', text)
    text = re.sub(r'(\d+)\s*(?:GHz)\b', r'\1 گیگاهرتز', text, flags=re.IGNORECASE)
    text = re.sub(r'(\d+)\s*(?:MHz)\b', r'\1 مگاهرتز', text, flags=re.IGNORECASE)
    text = re.sub(r'(\d+)\s*-?\s*bit\b', r'\1 بیتی', text, flags=re.IGNORECASE)

    return text


# Persian letter class for morphology-aware boundaries (Python \b is unreliable with ZWNJ).
_FA = r'[\u0600-\u06FF]'
_FA_SUFFIX = r'(?:\u200c?(?:هایی|های|ها|ی|ای))?'


def _fa_stem_pattern(stem: str) -> str:
    """Match a Persian stem plus common plural/ezāfe suffixes, not inside a longer word."""
    return rf'(?<!{_FA}){re.escape(stem)}({_FA_SUFFIX})(?!{_FA})'


def _attach_fa_suffix(replacement: str, suffix: str) -> str:
    """Re-attach a captured Persian suffix, inserting ZWNJ when needed."""
    if not suffix:
        return replacement
    if suffix.startswith("\u200c"):
        return replacement + suffix
    if suffix.startswith(("ها", "ی", "ای")) and not replacement.endswith("\u200c"):
        return replacement + "\u200c" + suffix
    return replacement + suffix


def _replace_fa_stem(text: str, stem: str, replacement: str) -> str:
    pattern = _fa_stem_pattern(stem)

    def _repl(m: re.Match) -> str:
        return _attach_fa_suffix(replacement, m.group(1) or "")

    return re.sub(pattern, _repl, text)


# Stems that TTS engines systematically misread (Piper/eSpeak/FaridNeural).
# Applied longest-conflict-first via ordered list; morphology covers ها/های/هایی/ی.
def mark_english_loanwords(text: str) -> str:
    """
    Replace FA spellings of English loan brands/words with EN speak markers.
    Hybrid TTS synthesizes these with an English voice (podcast, Knowly, …).
    """
    # Plurals first
    text = re.sub(
        r"پادک[اَ]?ست\u200c?ها(?:یی|ی)?",
        PODCASTS_SPOKEN,
        text,
    )
    text = re.sub(r"پادک[اَ]?ست", PODCAST_SPOKEN, text)
    text = re.sub(r"پاد\s+کاست", PODCAST_SPOKEN, text)
    # Brand (with/without damme, polluted cache form)
    text = re.sub(r"نُولی|ناولی|نولی", KNOWLY_SPOKEN, text)
    return text


PERSIAN_TTS_STEM_FIXES = [
    # سرور -> sarvar (master); vocalize server reading
    ("سرور", "سِروِر"),
    # دواپس / دوآپس misread without kasra
    ("دوآپس", "دِواپس"),
    ("دواپس", "دِواپس"),
    # کانتینر / کلاستر / کلستر (common spelling without alif)
    ("کانتینر", "کانتِینِر"),
    ("کلاستر", "کِلاستِر"),
    ("کلستر", "کِلاستِر"),
    # کیوبلت often mumbled; keep hyphenated vocalized form
    ("کیوبلت", "کیوب‌لِت"),
    # Other Piper/eSpeak tech misreads
    ("استارت", "اِستارت"),
    ("ایویکت", "اِویکت"),
    ("اورکامیت", "اُورکِمیت"),
    ("اورکومیت", "اُورکِمیت"),
    ("رول‌اوت", "رول‌آوت"),
    ("رولاوت", "رول‌آوت"),
    ("پچ", "پَچ"),
    ("کرنل", "کِرنِل"),
    ("متریک", "مِتریک"),
    ("لاگ", "لَگ"),
    ("کش", "کَش"),
]


# Number-ninety contexts that must NOT be rewritten to «گره» (cluster node).
_NINETY_PROTECT_PATTERNS = [
    r'پی\s+نود(?:\s+و\s+(?:یک|دو|سه|چهار|پنج|شش|هفت|هشت|نه))?',
    r'نود\s+و\s+(?:یک|دو|سه|چهار|پنج|شش|هفت|هشت|نه)',
    r'نود\s+درصد',
    r'نود\s+ممیز',
    r'نود\s+تا',
    # Units: «نود میلی‌ثانیه» must stay ninety, not become «گره میلی‌ثانیه»
    r'نود\s+میلی[\u200c\-]?ثانیه',
    r'نود\s+ثانیه',
    r'نود\s+دقیقه',
    r'نود\s+مگابایت',
    r'نود\s+گیگابایت',
    r'نود\s+مگابیت',
    r'نود\s+گیگابیت',
]


def _protect_ninety_number(text: str):
    """Mask Persian number-90 phrases so node→گره rewrites cannot corrupt them."""
    protected: List[str] = []

    def _mask(match: re.Match) -> str:
        protected.append(match.group(0))
        return f"٪٪NIN{len(protected) - 1}٪٪"

    for pattern in _NINETY_PROTECT_PATTERNS:
        text = re.sub(pattern, _mask, text)
    return text, protected


def _restore_ninety_number(text: str, protected: List[str]) -> str:
    for idx, value in enumerate(protected):
        text = text.replace(f"٪٪NIN{idx}٪٪", value)
    return text


def normalize_persian_homographs(text: str) -> str:
    """
    Disambiguate Persian technical homographs for accurate speech synthesis.

    Critical behaviors:
    - Preserve number ninety («نود و نه»، «پی نود»، «نود درصد»).
    - Rewrite cluster-node «نود/نودها/نودهای/نودهایی» → «گره…» (TTS otherwise says navad).
    - Cover ZWNJ and non-ZWNJ plurals via stem+suffix morphology.
    - Mark English loanwords (podcast, Knowly) for hybrid EN voice segments.
    """
    text, ninety_slots = _protect_ninety_number(text)

    for stem, replacement in PERSIAN_TTS_STEM_FIXES:
        text = _replace_fa_stem(text, stem, replacement)

    # Node → گره AFTER ninety protection (covers نودهایی which plain \\b rules missed).
    text = _replace_fa_stem(text, "نود", "گره")

    text = _restore_ninety_number(text, ninety_slots)
    text = mark_english_loanwords(text)
    return text


def protect_en_speak_markers(text: str):
    """Temporarily mask ⟦EN:…⟧ so Latin-stripping steps cannot destroy them.

    Placeholders must contain no Latin letters — step 4 purges/transliterates A–Z.
    """
    slots: List[str] = []

    def _mask(m: re.Match) -> str:
        slots.append(m.group(0))
        return f"٪٪نشان{len(slots) - 1}٪٪"

    return EN_SPEAK_MARKER_RE.sub(_mask, text), slots


def restore_en_speak_markers(text: str, slots: List[str]) -> str:
    for idx, value in enumerate(slots):
        text = text.replace(f"٪٪نشان{idx}٪٪", value)
    return text


def split_hybrid_speech_segments(script: str) -> List[tuple]:
    """
    Split a normalized FA script into [(lang, text), ...] where lang is 'fa' or 'en'.
    EN segments come from ⟦EN:word⟧ markers.
    """
    if not script:
        return []
    parts = re.split(r"(⟦EN:[^⟧]+⟧)", script)
    segments: List[tuple] = []
    for part in parts:
        if not part or not part.strip():
            continue
        m = re.fullmatch(r"⟦EN:([^⟧]+)⟧", part.strip())
        if m:
            segments.append(("en", m.group(1).strip()))
        else:
            segments.append(("fa", part))
    return segments

def _transliterate_unmapped_english_with_llm(words: List[str]) -> Dict[str, str]:
    """Call LLM to get phonetic Persian transliteration for novel English words."""
    if not words or not NEXUSLLM_API_KEY:
        return {}

    # Separate pure acronyms (all caps, 2-5 chars) which don't even need LLM
    novel_words = []
    acronym_results = {}
    for w in words:
        if w.isupper() and 2 <= len(w) <= 5:
            acronym_results[w] = phonetize_acronym(w)
        else:
            novel_words.append(w)

    if not novel_words:
        return acronym_results

    prompt = (
        "برای هر کدام از این اصطلاحات و کلمات انگلیسی حوزه فناوری، دقیقاً تلفظ و آوانگاری استاندارد آن را به خط فارسی بنویس. "
        "پاسخ را فقط به صورت یک آبجکت JSON معتبر بازگردان که کلیدها همان کلمات انگلیسی و مقادیر تلفظ فارسی باشند.\n\n"
        f"کلمات: {', '.join(novel_words[:30])}\n\n"
        'مثال خروجی: {"Karpenter": "کارپنتر", "vLLM": "وی اِل اِل اِم", "DeepSeek": "دیپ‌سیک"}'
    )

    payload = {
        "model": NEXUSLLM_MODEL,
        "messages": [{"role": "user", "content": prompt}],
        "max_tokens": 600,
        "temperature": 0.1,
        "chat_template_kwargs": {"enable_thinking": False}
    }

    import urllib.request
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    req = urllib.request.Request(
        f"{NEXUSLLM_BASE_URL}/chat/completions",
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Authorization": f"Bearer {NEXUSLLM_API_KEY}",
            "Content-Type": "application/json"
        }
    )

    results = dict(acronym_results)
    try:
        with opener.open(req, timeout=15) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            content = data["choices"][0]["message"].get("content", "").strip()
            content = re.sub(r'^```(?:json)?\s*', '', content)
            content = re.sub(r'```$', '', content).strip()
            match = re.search(r'\{[\s\S]*\}', content)
            if match:
                llm_dict = json.loads(match.group(0))
                results.update(llm_dict)
    except Exception as e:
        print(f"[TextNormalizer] LLM transliteration warning: {e}")

    # Auto-learn: persist only safe novel transliterations
    if results:
        updated = False
        stored = 0
        for k, v in results.items():
            if k in DYNAMIC_CACHE or k in BASE_TECHNICAL_DICTIONARY or k in _DICTIONARY_OVERRIDES:
                continue
            if not _is_safe_cache_entry(k, v):
                continue
            DYNAMIC_CACHE[k] = v
            updated = True
            stored += 1
        if updated:
            _save_persistent_cache()
            print(f"[TextNormalizer] Auto-learned and cached {stored} new technical terms permanently.")

    return results

def normalize_mixed_persian_english_text(
    text: str,
    enable_auto_learning: bool = True,
    enable_llm_for_unknown: Optional[bool] = None
) -> str:
    """
    Self-Learning Normalization Pipeline for Persian Text-to-Speech (TTS).
    
    Transforms mixed English and Persian text into pure, fluent, natural
    Persian phonetic script. Auto-detects unknown English words and queries LLM
    once, caching them permanently so no manual dictionary maintenance is needed.
    """
    if enable_llm_for_unknown is not None:
        enable_auto_learning = enable_llm_for_unknown

    if not text:
        return ""

    text = strip_foreign_script_glitches(text)

    # Step 1: Strip code fences, markdown syntax, links, and HTML
    text = re.sub(r'```[\s\S]*?```', '', text)
    text = re.sub(r'`[^`]*`', '', text)
    text = re.sub(r'\[([^\]]+)\]\([^\)]+\)', r'\1', text)
    # Brand site spoken form (before generic URL stripping).
    # Use plain «نولی» here — mark_english_loanwords later emits ⟦EN:Knowly⟧.
    # Do NOT inject markers early: the tech dictionary would nest-replace inside them.
    text = re.sub(
        r'(?:https?://)?(?:www\.)?blog\.knowly\.ir\b',
        ' وب‌سایت بلاگ نولی ',
        text,
        flags=re.IGNORECASE,
    )
    text = re.sub(r'https?://\S+', '', text)
    text = re.sub(r'\b(?:[\w-]+\.)+(?:com|org|net|io|ir|dev)/\S*', ' ', text)
    text = re.sub(r'<[^>]+>', '', text)
    # Drop Latin parentheticals like «(Isolation)» before stripping ()
    text = strip_english_parentheticals(text)
    text = re.sub(r'[#*_\(\)\[\]\{\}<>"\']', ' ', text)

    # Step 2: Replace Known Technical Vocabulary (Base + Learned Cache)
    active_dict = get_merged_dictionary()
    # Case-insensitive lookup map for O(1) replaces
    lower_map = {k.lower(): v for k, v in active_dict.items()}
    sorted_keys = sorted(active_dict.keys(), key=len, reverse=True)
    if sorted_keys:
        pattern = re.compile(r'\b(' + '|'.join(re.escape(k) for k in sorted_keys) + r')\b', flags=re.IGNORECASE)

        def _repl(m: re.Match):
            return lower_map.get(m.group(0).lower(), m.group(0))

        text = pattern.sub(_repl, text)

    # Step 3: Normalize Numbers, Versions, and Units
    text = normalize_numbers_versions_and_units(text)

    # Protect ⟦EN:…⟧ markers before Latin purge/transliteration
    text, en_speak_slots = protect_en_speak_markers(text)

    # Step 4: Convert ALL remaining English to Persian phonetics (never leave raw Latin for FA Piper)
    remaining_english = list(set(re.findall(r'\b[a-zA-Z][a-zA-Z0-9+/\-]{1,}\b', text)))
    if remaining_english:
        unmapped = [
            w for w in remaining_english
            if w.lower() not in lower_map
        ]

        learned_dict: Dict[str, str] = {}
        if unmapped and enable_auto_learning:
            learned_dict = _transliterate_unmapped_english_with_llm(unmapped)

        # Build final replacement map: LLM → acronym → offline phonetic approx
        for w in remaining_english:
            wl = w.lower()
            if wl in lower_map:
                repl = lower_map[wl]
            elif w in learned_dict:
                repl = learned_dict[w]
            elif any(k.lower() == wl for k in learned_dict):
                repl = next(v for k, v in learned_dict.items() if k.lower() == wl)
            elif w.isupper() and 2 <= len(w) <= 6:
                repl = phonetize_acronym(w)
            else:
                repl = approx_english_to_persian_phonetics(w)
            if repl:
                text = re.sub(rf'\b{re.escape(w)}\b', repl, text)

        # Absolute last resort: purge any leftover Latin so FA Piper never sees it
        text = re.sub(r'\b[a-zA-Z][a-zA-Z0-9+/\-]*\b', '', text)

    text = restore_en_speak_markers(text, en_speak_slots)

    # Step 5: Homographs + mark podcast/Knowly for hybrid English voice segments
    text = normalize_persian_homographs(text)

    # Step 6: Digits → spoken Persian words (critical for Piper fa_IR-amir)
    text = normalize_digits_for_speech(text)

    # Protect EN markers so punctuation cadence does not rewrite ⟦EN:word⟧ colons
    text, en_speak_slots = protect_en_speak_markers(text)

    # Step 7: Normalize Punctuation for Speech Breathing & Cadence
    # IMPORTANT: never split decimals like 1.35 → "1. 35" (breaks version reading).
    text = re.sub(r'[:؛–—]', '،', text)
    text = re.sub(r'[ \t]+', ' ', text)
    text = re.sub(r'\s*([،!?])\s*', r'\1 ', text)
    text = re.sub(r'(?<!\d)\s*\.\s*(?!\d)', '. ', text)
    text = re.sub(r'([،!?])\s*\1+', r'\1', text)
    text = re.sub(r'\n+', ' ', text)
    text = re.sub(r'\s{2,}', ' ', text)

    text = restore_en_speak_markers(text, en_speak_slots)

    # Step 8: Final Typography Cleanup
    text = text.replace("ك", "ک").replace("ي", "ی")
    return text.strip()


# Clean Persian phonetic spellings for Tigel's Persian voices (arman, mehdi, sahar, razieh),
# which mispronounce raw English tech words & acronyms.
_TIGEL_EN_TO_FA = {
    "episode": "ایپیسود",
    "episodes": "ایپیسودها",
    "nginx": "انجین‌ایکس",
    "envoy": "انوی",
    "caddy": "کدی",
    "kubernetes": "کوبرنتیز",
    "k8s": "کوبرنتیز",
    "docker": "داکر",
    "cloudflare": "کلودفلر",
    "knowly": "نولی",
    "podcast": "پادکست",
    "podcasts": "پادکست‌ها",
    "ebpf": "ای‌بی‌پی‌اف",
    "sre": "اس‌آر‌ای",
    "cpu": "سی‌پی‌یو",
    "gpu": "جی‌پی‌یو",
    "ram": "رم",
    "api": "ای‌پی‌آی",
    "http": "اچ‌تی‌تی‌پی",
    "https": "اچ‌تی‌تی‌پی‌اس",
    "tls": "تی‌ال‌اس",
    "ssl": "اس‌اس‌ال",
    "dns": "دی‌ان‌اس",
    "vpn": "وی‌پی‌ان",
    "cncf": "سی‌ان‌سی‌اف",
    "nvme": "ان وی ام ای",
    "ssd": "اس‌اس‌دی",
    "devops": "دواپس",
    "opentelemetry": "اوپن‌تله‌متری",
    "prometheus": "پرومتئوس",
    "grafana": "گرافانا",
    "postgresql": "پستگرس",
    "postgres": "پستگرس",
    "clickhouse": "کلیک‌هاوس",
    "redis": "ردیس",
    "valkey": "ولکی",
    "dragonfly": "دراگون‌فلای",
    "kafka": "کافکا",
    "rabbitmq": "ربیت‌ام‌کیو",
    "nats": "نتس",
    "grpc": "جی‌آرپی‌سی",
    "rest": "رست",
    "graphql": "گراف‌کیو‌ال",
    "wireguard": "وایرگارد",
    "openvpn": "اوپن‌وی‌پی‌ان",
    "tailscale": "تیل‌اسکیل",
    "pgbouncer": "پی‌جی‌بونسر",
    "traefik": "ترافیک",
    "victoriametrics": "ویکتوریا متریکس",
    "cgroup": "سی‌گروپ",
    "cgroups": "سی‌گروپ",
    "oomkill": "او او ام کیل",
    "conntrack": "کان‌ترک",
    "coredns": "کور دی‌ان‌اس",
    "linux": "لینوکس",
    "golang": "گولنگ",
    "terraform": "ترافورم",
    "opentofu": "اوپن‌توفو",
    "pulumi": "پولومی",
    "kubelet": "کیوب‌لت",
    "deployment": "دیپلوی‌منت",
    "statefulset": "استیت‌فول‌ست",
    "daemonset": "دیمن‌ست",
    "server": "سرور",
    "servers": "سرورها",
    "platform": "پلتفرم",
    "zero-downtime": "زیرو داون‌تایم",
    "zero downtime": "زیرو داون‌تایم",
    "downtime": "داون‌تایم",
    "compose": "کامپوز",
    "crash": "کرش",
    "crashes": "کرش‌ها",
    "ingress": "اینگرس",
    "reverse proxy": "ریورس پراکسی",
    "proxy": "پراکسی",
    "load balancer": "لودبالانسر",
    "throughput": "تروپوت",
    "latency": "لیتنسی",
    "healthcheck": "هلث‌چک",
    "health check": "هلث‌چک",
    "rolling update": "رولینگ آپدیت",
    "canary": "کنری",
    "helm": "هلم",
    "cilium": "سیلیوم",
    "istio": "ایستیو",
    "argocd": "آرگو سی‌دی",
    "gitlab": "گیت‌لب",
    "github": "گیت‌هاب",
    "ansible": "انسیبل",
    "yaml": "یامل",
    "json": "جیسون",
    "sqlite": "اس‌کیو‌لایت",
    # DB / SQL observability terms (war-story posts keep these in English; TTS must not mangle them)
    "select for update": "سِلِکت فور آپدیت",
    "select": "سِلِکت",
    "pg_stat_activity": "پی‌جی‌استت اکتیویتی",
    "pg_stat_statements": "پی‌جی‌استت استیتمنتس",
    "wait_event_type": "وِیت ایونت تایپ",
    "wait_event": "وِیت ایونت",
    "blocking pid": "بلاکینگ پی‌آی‌دی",
    "throttled periods": "ثرولد پیریودز",
    "throttled": "ثرولد شده",
    "connection pool exhaustion": "کانکشن پول اگزاستیون",
    "connection pool": "کانکشن پول",
    "pool exhaustion": "پول اگزاستیون",
    "latency sensitive": "لیتنسی سِنسیتیو",
    "idle": "آیدل",
    "duration": "دورِی‌شن",
    "state": "استیت",
    "waiting": "وِیتینگ",
    "mysql": "مای‌اس‌کیو‌ال",
    "mariadb": "ماری‌دی‌بی",
    "prepared statements": "پِرپد استیتمنتس",
    "prepared statement": "پِرپد استیتمنت",
    "deadlock": "ددلاک",
    "deadlocks": "ددلاک‌ها",
    "transaction": "ترانزاکشن",
    "transactions": "ترانزاکشن‌ها",
    "statement timeout": "استیتمنت تایم‌اوت",
    "lock timeout": "لاک تایم‌اوت",
    "acquire": "اکوایر",
    "acquisition": "اکویژیشن",
    # Dec 14 voice-s audit: prevent approx_english_to_persian_phonetics gibberish
    "debugging": "دیباگینگ",
    "debug": "دیباگ",
    "serialization": "سریالایزیشن",
    "deserialization": "دی‌سریالایزیشن",
    "serialize": "سریالایز",
    "deserialize": "دی‌سریالایز",
    "protobuf": "پروتوباف",
    "roaming": "رومینگ",
    "handshakes": "هندشیک‌ها",
    "handshake": "هندشیک",
    "mesh overlay": "مِش اورلی",
    "overlay": "اورلی",
    "overlays": "اورلی‌ها",
    "mesh": "مِش",
    "payloads": "پِیلودها",
    "payload": "پِیلود",
    "timeouts": "تایم‌اوت‌ها",
    "timeout": "تایم‌اوت",
    "conntrack": "کانترک",
    "netfilter": "نت‌فیلتر",
    "grpcurl": "جی‌آرپی‌سی‌کِرل",
    "curl": "کِرل",
    "tailscale": "تیل‌اسکیل",
    "wireguard": "وایرگارد",
    "openvpn": "اوپن‌وی‌پی‌ان",
    "graphql": "گراف‌کیوال",
    "grpc": "جی‌آرپی‌سی",
    "rest": "رست",
    "userspace": "یوزراسپیس",
    "user-space": "یوزراسپیس",
    "kernelspace": "کرنل‌اسپیس",
    "kernel-space": "کرنل‌اسپیس",
    "throttling": "تراتلینگ",
    "stampede": "استمپید",
    "valkey": "ولکی",
    "dragonfly": "دراگون‌فلای",
    "pgbouncer": "پی‌جی‌بونسر",
    "karpenter": "کارپنتر",
    "kueue": "کیو",
    "headlamp": "هدلمپ",
    "runtime": "رانتایم",
    "controller": "کنترلر",
    "pooling": "پولینگ",
    "sessions": "سشن‌ها",
    "session": "سشن",
    "pitfalls": "پیت‌فال‌ها",
    "benchmarks": "بنچمارک‌ها",
    "benchmark": "بنچمارک",
    "incident": "اینسیدنت",
    "etcd": "ای‌تی‌سی‌دی",
    "coderabbit": "کد ربیت",
    "sre": "اس آر ای",
    "prs": "پی آر ها",
    "pr": "پی آر",
}


# Stray foreign-script characters (Hangul, CJK, kana, Cyrillic, Indic, Thai…) occasionally leak
# into LLM-written scripts, e.g. «پ이프‌لاین». TTS reads them as garbage or skips them.
_FOREIGN_SCRIPT_RE = re.compile(
    r"[\u1100-\u11ff\u3040-\u30ff\u3130-\u318f\u3400-\u4dbf\u4e00-\u9fff\uac00-\ud7af"
    r"\u0400-\u04ff\u0900-\u0dff\u0e00-\u0e7f]+"
)
# Known leaks whose intended word is unambiguous (checked before the generic strip).
_FOREIGN_SCRIPT_REPAIRS = {
    "پ이프": "پایپ",
}


def strip_foreign_script_glitches(text: str) -> str:
    """Repair known glitches, then drop any remaining stray foreign-script characters."""
    if not text:
        return text
    for bad, good in _FOREIGN_SCRIPT_REPAIRS.items():
        text = text.replace(bad, good)
    found = _FOREIGN_SCRIPT_RE.findall(text)
    if found:
        print(f"[TextNormalizer] Dropped stray foreign-script text before TTS: {sorted(set(found))[:5]}")
        text = _FOREIGN_SCRIPT_RE.sub("", text)
    return text


def normalize_for_tigel_tts(text: str) -> str:
    """
    Prepare Persian+English technical text for Tigel (/api/speak, OmniVoice/Chatterbox).

    Tigel's Persian voices (arman, mehdi, sahar, razieh) mispronounce raw English
    words (like nginx, eBPF, etc.), and Tigel strips heavy Piper harakat.
    Therefore this function:
    - Converts English technical terms, acronyms, and leftover Latin words into
      clean, unvocalized Persian phonetic spellings (Tigel's tts_context_rules.json
      then applies the exact single-harakat hints where needed).
    - Disambiguates cluster-node «نود» -> «گره» while protecting number ninety.
    - Converts digits and versions into natural Persian words.
    """
    if not text:
        return ""

    text = strip_foreign_script_glitches(text)

    # 1. Strip code blocks, markdown links, URLs, HTML, and symbols
    text = re.sub(r"```[\s\S]*?```", "", text)
    text = re.sub(r"`([^`]*)`", r"\1", text)
    text = re.sub(r"\[([^\]]+)\]\([^\)]+\)", r"\1", text)
    text = re.sub(
        r"(?:https?://)?(?:www\.)?blog\.knowly\.ir\b",
        " وب‌سایت بلاگ نولی ",
        text,
        flags=re.IGNORECASE,
    )
    text = re.sub(r"https?://\S+", "", text)
    text = re.sub(r"\b(?:[\w-]+\.)+(?:com|org|net|io|ir|dev)/\S*", " ", text)
    text = re.sub(r"<[^>]+>", "", text)
    text = strip_english_parentheticals(text)
    # NOTE: keep '_' out of the strip set — identifiers like pg_stat_activity / wait_event_type
    # must survive intact to the tech-map step below (Tigel normalizer only).
    text = re.sub(r"[#*\(\)\[\]\{\}<>\"']", " ", text)

    # «اپیزود» is read unstably by Tigel (اپیزود / آپیزود / اوپیزود across runs and voices).
    # Chosen by ear on both voices: «ایپیسود» is the closest stable reading. Display text is untouched.
    text = _replace_fa_stem(text, "اپیزود", "ایپیسود")
    text = text.replace("خدانگیز", "خدانگهدار").replace("ات‌کد", "ای‌تی‌سی‌دی").replace("کدربیت", "کد ربیت")

    # «کالبدشکافی» is unstable as one word or with a space. Chosen by ear (razieh): with ZWNJ
    # «کالبد‌شکافی» — Tigel's own `kalbod-persian` rule then adds the damma (کالبُد). Do NOT respell
    # the letters here, that would bypass the rule. Display text is untouched.
    text = re.sub(r"کالبد[\u200c ]?شکافی", "کالبد\u200cشکافی", text)

    # X.509 certificates -> Persian spoken form for Tigel/Piper
    text = re.sub(r"(?i)\bX\.509\b", "ایکس 509", text)
    # Big-O notation
    text = re.sub(r"\bO\s*\(\s*n\s*(?:\^\s*2|²)\s*\)", "او ان به توان دو", text)
    text = re.sub(r"\bO\s*\(\s*n\s+log\s+n\s*\)", "او ان لاگ ان", text)
    text = re.sub(r"\bO\s*\(\s*log\s+n\s*\)", "او لاگ ان", text)
    text = re.sub(r"\bO\s*\(\s*1\s*\)", "او یک", text)
    text = re.sub(r"\bO\s*\(\s*n\s*\)", "او ان", text)

    # 2. Replace explicit Tigel English->Persian tech map first
    # NOTE: \b does NOT work around '_' (underscore is a word char), so identifiers like
    # pg_stat_activity would split into 'pg stat activity'. Use lookarounds + word-boundary at the end.
    sorted_keys = sorted(_TIGEL_EN_TO_FA.keys(), key=len, reverse=True)
    en_pat = re.compile(r"(?<![A-Za-z0-9_])(" + "|".join(re.escape(k) for k in sorted_keys) + r")\b", flags=re.IGNORECASE)
    text = en_pat.sub(lambda m: _TIGEL_EN_TO_FA.get(m.group(0).lower(), m.group(0)), text)

    # 3. Replace remaining known dictionary terms (without Piper harakat)
    active_dict = get_merged_dictionary()
    lower_map = {k.lower(): re.sub(r"[\u064b-\u065f\u0670]", "", v) for k, v in active_dict.items()}
    dict_keys = sorted(lower_map.keys(), key=len, reverse=True)
    if dict_keys:
        d_pat = re.compile(r"\b(" + "|".join(re.escape(k) for k in dict_keys) + r")\b", flags=re.IGNORECASE)
        text = d_pat.sub(lambda m: lower_map.get(m.group(0).lower(), m.group(0)), text)

    # 4. Normalize numbers, versions (v1.35), and units
    text = normalize_numbers_versions_and_units(text)

    # 5. Convert any leftover Latin words/acronyms to clean Persian phonetics (no raw English)
    remaining_en = list(set(re.findall(r"\b[a-zA-Z][a-zA-Z0-9+/\-]{1,}\b", text)))
    non_acronyms = [w for w in remaining_en if not (w.isupper() and 2 <= len(w) <= 6)]
    llm_mapped = _transliterate_unmapped_english_with_llm(non_acronyms) if non_acronyms else {}
    for w in remaining_en:
        if w.isupper() and 2 <= len(w) <= 6:
            repl = phonetize_acronym(w)
        else:
            repl = llm_mapped.get(w.lower()) or approx_english_to_persian_phonetics(w)
        repl = re.sub(r"[\u064b-\u065f\u0670]", "", repl or "")
        if repl:
            text = re.sub(rf"\b{re.escape(w)}\b", repl, text)
    text = re.sub(r"\b[a-zA-Z][a-zA-Z0-9+/\-]*\b", "", text)

    # 6. Strip any Piper harakat (Tigel applies its own tts_context_rules.json)
    text = re.sub(r"[\u064b-\u065f\u0670]", "", text)
    text = text.replace("ك", "ک").replace("ي", "ی")

    # 7. Disambiguate cluster-node «نود» -> «گره» while protecting number 90
    text, ninety_slots = _protect_ninety_number(text)
    text = _replace_fa_stem(text, "نود", "گره")
    text = _restore_ninety_number(text, ninety_slots)

    # 8. Convert remaining digits to spoken Persian words
    text = normalize_digits_for_speech(text)

    # 9. Clean punctuation & whitespace
    text = re.sub(r"[:؛–—]", "،", text)
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\s*([،!?؟])\s*", r"\1 ", text)
    text = re.sub(r"(?<!\d)\s*\.\s*(?!\d)", ". ", text)
    text = re.sub(r"([،!?؟])\s*\1+", r"\1", text)
    text = re.sub(r"\n+", " ", text)
    text = re.sub(r"\s{2,}", " ", text)
    return text.strip()


def normalize_for_latin_g2p(text: str) -> str:
    """
    Prepare Persian+English technical text for a speech server that has its own Latin-aware
    grapheme-to-phoneme front end (voice-pipeline on the Nexus gateway, TTS_KEEP_LATIN=true).

    Unlike `normalize_for_tigel_tts`, English technical terms, product names and acronyms are
    kept in Latin script: the server reads «ClickHouse» or «consistency» better than any Persian
    respelling we could produce here. Everything else is identical: markup/URL stripping, the
    «نود» -> «گره» disambiguation, digits -> spoken Persian, punctuation cleanup.
    """
    if not text:
        return ""

    text = strip_foreign_script_glitches(text)

    # 1. Strip code blocks, markdown links, URLs, HTML, and symbols (same as the Tigel path)
    text = re.sub(r"```[\s\S]*?```", "", text)
    text = re.sub(r"`([^`]*)`", r"\1", text)
    text = re.sub(r"\[([^\]]+)\]\([^\)]+\)", r"\1", text)
    text = re.sub(
        r"(?:https?://)?(?:www\.)?blog\.knowly\.ir\b",
        " وب‌سایت بلاگ نولی ",
        text,
        flags=re.IGNORECASE,
    )
    text = re.sub(r"https?://\S+", "", text)
    text = re.sub(r"\b(?:[\w-]+\.)+(?:com|org|net|io|ir|dev)/\S*", " ", text)
    text = re.sub(r"<[^>]+>", "", text)
    text = strip_english_parentheticals(text)
    # Convert X.509 and Big-O complexity notation before stripping '()' and symbols
    text = re.sub(r"(?i)\bX\.509\b", "X 509", text)
    text = re.sub(r"\bO\s*\(\s*n\s*(?:\^\s*2|²)\s*\)", "O n squared", text)
    text = re.sub(r"\bO\s*\(\s*n\s+log\s+n\s*\)", "O n log n", text)
    text = re.sub(r"\bO\s*\(\s*log\s+n\s*\)", "O log n", text)
    text = re.sub(r"\bO\s*\(\s*1\s*\)", "O 1", text)
    text = re.sub(r"\bO\s*\(\s*n\s*\)", "O n", text)
    # '_' is turned into a space on purpose (unlike the Tigel path, which keeps it for its tech map):
    # the speech server reads «pg stat activity» as English words, but cannot split «pg_stat_activity».
    text = re.sub(r"[#*_\(\)\[\]\{\}<>\"']", " ", text)

    text = _replace_fa_stem(text, "اپیزود", "ایپیسود")
    text = text.replace("خدانگیز", "خدانگهدار").replace("ات‌کد", "ای‌تی‌سی‌دی").replace("کدربیت", "کد ربیت")
    text = re.sub(r"کالبد[\u200c ]?شکافی", "کالبد\u200cشکافی", text)

    # 2. Numbers, versions and units to spoken words; Latin terms are left alone.
    text = normalize_numbers_versions_and_units(text)

    # 3. Harakat are not needed by the server's front end; unify Arabic letter forms.
    text = re.sub(r"[\u064b-\u065f\u0670]", "", text)
    text = text.replace("ك", "ک").replace("ي", "ی")

    # 4. Cluster-node «نود» -> «گره» while protecting the number ninety
    text, ninety_slots = _protect_ninety_number(text)
    text = _replace_fa_stem(text, "نود", "گره")
    text = _restore_ninety_number(text, ninety_slots)

    # 5. Remaining digits to spoken Persian words
    text = normalize_digits_for_speech(text)

    # 6. Clean punctuation & whitespace
    text = re.sub(r"[:؛–—]", "،", text)
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\s*([،!?؟])\s*", r"\1 ", text)
    text = re.sub(r"(?<!\d)\s*\.\s*(?!\d)", ". ", text)
    text = re.sub(r"([،!?؟])\s*\1+", r"\1", text)
    text = re.sub(r"\n+", " ", text)
    text = re.sub(r"\s{2,}", " ", text)
    return text.strip()
