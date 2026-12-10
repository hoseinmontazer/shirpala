"""
Post format taxonomy, classification, and diversity rotation for Shirpala/Knowly.

Supported formats (`content_kind`):
  - deep_dive  : Architectural deep-dive & internals analysis
  - news_flash : Concise breaking tech/security/release radar
  - battle     : Side-by-side comparison & trade-off matrix (A vs B)
  - war_story  : Production incident postmortem & debugging narrative
  - howto      : Practical step-by-step guide & command/YAML cheat sheet
"""

import re
from typing import Dict, Any, List, Optional

POST_FORMATS: Dict[str, Dict[str, Any]] = {
    "deep_dive": {
        "fa_label": "تحلیل عمیق معماری",
        "en_label": "Architecture Deep-Dive",
        "emoji": "🔬",
        "telegram_header": "🔬 <b>کالبدشکافی معماری | تحلیل عمیق</b>",
        "fa_structure": (
            "ساختار «تحلیل عمیق معماری»: "
            "۱) تشریح چالش یا گلوگاه معماری در سیستم‌های قبلی، "
            "۲) بررسی عمیق مکانیزم داخلی (under the hood) و جریان داده، "
            "۳) داده‌ها/بنچمارک‌ها یا نمونه YAML/کد واقعی، "
            "۴) ۳ نکته عملیاتی برای تیم‌های SRE."
        ),
        "en_structure": (
            "Structure as an 'Architecture Deep-Dive': "
            "1) Prior architectural bottleneck, 2) Under-the-hood mechanics & data flow, "
            "3) Benchmarks/metrics & realistic config/code snippet, 4) 3 SRE production takeaways."
        ),
    },
    "news_flash": {
        "fa_label": "رادار فناوری و خبر فنی",
        "en_label": "Tech Radar & Release",
        "emoji": "⚡",
        "telegram_header": "⚡ <b>رادار فناوری نولی | خبر و آپدیت مهم</b>",
        "fa_structure": (
            "ساختار «رادار فناوری و خبر سریع»: "
            "۱) خلاصه فوری TL;DR در ابتدای مقاله (۳ خط)، "
            "۲) دقیقاً چه چیزی تغییر کرده یا چه نسخه‌ای/آسیب‌پذیری‌ای منتشر شده، "
            "۳) تاثیر مستقیم روی کلاسترها و سرویس‌های پروداکشن، "
            "۴) چک‌لیست اقدام سریع و ارتقا (Upgrade / Mitigation)."
        ),
        "en_structure": (
            "Structure as a 'Tech Radar & Release Brief': "
            "1) Crisp TL;DR summary box at the top, 2) Exactly what changed / released / patched, "
            "3) Production cluster impact, 4) Immediate upgrade or mitigation checklist."
        ),
    },
    "battle": {
        "fa_label": "نبرد معماری و مقایسه",
        "en_label": "Architecture Battle",
        "emoji": "⚔️",
        "telegram_header": "⚔️ <b>نبرد معماری | مقایسه فنی و انتخاب در پروداکشن</b>",
        "fa_structure": (
            "ساختار «نبرد معماری و مقایسه فنی»: "
            "۱) معرفی دو رویکرد یا ابزار رقیب و زمین نبرد، "
            "۲) جدول مقایسه Markdown با معیارهای واقعی (معماری، مصرف منابع، کارایی، پیچیدگی عملیاتی)، "
            "۳) مزایا و محدودیت‌های هر گزینه زیر بار واقعی، "
            "۴) ماتریس تصمیم‌گیری («چه زمانی کدام را انتخاب کنیم؟»)."
        ),
        "en_structure": (
            "Structure as an 'Architecture Trade-off Battle': "
            "1) Frame the competing approaches, 2) Include a Markdown comparison table "
            "(Latency, Resource Footprint, Complexity, Best Fit), 3) Trade-offs under load, "
            "4) Clear decision matrix on when to pick each."
        ),
    },
    "war_story": {
        "fa_label": "کالبدشکافی خرابی پروداکشن",
        "en_label": "Production War Story",
        "emoji": "🔥",
        "telegram_header": "🔥 <b>پرونده خرابی ساعت ۳ صبح | کالبدشکافی پروداکشن</b>",
        "fa_structure": (
            "ساختار «گزارش حادثه و دیباگ پروداکشن»: "
            "۱) علائم بحران (Symptom) و تاثیر روی کاربران/متریک‌ها، "
            "۲) مسیر دیباگ گام‌به‌گام با دستورات واقعی لینوکس/کوبرنتیز، "
            "۳) علت ریشه‌ای (Root Cause) در کرنل یا شبکه یا کانتینر، "
            "۴) پچ نهایی و چک‌لیست پیشگیری از تکرار."
        ),
        "en_structure": (
            "Structure as a 'Production Incident Postmortem': "
            "1) Alert & symptoms in production, 2) Step-by-step debugging workflow with real CLI commands, "
            "3) Root cause under the hood, 4) Permanent fix & prevention guardrails."
        ),
    },
    "howto": {
        "fa_label": "راهنمای عملی و تقلب‌نامه",
        "en_label": "Hands-on Cheat Sheet",
        "emoji": "🛠",
        "telegram_header": "🛠 <b>راهنمای عملی و تقلب‌نامه (Cheat Sheet)</b>",
        "fa_structure": (
            "ساختار «راهنمای عملی و تقلب‌نامه مهندسی»: "
            "۱) پیش‌نیازها و کاربرد عملی، "
            "۲) پیاده‌سازی گام‌به‌گام با دستورات آماده کپی و فایل‌های پیکربندی (YAML/CLI)، "
            "۳) تله‌های رایج (Common Pitfalls) و نکات بهینه‌سازی، "
            "۴) خلاصه دستورات کلیدی در انتها."
        ),
        "en_structure": (
            "Structure as a 'Practical Guide & Cheat Sheet': "
            "1) Prerequisites & real-world use case, 2) Step-by-step implementation with copy-pasteable "
            "commands/YAML, 3) Common production pitfalls, 4) Quick command reference summary."
        ),
    },
}

ALL_FORMAT_KEYS = list(POST_FORMATS.keys())

_FORMAT_KEYWORDS: List[tuple] = [
    ("battle", re.compile(r"\b(vs\.?|versus|compare|comparison|benchmark|better than|alternative|trade-?off)\b", re.I)),
    ("war_story", re.compile(r"\b(outage|postmortem|incident|oom|oomkill|debugging|crash|memory leak|deadlock|use-after-free|bug|failure|downtime|latency spike)\b", re.I)),
    ("news_flash", re.compile(r"\b(cve-\d+|vulnerability|security|advisory|released|announcing|ga\b|generally available|deprecat|v\d+\.\d+)\b", re.I)),
    ("howto", re.compile(r"\b(how to|guide|tutorial|step-by-step|migrating|migration|setup|configure|cheat ?sheet|best practices)\b", re.I)),
]


def classify_post_format(
    article: Dict[str, Any],
    recent_formats: Optional[List[str]] = None,
) -> str:
    """
    Pick the best post format for an article while promoting variety across recent posts.
    If the article strongly matches a specific pattern, respect it unless it's already
    over-represented; otherwise rotate through underrepresented formats.
    """
    explicit = (article.get("content_kind") or "").strip().lower()
    if explicit in POST_FORMATS:
        return explicit

    text = f"{article.get('title', '')} {article.get('summary', '')[:700]}"
    matched: List[str] = []
    for fmt, pattern in _FORMAT_KEYWORDS:
        if pattern.search(text):
            matched.append(fmt)

    recent = [r for r in (recent_formats or []) if r in POST_FORMATS]
    last_fmt = recent[0] if recent else None

    if matched:
        # Prefer a matched format that isn't identical to the immediately previous post
        for fmt in matched:
            if fmt != last_fmt:
                return fmt
        return matched[0]

    # No strong keyword lock: rotate away from recent formats so the feed stays diverse
    rotation = ["deep_dive", "howto", "news_flash", "war_story", "battle"]
    for fmt in rotation:
        if fmt not in recent[:2]:
            return fmt
    for fmt in rotation:
        if fmt != last_fmt:
            return fmt
    return "deep_dive"
