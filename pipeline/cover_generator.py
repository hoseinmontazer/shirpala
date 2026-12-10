"""
Relevant cover image resolver & visual card generator for Shirpala/Knowly.

Resolution priority:
1. Real article hero/og:image downloaded and saved locally to blog/static/images/covers/{slug}.{ext}
   (used by both Hugo featuredImage and Telegram sendPhoto).
2. Optional Gemini image generation (when GEMINI_API_KEY and IMAGE_GEN_ENABLED=true).
3. Rich, topic-aware and format-aware branded cover cards generated via Pillow
   with distinct technical vector motifs per domain (Kubernetes, Linux/Kernel,
   Networking, Database, Security, Containers, AI) and distinct visual badges
   per post format (battle, war_story, news_flash, howto, deep_dive).
"""

import io
import os
import requests
from pathlib import Path
from typing import Optional, Tuple, List, Dict, Any

from .config import BASE_DIR, GEMINI_API_KEY, POSTS_FA_DIR, POSTS_EN_DIR, get_outbound_proxies
from .post_formats import POST_FORMATS, classify_post_format

try:
    from PIL import Image, ImageDraw, ImageFont
    _PIL_OK = True
except ImportError:
    _PIL_OK = False

COVERS_DIR = BASE_DIR / "blog" / "static" / "images" / "covers"
IMAGE_GEN_ENABLED = os.getenv("IMAGE_GEN_ENABLED", "false").lower() in ("true", "1", "yes")
IMAGE_GEN_MODEL = os.getenv("IMAGE_GEN_MODEL", "gemini-3.1-flash-image")

# Visual theme palettes per post format: (bg_dark, bg_mid, accent)
_FORMAT_PALETTES: Dict[str, Tuple[Tuple[int, int, int], Tuple[int, int, int], Tuple[int, int, int]]] = {
    "deep_dive":  ((11, 24, 41),  (24, 78, 128),  (56, 189, 248)),   # navy / ocean / sky cyan
    "battle":     ((36, 15, 42),  (98, 36, 120),  (244, 114, 182)),  # plum / violet / magenta
    "war_story":  ((41, 15, 13),  (138, 41, 28),  (251, 146, 60)),   # ember / crimson / orange
    "news_flash": ((8, 34, 30),   (18, 102, 88),  (52, 211, 153)),   # emerald / teal / mint
    "howto":      ((18, 28, 36),  (44, 82, 108),  (250, 204, 21)),   # slate / steel / gold
}

_FORMAT_BADGE_TEXT: Dict[str, Dict[str, str]] = {
    "deep_dive":  {"fa": "تحلیل عمیق معماری", "en": "ARCHITECTURE DEEP-DIVE"},
    "battle":     {"fa": "نبرد معماری (A vs B)", "en": "ARCHITECTURE BATTLE"},
    "war_story":  {"fa": "پرونده خرابی پروداکشن", "en": "3AM WAR STORY"},
    "news_flash": {"fa": "رادار فناوری و خبر", "en": "TECH RADAR FLASH"},
    "howto":      {"fa": "راهنمای عملی و تقلب‌نامه", "en": "HANDS-ON CHEAT SHEET"},
}


def _detect_domain(tags: List[str], title: str) -> str:
    blob = " ".join([title or ""] + list(tags or [])).lower()
    if any(k in blob for k in ("k8s", "kubernetes", "kubelet", "pod", "helm", "cncf", "sig apps", "cgroup")):
        return "kubernetes"
    if any(k in blob for k in ("network", "dns", "tcp", "mptcp", "ebpf", "nginx", "envoy", "caddy", "cloudflare", "wireguard", "conntrack", "ipam")):
        return "network"
    if any(k in blob for k in ("postgres", "postgresql", "redis", "valkey", "clickhouse", "kafka", "database", "pgbouncer", "sql")):
        return "database"
    if any(k in blob for k in ("security", "cve", "namespace", "capabilities", "zero-trust", "vulnerability", "auth")):
        return "security"
    if any(k in blob for k in ("docker", "container", "oci", "podman")):
        return "containers"
    if any(k in blob for k in ("ai", "llm", "agent", "ml", "gpu")):
        return "ai"
    return "linux"


def _draw_domain_motif(draw: "ImageDraw.ImageDraw", domain: str, W: int, H: int, bg_mid: tuple, accent: tuple):
    """Draw a clean technical diagram motif on the left/background canvas for visual variety."""
    cx, cy = 220, H // 2
    soft_accent = accent + (55,)
    bright_accent = accent + (140,)
    node_fill = bg_mid + (160,)

    # Subtle dot matrix on left third
    for gx in range(40, 420, 36):
        for gy in range(80, H - 60, 36):
            draw.ellipse([gx - 2, gy - 2, gx + 2, gy + 2], fill=accent + (24,))

    if domain == "kubernetes":
        # Interconnected cluster nodes
        pts = [(130, 210), (260, 175), (340, 290), (250, 420), (115, 370), (225, 295)]
        for i in range(len(pts)):
            for j in range(i + 1, len(pts)):
                if (i + j) % 2 == 0 or j == len(pts) - 1:
                    draw.line([pts[i], pts[j]], fill=soft_accent, width=3)
        for px, py in pts:
            draw.ellipse([px - 22, py - 22, px + 22, py + 22], fill=node_fill, outline=bright_accent, width=3)
            draw.ellipse([px - 7, py - 7, px + 7, py + 7], fill=bright_accent)

    elif domain == "network":
        # Concentric packet wave arcs & mesh endpoints
        for r in (90, 145, 200):
            draw.arc([cx - r, cy - r, cx + r, cy + r], start=290, end=70, fill=soft_accent, width=3)
            draw.arc([cx - r, cy - r, cx + r, cy + r], start=110, end=250, fill=soft_accent, width=3)
        nodes = [(90, 220), (220, 320), (350, 200), (330, 430), (110, 440)]
        for a, b in [(0, 1), (1, 2), (1, 3), (1, 4), (0, 4)]:
            draw.line([nodes[a], nodes[b]], fill=bright_accent, width=3)
        for nx, ny in nodes:
            draw.ellipse([nx - 14, ny - 14, nx + 14, ny + 14], fill=node_fill, outline=bright_accent, width=3)

    elif domain == "database":
        # Stacked storage cylinders + metric bars
        for i in range(3):
            y0 = 175 + i * 88
            draw.rounded_rectangle([95, y0, 315, y0 + 62], radius=16, fill=node_fill, outline=bright_accent, width=3)
            draw.ellipse([115, y0 + 22, 133, y0 + 40], fill=bright_accent)
            draw.line([(155, y0 + 31), (285, y0 + 31)], fill=soft_accent, width=4)

    elif domain == "security":
        # Shield polygon + lock core
        shield = [(210, 150), (330, 195), (315, 360), (210, 470), (105, 360), (90, 195)]
        draw.polygon(shield, fill=node_fill, outline=bright_accent)
        draw.line(shield + [shield[0]], fill=bright_accent, width=4)
        draw.arc([172, 245, 248, 320], start=180, end=0, fill=bright_accent, width=4)
        draw.rounded_rectangle([162, 282, 258, 355], radius=10, fill=bg_mid + (210,), outline=bright_accent, width=3)

    elif domain == "containers":
        # Stacked container blocks
        boxes = [(85, 320, 205, 420), (220, 320, 340, 420), (150, 200, 270, 300)]
        for x0, y0, x1, y1 in boxes:
            draw.rounded_rectangle([x0, y0, x1, y1], radius=12, fill=node_fill, outline=bright_accent, width=3)
            for sx in range(x0 + 24, x1 - 16, 22):
                draw.line([(sx, y0 + 18), (sx, y1 - 18)], fill=soft_accent, width=3)

    elif domain == "ai":
        # Neural lattice
        layers = [[(105, 200), (105, 320), (105, 440)], [(220, 245), (220, 395)], [(335, 320)]]
        for l_idx in range(len(layers) - 1):
            for p1 in layers[l_idx]:
                for p2 in layers[l_idx + 1]:
                    draw.line([p1, p2], fill=soft_accent, width=3)
        for layer in layers:
            for px, py in layer:
                draw.ellipse([px - 15, py - 15, px + 15, py + 15], fill=node_fill, outline=bright_accent, width=3)

    else:  # linux / systems
        # Terminal frame + prompt bars
        draw.rounded_rectangle([75, 175, 355, 435], radius=16, fill=node_fill, outline=bright_accent, width=3)
        draw.line([(75, 220), (355, 220)], fill=soft_accent, width=2)
        for idx, bx in enumerate((105, 128, 151)):
            draw.ellipse([bx - 6, 198 - 6, bx + 6, 198 + 6], fill=bright_accent)
        for row, w_bar in enumerate((195, 145, 220, 120)):
            ry = 250 + row * 38
            draw.rounded_rectangle([105, ry, 105 + w_bar, ry + 14], radius=6, fill=accent + (95 if row % 2 == 0 else 55,))


def _wrap_title_text(title: str, font, draw, max_width: int) -> list:
    lines: list = []
    for para in (title or "").splitlines():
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


def generate_branded_cover(
    title: str,
    tags: List[str],
    out_path: Path,
    post_format: str = "deep_dive",
    lang: str = "fa",
    source_name: str = "",
) -> bool:
    """Render a 1280x640 topic-aware & format-aware branded cover card."""
    if not _PIL_OK:
        return False

    W, H = 1280, 640
    fmt_key = post_format if post_format in _FORMAT_PALETTES else "deep_dive"
    bg_dark, bg_mid, accent = _FORMAT_PALETTES[fmt_key]
    domain = _detect_domain(tags, title)

    img = Image.new("RGB", (W, H), bg_dark)
    draw = ImageDraw.Draw(img, "RGBA")

    # Background diagonal gradient bands
    for i, alpha in enumerate((22, 34, 46)):
        y0 = H - (i + 1) * 95
        draw.polygon([(0, y0 + 140), (W, y0 - 80), (W, y0 + 50), (0, y0 + 270)], fill=bg_mid + (alpha,))

    # Technical domain illustration on left canvas
    _draw_domain_motif(draw, domain, W, H, bg_mid, accent)

    # Subtle bottom accent bar
    draw.rectangle([0, H - 12, W, H], fill=accent + (230,))

    # Load fonts (Vazirmatn supports both Persian via libraqm and crisp Latin)
    vazir_bold = BASE_DIR / "blog" / "static" / "images" / "Vazirmatn-Bold.ttf"
    candidates = [
        str(vazir_bold),
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    ]

    def _load_font(size: int):
        for c in candidates:
            try:
                return ImageFont.truetype(c, size)
            except Exception:
                continue
        return ImageFont.load_default()

    brand_font = _load_font(28)
    badge_font = _load_font(24)
    tag_font = _load_font(24)

    is_rtl = (lang == "fa")
    text_left = 420
    text_right = W - 70
    max_w = text_right - text_left

    # Top brand header + format pill
    badge_label = _FORMAT_BADGE_TEXT.get(fmt_key, _FORMAT_BADGE_TEXT["deep_dive"]).get(lang, "TECH BRIEF")
    badge_w = int(draw.textlength(badge_label, font=badge_font)) + 44
    if is_rtl:
        bx1 = text_right
        bx0 = bx1 - badge_w
        draw.rounded_rectangle([bx0, 46, bx1, 96], radius=14, fill=accent + (45,), outline=accent + (200,), width=2)
        draw.text((bx0 + 22, 55), badge_label, font=badge_font, fill=accent + (255,))
        brand_str = "نولی | Knowly Engineering"
        brand_w = draw.textlength(brand_str, font=brand_font)
        draw.text((W - 70 - brand_w, 120), brand_str, font=brand_font, fill=(195, 210, 225))
    else:
        bx0 = text_left
        bx1 = bx0 + badge_w
        draw.rounded_rectangle([bx0, 46, bx1, 96], radius=14, fill=accent + (45,), outline=accent + (200,), width=2)
        draw.text((bx0 + 22, 55), badge_label, font=badge_font, fill=accent + (255,))
        draw.text((text_left, 120), "Knowly Engineering Blog", font=brand_font, fill=(195, 210, 225))

    # Title block
    title_size = 54
    title_font = _load_font(title_size)
    lines = _wrap_title_text(title or "Knowly Technical Brief", title_font, draw, max_w)
    while len(lines) > 3 and title_size > 36:
        title_size -= 4
        title_font = _load_font(title_size)
        lines = _wrap_title_text(title or "Knowly Technical Brief", title_font, draw, max_w)

    y = 215
    line_h = title_size + 22
    for ln in lines:
        if is_rtl:
            lw = draw.textlength(ln, font=title_font)
            draw.text((text_right - lw, y), ln, font=title_font, fill=(248, 250, 252))
        else:
            draw.text((text_left, y), ln, font=title_font, fill=(248, 250, 252))
        y += line_h

    # Bottom tags & source pill (trim cleanly by pixel width so nothing clips at edges)
    tag_list = [str(t).replace("_", " ") for t in (tags or [])[:4]]
    while tag_list:
        tag_text = "  •  ".join(tag_list)
        meta_line = f"{source_name}  |  {tag_text}" if source_name else tag_text
        if draw.textlength(meta_line, font=tag_font) <= max_w:
            break
        tag_list.pop()
    else:
        meta_line = source_name or ""

    if meta_line:
        while meta_line and draw.textlength(meta_line, font=tag_font) > max_w:
            meta_line = meta_line[:-1]
        if is_rtl:
            mw = draw.textlength(meta_line, font=tag_font)
            draw.text((text_right - mw, H - 84), meta_line, font=tag_font, fill=(185, 202, 220))
        else:
            draw.text((text_left, H - 84), meta_line, font=tag_font, fill=(185, 202, 220))

    out_path.parent.mkdir(parents=True, exist_ok=True)
    img.save(out_path, "JPEG", quality=90)
    return True


def _download_and_save_source_image(image_url: str, slug: str, covers_dir: Path = COVERS_DIR) -> Optional[Tuple[str, bytes, str, str]]:
    """
    Download a reachable remote article image (via OUTBOUND_PROXY if set, with direct fallback)
    and save it locally as a JPEG/PNG cover under `blog/static/images/covers/{slug}.{ext}`.
    Returns (relative_hugo_url, bytes, filename, content_type) or None.
    """
    if not image_url or not image_url.startswith(("http://", "https://")):
        return None
    proxies = get_outbound_proxies()
    attempts = [proxies, None] if proxies else [None]
    resp = None
    for px in attempts:
        try:
            cand = requests.get(
                image_url,
                headers={"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36"},
                proxies=px,
                timeout=12,
            )
            if cand.status_code == 200:
                resp = cand
                break
        except Exception as e:
            last_err = e
    if resp is None:
        return None

    try:
        ctype = (resp.headers.get("content-type") or "").split(";")[0].strip().lower()
        if not ctype.startswith("image/") or not (2048 <= len(resp.content) <= 10 * 1024 * 1024):
            return None

        covers_dir.mkdir(parents=True, exist_ok=True)
        # Convert to clean JPEG if Pillow is available (normalizes WebP/RGBA/oversized images)
        if _PIL_OK:
            try:
                im = Image.open(io.BytesIO(resp.content))
                if im.width < 280 or im.height < 140:
                    return None
                if im.mode in ("RGBA", "P", "LA"):
                    bg = Image.new("RGB", im.size, (18, 24, 34))
                    if im.mode == "P":
                        im = im.convert("RGBA")
                    bg.paste(im, mask=im.split()[-1] if im.mode in ("RGBA", "LA") else None)
                    im = bg
                elif im.mode != "RGB":
                    im = im.convert("RGB")
                if im.width > 1400:
                    ratio = 1400 / float(im.width)
                    im = im.resize((1400, int(im.height * ratio)), Image.Resampling.LANCZOS)
                out_path = covers_dir / f"{slug}.jpg"
                im.save(out_path, "JPEG", quality=88)
                raw = out_path.read_bytes()
                return f"/images/covers/{slug}.jpg", raw, f"{slug}.jpg", "image/jpeg"
            except Exception:
                pass

        ext = "png" if "png" in ctype else ("webp" if "webp" in ctype else "jpg")
        out_path = covers_dir / f"{slug}.{ext}"
        out_path.write_bytes(resp.content)
        return f"/images/covers/{slug}.{ext}", resp.content, f"{slug}.{ext}", ctype
    except Exception as e:
        print(f"[CoverGen] Could not download source image ({image_url}): {e}")
        return None


def _try_gemini_image(title: str, tags: List[str], out_path: Path) -> bool:
    """Optionally generate a clean technical illustration using Gemini Image if enabled."""
    if not (IMAGE_GEN_ENABLED and GEMINI_API_KEY and _PIL_OK):
        return False
    try:
        from google import genai
        client = genai.Client(api_key=GEMINI_API_KEY)
        tag_str = ", ".join((tags or [])[:4]) or "cloud infrastructure, linux, kubernetes"
        prompt = (
            f"Modern editorial minimalist vector technical illustration for a software engineering blog article titled '{title}'. "
            f"Topics: {tag_str}. Clean geometric architecture diagram style, dark slate/navy background with cyan and amber highlights, "
            f"NO text, NO letters, NO words in the image."
        )
        resp = client.models.generate_content(model=IMAGE_GEN_MODEL, contents=prompt)
        for part in getattr(resp, "parts", []) or []:
            inline = getattr(part, "inline_data", None)
            if inline and getattr(inline, "data", None):
                im = Image.open(io.BytesIO(inline.data)).convert("RGB")
                im = im.resize((1280, 640), Image.Resampling.LANCZOS)
                out_path.parent.mkdir(parents=True, exist_ok=True)
                im.save(out_path, "JPEG", quality=88)
                return True
    except Exception as e:
        print(f"[CoverGen] Gemini image generation skipped: {e}")
    return False


def resolve_post_covers(
    slug: str,
    fa_title: str,
    en_title: str = "",
    tags: Optional[List[str]] = None,
    post_format: str = "deep_dive",
    source_name: str = "",
    image_url: str = "",
    covers_dir: Path = COVERS_DIR,
) -> Dict[str, Any]:
    """
    Resolve/create relevant cover images for both FA and EN versions of a post
    plus the Telegram upload bytes.

    Returns:
        {
          "fa_cover": "/images/covers/...",
          "en_cover": "/images/covers/...",
          "telegram_image": (bytes, filename, content_type) | None
        }
    """
    tags_list = list(tags or [])

    # 1. Real source article image (shared across FA, EN, and Telegram)
    if image_url:
        downloaded = _download_and_save_source_image(image_url, slug, covers_dir=covers_dir)
        if downloaded:
            rel_url, raw_bytes, fname, ctype = downloaded
            print(f"[CoverGen] Using source article image: {rel_url}")
            return {
                "fa_cover": rel_url,
                "en_cover": rel_url,
                "telegram_image": (raw_bytes, fname, ctype),
            }

    # 2. Optional AI-generated editorial illustration (shared across FA, EN, Telegram)
    ai_path = covers_dir / f"{slug}.jpg"
    if _try_gemini_image(en_title or fa_title, tags_list, ai_path):
        raw_bytes = ai_path.read_bytes()
        print(f"[CoverGen] Generated AI illustration: /images/covers/{slug}.jpg")
        return {
            "fa_cover": f"/images/covers/{slug}.jpg",
            "en_cover": f"/images/covers/{slug}.jpg",
            "telegram_image": (raw_bytes, f"{slug}.jpg", "image/jpeg"),
        }

    # 3. Topic-aware & format-aware branded visual cards (separate FA & EN titles)
    fa_path = covers_dir / f"{slug}.jpg"
    en_path = covers_dir / f"{slug}-en.jpg"

    fa_ok = generate_branded_cover(
        title=fa_title or en_title or slug,
        tags=tags_list,
        out_path=fa_path,
        post_format=post_format,
        lang="fa",
        source_name=source_name,
    )
    en_ok = generate_branded_cover(
        title=en_title or fa_title or slug,
        tags=tags_list,
        out_path=en_path,
        post_format=post_format,
        lang="en",
        source_name=source_name,
    )

    fa_rel = f"/images/covers/{slug}.jpg" if fa_ok else ""
    en_rel = f"/images/covers/{slug}-en.jpg" if en_ok else fa_rel
    tg_img = (fa_path.read_bytes(), fa_path.name, "image/jpeg") if fa_ok and fa_path.exists() else None
    if fa_ok:
        print(f"[CoverGen] Generated topic-aware covers: {fa_rel}" + (f" & {en_rel}" if en_ok else ""))

    return {
        "fa_cover": fa_rel,
        "en_cover": en_rel,
        "telegram_image": tg_img,
    }


def _parse_frontmatter_quick(text: str) -> Dict[str, Any]:
    """Extract basic frontmatter keys (title, tags, link, featuredImage, post_format) from TOML/YAML."""
    meta: Dict[str, Any] = {"tags": []}
    lines = text.splitlines()
    if not lines:
        return meta
    delim = "+++" if lines[0].strip() == "+++" else ("---" if lines[0].strip() == "---" else None)
    if not delim:
        return meta
    for line in lines[1:]:
        s = line.strip()
        if s == delim:
            break
        if delim == "+++" and "=" in s:
            k, v = s.split("=", 1)
            k = k.strip()
            v = v.strip()
            if k in ("title", "link", "featuredImage", "post_format", "translationKey", "description"):
                meta[k] = v.strip('"\'')
            elif k == "tags" and v.startswith("["):
                meta["tags"] = [t.strip().strip('"\'') for t in v.strip("[]").split(",") if t.strip()]
        elif delim == "---" and ":" in s:
            k, v = s.split(":", 1)
            k = k.strip()
            v = v.strip()
            if k in ("title", "link", "featuredImage", "post_format", "translationKey", "description"):
                meta[k] = v.strip('"\'')
    return meta


def _inject_cover_and_format(text: str, cover_url: str, post_format: str) -> str:
    """Safely update or insert featuredImage and post_format in TOML or YAML frontmatter."""
    import re
    if text.startswith("+++"):
        parts = text.split("+++", 2)
        if len(parts) < 3:
            return text
        fm, body = parts[1], parts[2]
        if re.search(r'(?m)^featuredImage\s*=', fm):
            fm = re.sub(r'(?m)^featuredImage\s*=.*$', f'featuredImage = "{cover_url}"', fm)
        else:
            fm = fm.rstrip() + f'\nfeaturedImage = "{cover_url}"\n'
        if not re.search(r'(?m)^post_format\s*=', fm):
            fm = fm.rstrip() + f'\npost_format = "{post_format}"\n'
        return "+++" + fm + "+++" + body

    if text.startswith("---"):
        parts = text.split("---", 2)
        if len(parts) < 3:
            return text
        fm, body = parts[1], parts[2]
        if re.search(r'(?m)^featuredImage\s*:', fm):
            fm = re.sub(r'(?m)^featuredImage\s*:.*$', f'featuredImage: "{cover_url}"', fm)
        else:
            fm = fm.rstrip() + f'\nfeaturedImage: "{cover_url}"\n'
        if not re.search(r'(?m)^post_format\s*:', fm):
            fm = fm.rstrip() + f'\npost_format: "{post_format}"\n'
        return "---" + fm + "---" + body

    return text


def backfill_all_covers(
    fetch_remote: bool = False,
    posts_fa_dir: Path = POSTS_FA_DIR,
    posts_en_dir: Path = POSTS_EN_DIR,
    covers_dir: Path = COVERS_DIR,
) -> int:
    """
    Scan all FA and EN posts; for any post missing `featuredImage` or whose cover file
    does not exist on disk, generate a topic-aware cover (or fetch remote og:image if
    `fetch_remote=True`) and update frontmatter. Returns count of updated files.
    """
    updated = 0
    static_root = BASE_DIR / "blog" / "static"

    for lang, post_dir in (("fa", posts_fa_dir), ("en", posts_en_dir)):
        if not post_dir.exists():
            continue
        for md_path in sorted(post_dir.glob("*.md")):
            text = md_path.read_text(encoding="utf-8")
            meta = _parse_frontmatter_quick(text)
            feat = (meta.get("featuredImage") or "").strip()
            cover_exists = bool(feat) and (static_root / feat.lstrip("/")).exists() and (static_root / feat.lstrip("/")).stat().st_size > 1000
            if cover_exists:
                continue

            slug = (meta.get("translationKey") or md_path.stem).strip()
            if lang == "en" and slug.endswith("-en"):
                slug = slug[:-3]
            fmt = (meta.get("post_format") or "").strip()
            if not fmt:
                fmt = classify_post_format({"title": meta.get("title", ""), "summary": meta.get("description", "")})

            # Try remote og:image if requested and link exists
            remote_img_url = ""
            if fetch_remote and meta.get("link"):
                try:
                    from .fetcher import extract_article_image
                    remote_img_url = extract_article_image(meta["link"])
                except Exception:
                    remote_img_url = ""

            if remote_img_url:
                dl = _download_and_save_source_image(remote_img_url, slug, covers_dir=covers_dir)
                if dl:
                    rel_url = dl[0]
                    new_text = _inject_cover_and_format(text, rel_url, fmt)
                    md_path.write_text(new_text, encoding="utf-8")
                    updated += 1
                    continue

            suffix = "-en" if lang == "en" else ""
            out_file = covers_dir / f"{slug}{suffix}.jpg"
            rel_url = f"/images/covers/{slug}{suffix}.jpg"
            if not out_file.exists() or out_file.stat().st_size <= 1000:
                generate_branded_cover(
                    title=meta.get("title") or slug,
                    tags=meta.get("tags") or [],
                    out_path=out_file,
                    post_format=fmt,
                    lang=lang,
                    source_name="Knowly Engineering",
                )
            if out_file.exists():
                new_text = _inject_cover_and_format(text, rel_url, fmt)
                md_path.write_text(new_text, encoding="utf-8")
                updated += 1

    print(f"[CoverGen] Backfill complete: updated {updated} post(s).")
    return updated
