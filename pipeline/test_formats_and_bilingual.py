"""Unit tests for multi-format posts, Telegram templates, covers, and guaranteed bilingual EN+FA generation."""

import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image

from pipeline.cover_generator import backfill_all_covers, resolve_post_covers
from pipeline.fetcher import _http_get_text
from pipeline.post_formats import classify_post_format
from pipeline.publisher import format_hugo_post, publish_post
from pipeline.telegram_publisher import _build_telegram_caption
from pipeline.translator import _is_valid_english_block, translate_article


def _make_sample_english_md(topic: str = "Kubernetes eBPF Networking") -> str:
    return (
        f"## Architectural Bottlenecks in {topic}\n\n"
        "In production Linux and Kubernetes clusters, legacy iptables chains introduce quadratic packet "
        "inspection overhead as service endpoints scale past several thousand entries. Under bursty "
        "microservice traffic, connection tracking tables contend on kernel locks and increase p99 tail latency.\n\n"
        "## Under-the-Hood Mechanics and Verification\n\n"
        "Modern eBPF data paths attach directly to socket and XDP hooks, replacing linear rule traversal "
        "with O(1) hash map lookups inside the kernel. Operators can inspect live socket maps and verify "
        "packet forwarding efficiency without restarting workloads.\n\n"
        "```bash\nbpftool map list\nkubectl -n kube-system get pods -l k8s-app=cilium\n```\n\n"
        "## Production SRE Takeaways\n\n"
        "Always benchmark p99 latency under realistic connection churn, monitor conntrack table saturation, "
        "verify kernel version compatibility across your worker node fleet, enable Hubble or eBPF flow metrics, "
        "and roll out kernel dataplane upgrades canary-first across isolated node pools before cluster-wide cutover."
    )


def _make_sample_persian_md() -> str:
    return (
        "## گلوگاه‌های معماری در شبکه کوبرنتیز\n\n"
        "در کلاسترهای پروداکشن کوبرنتیز، استفاده از قوانین سنتی iptables در مقیاس چند هزار سرویس باعث افزایش "
        "تاخیر دم یا p99 و رقابت قفل‌ها در جدول conntrack هسته لینوکس می‌شود.\n\n"
        "## مکانیزم داخلی eBPF و XDP\n\n"
        "مسیر داده مبتنی بر eBPF به جای پیمایش خطی زنجیره‌های شبکه، از جدول‌های هش در هسته لینوکس استفاده می‌کند "
        "و بسته‌ها را با پیچیدگی ثابت هدایت می‌کند.\n\n"
        "## نکات عملیاتی برای تیم‌های SRE\n\n"
        "پیش از مهاجرت کامل، بنچمارک تاخیر و مصرف حافظه هسته را روی یک نود پول آزمایشی بررسی کنید."
    )


class TestPostFormatsAndRotation(unittest.TestCase):
    def test_keyword_classification_picks_expected_formats(self):
        self.assertEqual(
            classify_post_format({"title": "Nginx vs Envoy: Benchmark Comparison", "summary": "A vs B"}),
            "battle",
        )
        self.assertEqual(
            classify_post_format({"title": "CVE-2026-1234 security vulnerability in Linux", "summary": "Advisory released"}),
            "news_flash",
        )
        self.assertEqual(
            classify_post_format({"title": "Debugging OOMKill outage postmortem", "summary": "Production failure"}),
            "war_story",
        )
        self.assertEqual(
            classify_post_format({"title": "How to migrate cgroup v2 step-by-step guide", "summary": "Tutorial"}),
            "howto",
        )

    def test_rotation_avoids_repeating_recent_format(self):
        generic = {"title": "Exploring distributed storage engines", "summary": "Architecture overview"}
        fmt = classify_post_format(generic, recent_formats=["deep_dive", "howto"])
        self.assertNotIn(fmt, ("deep_dive", "howto"))


class TestGuaranteedEnglishGeneration(unittest.TestCase):
    def test_is_valid_english_block_rejects_persian_or_short(self):
        fa_block = {"title": "مقاله فارسی", "content_markdown": _make_sample_persian_md()}
        self.assertFalse(_is_valid_english_block({"title": "Short", "content_markdown": "Too short"}, fa_block))
        self.assertFalse(_is_valid_english_block({"title": "عنوان فارسی", "content_markdown": _make_sample_persian_md()}, fa_block))
        self.assertTrue(
            _is_valid_english_block(
                {"title": "Kubernetes eBPF Dataplane Deep Dive", "content_markdown": _make_sample_english_md()},
                fa_block,
            )
        )

    def test_translate_article_runs_second_pass_when_english_missing(self):
        calls = []

        def fake_llm(prompt: str, max_tokens: int = 4000):
            calls.append(prompt)
            if len(calls) == 1:
                # First call returns ONLY Persian `fa` without `en`
                return {
                    "slug": "ebpf-packet-steering",
                    "fa": {
                        "title": "شتاب‌دهی شبکه با eBPF در لینوکس",
                        "hook": "چرا iptables در مقیاس بالا کند می‌شود؟",
                        "description": "بررسی معماری eBPF و حذف سربار conntrack در کلاسترهای پرترافیک.",
                        "categories": ["لینوکس و شبکه"],
                        "tags": ["eBPF", "Linux", "Kubernetes"],
                        "telegram_bullets": ["کاهش ۴۰ درصدی تاخیر", "حذف پیمایش خطی", "مانیتورینگ دقیق"],
                        "code_snippet": "bpftool prog list",
                        "content_markdown": _make_sample_persian_md(),
                        "audio_script": "پادکست آزمایشی فارسی",
                    },
                }
            # Second call is dedicated English prompt
            return {
                "en": {
                    "title": "Accelerating Linux Networking with eBPF",
                    "description": "Deep architectural analysis of eBPF datapaths and conntrack bypass in Linux.",
                    "categories": ["Linux & Networking"],
                    "tags": ["eBPF", "Linux", "Kubernetes"],
                    "content_markdown": _make_sample_english_md(),
                    "audio_script": "Welcome to the Knowly Engineering Podcast. Today we examine eBPF packet steering.",
                }
            }

        article = {
            "title": "Accelerating Linux Networking with eBPF",
            "url": "https://example.com/ebpf",
            "source_name": "Cloudflare Engineering Blog",
            "summary": "Detailed summary of eBPF socket lookup and XDP packet acceleration.",
            "default_tags": ["eBPF", "Linux"],
        }

        with patch("pipeline.translator.get_recent_formats", return_value=[]), patch(
            "pipeline.translator._call_active_llm", side_effect=fake_llm
        ), patch("pipeline.translator.LLM_PROVIDER", "nexusllm"):
            res = translate_article(article, post_format="deep_dive")

        self.assertEqual(len(calls), 2)
        self.assertEqual(res["slug"], "ebpf-packet-steering")
        self.assertEqual(res["content_kind"], "deep_dive")
        self.assertTrue(_is_valid_english_block(res["en"], res["fa"]))
        self.assertIn("Accelerating Linux Networking", res["en"]["title"])


class TestDistinctTelegramFormats(unittest.TestCase):
    def test_all_five_telegram_formats_render_distinct_layouts_within_limit(self):
        outputs = {}
        for kind in ("battle", "war_story", "news_flash", "howto", "deep_dive"):
            cap = _build_telegram_caption(
                title="مقایسه و بررسی معماری شبکه در کوبرنتیز",
                description="تحلیل فنی جامع از کارایی، مصرف منابع و نکات عملیاتی در محیط پروداکشن.",
                slug="k8s-network-check",
                tags=["Kubernetes", "Networking", "SRE"],
                hook="آیا انتخاب پیش‌فرض سیستم عامل زیر بار بالا دوام می‌آورد؟",
                content_kind=kind,
                telegram_bullets=["نکته اول معماری", "کاهش تاخیر p99", "پایش متریک‌ها"],
                code_snippet="kubectl get pods -A -o wide",
            )
            self.assertLessEqual(len(cap), 1024, f"{kind} exceeded Telegram caption limit")
            outputs[kind] = cap

        self.assertIn("نبرد معماری", outputs["battle"])
        self.assertIn("محورهای نبرد", outputs["battle"])
        self.assertIn("پرونده خرابی ساعت ۳ صبح", outputs["war_story"])
        self.assertIn("سناریوی بحران", outputs["war_story"])
        self.assertIn("رادار فناوری نولی", outputs["news_flash"])
        self.assertIn("چرا مهم است؟", outputs["news_flash"])
        self.assertIn("تقلب‌نامه", outputs["howto"])
        self.assertIn("<pre><code>kubectl get pods -A -o wide</code></pre>", outputs["howto"])
        self.assertIn("1️⃣ نکته اول معماری", outputs["deep_dive"])


class TestCoversAndBilingualPublisher(unittest.TestCase):
    def test_resolve_post_covers_generates_fa_and_en_and_downloads_source_image(self):
        with tempfile.TemporaryDirectory() as tmp:
            covers_dir = Path(tmp) / "covers"
            # Case 1: Branded topic-aware covers when no source image URL exists
            res = resolve_post_covers(
                slug="cilium-vs-kube-proxy",
                fa_title="نبرد معماری: Cilium در برابر kube-proxy",
                en_title="Architecture Battle: Cilium vs kube-proxy",
                tags=["Kubernetes", "eBPF", "Networking"],
                post_format="battle",
                source_name="CNCF Blog",
                image_url="",
                covers_dir=covers_dir,
            )
            self.assertEqual(res["fa_cover"], "/images/covers/cilium-vs-kube-proxy.jpg")
            self.assertEqual(res["en_cover"], "/images/covers/cilium-vs-kube-proxy-en.jpg")
            self.assertTrue((covers_dir / "cilium-vs-kube-proxy.jpg").exists())
            self.assertTrue((covers_dir / "cilium-vs-kube-proxy-en.jpg").exists())
            self.assertIsNotNone(res["telegram_image"])

            # Case 2: Reachable source image saved locally and shared
            img_buf = io.BytesIO()
            Image.new("RGB", (600, 320), (20, 60, 100)).save(img_buf, format="JPEG")
            fake_bytes = img_buf.getvalue()

            class FakeResp:
                status_code = 200
                headers = {"content-type": "image/jpeg"}
                content = fake_bytes

            with patch("pipeline.cover_generator.requests.get", return_value=FakeResp()):
                res_remote = resolve_post_covers(
                    slug="remote-hero",
                    fa_title="مقاله با عکس منبع",
                    en_title="Article With Source Hero",
                    tags=["Docker"],
                    image_url="https://example.com/hero.jpg",
                    covers_dir=covers_dir,
                )
            self.assertEqual(res_remote["fa_cover"], "/images/covers/remote-hero.jpg")
            self.assertEqual(res_remote["en_cover"], "/images/covers/remote-hero.jpg")
            self.assertTrue((covers_dir / "remote-hero.jpg").exists())

    def test_publish_post_writes_bilingual_files_with_cover_and_format(self):
        with tempfile.TemporaryDirectory() as tmp:
            fa_dir = Path(tmp) / "fa"
            en_dir = Path(tmp) / "en"
            post_data = {
                "slug": "test-bilingual-post",
                "content_kind": "battle",
                "fa": {
                    "title": "مقاله فارسی",
                    "description": "توضیح فارسی",
                    "tags": ["Kubernetes"],
                    "categories": ["ابری"],
                    "link": "https://example.com",
                    "content_markdown": _make_sample_persian_md(),
                },
                "en": {
                    "title": "English Post Title",
                    "description": "English description",
                    "tags": ["Kubernetes"],
                    "categories": ["Cloud"],
                    "link": "https://example.com",
                    "content_markdown": _make_sample_english_md(),
                },
            }
            with patch("pipeline.publisher.POSTS_FA_DIR", fa_dir), patch(
                "pipeline.publisher.POSTS_EN_DIR", en_dir
            ), patch("pipeline.publisher.HUGO_REBUILD_ON_PUBLISH", False):
                res = publish_post(
                    post_data=post_data,
                    is_approved=True,
                    audit_score=95,
                    audit_notes=["PASS"],
                    audio_url={"fa": "/audio/posts/test-fa.mp3", "en": "/audio/posts/test-en.mp3"},
                    cover_urls={"fa": "/images/covers/test.jpg", "en": "/images/covers/test-en.jpg"},
                )

            self.assertIn("fa", res)
            self.assertIn("en", res)
            fa_txt = res["fa"].read_text(encoding="utf-8")
            en_txt = res["en"].read_text(encoding="utf-8")
            self.assertIn('post_format = "battle"', fa_txt)
            self.assertIn('featuredImage = "/images/covers/test.jpg"', fa_txt)
            self.assertIn('post_format = "battle"', en_txt)
            self.assertIn('featuredImage = "/images/covers/test-en.jpg"', en_txt)
            self.assertIn('translationKey = "test-bilingual-post"', en_txt)

    def test_backfill_all_covers_populates_missing_covers(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            fa_dir = root / "fa"
            en_dir = root / "en"
            covers_dir = root / "covers"
            fa_dir.mkdir()
            en_dir.mkdir()

            (fa_dir / "old-post.md").write_text(
                '+++\ntitle = "پست قدیمی بدون کاور"\ndate = 2026-11-01\ntags = ["Kubernetes"]\n+++\nمتن مقاله\n',
                encoding="utf-8",
            )
            (en_dir / "old-post.md").write_text(
                '+++\ntitle = "Old Post Without Cover"\ndate = 2026-11-01\ntags = ["Kubernetes"]\n+++\nBody text\n',
                encoding="utf-8",
            )

            with patch("pipeline.cover_generator.BASE_DIR", root):
                updated = backfill_all_covers(
                    fetch_remote=False,
                    posts_fa_dir=fa_dir,
                    posts_en_dir=en_dir,
                    covers_dir=covers_dir,
                )

            self.assertEqual(updated, 2)
            self.assertTrue((covers_dir / "old-post.jpg").exists())
            self.assertTrue((covers_dir / "old-post-en.jpg").exists())
            self.assertIn('featuredImage = "/images/covers/old-post.jpg"', (fa_dir / "old-post.md").read_text(encoding="utf-8"))
            self.assertIn('featuredImage = "/images/covers/old-post-en.jpg"', (en_dir / "old-post.md").read_text(encoding="utf-8"))

    def test_fetcher_http_get_text_uses_outbound_proxy_and_falls_back_to_direct(self):
        seen_proxies = []

        class FakeResp:
            status_code = 200
            encoding = "utf-8"
            text = "<rss>ok</rss>"

        def fake_get(url, headers=None, proxies=None, timeout=12):
            seen_proxies.append(proxies)
            if proxies is not None:
                raise ConnectionError("proxy down")
            return FakeResp()

        with patch("pipeline.fetcher.get_outbound_proxies", return_value={"http": "socks5h://127.0.0.1:1080", "https": "socks5h://127.0.0.1:1080"}), patch(
            "pipeline.fetcher.requests.get", side_effect=fake_get
        ):
            out = _http_get_text("https://example.com/feed.xml", accept="text/xml")

        self.assertEqual(out, "<rss>ok</rss>")
        self.assertEqual(len(seen_proxies), 2)
        self.assertIsNotNone(seen_proxies[0])
        self.assertIsNone(seen_proxies[1])


if __name__ == "__main__":
    unittest.main()
