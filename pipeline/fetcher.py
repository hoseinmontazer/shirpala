import urllib.parse
import xml.etree.ElementTree as ET
import random
import re
import requests
import yaml
from html import unescape
from typing import List, Dict, Any, Tuple, Optional
from pathlib import Path
from .config import SOURCES_FILE, get_outbound_proxies
from .db import is_url_processed, record_fetched_article

USER_AGENT = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/128.0.0.0 Safari/537.36"


def _http_get_text(url: str, accept: str, timeout: int = 12, max_chars: Optional[int] = None) -> str:
    """Fetch URL text using configured OUTBOUND_PROXY first, with direct fallback."""
    headers = {"User-Agent": USER_AGENT, "Accept": accept}
    proxies = get_outbound_proxies()
    attempts = [proxies, None] if proxies else [None]

    last_err = None
    for px in attempts:
        try:
            resp = requests.get(url, headers=headers, proxies=px, timeout=timeout)
            if resp.status_code == 200:
                resp.encoding = resp.encoding or "utf-8"
                text = resp.text
                return text[:max_chars] if max_chars else text
            last_err = RuntimeError(f"HTTP {resp.status_code}")
        except Exception as e:
            last_err = e
    raise last_err or RuntimeError(f"Failed to fetch {url}")

# Low-value or noise patterns to filter out
DISALLOWED_TITLE_PATTERNS = [
    r'^\[\$\].*',                                       # Paywalled teasers (e.g. LWN [$])
    r'security updates for (monday|tuesday|wednesday|thursday|friday|saturday|sunday)',  # Package lists
    r'weekly digest\b',                                  # General digests
    r'meeting minutes\b',                                # Agenda/minutes notes
    r'biweekly update\b',
    r'happy (holidays|new year)',                        # Holiday greetings
]

def clean_html(raw_html: str) -> str:
    """Strip HTML tags, scripts, and normalize entities."""
    if not raw_html:
        return ""
    # Strip script and style blocks first
    cleaned = re.sub(r'<(script|style|svg|pre\s+class="[^"]*hidden")[^>]*>[\s\S]*?</\1>', ' ', raw_html, flags=re.IGNORECASE)
    # Strip remaining HTML tags
    cleaned = re.sub(r'<[^>]+>', ' ', cleaned)
    cleaned = unescape(cleaned)
    return " ".join(cleaned.split())

def _is_valid_article_image(img_url: str) -> bool:
    if not img_url or not img_url.startswith(("http://", "https://")):
        return False
    lower = img_url.lower()
    skip_tokens = (
        "favicon", "avatar", "logo-small", "1x1", "pixel", ".svg", "badge",
        "lwn-logo", "penguin-logo", "gravatar", "icon-", "apple-touch-icon",
        "site-logo", "brand-logo",
    )
    if any(skip in lower for skip in skip_tokens):
        return False
    return True


def extract_article_image(url: str, timeout: int = 8) -> str:
    """Extract og:image, twitter:image, or first meaningful article image from a webpage."""
    if not url:
        return ""
    try:
        html_text = _http_get_text(
            url,
            accept="text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            timeout=timeout,
            max_chars=150000,
        )
    except Exception:
        return ""

    meta_patterns = [
        r'<meta[^>]+(?:property|name)=["\'](?:og:image:secure_url|og:image|twitter:image:src|twitter:image)["\'][^>]+content=["\']([^"\']+)["\']',
        r'<meta[^>]+content=["\']([^"\']+)["\'][^>]+(?:property|name)=["\'](?:og:image:secure_url|og:image|twitter:image:src|twitter:image)["\']',
    ]
    for pat in meta_patterns:
        m = re.search(pat, html_text, flags=re.IGNORECASE)
        if m:
            candidate = urllib.parse.urljoin(url, unescape(m.group(1).strip()))
            if _is_valid_article_image(candidate):
                return candidate

    article_match = re.search(r'<(?:article|main)[^>]*>([\s\S]*?)</(?:article|main)>', html_text, re.IGNORECASE)
    scope = article_match.group(1) if article_match else html_text
    for m in re.finditer(r'<img[^>]+(?:data-src|src)=["\']([^"\']+)["\']', scope, flags=re.IGNORECASE):
        candidate = urllib.parse.urljoin(url, unescape(m.group(1).strip()))
        if _is_valid_article_image(candidate):
            return candidate
    return ""


def _extract_feed_item_image(item: ET.Element, link: str) -> str:
    """Extract image URL from RSS/Atom media tags if present."""
    for elem in item.iter():
        tag = elem.tag.lower()
        if tag.endswith("content") or tag.endswith("thumbnail"):
            url_attr = elem.get("url", "").strip()
            if _is_valid_article_image(url_attr):
                return url_attr
        if tag.endswith("enclosure"):
            etype = (elem.get("type") or "").lower()
            url_attr = elem.get("url", "").strip()
            if etype.startswith("image/") and _is_valid_article_image(url_attr):
                return url_attr
    return extract_article_image(link) if link else ""


def extract_main_article(url: str, timeout: int = 8) -> str:
    """Scrape and extract article body from a webpage if feed summary is too brief."""
    try:
        html = _http_get_text(
            url,
            accept="text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            timeout=timeout,
        )
        # Strip non-content blocks
        html = re.sub(r'<(script|style|nav|footer|header|aside|noscript)[^>]*>[\s\S]*?</\1>', ' ', html, flags=re.IGNORECASE)
        # Look for semantic article containers
        article_match = re.search(r'<(?:article|main)[^>]*>([\s\S]*?)</(?:article|main)>', html, re.IGNORECASE)
        target = article_match.group(1) if article_match else html
        clean_text = clean_html(target)
        return clean_text[:6500]
    except Exception:
        return ""

def is_high_signal_article(title: str, summary: str) -> Tuple[bool, str]:
    """Validate that the candidate article is informative, relevant, and not low-value noise."""
    title_lower = title.strip().lower()

    for pat in DISALLOWED_TITLE_PATTERNS:
        if re.search(pat, title_lower):
            return False, f"Matches noise pattern: '{pat}'"

    if len(title.strip()) < 8:
        return False, "Title is too short"

    if len(summary.strip()) < 200:
        return False, f"Summary too brief ({len(summary.strip())} chars; need >= 200 for technical depth)"

    return True, "OK"

def load_sources(file_path: Path = SOURCES_FILE) -> List[Dict[str, Any]]:
    if not file_path.exists():
        raise FileNotFoundError(f"Sources configuration file not found at {file_path}")
    with open(file_path, "r", encoding="utf-8") as f:
        data = yaml.safe_load(f)
        return data.get("sources", [])

def fetch_feed_xml(url: str, timeout: int = 15) -> str:
    return _http_get_text(
        url,
        accept="application/rss+xml, application/atom+xml, text/xml, */*",
        timeout=timeout,
    )

def parse_feed(xml_text: str, source: Dict[str, Any]) -> List[Dict[str, Any]]:
    items = []
    try:
        root = ET.fromstring(xml_text)
    except Exception as e:
        print(f"[Fetcher] Failed to parse XML from {source['name']}: {e}")
        return items

    ns = {
        'atom': 'http://www.w3.org/2005/Atom',
        'content': 'http://purl.org/rss/1.0/modules/content/'
    }

    # Case 1: RSS 2.0 (channel -> item)
    channel = root.find("channel")
    if channel is not None:
        for item in channel.findall("item"):
            title_elem = item.find("title")
            link_elem = item.find("link")
            desc_elem = item.find("description")
            pub_elem = item.find("pubDate")
            content_elem = item.find("content:encoded", ns) or item.find("{http://purl.org/rss/1.0/modules/content/}encoded")

            title = title_elem.text.strip() if title_elem is not None and title_elem.text else ""
            link = link_elem.text.strip() if link_elem is not None and link_elem.text else ""
            pub_date = pub_elem.text.strip() if pub_elem is not None and pub_elem.text else ""

            # Prioritize full content over brief description
            raw_content = ""
            if content_elem is not None and content_elem.text:
                raw_content = content_elem.text
            elif desc_elem is not None and desc_elem.text:
                raw_content = desc_elem.text

            summary = clean_html(raw_content)[:6500]

            # If RSS gave only a short teaser, enrich from actual page
            if len(summary) < 600 and link:
                web_body = extract_main_article(link)
                if len(web_body) > len(summary):
                    summary = web_body

            if link and title:
                is_valid, reason = is_high_signal_article(title, summary)
                if not is_valid:
                    # Skip low-signal article
                    continue

                items.append({
                    "url": link,
                    "title": title,
                    "summary": summary,
                    "published": pub_date,
                    "image_url": _extract_feed_item_image(item, link),
                    "source_name": source["name"],
                    "source_category": source.get("category", "تکنولوژی و دواپس"),
                    "default_tags": source.get("default_tags", [])
                })
        return items

    # Case 2: Atom (entry)
    entries = root.findall("{http://www.w3.org/2005/Atom}entry") or root.findall("entry")
    for entry in entries:
        title_elem = entry.find("{http://www.w3.org/2005/Atom}title") or entry.find("title")
        link_elem = entry.find("{http://www.w3.org/2005/Atom}link") or entry.find("link")
        summary_elem = entry.find("{http://www.w3.org/2005/Atom}summary") or entry.find("summary")
        content_elem = entry.find("{http://www.w3.org/2005/Atom}content") or entry.find("content")
        pub_elem = entry.find("{http://www.w3.org/2005/Atom}published") or entry.find("published") or entry.find("updated")

        title = title_elem.text.strip() if title_elem is not None and title_elem.text else ""
        link = ""
        if link_elem is not None:
            link = link_elem.get("href", "") or (link_elem.text.strip() if link_elem.text else "")

        raw_content = ""
        if content_elem is not None and content_elem.text:
            raw_content = content_elem.text
        elif summary_elem is not None and summary_elem.text:
            raw_content = summary_elem.text

        summary = clean_html(raw_content)[:6500]

        # Enrich if too brief
        if len(summary) < 600 and link:
            web_body = extract_main_article(link)
            if len(web_body) > len(summary):
                summary = web_body

        pub_date = pub_elem.text.strip() if pub_elem is not None and pub_elem.text else ""

        if link and title:
            is_valid, reason = is_high_signal_article(title, summary)
            if not is_valid:
                continue

            items.append({
                "url": link,
                "title": title,
                "summary": summary,
                "published": pub_date,
                "image_url": _extract_feed_item_image(entry, link),
                "source_name": source["name"],
                "source_category": source.get("category", "تکنولوژی و دواپس"),
                "default_tags": source.get("default_tags", [])
            })

    return items

def enrich_with_source_metadata(articles: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Attach source_category and default_tags from sources.yaml to candidate dicts."""
    source_map = {s["name"]: s for s in load_sources()}
    for item in articles:
        src = source_map.get(item.get("source_name", ""), {})
        item.setdefault("source_category", src.get("category", "تکنولوژی و دواپس"))
        item.setdefault("default_tags", src.get("default_tags", []))
    return articles


def select_diverse_articles(
    candidates: List[Dict[str, Any]],
    limit: int,
    published_counts: Optional[Dict[str, int]] = None,
    max_per_source: int = 1,
) -> List[Dict[str, Any]]:
    """
    Select up to `limit` articles while maximizing source diversity.

    Pass 1: round-robin across sources (least-published first, random tie-break),
    taking at most `max_per_source` per source.
    Pass 2: if fewer than `limit` articles were selected, fill remaining slots
    round-robin from leftover candidates.
    """
    if not candidates or limit <= 0:
        return []

    counts = published_counts or {}
    buckets: Dict[str, List[Dict[str, Any]]] = {}
    seen_urls = set()
    for item in candidates:
        url = (item.get("url") or "").strip()
        if url and url in seen_urls:
            continue
        if url:
            seen_urls.add(url)
        src = item.get("source_name", "Unknown")
        buckets.setdefault(src, []).append(item)

    ordered_sources = sorted(
        buckets.keys(),
        key=lambda s: (counts.get(s, 0), random.random()),
    )

    selected: List[Dict[str, Any]] = []
    per_source_taken: Dict[str, int] = {s: 0 for s in ordered_sources}

    # Pass 1: enforce max_per_source (default 1 per source for maximum daily diversity)
    while len(selected) < limit:
        progressed = False
        for src in ordered_sources:
            if len(selected) >= limit:
                break
            if per_source_taken[src] >= max_per_source or not buckets[src]:
                continue
            selected.append(buckets[src].pop(0))
            per_source_taken[src] += 1
            progressed = True
        if not progressed:
            break

    # Pass 2: backfill if fewer than `limit` distinct sources had articles
    while len(selected) < limit:
        progressed = False
        for src in ordered_sources:
            if len(selected) >= limit:
                break
            if not buckets[src]:
                continue
            selected.append(buckets[src].pop(0))
            progressed = True
        if not progressed:
            break

    return selected


def fetch_new_articles(limit_per_source: int = 3) -> List[Dict[str, Any]]:
    """Fetch high-signal candidate articles from curated engineering sources."""
    sources = list(load_sources())
    random.shuffle(sources)
    per_source_items: List[List[Dict[str, Any]]] = []

    for source in sources:
        if not source.get("enabled", True):
            continue
        print(f"[Fetcher] Checking {source['name']} ({source['url']})...")
        try:
            xml_text = fetch_feed_xml(source["url"])
            parsed_items = parse_feed(xml_text, source)

            source_items = []
            for item in parsed_items:
                if is_url_processed(item["url"]):
                    continue

                # Save into database as fetched
                article_id = record_fetched_article(
                    url=item["url"],
                    source_name=item["source_name"],
                    original_title=item["title"],
                    original_summary=item["summary"],
                    original_published=item["published"]
                )
                item["article_id"] = article_id
                source_items.append(item)
                if len(source_items) >= limit_per_source:
                    break

            if source_items:
                per_source_items.append(source_items)
            print(f"[Fetcher] Found {len(source_items)} high-quality candidate(s) from {source['name']}")
        except Exception as e:
            print(f"[Fetcher] Error fetching {source['name']}: {e}")

    # Interleave round-robin across sources so callers never get all items from one source first
    new_articles: List[Dict[str, Any]] = []
    idx = 0
    while True:
        added = False
        for bucket in per_source_items:
            if idx < len(bucket):
                new_articles.append(bucket[idx])
                added = True
        if not added:
            break
        idx += 1

    return new_articles
