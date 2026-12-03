"""Unit tests for Tigel random multi-voice TTS and diverse source selection."""

import io
import json
import os
import tempfile
import unittest
import wave
from pathlib import Path
from unittest.mock import patch

from pipeline.audio_generator import (
    _synthesize_tigel_tts,
    generate_post_audio,
    pick_tigel_voice,
)
from pipeline.fetcher import select_diverse_articles


def _make_silent_wav(frames: int = 800, rate: int = 22050) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(b"\x00\x00" * frames)
    return buf.getvalue()


class TestTigelTTS(unittest.TestCase):
    def test_pick_tigel_voice_from_four_voices(self):
        voices = ["arman", "mehdi", "sahar", "razieh"]
        picked = {pick_tigel_voice(voices) for _ in range(40)}
        self.assertTrue(picked.issubset(set(voices)))
        self.assertGreater(len(picked), 1)

    def test_synthesize_tigel_tts_uses_consistent_voice_and_headers(self):
        wav = _make_silent_wav()
        calls = []

        class FakeResp:
            def __init__(self, data: bytes):
                self._data = data

            def read(self) -> bytes:
                return self._data

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

        class FakeOpener:
            def open(self, req, timeout=45):
                calls.append(
                    {
                        "url": req.full_url,
                        "headers": dict(req.header_items()),
                        "body": json.loads(req.data.decode("utf-8")),
                    }
                )
                return FakeResp(wav)

        long_text = "این یک جمله آزمایشی طولانی است. " * 20
        with patch.dict(
            os.environ,
            {
                "TIGEL_TTS_URL": "https://api.tigel.ir",
                "TIGEL_TTS_API_KEY": "sts_app_test_key",
            },
        ), patch("urllib.request.build_opener", return_value=FakeOpener()):
            out = _synthesize_tigel_tts(long_text, voice="sahar")

        self.assertIsNotNone(out)
        self.assertTrue(out.startswith(b"RIFF"))
        self.assertGreaterEqual(len(calls), 2)
        for c in calls:
            self.assertEqual(c["url"], "https://api.tigel.ir/api/speak")
            self.assertEqual(c["body"]["voice"], "sahar")
            headers_lower = {k.lower(): v for k, v in c["headers"].items()}
            self.assertEqual(headers_lower.get("x-api-key"), "sts_app_test_key")
            self.assertEqual(headers_lower.get("authorization"), "Bearer sts_app_test_key")

    def test_generate_post_audio_flattens_en_markers_for_tigel(self):
        wav = _make_silent_wav(frames=2000)
        sent_texts = []

        def fake_synth(script: str, voice=None):
            sent_texts.append((script, voice))
            return wav

        post = {
            "slug": "sample-post",
            "title": "بررسی کوبرنتیز",
            "description": "توضیح کوتاه",
            "audio_script": "سلام به پادکست فنی Knowly خوش آمدید. " * 5,
        }
        with tempfile.TemporaryDirectory() as tmp:
            with patch.dict(os.environ, {"TTS_PROVIDER": "tigel", "TTS_VOICE": "default"}), patch(
                "pipeline.audio_generator.pick_tigel_voice", return_value="razieh"
            ), patch(
                "pipeline.audio_generator._synthesize_tigel_tts", side_effect=fake_synth
            ):
                rel = generate_post_audio(post, lang="fa", output_dir=Path(tmp))

            self.assertEqual(rel, "/audio/posts/sample-post-fa.mp3")
            self.assertTrue((Path(tmp) / "sample-post-fa.mp3").exists())
            self.assertEqual(len(sent_texts), 1)
            self.assertNotIn("⟦EN:", sent_texts[0][0])
            self.assertEqual(sent_texts[0][1], "razieh")


class TestDiverseSourceSelection(unittest.TestCase):
    def test_prioritizes_underrepresented_sources_and_limits_one_per_source(self):
        candidates = [
            {"url": "https://k8s.io/1", "source_name": "Kubernetes Official Blog"},
            {"url": "https://k8s.io/2", "source_name": "Kubernetes Official Blog"},
            {"url": "https://cf.com/1", "source_name": "Cloudflare Engineering Blog"},
            {"url": "https://cf.com/2", "source_name": "Cloudflare Engineering Blog"},
            {"url": "https://grafana.com/1", "source_name": "Grafana Labs Engineering Blog"},
            {"url": "https://cncf.io/1", "source_name": "CNCF Official Blog"},
            {"url": "https://netflix.com/1", "source_name": "Netflix TechBlog"},
        ]
        published_counts = {
            "Kubernetes Official Blog": 8,
            "Cloudflare Engineering Blog": 4,
            "Grafana Labs Engineering Blog": 0,
            "CNCF Official Blog": 0,
            "Netflix TechBlog": 0,
        }
        selected = select_diverse_articles(candidates, limit=3, published_counts=published_counts, max_per_source=1)
        self.assertEqual(len(selected), 3)
        sources = [a["source_name"] for a in selected]
        self.assertEqual(len(set(sources)), 3)
        self.assertNotIn("Kubernetes Official Blog", sources)
        self.assertNotIn("Cloudflare Engineering Blog", sources)

    def test_backfills_if_fewer_distinct_sources_available(self):
        candidates = [
            {"url": "https://cf.com/1", "source_name": "Cloudflare Engineering Blog"},
            {"url": "https://cf.com/2", "source_name": "Cloudflare Engineering Blog"},
            {"url": "https://cf.com/3", "source_name": "Cloudflare Engineering Blog"},
        ]
        selected = select_diverse_articles(candidates, limit=3, published_counts={}, max_per_source=1)
        self.assertEqual(len(selected), 3)


class TestTigelNormalizationAndTelegramMedia(unittest.TestCase):
    def test_normalize_for_tigel_tts_preserves_english_and_strips_piper_harakat(self):
        from pipeline.text_normalizer import normalize_for_tigel_tts

        raw = "در این پادکَست فنی نُولی، سِروِرهای کوبرنتیز و ای‌بی‌پی‌اف و نودهای کِلاستِر با رم و v1.35 و نود و نه درصد بررسی می‌شوند."
        out = normalize_for_tigel_tts(raw)
        # No Piper harakat left
        self.assertNotRegex(out, r"[\u064b-\u065f\u0670]")
        # Natural bilingual forms for OmniVoice
        self.assertIn("podcast", out)
        self.assertIn("Knowly", out)
        self.assertIn("Kubernetes", out)
        self.assertIn("eBPF", out)
        self.assertIn("RAM", out)
        self.assertIn("1.35", out)
        # Cluster node -> گره while ninety stays نود و نه
        self.assertIn("گره‌های", out)
        self.assertIn("نود و نه درصد", out)

    def test_telegram_highlights_and_caption(self):
        from pipeline.telegram_publisher import _build_telegram_caption, _extract_key_highlights

        md = "## معماری کنترل‌پلین\nمتن\n\n## بهینه‌سازی حافظه\nمتن"
        highlights = _extract_key_highlights(md)
        self.assertEqual(highlights, ["معماری کنترل‌پلین", "بهینه‌سازی حافظه"])
        caption = _build_telegram_caption("عنوان تست", "توضیح تست", "test-slug", ["Kubernetes"], highlights=highlights)
        self.assertIn("معماری کنترل‌پلین", caption)
        self.assertLessEqual(len(caption), 1024)


if __name__ == "__main__":
    unittest.main()
