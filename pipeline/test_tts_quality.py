import json
import os
import tempfile
import unittest
from unittest import mock

from pipeline import tts_quality as tq


class TTSQualityTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.env = mock.patch.dict(os.environ, {
            "PIPELINE_DATA_DIR": self.tmp.name,
            "TTS_QUALITY_CER_THRESHOLD": "0.25",
            "TTS_QUALITY_MAX_RETRIES": "2",
        })
        self.env.start()
        tq.reset_stats()

    def tearDown(self):
        self.env.stop()
        self.tmp.cleanup()

    def test_flag_default_on_and_can_be_disabled(self):
        env = {k: v for k, v in os.environ.items() if k != "TTS_QUALITY_LOOP"}
        with mock.patch.dict(os.environ, env, clear=True):
            self.assertTrue(tq.is_enabled())
        with mock.patch.dict(os.environ, {"TTS_QUALITY_LOOP": "false"}):
            self.assertFalse(tq.is_enabled())
        with mock.patch.dict(os.environ, {"TTS_QUALITY_LOOP": "true"}):
            self.assertTrue(tq.is_enabled())

    def test_cer_ignores_punctuation_digits_and_arabic_letters(self):
        self.assertEqual(tq.char_error_rate("سلام، دنیا!", "سلام دنیا"), 0.0)
        self.assertEqual(tq.char_error_rate("علي ۱۲", "علی 12"), 0.0)
        self.assertGreater(tq.char_error_rate("میدان بزرگ", "مدان بزگ"), 0.1)

    def test_suspect_pairs(self):
        pairs = tq.suspect_word_pairs("این میدان بزرگ است", "این کتاب بزرگ است")
        self.assertEqual(pairs, [("میدان", "کتاب")])
        # spelling noise / split compounds are tolerated
        self.assertEqual(tq.suspect_word_pairs("پرترافیک است", "پر ترافیک است"), [])
        self.assertEqual(tq.suspect_word_pairs("این میدان بزرگ", "این میدون بزرگ"), [])
        # a vanished content word is flagged
        self.assertEqual(tq.suspect_word_pairs("این میدان بزرگ", "این بزرگ"), [("میدان", "")])

    def test_homophone_letter_swaps_are_not_errors(self):
        self.assertEqual(tq.suspect_word_pairs("برای توزیع و توسعه و هوش", "برای توضیح و توصیع و حوش"), [])
        self.assertEqual(tq.suspect_word_pairs("این است", "این هست"), [])
        # a genuinely different word is still caught, and keeps its original letters
        self.assertEqual(tq.suspect_word_pairs("نصب کن", "نصف کن"), [])  # ب/ف: close, tolerated
        self.assertEqual(tq.suspect_word_pairs("رفع مشکل", "کتاب مشکل"), [("رفع", "کتاب")])

    def test_latin_transcription_of_acronym_is_unverifiable_not_wrong(self):
        self.assertEqual(tq.suspect_word_pairs("با ای پی وی اس کار کن", "با ipvas کار کن"), [])

    def test_single_bad_word_in_long_chunk_is_caught(self):
        ref = " ".join(["کلمه"] * 40 + ["میدان"])
        hyp = " ".join(["کلمه"] * 40 + ["کتاب"])
        self.assertLess(tq.char_error_rate(ref, hyp), 0.25)  # CER alone would pass it
        self.assertEqual(len(tq.suspect_word_pairs(ref, hyp)), 1)

    def test_rewrite_rejects_latin_and_wrong_length(self):
        src = "این یک متن آزمایشی است"
        self.assertEqual(tq.rewrite_phonetic(src, chat=lambda m: "this is nginx"), src)
        self.assertEqual(tq.rewrite_phonetic(src, chat=lambda m: "این"), src)
        self.assertEqual(tq.rewrite_phonetic(src, chat=lambda m: None), src)

    def test_rewrite_accepts_and_caches(self):
        src = "این یک متن آزمایشی است"
        calls = []

        def chat(m):
            calls.append(1)
            return "این یک متن آزمایشی هست"

        self.assertEqual(tq.rewrite_phonetic(src, chat=chat), "این یک متن آزمایشی هست")
        self.assertEqual(tq.rewrite_phonetic(src, chat=chat), "این یک متن آزمایشی هست")
        self.assertEqual(len(calls), 1)

    def test_lexicon_applies_whole_words_only(self):
        lex = {"انجینیکس": "انجین اکس"}
        self.assertEqual(tq.apply_lexicon("با انجینیکس کار کن", lex), "با انجین اکس کار کن")
        self.assertEqual(tq.apply_lexicon("انجینیکسی", lex), "انجینیکسی")

    def test_passes_first_try(self):
        out = tq.synthesize_chunk(
            "سلام دنیا",
            call_tts=lambda t: b"AUDIO",
            transcribe=lambda a: "سلام دنیا",
            chat=lambda m: None,
        )
        self.assertEqual(out, b"AUDIO")
        self.assertEqual(tq.STATS["passed_first"], 1)

    def test_retry_fixes_and_learns(self):
        src = "این میدان بزرگ است"
        spoken = {}

        def chat(messages):
            user = messages[-1]["content"]
            return "این میدون بزرگ است" if "اشتباه خوانده شدند" in user else "این میدان بزرگ است"

        def call_tts(text):
            spoken["last"] = text
            return text.encode("utf-8")

        def transcribe(audio):
            return "این کتاب بزرگ است" if "میدان" in audio.decode("utf-8") else audio.decode("utf-8")

        out = tq.synthesize_chunk(src, call_tts=call_tts, transcribe=transcribe, chat=chat)
        self.assertEqual(out.decode("utf-8"), "این میدون بزرگ است")
        self.assertEqual(tq.STATS["fixed_by_retry"], 1)
        with open(os.path.join(self.tmp.name, tq.LEXICON_FILE), encoding="utf-8") as f:
            self.assertEqual(json.load(f), {"میدان": "میدون"})

    def test_gives_up_keeps_best(self):
        scores = iter(["xxxxxx", "سلام", "yyyyyy"])
        out = tq.synthesize_chunk(
            "سلام دنیا",
            call_tts=lambda t: b"A",
            transcribe=lambda a: next(scores),
            chat=lambda m: None,
        )
        self.assertEqual(out, b"A")
        self.assertEqual(tq.STATS["gave_up"], 1)

    def test_fails_open_when_whisper_down(self):
        out = tq.synthesize_chunk(
            "سلام دنیا", call_tts=lambda t: b"A", transcribe=lambda a: None, chat=lambda m: None
        )
        self.assertEqual(out, b"A")
        self.assertEqual(tq.STATS["unchecked"], 1)

    def test_returns_none_when_tts_never_works(self):
        out = tq.synthesize_chunk(
            "سلام دنیا", call_tts=lambda t: None, transcribe=lambda a: "x", chat=lambda m: None
        )
        self.assertIsNone(out)

    def test_repeated_misread_word_becomes_candidate_not_lexicon(self):
        # TTS always misreads «موتور» no matter how the text is respelled.
        def transcribe(audio):
            return audio.decode("utf-8").replace("موتور", "کتاب")

        for _ in range(2):
            tq.synthesize_chunk(
                "این موتور بزرگ است",
                call_tts=lambda t: t.encode("utf-8"),
                transcribe=transcribe,
                chat=lambda m: None,
            )
        rows = tq.candidates_report(min_count=2)
        self.assertEqual([r["word"] for r in rows], ["موتور"])
        self.assertEqual(rows[0]["count"], 2)
        self.assertEqual(rows[0]["usually_heard_as"], "کتاب")
        self.assertEqual(rows[0]["rule_skeleton"]["replace"], "")
        self.assertEqual(tq.candidates_report(min_count=3), [])
        self.assertFalse(os.path.exists(os.path.join(self.tmp.name, tq.LEXICON_FILE)))

    def test_candidate_skipped_when_tigel_rule_already_covers_word(self):
        rules = os.path.join(self.tmp.name, "rules.json")
        with open(rules, "w", encoding="utf-8") as f:
            json.dump({"rules": [{"pattern": "^موتور$", "replace": "مُتور"}]}, f, ensure_ascii=False)
        with mock.patch.dict(os.environ, {"TIGEL_RULES_FILE": rules}):
            tq.record_candidates({"موتور": {"heard": "کتاب"}}, "جمله")
            tq.record_candidates({"موتور": {"heard": "کتاب"}}, "جمله")
            rows = tq.candidates_report(min_count=2)
        self.assertTrue(rows[0]["already_covered_by_tigel_rule"])

    def test_critical_word_misread_is_caught_even_when_letters_are_close(self):
        sent = "به کالبد‌شکافی عمیق"
        self.assertEqual(tq.critical_failures(sent, "به کالبوت شکافی عمیق"), [])
        self.assertEqual(tq.critical_failures(sent, "به کال بودشکافی عمیق"), [])
        self.assertEqual(len(tq.critical_failures(sent, "به کالبوتش کافی عمیق")), 1)
        self.assertEqual(len(tq.critical_failures(sent, "به کالبوچکافی عمیق")), 1)
        # word not in what we sent => never a failure
        self.assertEqual(tq.critical_failures("سلام دنیا", "چیز دیگر"), [])

    def test_rewrite_that_undoes_a_protected_fix_is_discarded(self):
        src = "این ایپیسود و کالبد\u200cشکافی مهم است"
        undone = "این اپیزود و کالبدشکافی مهم است"
        self.assertEqual(tq.rewrite_phonetic(src, chat=lambda m: undone), src)
        kept = "این ایپیسود و کالبد\u200cشکافی بسیار مهم است"
        self.assertEqual(tq.rewrite_phonetic(src, chat=lambda m: kept), kept)

    def test_first_attempt_rewrite_is_off_by_default(self):
        seen = []

        def chat(m):
            seen.append(1)
            return "این متن آزمایشی هست"

        tq.synthesize_chunk("این متن آزمایشی است", call_tts=lambda t: b"A",
                            transcribe=lambda a: "این متن آزمایشی است", chat=chat)
        self.assertEqual(seen, [])

    def test_accepted_critical_form_is_not_flagged_as_misread_word(self):
        # «کالبوت» is the accepted sound of «کالبد» (damma -> long u); must not fail the chunk.
        out = tq.synthesize_chunk(
            "به کالبد‌شکافی عمیق بپردازیم",
            call_tts=lambda t: b"A",
            transcribe=lambda a: "به کالبوت شکافی عمیق بپردازیم",
            chat=lambda m: None,
        )
        self.assertEqual(out, b"A")
        self.assertEqual(tq.STATS["passed_first"], 1)

    def test_critical_misread_triggers_retry_then_passes(self):
        sent = "به کالبد‌شکافی عمیق بپردازیم"
        heard_by_attempt = iter(["به کالبوتش کافی عمیق بپردازیم", "به کالبوت شکافی عمیق بپردازیم"])
        calls = []

        def call_tts(text):
            calls.append(text)
            return b"A"

        out = tq.synthesize_chunk(sent, call_tts=call_tts,
                                  transcribe=lambda a: next(heard_by_attempt), chat=lambda m: None)
        self.assertEqual(out, b"A")
        self.assertEqual(len(calls), 2)
        self.assertEqual(tq.STATS["fixed_by_retry"], 1)


if __name__ == "__main__":
    unittest.main()
