import os
import re
import html
import requests
from pathlib import Path
from typing import Dict, Any, Optional, Union, List, Tuple
from .config import (
    BASE_DIR,
    TELEGRAM_ENABLED,
    TELEGRAM_BOT_TOKEN,
    TELEGRAM_CHANNEL_ID,
    TELEGRAM_SEND_AUDIO,
    TELEGRAM_PROXY,
    SITE_BASE_URL,
    AUDIO_OUTPUT_DIR,
    get_outbound_proxies,
)

def _get_proxies() -> Optional[Dict[str, str]]:
    """Resolve proxy configuration for Telegram requests."""
    proxy = TELEGRAM_PROXY or os.getenv("HTTPS_PROXY") or os.getenv("HTTP_PROXY") or os.getenv("ALL_PROXY")
    if proxy:
        return {"http": proxy, "https": proxy}
    return None

def _format_hashtags(tags: List[str]) -> str:
    """Format tags as Telegram hashtags."""
    formatted = []
    for tag in tags:
        t = tag.strip().replace(" ", "_").replace("-", "_")
        # Remove special characters from hashtag
        t = re.sub(r'[^\w\u0600-\u06FF]', '', t)
        if t and not t.isdigit():
            formatted.append(f"#{t}")
    return " ".join(formatted[:6])

def _extract_key_highlights(content_markdown: str, max_items: int = 3) -> List[str]:
    """Extract up to `max_items` concise section headings or bullet takeaways for Telegram."""
    if not content_markdown:
        return []
    highlights: List[str] = []
    for line in content_markdown.splitlines():
        s = line.strip()
        if s.startswith("## "):
            heading = re.sub(r"[#*_`]+", "", s[3:]).strip()
            if 8 <= len(heading) <= 90:
                highlights.append(heading)
        if len(highlights) >= max_items:
            break
    return highlights


def _download_image_bytes(image_url: str, timeout: int = 12) -> Optional[Tuple[bytes, str, str]]:
    """Download an article image safely (via proxy if configured) so Telegram does not fail."""
    if not image_url or not image_url.startswith(("http://", "https://")):
        return None
    proxies = get_outbound_proxies()
    attempts = [proxies, None] if proxies else [None]
    for px in attempts:
        try:
            resp = requests.get(
                image_url,
                headers={"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36"},
                proxies=px,
                timeout=timeout,
            )
            ctype = (resp.headers.get("content-type") or "").split(";")[0].strip().lower()
            if resp.status_code == 200 and ctype.startswith("image/") and 2048 <= len(resp.content) <= 10 * 1024 * 1024:
                ext = "png" if "png" in ctype else ("webp" if "webp" in ctype else "jpg")
                return resp.content, f"cover.{ext}", ctype
        except Exception as e:
            print(f"[Telegram] ⚠️ Could not download article image: {e}")
    return None


from .cover_generator import (
    COVERS_DIR,
    _download_and_save_source_image,
    generate_branded_cover,
    resolve_post_covers,
)


def _generate_cover_image(title: str, tags: list, out_path: Path, post_format: str = "deep_dive", lang: str = "fa") -> bool:
    """Delegate cover card rendering to pipeline.cover_generator."""
    return generate_branded_cover(
        title=title,
        tags=tags or [],
        out_path=out_path,
        post_format=post_format,
        lang=lang,
    )


def _resolve_cover_for_post(
    title: str,
    tags: list,
    slug: str,
    post_format: str = "deep_dive",
    lang: str = "fa",
    source_name: str = "",
) -> Optional[Tuple[bytes, str, str]]:
    """Get (bytes, filename, content-type) for the post visual."""
    suffix = "-en" if lang == "en" else ""
    cache_path = COVERS_DIR / f"{slug}{suffix}.jpg"
    if cache_path.exists() and cache_path.stat().st_size > 1000:
        try:
            return cache_path.read_bytes(), cache_path.name, "image/jpeg"
        except OSError:
            pass
    if generate_branded_cover(
        title=title or "",
        tags=tags or [],
        out_path=cache_path,
        post_format=post_format,
        lang=lang,
        source_name=source_name,
    ):
        try:
            return cache_path.read_bytes(), cache_path.name, "image/jpeg"
        except OSError:
            pass
    return None


def _resolve_default_cover_path() -> Optional[Path]:
    """Locate a local site cover image to attach as audio thumbnail."""
    for rel in (
        BASE_DIR / "blog" / "static" / "images" / "avatar.jpg",
        BASE_DIR / "blog" / "images" / "tn.png",
        BASE_DIR / "blog" / "static" / "images" / "N90.jpg",
    ):
        if rel.exists() and rel.stat().st_size > 1000:
            return rel
    return None


def _try_send_as_voice(
    audio_file_path: Path,
    caption: str,
    base_api: str,
    proxies: Optional[Dict[str, str]],
    downloaded_image: Optional[Tuple[bytes, str, str]],
) -> bool:
    """Fallback: send the podcast as a Telegram voice message (sendVoice).

    Telegram only accepts OGG/Opus for voice messages — MP3 files are rejected.
    If ffmpeg is available in the container, transcode first; otherwise skip
    gracefully (the caller already fell back to a text message).
    """
    import shutil
    import subprocess
    import tempfile

    if not shutil.which("ffmpeg"):
        print("[Telegram] ⚠️ Voice fallback skipped: ffmpeg not available in container.")
        return False

    ogg_path: Optional[Path] = None
    try:
        with tempfile.NamedTemporaryFile(suffix=".ogg", delete=False) as tmp:
            ogg_path = Path(tmp.name)
        subprocess.run(
            ["ffmpeg", "-y", "-loglevel", "error", "-i", str(audio_file_path),
             "-acodec", "libopus", "-vn", "-b:a", "48k", str(ogg_path)],
            check=True, timeout=120,
        )
        with open(ogg_path, "rb") as f:
            resp = requests.post(
                f"{base_api}/sendVoice",
                data={
                    "chat_id": TELEGRAM_CHANNEL_ID,
                    "caption": caption,
                    "parse_mode": "HTML",
                },
                files={"voice": (audio_file_path.stem + ".ogg", f, "audio/ogg")},
                proxies=proxies,
                timeout=120,
            )
        result = resp.json()
        if result.get("ok"):
            print(f"[Telegram] ✅ Voice message sent to channel {TELEGRAM_CHANNEL_ID}!")
            return True
        print(f"[Telegram] ⚠️ sendVoice API returned error: {result.get('description')}")
        return False
    except Exception as e:
        print(f"[Telegram] ⚠️ Voice fallback error: {e}")
        return False
    finally:
        if ogg_path and ogg_path.exists():
            try:
                ogg_path.unlink()
            except OSError:
                pass


def _build_telegram_caption(
    title: str,
    description: str,
    slug: str,
    tags: List[str],
    is_podcast: bool = True,
    highlights: Optional[List[str]] = None,
    hook: Optional[str] = None,
    content_kind: Optional[str] = None,
    telegram_bullets: Optional[List[str]] = None,
    code_snippet: Optional[str] = None,
) -> str:
    """Construct an engaging, format-specific HTML message for Telegram."""
    fa_url = f"{SITE_BASE_URL}/fa/posts/{slug}/"
    en_url = f"{SITE_BASE_URL}/en/posts/{slug}/"
    hashtags = _format_hashtags(tags)
    channel_display = TELEGRAM_CHANNEL_ID if TELEGRAM_CHANNEL_ID.startswith("@") else "کانال نولی (Knowly)"

    kind = (content_kind or "").strip().lower()
    if not kind:
        kind = "deep_dive" if is_podcast else "news_flash"

    hook_clean = html.escape(hook.strip()) if (hook and hook.strip()) else ""
    items = [b.strip() for b in (telegram_bullets or []) if b and b.strip()][:3]
    if not items and highlights:
        items = highlights[:3]

    def _clamp(render_fn, desc_val: str) -> str:
        out = render_fn(desc_val, True)
        if len(out) > 1020:
            out = render_fn(desc_val, False)
        if len(out) > 1020 and len(desc_val) > 60:
            excess = len(out) - 1005
            trimmed = desc_val[: max(40, len(desc_val) - excess)].rstrip() + "..."
            out = render_fn(trimmed, False)
        if len(out) > 1020:
            out = out[:1017] + "..."
        return out

    # Format 1: Architecture Battle (A vs B)
    if kind == "battle":
        header = "⚔️ <b>نبرد معماری و مقایسه فنی (کدام برنده است؟)</b>"
        hook_line = f"💡 <i>{hook_clean}</i>\n\n" if hook_clean else ""
        bullets_str = "\n".join(f"🆚 {html.escape(b)}" for b in items)
        extra_base = f"\n\n📊 <b>محورهای نبرد:</b>\n{bullets_str}" if bullets_str else ""

        def _render_battle(d: str, include_extra: bool) -> str:
            extra = extra_base if include_extra else ""
            return (
                f"{header}\n\n"
                f"{hook_line}"
                f"📌 <b>{html.escape(title)}</b>\n\n"
                f"📝 {html.escape(d)}{extra}\n\n"
                f"💬 <i>شما در پروداکشن کدام گزینه را انتخاب می‌کنید؟</i>\n"
                f"🔗 <a href=\"{fa_url}\">جدول مقایسه (فارسی)</a> | <a href=\"{en_url}\">English Battle</a>\n\n"
                f"🏷 {hashtags}\n📡 {channel_display}"
            )
        return _clamp(_render_battle, description)

    # Format 2: 3AM Production War Story (Postmortem)
    if kind == "war_story":
        header = "🔥 <b>پرونده خرابی ساعت ۳ صبح | Postmortem</b>"
        symptom = hook_clean or html.escape(description)
        bullets_str = "\n".join(f"🔍 {html.escape(b)}" for b in items)
        extra_base = f"\n\n🧩 <b>ردپای دیباگ:</b>\n{bullets_str}" if bullets_str else ""

        def _render_war(d: str, include_extra: bool) -> str:
            extra = extra_base if include_extra else ""
            return (
                f"{header}\n\n"
                f"📌 <b>{html.escape(title)}</b>\n\n"
                f"🚨 <b>سناریوی بحران:</b> {symptom}\n"
                f"🛠 <b>تحلیل و راه‌حل:</b> {html.escape(d)}{extra}\n\n"
                f"🔗 <a href=\"{fa_url}\">کالبدشکافی کامل (فارسی)</a> | <a href=\"{en_url}\">English Postmortem</a>\n\n"
                f"🏷 {hashtags}\n📡 {channel_display}"
            )
        return _clamp(_render_war, description)

    # Format 3: Tech Radar / News Flash
    if kind == "news_flash":
        header = "⚡ <b>رادار فناوری نولی | آپدیت و خبر مهم</b>"
        bullets_str = "\n".join(f"🔸 {html.escape(b)}" for b in items)
        extra_base = f"\n\n📌 <b>چرا مهم است؟</b>\n{bullets_str}" if bullets_str else ""
        hook_line = f"💬 <i>{hook_clean}</i>\n\n" if hook_clean else ""

        def _render_news(d: str, include_extra: bool) -> str:
            extra = extra_base if include_extra else ""
            return (
                f"{header}\n\n"
                f"📰 <b>{html.escape(title)}</b>\n\n"
                f"{hook_line}"
                f"📋 {html.escape(d)}{extra}\n\n"
                f"🌐 <a href=\"{fa_url}\">گزارش کامل فارسی</a> | <a href=\"{en_url}\">English Brief</a>\n\n"
                f"🏷 {hashtags}\n📡 {channel_display}"
            )
        return _clamp(_render_news, description)

    # Format 4: Hands-on Guide & Cheat Sheet
    if kind == "howto":
        header = "🛠 <b>راهنمای عملی و تقلب‌نامه (Cheat Sheet)</b>"
        snip = (code_snippet or "").strip()
        if snip:
            extra_base = f"\n\n💻 <b>دستور/پیکربندی کلیدی:</b>\n<pre><code>{html.escape(snip[:240])}</code></pre>"
        elif items:
            bullets_str = "\n".join(f"✅ {html.escape(b)}" for b in items)
            extra_base = f"\n\n📋 <b>گام‌های کلیدی:</b>\n{bullets_str}"
        else:
            extra_base = ""

        def _render_howto(d: str, include_extra: bool) -> str:
            extra = extra_base if include_extra else ""
            return (
                f"{header}\n\n"
                f"📌 <b>{html.escape(title)}</b>\n\n"
                f"📝 {html.escape(d)}{extra}\n\n"
                f"📖 <a href=\"{fa_url}\">آموزش گام‌به‌گام (فارسی)</a> | <a href=\"{en_url}\">English Guide</a>\n\n"
                f"🏷 {hashtags}\n📡 {channel_display}"
            )
        return _clamp(_render_howto, description)

    # Format 5 (Default): Deep-Dive Architecture & Podcast
    header = "🔬 <b>پادکست و تحلیل عمیق معماری نولی</b>" if is_podcast else "🔬 <b>تحلیل عمیق معماری | Knowly</b>"
    hook_block = f"💡 <i>{hook_clean}</i>\n\n" if hook_clean else ""
    num_emojis = ["1️⃣", "2️⃣", "3️⃣"]
    highlights_block = ""
    if items:
        bullet_lines = "\n".join(f"{num_emojis[idx]} {html.escape(h)}" for idx, h in enumerate(items[:3]))
        highlights_block = f"\n\n🧭 <b>سرفصل‌های کلیدی:</b>\n{bullet_lines}"

    def _render_deep(d: str, include_extra: bool) -> str:
        extra = highlights_block if include_extra else ""
        return (
            f"{hook_block}"
            f"{header}\n\n"
            f"📌 <b>{html.escape(title)}</b>\n\n"
            f"📝 {html.escape(d)}{extra}\n\n"
            f"🌐 <b>مطالعه مقاله و کدهای معماری:</b>\n"
            f"🔗 <a href=\"{fa_url}\">نسخه فارسی در وب‌سایت</a>\n"
            f"🇬🇧 <a href=\"{en_url}\">English Architecture Deep-Dive</a>\n\n"
            f"🏷 {hashtags}\n📡 {channel_display}"
        )

    return _clamp(_render_deep, description)

def broadcast_to_telegram(
    post_data: Dict[str, Any],
    audio_urls: Optional[Dict[str, Optional[str]]] = None,
    slug: Optional[str] = None,
    image_url: Optional[str] = None,
    cover_image: Optional[Tuple[bytes, str, str]] = None,
) -> bool:
    """
    Broadcast a newly published article and its media (image + podcast audio) to Telegram.
    Respects TELEGRAM_ENABLED and gracefully handles proxies and network conditions.
    """
    if not TELEGRAM_ENABLED:
        print("[Telegram] Telegram broadcast is currently disabled (TELEGRAM_ENABLED=false).")
        return True

    if not TELEGRAM_BOT_TOKEN or not TELEGRAM_CHANNEL_ID:
        print("[Telegram] ⚠️ TELEGRAM_BOT_TOKEN or TELEGRAM_CHANNEL_ID is not configured in .env.")
        return False

    slug_val = slug or post_data.get("slug", "post")

    # Extract Persian post metadata (preferred) or general
    fa_data = post_data.get("fa", post_data)
    title = fa_data.get("title", "مقاله جدید نولی")
    description = fa_data.get("description", "")
    tags = fa_data.get("tags", [])
    hook = fa_data.get("hook", "")
    telegram_bullets = fa_data.get("telegram_bullets") or []
    code_snippet = fa_data.get("code_snippet") or ""
    content_kind = post_data.get("content_kind", "")
    highlights = _extract_key_highlights(fa_data.get("content_markdown", ""))

    proxies = _get_proxies()
    base_api = f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}"

    # Check for local Persian audio file
    audio_file_path: Optional[Path] = None
    if TELEGRAM_SEND_AUDIO:
        candidate_fa = AUDIO_OUTPUT_DIR / f"{slug_val}-fa.mp3"
        if candidate_fa.exists() and candidate_fa.stat().st_size > 1000:
            audio_file_path = candidate_fa
        elif audio_urls and audio_urls.get("fa"):
            # Check if relative path points to local static folder
            rel = audio_urls["fa"].lstrip("/")
            local_cand = BASE_DIR / "blog" / "static" / rel
            if local_cand.exists():
                audio_file_path = local_cand

    downloaded_image = cover_image
    if downloaded_image is None and image_url:
        downloaded_image = _download_image_bytes(image_url)
    if downloaded_image is None:
        downloaded_image = _resolve_cover_for_post(
            title, tags, slug_val, post_format=content_kind or "deep_dive", lang="fa"
        )
    photo_sent = False

    # 1. Send Photo card first if article has a visual/diagram image
    if downloaded_image:
        img_bytes, img_name, img_ctype = downloaded_image
        photo_caption = _build_telegram_caption(
            title,
            description,
            slug_val,
            tags,
            is_podcast=False,
            highlights=highlights,
            hook=hook,
            content_kind=content_kind,
            telegram_bullets=telegram_bullets,
            code_snippet=code_snippet,
        )
        print(f"[Telegram] Uploading article visual to channel ({TELEGRAM_CHANNEL_ID}): {img_name}...")
        try:
            resp = requests.post(
                f"{base_api}/sendPhoto",
                data={
                    "chat_id": TELEGRAM_CHANNEL_ID,
                    "caption": photo_caption,
                    "parse_mode": "HTML",
                },
                files={"photo": (img_name, img_bytes, img_ctype)},
                proxies=proxies,
                timeout=45,
            )
            result = resp.json()
            if result.get("ok"):
                print(f"[Telegram] ✅ Sent visual article card to {TELEGRAM_CHANNEL_ID}!")
                photo_sent = True
            else:
                print(f"[Telegram] ⚠️ sendPhoto API returned error: {result.get('description')}")
        except Exception as e:
            print(f"[Telegram] ⚠️ Error sending photo: {e}")

    # 2. Send Audio (short podcast caption if photo already sent, full caption otherwise) + thumbnail
    if audio_file_path and audio_file_path.exists():
        if photo_sent:
            fa_url = f"{SITE_BASE_URL}/fa/posts/{slug_val}/"
            caption = f"🎧 <b>نسخه صوتی مقاله:</b> {html.escape(title)}\n🔗 <a href=\"{fa_url}\">مطالعه در وب‌سایت</a>"
        else:
            caption = _build_telegram_caption(
                title,
                description,
                slug_val,
                tags,
                is_podcast=True,
                highlights=highlights,
                hook=hook,
                content_kind=content_kind,
                telegram_bullets=telegram_bullets,
                code_snippet=code_snippet,
            )
        print(f"[Telegram] Uploading podcast audio to channel ({TELEGRAM_CHANNEL_ID}): {audio_file_path.name}...")

        try:
            with open(audio_file_path, "rb") as f:
                files_payload: Dict[str, Any] = {
                    "audio": (audio_file_path.name, f, "audio/mpeg")
                }
                thumb_file = None
                try:
                    if downloaded_image:
                        files_payload["thumbnail"] = (downloaded_image[1], downloaded_image[0], downloaded_image[2])
                    else:
                        default_cover = _resolve_default_cover_path()
                        if default_cover:
                            thumb_file = open(default_cover, "rb")
                            files_payload["thumbnail"] = (default_cover.name, thumb_file, "image/jpeg")

                    resp = requests.post(
                        f"{base_api}/sendAudio",
                        data={
                            "chat_id": TELEGRAM_CHANNEL_ID,
                            "caption": caption,
                            "parse_mode": "HTML",
                            "title": title[:64],
                            "performer": "رادیو نولی | Knowly Podcast",
                        },
                        files=files_payload,
                        proxies=proxies,
                        timeout=90
                    )
                finally:
                    if thumb_file:
                        thumb_file.close()
            result = resp.json()
            if result.get("ok"):
                print(f"[Telegram] ✅ Successfully published podcast & post to channel {TELEGRAM_CHANNEL_ID}!")
                return True
            else:
                print(f"[Telegram] ⚠️ sendAudio API returned error: {result.get('description')}")
                if photo_sent:
                    return True
                print("[Telegram] Falling back to text message...")
        except Exception as e:
            print(f"[Telegram] ⚠️ Error sending audio: {e}.")
            if photo_sent:
                return True
            print("[Telegram] Falling back to text message...")

        # Voice-message fallback: if sendAudio failed, try sendVoice (OGG/Opus only —
        # Telegram rejects MP3 as voice, so convert with ffmpeg when available).
        if not photo_sent:
            _try_send_as_voice(
                audio_file_path=audio_file_path,
                caption=caption,
                base_api=base_api,
                proxies=proxies,
                downloaded_image=downloaded_image,
            )

    if photo_sent:
        return True

    # 3. Fallback to rich text message (sendMessage)
    text_message = _build_telegram_caption(
        title,
        description,
        slug_val,
        tags,
        is_podcast=False,
        highlights=highlights,
        hook=hook,
        content_kind=content_kind,
        telegram_bullets=telegram_bullets,
        code_snippet=code_snippet,
    )
    print(f"[Telegram] Sending article text message to channel ({TELEGRAM_CHANNEL_ID})...")

    try:
        resp = requests.post(
            f"{base_api}/sendMessage",
            json={
                "chat_id": TELEGRAM_CHANNEL_ID,
                "text": text_message,
                "parse_mode": "HTML",
                "disable_web_page_preview": False
            },
            proxies=proxies,
            timeout=30
        )
        result = resp.json()
        if result.get("ok"):
            print(f"[Telegram] ✅ Successfully sent article update to {TELEGRAM_CHANNEL_ID}!")
            return True
        else:
            print(f"[Telegram] ❌ sendMessage API error: {result.get('description')}")
            return False
    except Exception as e:
        print(f"[Telegram] ❌ Telegram connection error: {e}")
        if not proxies:
            print("[Telegram] 💡 Tip: If you are behind a firewall or in an environment where api.telegram.org is filtered, set TELEGRAM_PROXY=socks5://127.0.0.1:1080 (or your proxy) in .env.")
        return False


def send_telegram_quiz(
    question: str,
    options: List[str],
    correct_option_id: int,
    explanation: str = "",
) -> bool:
    """Send an interactive Telegram Quiz poll (`sendPoll` type='quiz') to the channel."""
    if not TELEGRAM_ENABLED:
        print("[Telegram] Telegram quiz skipped (TELEGRAM_ENABLED=false).")
        return True
    if not TELEGRAM_BOT_TOKEN or not TELEGRAM_CHANNEL_ID:
        print("[Telegram] ⚠️ TELEGRAM_BOT_TOKEN or TELEGRAM_CHANNEL_ID is not configured.")
        return False
    if not question or len(options) < 2 or not (0 <= correct_option_id < len(options)):
        return False

    proxies = _get_proxies()
    base_api = f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}"
    payload: Dict[str, Any] = {
        "chat_id": TELEGRAM_CHANNEL_ID,
        "question": question[:300],
        "options": [o[:100] for o in options[:10]],
        "type": "quiz",
        "correct_option_id": correct_option_id,
        "is_anonymous": True,
    }
    if explanation:
        payload["explanation"] = explanation[:200]
        payload["explanation_parse_mode"] = "HTML"

    try:
        resp = requests.post(
            f"{base_api}/sendPoll",
            json=payload,
            proxies=proxies,
            timeout=30,
        )
        result = resp.json()
        if result.get("ok"):
            print(f"[Telegram] ✅ Published interactive quiz poll to {TELEGRAM_CHANNEL_ID}!")
            return True
        print(f"[Telegram] ⚠️ sendPoll API returned error: {result.get('description')}")
        return False
    except Exception as e:
        print(f"[Telegram] ⚠️ Error sending quiz poll: {e}")
        return False

def test_telegram_connection() -> bool:
    """Diagnostic tool to verify bot credentials and channel permissions."""
    print("=" * 60)
    print("🔍 Testing Telegram Bot Connection & Channel Configuration...")
    print(f"  • Enabled in Config : {TELEGRAM_ENABLED}")
    print(f"  • Bot Token Status  : {'Configured (' + TELEGRAM_BOT_TOKEN[:10] + '...)' if TELEGRAM_BOT_TOKEN else 'MISSING'}")
    print(f"  • Channel Target    : {TELEGRAM_CHANNEL_ID or 'MISSING'}")
    print(f"  • Proxy Configured  : {TELEGRAM_PROXY or 'None (Direct / Env)'}")
    print("=" * 60)

    if not TELEGRAM_BOT_TOKEN:
        print("❌ TELEGRAM_BOT_TOKEN is empty. Please set it in .env.")
        return False

    proxies = _get_proxies()
    base_api = f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}"

    # Step 1: getMe
    try:
        print("\n[Step 1/2] Checking Bot Token with getMe...")
        resp = requests.get(f"{base_api}/getMe", proxies=proxies, timeout=15)
        data = resp.json()
        if not data.get("ok"):
            print(f"❌ Bot token is invalid: {data.get('description')}")
            return False
        bot_user = data["result"]
        print(f"✅ Bot Connected: @{bot_user.get('username')} ({bot_user.get('first_name')})")
    except Exception as e:
        print(f"❌ Failed to reach api.telegram.org: {e}")
        print("💡 Ensure internet access or configure TELEGRAM_PROXY in your .env file.")
        return False

    # Step 2: Send test message to channel
    if not TELEGRAM_CHANNEL_ID:
        print("\nℹ️ No TELEGRAM_CHANNEL_ID set. Skipping channel message test.")
        return True

    print(f"\n[Step 2/2] Sending test message to channel '{TELEGRAM_CHANNEL_ID}'...")
    try:
        test_text = (
            "🚀 <b>اتصال بات وبلاگ و پادکست نولی (Knowly) با موفقیت برقرار شد.</b>\n\n"
            "این یک پیام آزمایشی برای تایید دسترسی بات به کانال است.\n"
            "از این پس خلاصه مقالات و پادکست‌های صوتی به صورت خودکار در این کانال منتشر خواهند شد.\n\n"
            "🌐 https://blog.knowly.ir"
        )
        resp = requests.post(
            f"{base_api}/sendMessage",
            json={
                "chat_id": TELEGRAM_CHANNEL_ID,
                "text": test_text,
                "parse_mode": "HTML"
            },
            proxies=proxies,
            timeout=20
        )
        res_data = resp.json()
        if res_data.get("ok"):
            print(f"🎉 SUCCESS! Test message sent to {TELEGRAM_CHANNEL_ID}.")
            return True
        else:
            print(f"❌ Failed to send message to channel: {res_data.get('description')}")
            print("💡 Common causes:")
            print("   1. The bot has not been added to the channel as an Administrator.")
            print("   2. The bot does not have 'Post Messages' permission in the channel.")
            print("   3. Channel ID/username is misspelled (e.g. should start with '@').")
            return False
    except Exception as e:
        print(f"❌ Error during channel send test: {e}")
        return False

if __name__ == "__main__":
    import sys
    test_telegram_connection()
