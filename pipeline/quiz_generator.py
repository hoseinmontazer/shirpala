import json
import re
from pathlib import Path
from typing import Any, Dict, List, Optional

from .config import GEMINI_API_KEY, GEMINI_MODEL, LLM_PROVIDER, NEXUSLLM_API_KEY, NEXUSLLM_MODEL
from .db import is_url_processed, record_fetched_article
from .translator import call_gemini_api, call_nexusllm_api, extract_json_object

QUIZ_BANK: List[Dict[str, Any]] = [
    {
        "slug": "quiz-k8s-exit-137-oomkill",
        "question": "پاد در Kubernetes با Exit Code 137 متوقف شده ولی مصرف Heap اپلیکیشن پایین بوده. محتمل‌ترین علت چیست؟",
        "options": [
            "Page Cache فایل‌ها از memory limit کانتینر (cgroup) رد شده",
            "تعداد CPU core کلاستر کافی نبوده",
            "پورت سرویس در Ingress تداخل داشته",
            "گواهی TLS منقضی شده است",
        ],
        "correct_option_id": 0,
        "explanation": "در cgroup، مصرف Page Cache هم جزو حافظه کانتینر حساب می‌شود و با عبور از limit کرنل OOMKill (SIGKILL=137) می‌زند.",
    },
    {
        "slug": "quiz-linux-ndots5-dns-latency",
        "question": "چرا در پادهای Kubernetes با تنظیم پیش‌فرض ndots:5 درخواست‌های DNS به دامنه‌های بیرونی ۵ برابر کندتر می‌شوند؟",
        "options": [
            "ابتدا تمام search domainهای کلاستر امتحان می‌شوند",
            "CoreDNS فقط از TCP استفاده می‌کند",
            "کرنل کش DNS را غیرفعال می‌کند",
            "kube-proxy بسته‌های DNS را دراپ می‌کند",
        ],
        "correct_option_id": 0,
        "explanation": "اگر دامنه کمتر از ۵ نقطه داشته باشد، ابتدا با پسوندهای cluster.local جست‌وجو می‌شود و کلی کوئری NXDOMAIN اضافی می‌سازد.",
    },
    {
        "slug": "quiz-linux-deleted-file-disk-full",
        "question": "فایل لاگ ۱۰ گیگابایتی را rm کرده‌اید ولی df -h هنوز دیسک را ۱۰۰٪ پر نشان می‌دهد. علت چیست؟",
        "options": [
            "یک پروسه هنوز File Descriptor فایل را باز نگه داشته است",
            "باید دستور sync اجرا شود تا inode آزاد شود",
            "کرنل فایل‌های پاک‌شده را در کش نگه می‌دارد",
            "فایل‌سیستم ext4 نیاز به ریستارت دارد",
        ],
        "correct_option_id": 0,
        "explanation": "تا زمانی که پروسه‌ای فایل را باز نگه داشته باشد (lsof +L1)، فضای دیسک آزاد نمی‌شود؛ باید پروسه reload یا truncate شود.",
    },
    {
        "slug": "quiz-k8s-cpu-throttling-cfs",
        "question": "مصرف CPU پاد فقط ۲۰٪ است اما latency سرویس ناگهان بالا می‌رود. کدام تنظیم باعث CPU Throttling پنهان می‌شود؟",
        "options": [
            "تنظیم سخت‌گیرانه cpu limits (CFS Quota)",
            "تنظیم پایین memory requests",
            "فعال بودن Liveness Probe",
            "استفاده از EmptyDir برای حجم موقت",
        ],
        "correct_option_id": 0,
        "explanation": "در CFS Quota، اگر تردهای یک اپ در بازه ۱۰۰ms سهمیه خود را سریع مصرف کنند، بقیه بازه را فریز می‌شوند حتی اگر میانگین CPU کم باشد.",
    },
    {
        "slug": "quiz-redis-cache-stampede",
        "question": "در یک سرویس پرترافیک، هم‌زمان با انقضای TTL یک کلید محبوب در Redis، دیتابیس زیر بار کوئری می‌خوابد. نام این پدیده چیست؟",
        "options": [
            "Cache Stampede (Thundering Herd)",
            "Split-Brain",
            "Head-of-Line Blocking",
            "Write Amplification",
        ],
        "correct_option_id": 0,
        "explanation": "با انقضای کلید، هزاران درخواست هم‌زمان Cache Miss می‌گیرند و همگی به دیتابیس هجوم می‌برند؛ راه‌حل: Singleflight یا Probabilistic Early Expiration.",
    },
    {
        "slug": "quiz-linux-conntrack-full",
        "question": "در اوج ترافیک روی سرور لینوکس، کانکشن‌های جدید به صورت تصادفی تایم‌اوت می‌خورند و در dmesg خطای nf_conntrack: table full دیده می‌شود. سریع‌ترین راه‌حل اصولی چیست؟",
        "options": [
            "افزایش nf_conntrack_max و بررسی NOTRACK روی ترافیک stateless",
            "خاموش کردن KeepAlive در Nginx",
            "کاهش MTU کارت شبکه به 576",
            "تغییر scheduler دیسک به noop",
        ],
        "correct_option_id": 0,
        "explanation": "پر شدن جدول conntrack باعث drop شدن بسته‌های جدید می‌شود؛ افزایش سقف جدول یا معاف کردن پورت‌های پرترافیک با NOTRACK مشکل را حل می‌کند.",
    },
    {
        "slug": "quiz-pgbouncer-transaction-pooling",
        "question": "در حالت Transaction Pooling در PgBouncer کدام قابلیت PostgreSQL به مشکل می‌خورد؟",
        "options": [
            "Prepared Statements و متغیرهای سطح Session (SET)",
            "کوئری‌های SELECT با JOIN",
            "ایندکس‌های B-Tree",
            "تراکنش‌های ACID",
        ],
        "correct_option_id": 0,
        "explanation": "در Transaction Pooling هر تراکنش ممکن است روی یک کانکشن بک‌اند متفاوت اجرا شود، پس وضعیت Session (مثل SET یا Prepared Statements) پایدار نمی‌ماند.",
    },
    {
        "slug": "quiz-postgres-zero-downtime-alter",
        "question": "چرا اجرای ALTER TABLE ساده با DEFAULT روی یک جدول پرترافیک می‌تواند کل سرویس را قفل کند؟",
        "options": [
            "نیاز به AccessExclusiveLock دارد و پشت کوئری‌های طولانی در صف می‌ماند",
            "PostgreSQL کل جدول را در حافظه کپی می‌کند",
            "تمام ایندکس‌ها را پاک و دوباره می‌سازد",
            "باعث ریستارت شدن WAL Writer می‌شود",
        ],
        "correct_option_id": 0,
        "explanation": "درخواست AccessExclusiveLock پشت تراکنش‌های باز می‌ایستد و هم‌زمان تمام SELECT/INSERTهای بعدی را پشت سر خود بلاک می‌کند.",
    },
]

QUIZ_PROMPT_TEMPLATE = """Create ONE sharp, practical Persian technical multiple-choice quiz for senior DevOps/SRE/Linux/Backend engineers on Telegram, inspired by this topic:

Topic: {title}
Summary: {summary}

STRICT TELEGRAM LIMITS:
- `question`: concise Persian + standard English tech terms (MAX 240 characters).
- `options`: EXACTLY 4 options, each concise (MAX 85 characters).
- `correct_option_id`: integer 0, 1, 2, or 3.
- `explanation`: concise Persian explanation of WHY the answer is right (MAX 185 characters).
- `slug`: short lowercase kebab-case slug starting with `quiz-`.

Return ONLY valid JSON:
{{
  "slug": "quiz-topic-name",
  "question": "...",
  "options": ["...", "...", "...", "..."],
  "correct_option_id": 0,
  "explanation": "..."
}}"""


def _sanitize_quiz(raw: Dict[str, Any], fallback_slug: str) -> Optional[Dict[str, Any]]:
    question = str(raw.get("question", "")).strip()
    options = [str(o).strip() for o in (raw.get("options") or []) if str(o).strip()]
    explanation = str(raw.get("explanation", "")).strip()
    try:
        correct_id = int(raw.get("correct_option_id", 0))
    except (TypeError, ValueError):
        return None

    if not question or len(options) != 4 or not (0 <= correct_id < 4):
        return None

    slug = re.sub(r"[^a-zA-Z0-9-]+", "-", str(raw.get("slug", fallback_slug))).strip("-").lower()
    if not slug.startswith("quiz-"):
        slug = f"quiz-{slug}" if slug else fallback_slug

    return {
        "slug": slug[:64],
        "question": question[:295],
        "options": [o[:98] for o in options],
        "correct_option_id": correct_id,
        "explanation": explanation[:195],
    }


def generate_daily_quiz(
    context_title: str = "",
    context_summary: str = "",
    db_path: Optional[Path] = None,
) -> Optional[Dict[str, Any]]:
    """Generate a unique technical quiz (LLM-authored or from curated bank) and record it in DB."""
    quiz_data: Optional[Dict[str, Any]] = None

    if context_title:
        prompt = QUIZ_PROMPT_TEMPLATE.format(
            title=context_title,
            summary=(context_summary or "")[:1500],
        )
        raw_out = None
        if LLM_PROVIDER == "nexusllm" or NEXUSLLM_API_KEY:
            raw_out = call_nexusllm_api(prompt)
        if not raw_out and (LLM_PROVIDER == "gemini" or GEMINI_API_KEY):
            raw_out = call_gemini_api(prompt)
        if raw_out:
            parsed = extract_json_object(raw_out)
            if parsed:
                cand = _sanitize_quiz(parsed, fallback_slug="quiz-daily-tech")
                if cand and not is_url_processed(f"quiz://{cand['slug']}", db_path=db_path):
                    quiz_data = cand

    if not quiz_data:
        for item in QUIZ_BANK:
            if not is_url_processed(f"quiz://{item['slug']}", db_path=db_path):
                quiz_data = _sanitize_quiz(item, fallback_slug=item["slug"])
                break

    if not quiz_data:
        return None

    record_fetched_article(
        url=f"quiz://{quiz_data['slug']}",
        source_name="Knowly Daily Quiz",
        original_title=quiz_data["question"],
        original_summary=quiz_data.get("explanation", ""),
        original_published="",
        db_path=db_path,
    )
    return quiz_data
