import json
import re
import time
import urllib.request
import urllib.error
from typing import Dict, Any, Optional, List
from .config import (
    LLM_PROVIDER,
    NEXUSLLM_BASE_URL,
    NEXUSLLM_API_KEY,
    NEXUSLLM_MODEL,
    GEMINI_API_KEY,
    GEMINI_MODEL
)
from .db import record_translation, get_recent_formats
from .post_formats import POST_FORMATS, classify_post_format

FA_PROMPT_TEMPLATE = """You are a Principal Systems Engineer and Chief Editor for "نولی" (Knowly - blog.knowly.ir), a premier Persian & English technical publication for senior DevOps, SRE, Linux, and Cloud Infrastructure Engineers.

Author a high-impact PERSIAN (`fa`) technical article and Telegram-ready summary in the specific format requested below.

Post Format: {format_label} ({post_format})
Format Structure Requirement:
{fa_structure}

Source Material:
- Source: {source_name}
- Original Title: {title}
- Original URL: {url}
- Source Content:
{summary}

STRICT EDITORIAL & QUALITY PRINCIPLES:
1. BAN GENERIC CLICHÉS: NEVER start with filler like "در دنیای امروز با پیشرفت فناوری" or "در این مقاله قصد داریم...". Start immediately with the technical reality, benchmark, or architectural problem.
2. ARCHITECTURAL DEPTH & RIGOR: Explain the "Why" and "How" under the hood. Include realistic YAML config, CLI commands, or comparison tables where appropriate.
3. PRESERVE CONCRETE DATA: Keep version numbers, latency percentiles (p95, p99), benchmarks, and CVE/KEP IDs from the source.
4. TERMINOLOGY: Keep standard English technical terms in parentheses on first mention in `content_markdown` (e.g., گذرگاه داده سریع (XDP), کنترل‌گروه (cgroup)).
5. CONTENT VOLUME: `content_markdown` must be 350-550 words in Persian with 3-4 structured `##` sections.
6. TELEGRAM-READY HOOK & EXTRAS:
   - `hook`: A punchy 1-2 sentence Persian opening hook for Telegram (no greeting, start with a sharp fact, metric, or question).
   - `telegram_bullets`: 3 ultra-concise Persian bullet points summarizing key takeaways (max 110 chars each).
   - `code_snippet`: One short, useful CLI command or 3-5 line YAML/config snippet related to the topic (optional, empty string if not applicable).
7. PODCAST AUDIO SCRIPT (`audio_script`, 420-650 words in Persian):
   - Conversational tech podcast narration on behalf of "پادکَست فنی نُولی" (NO personal names!).
   - Critical TTS spelling rules:
     * NEVER use raw English letters in `fa.audio_script` — phonetically transliterate technical terms («کوبرنتیز»، «داکر»، «لینوکس»، «اس‌آر‌ای»، «ای‌بی‌پی‌اف»، «سی‌پی‌یو»، «رم»).
     * ALWAYS write «پادکَست» with fatha on ک, «نُولی» with damme on ن, «گره»/«گره‌ها» for nodes (NEVER «نود»), «سِروِر», «کِلاستِر», «کانتِینِر», «دِواپس», «وب‌سایت بلاگ نُولی».
     * Short, flowing sentences with commas (،). NO markdown (`#`, `*`, backticks, parentheses).

Return ONLY a valid JSON object matching this exact structure:
{{
  "slug": "english-kebab-case-slug",
  "fa": {{
    "title": "عنوان جذاب، دقیق و مهندسی به زبان فارسی",
    "hook": "قلاب کوتاه ۱ تا ۲ جمله‌ای برای خط اول تلگرام",
    "description": "خلاصه دو جمله‌ای دقیق و فنی برای متادیتا",
    "categories": ["کوبرنتیز و ابری"],
    "tags": ["Tag1", "Tag2", "تگ۳"],
    "telegram_bullets": ["نکته اول", "نکته دوم", "نکته سوم"],
    "code_snippet": "kubectl get pods -A",
    "content_markdown": "متن کامل و ساختاریافته مقاله به زبان فارسی با تیترهای ## و کد/جدول",
    "audio_script": "متن کامل پادکَست فنی نُولی به زبان فارسی بدون هیچ حرف انگلیسی و بدون مارک‌داون"
  }}
}}
"""

EN_PROMPT_TEMPLATE = """You are a Principal Systems Engineer and Chief Editor for "Knowly" (blog.knowly.ir), a technical publication for senior DevOps, SRE, Linux, and Cloud Infrastructure Engineers.

Author a rigorous, deeply technical ENGLISH (`en`) article and podcast narration script from the source material below.

Post Format: {format_label_en} ({post_format})
Format Structure Requirement:
{en_structure}

Target Slug: {slug}
Persian Title Reference (for topic alignment): {fa_title}

Source Material:
- Source: {source_name}
- Original Title: {title}
- Original URL: {url}
- Source Content:
{summary}

REQUIREMENTS:
1. NO generic AI filler ("In today's fast-paced digital landscape..."). Start directly with the technical mechanism, bottleneck, or release impact.
2. `content_markdown`: 380-580 words in clean GitHub-flavored Markdown, with 3-4 `##` sections, concrete version numbers/metrics, and realistic CLI commands, YAML manifests, or a comparison table (especially for `battle`).
3. `audio_script`: 400-600 words of natural conversational spoken English for the "Knowly Engineering Podcast" (no personal names, no markdown symbols, no bullet lists, smooth spoken flow with 3 SRE takeaways).

Return ONLY a valid JSON object:
{{
  "en": {{
    "title": "Sharp Technical Title in English",
    "description": "Concise 1-2 sentence technical overview for SEO metadata",
    "categories": ["Cloud & Infrastructure"],
    "tags": ["Tag1", "Tag2", "Tag3"],
    "content_markdown": "Comprehensive technical article in English markdown...",
    "audio_script": "Conversational podcast narration script in plain spoken English..."
  }}
}}
"""

# Backward-compatible alias for any external imports
PROMPT_TEMPLATE = FA_PROMPT_TEMPLATE


def _is_valid_english_block(en_block: Any, fa_block: Optional[Dict[str, Any]] = None) -> bool:
    """Return True only if `en_block` is a real, sufficiently detailed English article."""
    if not isinstance(en_block, dict):
        return False
    title = (en_block.get("title") or "").strip()
    body = (en_block.get("content_markdown") or "").strip()
    if len(title) < 8 or len(body.split()) < 90:
        return False

    # Reject if Persian characters slipped into English body or title
    persian_chars_in_title = len(re.findall(r"[\u0600-\u06FF]", title))
    persian_chars_in_body = len(re.findall(r"[\u0600-\u06FF]", body))
    if persian_chars_in_title > 3 or persian_chars_in_body > len(body) * 0.1:
        return False

    # Reject if identical to FA body
    if fa_block and body == (fa_block.get("content_markdown") or "").strip():
        return False

    # Ensure meaningful ASCII English prose
    ascii_words = re.findall(r"\b[A-Za-z]{2,}\b", body)
    return len(ascii_words) >= 55


# TTS_KEEP_LATIN=true (Nexus route, voice-pipeline has its own Latin-aware G2P): the Persian audio
# script keeps English technical terms in Latin script instead of respelling them in Persian letters.
# Each pair is (text in PROMPT_TEMPLATE, replacement); with the flag off the template is untouched.
_KEEP_LATIN_PROMPT_EDITS = (
    (
        "NEVER use raw English letters in `fa.audio_script` — phonetically transliterate technical terms («کوبرنتیز»، «داکر»، «لینوکس»، «اس‌آر‌ای»، «ای‌بی‌پی‌اف»، «سی‌پی‌یو»، «رم»).",
        'Write English technical terms, product names and acronyms in `fa.audio_script` in their ORIGINAL LATIN spelling (e.g. "Kubernetes", "StatefulSet", "eBPF", "ClickHouse", "PostgreSQL", "SRE", "p99"). The speech engine reads Latin terms correctly. NEVER respell an English word with Persian letters (no «کانسایستانسی», «راگایان», «اوانتاال»): write "consistency", "revenue", "eventual". Only widely used loanwords with a standard Persian spelling stay Persian («پاد»، «کرنل»، «لینوکس»، «رم»، «هوش مصنوعی»).',
    ),
    ("بدون هیچ حرف انگلیسی و بدون مارک‌داون", "با اصطلاحات فنی انگلیسی به خط لاتین و بدون مارک‌داون"),
)


def _keep_latin_enabled() -> bool:
    import os

    return os.getenv("TTS_KEEP_LATIN", "false").strip().lower() in ("1", "true", "yes")


def build_prompt_template() -> str:
    """FA_PROMPT_TEMPLATE, adjusted for Latin-preserving TTS when TTS_KEEP_LATIN is on."""
    template = FA_PROMPT_TEMPLATE
    if not _keep_latin_enabled():
        return template
    for old, new in _KEEP_LATIN_PROMPT_EDITS:
        if old not in template:
            print(f"[Translator] TTS_KEEP_LATIN: prompt text not found, edit skipped: {old[:50]}...")
            continue
        # PROMPT_TEMPLATE goes through str.format(); keep braces in replacements literal.
        template = template.replace(old, new.replace("{", "{{").replace("}", "}}"))
    return template


def extract_json_object(raw_text: str) -> Optional[Dict[str, Any]]:
    """Robust JSON extraction from LLM response."""
    if not raw_text:
        return None

    cleaned = raw_text.strip()
    if "```" in cleaned:
        cleaned = re.sub(r'^```(?:json)?\s*', '', cleaned)
        cleaned = re.sub(r'```$', '', cleaned).strip()

    try:
        return json.loads(cleaned)
    except Exception:
        pass

    start = raw_text.find('{')
    end = raw_text.rfind('}')
    if start != -1 and end != -1 and end > start:
        candidate = raw_text[start:end + 1]
        try:
            return json.loads(candidate)
        except Exception:
            try:
                candidate_cleaned = re.sub(r'[\x00-\x1f\x7f-\x9f]', ' ', candidate)
                return json.loads(candidate_cleaned)
            except Exception:
                pass

    return None


def call_nexusllm_api(prompt: str, max_tokens: int = 4000) -> Optional[str]:
    """Call DariaSystem NexusLLM chat completions endpoint (OpenAI compatible)."""
    if not NEXUSLLM_API_KEY:
        return None

    base_urls = [NEXUSLLM_BASE_URL]
    if "api-nexusllm.dariasystem.com" in NEXUSLLM_BASE_URL:
        base_urls.append("http://192.168.0.200:8880/v1")
    elif "192.168.0.200" in NEXUSLLM_BASE_URL:
        base_urls.append("https://api-nexusllm.dariasystem.com/v1")

    payload = {
        "model": NEXUSLLM_MODEL,
        "messages": [
            {
                "role": "system",
                "content": (
                    "You are a Principal Systems Engineer and Chief Editor for Knowly bilingual tech publication. "
                    "Output ONLY a valid JSON object matching the exact requested schema."
                )
            },
            {
                "role": "user",
                "content": prompt
            }
        ],
        "max_tokens": max_tokens,
        "temperature": 0.3,
        "chat_template_kwargs": {"enable_thinking": False}
    }

    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))

    for base_url in base_urls:
        endpoint = f"{base_url}/chat/completions"
        for attempt in range(1, 4):
            req = urllib.request.Request(
                endpoint,
                data=json.dumps(payload).encode("utf-8"),
                headers={
                    "Authorization": f"Bearer {NEXUSLLM_API_KEY}",
                    "Content-Type": "application/json"
                }
            )

            try:
                with opener.open(req, timeout=120) as resp:
                    res_data = json.loads(resp.read().decode("utf-8"))
                    message = res_data["choices"][0]["message"]
                    content = message.get("content")
                    if content and content.strip():
                        return content
                    reasoning = message.get("reasoning")
                    if reasoning and "{" in reasoning and "}" in reasoning:
                        print("[Translator] Content was empty; using reasoning field as fallback...")
                        return reasoning
            except urllib.error.HTTPError as e:
                err_body = e.read().decode("utf-8", errors="ignore")
                print(f"[Translator] NexusLLM HTTP {e.code} (attempt {attempt}/3 at {base_url}): {err_body[:100]}")
                if e.code in (502, 503, 504) and attempt < 3:
                    time.sleep(3 * attempt)
                    continue
                break
            except Exception as e:
                print(f"[Translator] NexusLLM error (attempt {attempt}/3 at {base_url}): {e}")
                if attempt < 3:
                    time.sleep(2)
                    continue
                break

    return None


def call_gemini_api(prompt: str) -> Optional[str]:
    """Call Gemini API using google-genai SDK or direct REST API."""
    if not GEMINI_API_KEY:
        return None

    try:
        from google import genai
        from google.genai import types
        client = genai.Client(api_key=GEMINI_API_KEY)
        response = client.models.generate_content(
            model=GEMINI_MODEL,
            contents=prompt,
            config=types.GenerateContentConfig(response_mime_type="application/json")
        )
        return response.text
    except ImportError:
        pass
    except Exception as e:
        print(f"[Translator] google-genai SDK call error: {e}, attempting HTTP fallback...")

    endpoint = f"https://generativelanguage.googleapis.com/v1beta/models/{GEMINI_MODEL}:generateContent?key={GEMINI_API_KEY}"
    payload = {
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {"responseMimeType": "application/json"}
    }
    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(endpoint, data=data, headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            res_json = json.loads(resp.read().decode("utf-8"))
            return res_json["candidates"][0]["content"]["parts"][0]["text"]
    except Exception as e:
        print(f"[Translator] Gemini REST API call failed: {e}")
        return None


def _call_active_llm(prompt: str, max_tokens: int = 4000) -> Optional[Dict[str, Any]]:
    """Dispatch prompt to the configured LLM provider and extract JSON."""
    raw_output = None
    if LLM_PROVIDER == "nexusllm" or NEXUSLLM_API_KEY:
        raw_output = call_nexusllm_api(prompt, max_tokens=max_tokens)
    if not raw_output and (LLM_PROVIDER == "gemini" or GEMINI_API_KEY):
        raw_output = call_gemini_api(prompt)
    return extract_json_object(raw_output) if raw_output else None


def generate_mock_english_block(article: Dict[str, Any], post_format: str = "deep_dive") -> Dict[str, Any]:
    """Build a format-aware fallback English article block when LLM is unavailable."""
    title = article.get("title", "Modern Systems & Cloud Infrastructure Update")
    source_name = article.get("source_name", "Reference Source")
    url = article.get("url", "#")
    summary = (article.get("summary") or "Detailed engineering breakdown and system considerations.").strip()
    tags = article.get("default_tags", ["DevOps", "Infrastructure"])

    if post_format == "battle":
        en_body = f"""Architectural comparison and production trade-off evaluation inspired by **{source_name}**: {title}.

## Comparison Overview

| Criterion | Approach A (Traditional) | Approach B (Modern) |
| :--- | :--- | :--- |
| Tail Latency (p99) | Higher lock/context contention | Lower overhead under concurrency |
| Operational Complexity | Familiar tooling | Requires observability tuning |
| Production Fit | Standard workloads | High-throughput distributed clusters |

## Architectural Context

{summary}

## Production Decision Matrix

- Benchmark under realistic p99 concurrency before switching defaults.
- Verify observability metrics, failure modes, and rollback paths.
- Standardize configuration templates across staging and production clusters.

---
Original Source: [{title}]({url})
"""
    elif post_format == "war_story":
        en_body = f"""Production incident analysis and debugging workflow derived from **{source_name}**: {title}.

## Symptoms & Incident Scope

{summary}

## Investigation & Diagnostic Commands

```bash
kubectl get events --sort-by='.lastTimestamp' -A
dmesg -T | tail -n 30
```

## Root Cause & Permanent Guardrails

- Validate kernel and runtime limits before traffic spikes occur.
- Add proactive alerts for saturation signals and tail latency regressions.
- Document postmortem remediation steps in team runbooks.

---
Original Source: [{title}]({url})
"""
    elif post_format == "news_flash":
        en_body = f"""> **TL;DR:** Key engineering update reported by **{source_name}** regarding *{title}*.

## What Changed

{summary}

## Production Impact & Upgrade Checklist

- Review release notes and breaking configuration flags in staging first.
- Audit affected workloads, dependencies, and security boundaries.
- Schedule rolling cluster upgrades with automated health checks.

---
Original Source: [{title}]({url})
"""
    elif post_format == "howto":
        en_body = f"""Practical implementation guide based on **{source_name}**: {title}.

## Overview & Prerequisites

{summary}

## Step-by-Step Verification

```bash
# Verify cluster and runtime baseline before applying changes
kubectl version --short || uname -r
```

## Common Pitfalls & Best Practices

- Avoid applying tuning parameters without baseline p95/p99 telemetry.
- Validate configuration changes incrementally in canary environments.
- Automate repeatable checks in CI/CD pipelines.

---
Original Source: [{title}]({url})
"""
    else:
        en_body = f"""In-depth technical breakdown of architectural developments reported by **{source_name}**.

## Architecture & System Challenges

This article investigates "{title}". Modern distributed cloud platforms demand rigorous isolation, predictable resource consumption, and low tail latencies.

{summary}

## Key Takeaways for SRE & Platform Teams

- Processing overhead minimization and zero-copy data paths
- Hardened security boundaries and fine-grained observability
- Continuous deployment resilience and zero-downtime rolling upgrades

---
Original Source: [{title}]({url})
"""

    return {
        "title": f"{title}" if len(title) > 18 else f"Technical Deep-Dive: {title}",
        "description": f"Comprehensive engineering review of {title} for DevOps, SRE, and platform engineers.",
        "categories": ["Cloud & Infrastructure"],
        "tags": tags,
        "content_markdown": en_body,
        "audio_script": (
            f"Welcome to the Knowly Engineering Podcast. Today we examine {title}, reported by {source_name}. "
            f"{summary[:500]} "
            "When running distributed workloads in production, engineers should always benchmark tail latency, "
            "monitor memory and CPU saturation closely, and validate configuration changes incrementally in staging before rolling out to production."
        ),
    }


def generate_mock_translation(article: Dict[str, Any], post_format: str = "deep_dive") -> Dict[str, Any]:
    """Fallback bilingual generator when no LLM API is available."""
    title = article.get("title", "Modern Systems & Cloud Infrastructure Update")
    slug = re.sub(r'[^a-zA-Z0-9]+', '-', article.get("title", "tech-post")).strip('-').lower()[:45] or "tech-update"

    raw_summary = (article.get("summary") or "").strip()
    summary_is_english = bool(raw_summary) and len(re.findall(r'\b[A-Za-z]{3,}\b', raw_summary)) > len(raw_summary.split()) * 0.5

    fa_body = f"""تحلیل و بررسی عمیق آخرین تحولات فنی مطرح شده توسط **{article.get('source_name', 'منبع مرجع')}**.

## معماری و چالش‌های فنی

موضوع اصلی پیرامون «{title}» است. در سیستم‌های ابری توزیع‌شده مدرن، بهینه‌سازی منابع و ایزوله‌سازی کارآمد دغدغه بنیادین تیم‌های SRE است.

{'' if summary_is_english else raw_summary or 'این گزارش شامل بررسی معماری و بهبودهای فنی سرویس‌ها می‌باشد.'}

## نکات کلیدی برای تیم‌های دواپس

- بهینه‌سازی بار پردازشی و کاهش سربار I/O
- ارتقای الگوهای امنیتی و مانیتورینگ جامع
- استفاده از خطوط لوله مدرن CI/CD برای استقرار بدون توقف

---
منبع اصلی: [{title}]({article.get('url', '#')})
"""

    return {
        "slug": slug,
        "content_kind": post_format,
        "source_name": article.get("source_name", ""),
        "link": article.get("url", ""),
        "fa": {
            "title": f"گزارش فنی: {title}",
            "hook": f"بررسی نکات کلیدی {title} و تاثیر آن روی زیرساخت‌های پروداکشن.",
            "description": f"تحلیل و بررسی تحولات {title} از دیدگاه مهندسی نرم‌افزار و زیرساخت.",
            "categories": [article.get("source_category", "کوبرنتیز و ابری")],
            "tags": article.get("default_tags", ["DevOps", "Infrastructure"]),
            "content_markdown": fa_body,
        },
        "en": generate_mock_english_block(article, post_format=post_format),
    }


def _generate_english_via_llm(
    article: Dict[str, Any],
    slug: str,
    fa_title: str,
    post_format: str,
) -> Optional[Dict[str, Any]]:
    """Dedicated focused LLM call to guarantee a rich English post + audio script."""
    fmt_meta = POST_FORMATS.get(post_format, POST_FORMATS["deep_dive"])
    en_prompt = EN_PROMPT_TEMPLATE.format(
        format_label_en=fmt_meta["en_label"],
        post_format=post_format,
        en_structure=fmt_meta["en_structure"],
        slug=slug,
        fa_title=fa_title,
        source_name=article.get("source_name", "Technical Source"),
        title=article.get("title", ""),
        url=article.get("url", ""),
        summary=article.get("summary", ""),
    )
    en_resp = _call_active_llm(en_prompt, max_tokens=3200)
    if not en_resp:
        return None
    en_block = en_resp.get("en") if isinstance(en_resp.get("en"), dict) else en_resp
    if _is_valid_english_block(en_block):
        return en_block
    return None


def translate_article(article: Dict[str, Any], post_format: Optional[str] = None) -> Dict[str, Any]:
    """
    Generate bilingual (Persian & English) articles from source material
    with distinct structural models (`deep_dive`, `news_flash`, `battle`, `war_story`, `howto`).
    """
    if not post_format or post_format not in POST_FORMATS:
        recent_formats = get_recent_formats(limit=4)
        post_format = classify_post_format(article, recent_formats=recent_formats)

    fmt_meta = POST_FORMATS[post_format]
    print(f"[Translator] Selected post format: {post_format} ({fmt_meta['en_label']})")

    fa_prompt = build_prompt_template().format(
        format_label=fmt_meta["fa_label"],
        post_format=post_format,
        fa_structure=fmt_meta["fa_structure"],
        source_name=article.get("source_name", "Technical Source"),
        title=article.get("title", ""),
        url=article.get("url", ""),
        summary=article.get("summary", "")
    )

    result_json = None
    if LLM_PROVIDER in ("nexusllm", "gemini") or NEXUSLLM_API_KEY or GEMINI_API_KEY:
        print(f"[Translator] Generating Persian ({post_format}) via {LLM_PROVIDER}...")
        result_json = _call_active_llm(fa_prompt, max_tokens=4000)

    if not result_json:
        print("[Translator] Falling back to local bilingual adapter.")
        result_json = generate_mock_translation(article, post_format=post_format)

    slug = (result_json.get("slug") or "").strip()
    if not slug:
        slug = re.sub(r'[^a-zA-Z0-9]+', '-', article.get("title", "post")).strip('-').lower()[:45] or "tech-update"
    slug = re.sub(r'[^a-zA-Z0-9-]+', '-', slug).strip('-').lower() or "tech-update"

    source_name = article.get("source_name", "")
    link = article.get("url", "")

    if isinstance(result_json.get("fa"), dict):
        fa_block = result_json["fa"]
    else:
        fa_block = {
            "title": result_json.get("title", article.get("title", "")),
            "hook": result_json.get("hook", ""),
            "description": result_json.get("description", ""),
            "categories": result_json.get("categories", [article.get("source_category", "کوبرنتیز و ابری")]),
            "tags": result_json.get("tags", article.get("default_tags", ["DevOps"])),
            "telegram_bullets": result_json.get("telegram_bullets", []),
            "code_snippet": result_json.get("code_snippet", ""),
            "content_markdown": result_json.get("content_markdown", ""),
            "audio_script": result_json.get("audio_script", ""),
        }

    # Ensure English block is genuinely rich English — run dedicated EN call if missing/weak
    en_block = result_json.get("en")
    if not _is_valid_english_block(en_block, fa_block=fa_block):
        if LLM_PROVIDER in ("nexusllm", "gemini") or NEXUSLLM_API_KEY or GEMINI_API_KEY:
            print(f"[Translator] Generating dedicated English ({post_format}) article...")
            generated_en = _generate_english_via_llm(
                article=article,
                slug=slug,
                fa_title=fa_block.get("title", ""),
                post_format=post_format,
            )
            if generated_en:
                en_block = generated_en

    if not _is_valid_english_block(en_block, fa_block=fa_block):
        print("[Translator] Using structured English fallback block.")
        en_block = generate_mock_english_block(article, post_format=post_format)

    bilingual_data = {
        "slug": slug,
        "content_kind": post_format,
        "source_name": source_name,
        "link": link,
        "fa": fa_block,
        "en": en_block,
    }

    if "article_id" in article:
        record_translation(
            article_id=article["article_id"],
            translated_title=fa_block.get("title", ""),
            description=fa_block.get("description", ""),
            translated_content=fa_block.get("content_markdown", ""),
            slug=slug,
            tags=",".join(fa_block.get("tags", [])),
            categories=",".join(fa_block.get("categories", [])),
            content_kind=post_format,
        )

    return bilingual_data
