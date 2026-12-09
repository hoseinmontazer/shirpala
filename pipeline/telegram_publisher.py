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
    AUDIO_OUTPUT_DIR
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
    """Download an article image safely so Telegram does not fail on hotlink protection."""
    if not image_url or not image_url.startswith(("http://", "https://")):
        return None
    try:
        resp = requests.get(
            image_url,
            headers={"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36"},
            timeout=timeout,
        )
        ctype = (resp.headers.get("content-type") or "").split(";")[0].strip().lower()
        if resp.status_code == 200 and ctype.startswith("image/") and 2048 <= len(resp.content) <= 10 * 1024 * 1024:
            ext = "png" if "png" in ctype else ("webp" if "webp" in ctype else "jpg")
            return resp.content, f"cover.{ext}", ctype
    except Exception as e:
        print(f"[Telegram] ⚠️ Could not download article image: {e}")
    return None


# ---------------------------------------------------------------------------
# Generated cover cards: when the source article has no reachable image, we
# render a branded cover with the post title instead of reusing avatar.jpg.
# ---------------------------------------------------------------------------
try:
    from PIL import Image as _PILImage, ImageDraw as _PILImageDraw, ImageFont as _PILImageFont
    _PIL_OK = True
except ImportError:
    _PIL_OK = False
_COVER_THEME_PALETTE = [
    ((13, 27, 42), (30, 96, 146), (240, 165, 0)),   # navy / steel blue / amber
    ((26, 15, 46), (88, 44, 140), (255, 121, 198)), # deep purple / violet / pink
    ((8, 33, 24), (22, 101, 82), (190, 230, 120)),  # forest / green / lime
    ((40, 16, 12), (140, 50, 30), (255, 170, 90)),  # ember / rust / orange
    ((12, 30, 38), (24, 90, 110), (120, 220, 230)), # midnight / teal / cyan
]


def _wrap_title_text(title: str, font, draw, max_width: int) -> list:
    """Greedy word-wrap (Latin) / char-based wrap fallback for Persian titles."""
    lines: list = []
    for para in title.splitlines():
        para = para.strip()
        if not para:
            continue
        if " " in para:
            cur = ""
            for word in para.split():
                trial = f"{cur} {word}".strip()
                if draw.textlength(trial, font=font) <= max_width or not cur:
                    cur = trial
                else:
                    lines.append(cur)
                    cur = word
            if cur:
                lines.append(cur)
        else:
            # no spaces — break by character clusters
            cur = ""
            for ch in para:
                trial = cur + ch
                if draw.textlength(trial, font=font) <= max_width or not cur:
                    cur = trial
                else:
                    lines.append(cur)
                    cur = ch
            if cur:
                lines.append(cur)
        if len(lines) >= 4:
            break
    return lines[:4]


def _generate_cover_image(title: str, tags: list, out_path: Path) -> bool:
    """Render a 1280x640 branded cover card with the post title baked in.

    Uses Vazirmatn (Persian-capable) when available; falls back to DejaVu.
    Returns True on success.
    """
    if not _PIL_OK:
        return False
    Image, ImageDraw, ImageFont = _PILImage, _PILImageDraw, _PILImageFont

    W, H = 1280, 640
    bg_dark, bg_mid, accent = _COVER_THEME_PALETTE[hash(title) % len(_COVER_THEME_PALETTE)]

    img = Image.new("RGB", (W, H), bg_dark)
    draw = ImageDraw.Draw(img, "RGBA")

    # layered geometric background: diagonal bands + circles
    for i, alpha in enumerate((26, 40, 54)):
        y0 = H - (i + 1) * 90
        draw.polygon(
            [(0, y0 + 120), (W, y0 - 60), (W, y0 + 60), (0, y0 + 240)],
            fill=bg_mid + (alpha,),
        )
    draw.ellipse([W - 420, -180, W + 160, 400], outline=accent + (70,), width=3)
    draw.ellipse([-160, H - 320, 260, H + 100], fill=bg_mid + (60,))
    draw.rectangle([0, H - 14, W, H], fill=accent + (220,))

    # fonts
    font_path = BASE_DIR / "blog" / "static" / "images" / "Vazirmatn-Bold.ttf"
    candidates = [
        str(font_path),
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    ]
    def _load(size: int):
        for c in candidates:
            try:
                return ImageFont.truetype(c, size)
            except Exception:
                continue
        return ImageFont.load_default()

    title_size = 58
    title_font = _load(title_size)
    brand_font = _load(30)
    tag_font = _load(26)

    # brand strip
    draw.text((60, 48), "🎙 Knowly  |  پادکست فنی", font=brand_font, fill=(235, 240, 245))
    draw.line([(60, 108), (420, 108)], fill=accent + (200,), width=4)

    # title block (vertical center-ish, max 4 lines)
    margin = 80
    max_w = W - margin * 2
    lines = _wrap_title_text(title, title_font, draw, max_w)
    # shrink font until it fits in 4 lines
    while len(lines) > 4 and title_size > 34:
        title_size -= 6
        title_font = _load(title_size)
        lines = _wrap_title_text(title, title_font, draw, max_w)
    y = 200
    line_h = title_font.size + 22
    for ln in lines:
        draw.text((margin, y), ln, font=title_font, fill=(248, 250, 252))
        y += line_h

    # tags row (bottom area)
    tag_text = "  •  ".join(t.replace("_", " ") for t in (tags or [])[:3])
    if tag_text:
        draw.text((60, H - 90), tag_text[:90], font=tag_font, fill=(200, 210, 220))

    out_path.parent.mkdir(parents=True, exist_ok=True)
    img.save(out_path, "JPEG", quality=88)
    return True


def _resolve_cover_for_post(title: str, tags: list, slug: str) -> Optional[Tuple[bytes, str, str]]:
    """Get (bytes, filename, content-type) for the post visual.

    Priority: generated branded cover (always relevant — carries the title).
    avatar.jpg is NOT used as a post visual anymore.
    """
    if not _PIL_OK:
        return None
    cache_dir = BASE_DIR / "blog" / "static" / "images" / "covers"
    cache_path = cache_dir / f"{slug}.jpg"
    if cache_path.exists() and cache_path.stat().st_size > 1000:
        try:
            return cache_path.read_bytes(), cache_path.name, "image/jpeg"
        except OSError:
            pass
    if _generate_cover_image(title or "", tags or [], cache_path):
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
) -> str:
    """Construct an engaging, beautifully formatted HTML message for Telegram."""
    fa_url = f"{SITE_BASE_URL}/fa/posts/{slug}/"
    en_url = f"{SITE_BASE_URL}/en/posts/{slug}/"
    hashtags = _format_hashtags(tags)

    if content_kind == "battle":
        header = "⚔️ <b>نبرد معماری و مقایسه فنی (مناظره ۲ نفره)</b>"
    elif content_kind == "war_story":
        header = "🔥 <b>سناریوی خرابی پروداکشن (کالبدشکافی ۳ صبح)</b>"
    elif is_podcast:
        header = "🎙 <b>پادکست و تحلیل فنی نولی (Knowly)</b>"
    else:
        header = "🚀 <b>مقاله جدید در پایگاه فنی نولی (Knowly)</b>"
    channel_display = TELEGRAM_CHANNEL_ID if TELEGRAM_CHANNEL_ID.startswith("@") else "کانال نولی (Knowly)"

    hook_block = f"💡 <i>{html.escape(hook.strip())}</i>\n\n" if (hook and hook.strip()) else ""

    highlights_block = ""
    if highlights:
        bullet_lines = "\n".join(f"▫️ {html.escape(h)}" for h in highlights[:3])
        highlights_block = f"\n\n🧭 <b>سرفصل‌های کلیدی:</b>\n{bullet_lines}"

    def _render(desc_text: str, extra_block: str) -> str:
        return (
            f"{hook_block}"
            f"{header}\n\n"
            f"📌 <b>{html.escape(title)}</b>\n\n"
            f"📝 {html.escape(desc_text)}"
            f"{extra_block}\n\n"
            f"🌐 <b>مطالعه مقاله و کدهای معماری:</b>\n"
            f"🔗 <a href=\"{fa_url}\">نسخه فارسی در وب‌سایت</a>\n"
            f"🇬🇧 <a href=\"{en_url}\">English Architecture Deep-Dive</a>\n\n"
            f"🏷 {hashtags}\n"
            f"📡 {channel_display}"
        )

    caption_template = _render(description, highlights_block)
    if len(caption_template) > 1020 and highlights_block:
        caption_template = _render(description, "")

    # Telegram caption limit is 1024 characters. Truncate description if needed.
    if len(caption_template) > 1020:
        excess = len(caption_template) - 1010
        truncated_desc = description[:-excess].rstrip() + "..."
        caption_template = _render(truncated_desc, "")

    return caption_template

def broadcast_to_telegram(
    post_data: Dict[str, Any],
    audio_urls: Optional[Dict[str, Optional[str]]] = None,
    slug: Optional[str] = None,
    image_url: Optional[str] = None,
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
    title = fa_data.get("title", "مقاله جدید شیرپالا")
    description = fa_data.get("description", "")
    tags = fa_data.get("tags", [])
    hook = fa_data.get("hook", "")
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

    downloaded_image = _download_image_bytes(image_url or "") if image_url else None
    if downloaded_image is None:
        # No reachable article image → generate a branded cover card carrying
        # the post title (avatar.jpg is NOT used as a post visual anymore).
        downloaded_image = _resolve_cover_for_post(title, tags, slug_val)
    photo_sent = False

    # 1. Send Photo card first if article has a visual/diagram image
    if downloaded_image:
        img_bytes, img_name, img_ctype = downloaded_image
        photo_caption = _build_telegram_caption(
            title, description, slug_val, tags, is_podcast=False, highlights=highlights, hook=hook, content_kind=content_kind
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
                title, description, slug_val, tags, is_podcast=True, highlights=highlights, hook=hook, content_kind=content_kind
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
        title, description, slug_val, tags, is_podcast=False, highlights=highlights, hook=hook, content_kind=content_kind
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
