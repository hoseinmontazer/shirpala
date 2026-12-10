import re
import yaml
from pathlib import Path
from typing import Dict, Any, List, Optional

from .config import PIPELINE_DIR
from .db import is_url_processed, record_fetched_article, record_translation
from .translator import (
    LLM_PROVIDER,
    NEXUSLLM_API_KEY,
    NEXUSLLM_MODEL,
    GEMINI_API_KEY,
    GEMINI_MODEL,
    call_nexusllm_api,
    call_gemini_api,
    extract_json_object,
    _is_valid_english_block,
    _generate_english_via_llm,
    generate_mock_english_block,
)

ORIGINAL_TOPICS_FILE = PIPELINE_DIR / "original_topics.yaml"

ORIGINAL_PROMPT_TEMPLATE = """You are a Principal Systems Engineer and Chief Editor for "Knowly" (نولی - blog.knowly.ir), authoring an ORIGINAL, deeply technical, high-retention article and a 2-HOST PODCAST DIALOGUE (NOT a news repost).

Format: {kind_label}
Topic Title: {title}
Technical Angle: {angle}
Category: {category}
Tags: {tags}

REQUIREMENTS:
1. Write BOTH:
   - `fa`: Authoritative, vivid Persian technical article (`content_markdown`, 450-700 words, 3-4 `##` sections with real commands/YAML/tables/trade-offs).
   - `en`: Rigorous English technical article (`content_markdown`, 450-700 words).
   - `fa.hook`: A punchy 1-2 sentence Telegram opening hook (NO generic greetings! Start with a surprising number, real 3AM production pain, or sharp engineering question that makes engineers forward the post).
2. NO AI clichés ("در دنیای امروز", "In today's fast-paced world"). Start directly with the engineering reality.
3. TWO-HOST PODCAST DIALOGUE (`fa.audio_script` and `en.audio_script`, 500-750 words each):
   - Write a lively, natural back-and-forth conversation between TWO engineers:
     * `[HOST_A]:` (میزبان / معمار سیستم — curious, sharp, sets up the production dilemma)
     * `[HOST_B]:` (مهندس ارشد SRE — pragmatic, shares war-story details, benchmarks, and concrete commands)
   - Format EVERY spoken turn on its own line starting strictly with `[HOST_A]: ` or `[HOST_B]: ` (6 to 10 alternating turns total).
   - In `fa.audio_script`:
     * Use clean Persian + standard English technical words (e.g. Kubernetes, Docker, Nginx, Envoy, Redis, PostgreSQL, eBPF, cgroup, CPU, RAM, DNS, API, p99, Knowly, podcast).
     * CRITICAL: Keep standard English technical terms, commands and identifiers EXACTLY as written in English — never Persianize/transliterate them: SELECT FOR UPDATE, pg_stat_activity, wait_event_type, blocking PID, throttled periods, connection pool exhaustion, PgBouncer, MySQL, API gateway, latency sensitive, idle, duration, state, waiting. The speech normalizer converts these to correct Persian phonetics automatically.
     * Never invent personal names ("من فلانی هستم" forbidden).
     * Keep sentences crisp and conversational for natural speech synthesis.
     * Avoid markdown (`#`, `*`, backticks, parentheses) inside `audio_script`.

Return ONLY a valid JSON object:
{{
  "slug": "{slug}",
  "fa": {{
    "title": "عنوان جذاب و دقیق فارسی",
    "hook": "قلاب کوتاه ۱ تا ۲ جمله‌ای برای خط اول تلگرام",
    "description": "خلاصه دو جمله‌ای فنی برای متادیتا",
    "categories": ["{category}"],
    "tags": {tags_json},
    "content_markdown": "متن کامل و عمیق فارسی با جدول مقایسه یا دستورات دیباگ",
    "audio_script": "[HOST_A]: ...\n[HOST_B]: ...\n[HOST_A]: ..."
  }},
  "en": {{
    "title": "Sharp Technical Title in English",
    "description": "Two-sentence technical overview in English",
    "categories": ["Cloud & Infrastructure"],
    "tags": {tags_json},
    "content_markdown": "Full English deep-dive with commands/tables",
    "audio_script": "[HOST_A]: ...\n[HOST_B]: ...\n[HOST_A]: ..."
  }}
}}"""


def load_original_topics(file_path: Path = ORIGINAL_TOPICS_FILE) -> List[Dict[str, Any]]:
    if not file_path.exists():
        return []
    with open(file_path, "r", encoding="utf-8") as f:
        data = yaml.safe_load(f) or {}
    return data.get("topics", [])


def pick_next_original_topics(
    limit: int = 1,
    file_path: Path = ORIGINAL_TOPICS_FILE,
    db_path: Optional[Path] = None,
) -> List[Dict[str, Any]]:
    """Select up to `limit` unpublished original topics, alternating battle & war_story."""
    if limit <= 0:
        return []
    topics = load_original_topics(file_path)
    unused = [t for t in topics if not is_url_processed(f"original://{t['slug']}", db_path=db_path)]
    if not unused:
        return []

    battles = [t for t in unused if t.get("kind") == "battle"]
    wars = [t for t in unused if t.get("kind") == "war_story"]
    other = [t for t in unused if t.get("kind") not in ("battle", "war_story")]

    picked: List[Dict[str, Any]] = []
    buckets = [b for b in (battles, wars, other) if b]
    while len(picked) < limit and buckets:
        next_buckets = []
        for b in buckets:
            if len(picked) < limit and b:
                picked.append(b.pop(0))
            if b:
                next_buckets.append(b)
        buckets = next_buckets
    return picked


def _build_mock_original(topic: Dict[str, Any]) -> Dict[str, Any]:
    title = topic["title"]
    slug = topic["slug"]
    angle = topic.get("angle", "")
    category = topic.get("category", "معماری و زیرساخت")
    tags = topic.get("tags", ["DevOps", "SRE"])

    fa_script = (
        f"[HOST_A]: سلام به همه شنوندگان podcast فنی Knowly. امروز سراغ یکی از داغ‌ترین چالش‌های پروداکشن رفتیم: {title}.\n"
        f"[HOST_B]: دقیقاً، خیلی از تیم‌ها اینجا به خاطر تصمیم‌های عجولانه دچار مشکل می‌شوند. {angle}\n"
        f"[HOST_A]: پس در عمل چه معیاری باید مبنای انتخاب یا دیباگ باشد؟\n"
        f"[HOST_B]: همیشه قبل از تغییر معماری، متریک‌های p99، مصرف RAM و رفتار سیستم زیر بار واقعی را اندازه بگیرید و گام‌به‌گام تست کنید."
    )
    en_script = (
        f"[HOST_A]: Welcome to the Knowly engineering podcast. Today we examine {slug.replace('-', ' ')}.\n"
        f"[HOST_B]: In production, teams hit bottlenecks when defaults go unchecked. Always measure p99 latency and memory before tuning."
    )
    return {
        "slug": slug,
        "fa": {
            "title": title,
            "hook": f"در سیستم‌های پرترافیک، یک انتخاب اشتباه در این بخش می‌تواند کل سرویس را به زانو درآورد: {title}",
            "description": f"تحلیل عملیاتی و اختصاصی {title} برای مهندسان زیرساخت و SRE.",
            "categories": [category],
            "tags": tags,
            "content_markdown": f"## مسئله اصلی در پروداکشن\n\n{angle}\n\n## جمع‌بندی عملیاتی\n\nپایش مستمر متریک‌ها و تست بار واقعی پیش از اعمال تغییر در پروداکشن ضروری است.",
            "audio_script": fa_script,
        },
        "en": {
            "title": slug.replace("-", " ").title(),
            "description": f"Production engineering deep dive on {slug.replace('-', ' ')}.",
            "categories": ["Cloud & Infrastructure"],
            "tags": tags,
            "content_markdown": f"## Production Reality\n\n{angle}\n\n## Key Takeaways\n\nAlways benchmark under realistic load and monitor p99 latency.",
            "audio_script": en_script,
        },
    }


def generate_original_post(topic: Dict[str, Any], db_path: Optional[Path] = None) -> Dict[str, Any]:
    """Generate a bilingual original post + 2-host dialogue script from a topic definition."""
    import json

    slug = topic["slug"]
    synthetic_url = f"original://{slug}"
    kind = topic.get("kind", "battle")
    kind_label = "Architecture Trade-off Battle (A vs B)" if kind == "battle" else "Production 3AM War Story & Debug Lab"

    article_id = record_fetched_article(
        url=synthetic_url,
        source_name=topic.get("source_name", "Knowly Original"),
        original_title=topic["title"],
        original_summary=topic.get("angle", ""),
        original_published="",
        db_path=db_path,
    )

    prompt = ORIGINAL_PROMPT_TEMPLATE.format(
        kind_label=kind_label,
        title=topic["title"],
        angle=topic.get("angle", ""),
        category=topic.get("category", "معماری و زیرساخت"),
        tags=", ".join(topic.get("tags", [])),
        tags_json=json.dumps(topic.get("tags", ["DevOps", "SRE"]), ensure_ascii=False),
        slug=slug,
    )

    result_json = None
    if LLM_PROVIDER == "nexusllm" or (not result_json and NEXUSLLM_API_KEY):
        print(f"[OriginalGen] Using NexusLLM ({NEXUSLLM_MODEL}) for '{slug}'...")
        raw = call_nexusllm_api(prompt)
        if raw:
            result_json = extract_json_object(raw)

    if not result_json and (LLM_PROVIDER == "gemini" or GEMINI_API_KEY):
        print(f"[OriginalGen] Using Gemini ({GEMINI_MODEL}) for '{slug}'...")
        raw = call_gemini_api(prompt)
        if raw:
            result_json = extract_json_object(raw)

    if not result_json:
        print("[OriginalGen] Falling back to local original post template.")
        result_json = _build_mock_original(topic)

    fa_block = result_json.get("fa", {})
    en_block = result_json.get("en", {})
    out_slug = re.sub(r"[^a-zA-Z0-9-]+", "-", result_json.get("slug", slug)).strip("-").lower() or slug

    # Guarantee valid, rich English article even if the bilingual JSON omitted or truncated `en`
    if not _is_valid_english_block(en_block, fa_block=fa_block):
        synth_article = {
            "title": topic["title"],
            "summary": topic.get("angle", ""),
            "source_name": topic.get("source_name", "Knowly Original"),
            "url": "",
            "default_tags": topic.get("tags", ["DevOps", "SRE"]),
        }
        if LLM_PROVIDER in ("nexusllm", "gemini") or NEXUSLLM_API_KEY or GEMINI_API_KEY:
            print(f"[OriginalGen] Generating dedicated English original article for '{out_slug}'...")
            generated_en = _generate_english_via_llm(
                article=synth_article,
                slug=out_slug,
                fa_title=fa_block.get("title", topic["title"]),
                post_format=kind if kind in ("battle", "war_story", "howto", "news_flash", "deep_dive") else "deep_dive",
            )
            if generated_en:
                en_block = generated_en
        if not _is_valid_english_block(en_block, fa_block=fa_block):
            en_block = generate_mock_english_block(synth_article, post_format=kind)

    bilingual_data = {
        "slug": out_slug,
        "source_name": topic.get("source_name", "Knowly Original"),
        "link": "",
        "content_kind": kind,
        "fa": fa_block,
        "en": en_block,
    }

    record_translation(
        article_id=article_id,
        translated_title=fa_block.get("title", topic["title"]),
        description=fa_block.get("description", ""),
        translated_content=fa_block.get("content_markdown", ""),
        slug=out_slug,
        tags=",".join(fa_block.get("tags", [])),
        categories=",".join(fa_block.get("categories", [])),
        content_kind=kind,
        db_path=db_path,
    )

    bilingual_data["article_id"] = article_id
    return bilingual_data
