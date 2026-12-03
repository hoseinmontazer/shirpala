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
                "TIGEL_TTS_URL": "https://api.tigen.ir",
                "TIGEL_TTS_API_KEY": "sts_app_test_key",
                "TTS_QUALITY_LOOP": "false",  # loop is on by default; this test counts raw Tigel calls
            },
        ), patch("urllib.request.build_opener", return_value=FakeOpener()):
            out = _synthesize_tigel_tts(long_text, voice="sahar")

        self.assertIsNotNone(out)
        self.assertTrue(out.startswith(b"RIFF"))
        self.assertGreaterEqual(len(calls), 2)
        for c in calls:
            self.assertEqual(c["url"], "https://api.tigen.ir/api/speak")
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

        raw = "در این پادکَست فنی نُولی، Nginx و سِروِرهای Kubernetes و eBPF و نودهای کِلاستِر با RAM و v1.35 و نود و نه درصد بررسی می‌شوند."
        out = normalize_for_tigel_tts(raw)
        # No Piper harakat and no raw English words left for Tigel's Persian voices
        self.assertNotRegex(out, r"[\u064b-\u065f\u0670]")
        self.assertNotRegex(out, r"[A-Za-z]")
        self.assertIn("انجین‌ایکس", out)
        self.assertIn("پادکست", out)
        self.assertIn("نولی", out)
        self.assertIn("کوبرنتیز", out)
        self.assertIn("ای‌بی‌پی‌اف", out)
        self.assertIn("رم", out)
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

        hook_caption = _build_telegram_caption(
            "Nginx در برابر Envoy",
            "مقایسه معماری",
            "nginx-vs-envoy",
            ["Nginx", "Envoy"],
            hook="چرا ۹۰٪ تیم‌ها Proxy اشتباهی انتخاب می‌کنند؟",
            content_kind="battle",
        )
        self.assertIn("چرا ۹۰٪ تیم‌ها", hook_caption)
        self.assertIn("نبرد معماری", hook_caption)


class TestOriginalAndTwoHostPodcast(unittest.TestCase):
    def test_dialogue_parsing_and_two_host_tigel_tts(self):
        from pipeline.audio_generator import (
            parse_dialogue_turns,
            pick_tigel_dialogue_pair,
            strip_dialogue_labels,
        )

        dialogue = (
            "[HOST_A]: سلام به همه شنوندگان podcast فنی Knowly.\n"
            "[HOST_B]: امروز سراغ Nginx در برابر Envoy رفتیم.\n"
            "[HOST_A]: کدوم یکی توی پروداکشن بهتره؟\n"
            "[HOST_B]: بستگی به نیاز سرویس‌مش و مصرف RAM داره."
        )
        turns = parse_dialogue_turns(dialogue)
        self.assertEqual(len(turns), 4)
        self.assertEqual(turns[0][0], "HOST_A")
        self.assertEqual(turns[1][0], "HOST_B")
        self.assertNotIn("[HOST_A]:", strip_dialogue_labels(dialogue))

        pair = pick_tigel_dialogue_pair(["arman", "mehdi", "sahar", "razieh"])
        self.assertEqual(len(pair), 2)
        self.assertNotEqual(pair[0], pair[1])

        wav = _make_silent_wav(frames=2000)
        called_voices = []

        def fake_synth(script: str, voice=None):
            called_voices.append(voice)
            return wav

        post = {"slug": "battle-test", "audio_script": dialogue}
        with tempfile.TemporaryDirectory() as tmp:
            with patch.dict(os.environ, {"TTS_PROVIDER": "tigel"}), patch(
                "pipeline.audio_generator.pick_tigel_dialogue_pair", return_value=("arman", "sahar")
            ), patch(
                "pipeline.audio_generator._synthesize_tigel_tts", side_effect=fake_synth
            ):
                rel = generate_post_audio(post, lang="fa", output_dir=Path(tmp))

            self.assertEqual(rel, "/audio/posts/battle-test-fa.mp3")
            self.assertEqual(called_voices, ["arman", "sahar", "arman", "sahar"])

    def test_pick_next_original_topics_skips_processed(self):
        from pipeline.db import init_db, record_fetched_article
        from pipeline.original_generator import pick_next_original_topics

        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "test.db"
            init_db(db_path=db_path)
            first = pick_next_original_topics(limit=2, db_path=db_path)
            self.assertEqual(len(first), 2)
            self.assertEqual({t["kind"] for t in first}, {"battle", "war_story"})

            record_fetched_article(
                url=f"original://{first[0]['slug']}",
                source_name="Knowly Original",
                original_title=first[0]["title"],
                db_path=db_path,
            )
            second = pick_next_original_topics(limit=1, db_path=db_path)
            self.assertEqual(len(second), 1)
            self.assertNotEqual(second[0]["slug"], first[0]["slug"])

    def test_generate_daily_quiz_dedup_and_send_poll(self):
        from pipeline.db import init_db
        from pipeline.quiz_generator import generate_daily_quiz
        from pipeline.telegram_publisher import send_telegram_quiz

        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "quiz.db"
            init_db(db_path=db_path)
            q1 = generate_daily_quiz(db_path=db_path)
            q2 = generate_daily_quiz(db_path=db_path)
            self.assertIsNotNone(q1)
            self.assertIsNotNone(q2)
            self.assertNotEqual(q1["slug"], q2["slug"])
            self.assertEqual(len(q1["options"]), 4)
            self.assertIn(q1["correct_option_id"], (0, 1, 2, 3))

        captured = {}

        class FakePostResp:
            def json(self):
                return {"ok": True}

        def fake_post(url, json=None, proxies=None, timeout=30):
            captured["url"] = url
            captured["payload"] = json
            return FakePostResp()

        with patch("pipeline.telegram_publisher.TELEGRAM_ENABLED", True), patch(
            "pipeline.telegram_publisher.TELEGRAM_BOT_TOKEN", "123:ABC"
        ), patch(
            "pipeline.telegram_publisher.TELEGRAM_CHANNEL_ID", "@knowly_test"
        ), patch(
            "pipeline.telegram_publisher.requests.post", side_effect=fake_post
        ):
            ok = send_telegram_quiz(
                question=q1["question"],
                options=q1["options"],
                correct_option_id=q1["correct_option_id"],
                explanation=q1["explanation"],
            )
        self.assertTrue(ok)
        self.assertTrue(captured["url"].endswith("/sendPoll"))
        self.assertEqual(captured["payload"]["type"], "quiz")
        self.assertEqual(len(captured["payload"]["options"]), 4)


if __name__ == "__main__":
    unittest.main()
