import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parents[1]))

from voiceforge_engine.chunking import (
    MAX_WORDS_PER_GENERATION, chunk_text, count_words, estimate_seconds,
    split_sentences)


class ChunkingTests(unittest.TestCase):
    def test_empty(self):
        self.assertEqual(chunk_text(""), [])
        self.assertEqual(chunk_text("   "), [])

    def test_short_text_one_chunk(self):
        self.assertEqual(chunk_text("Hello world."), ["Hello world."])

    def test_merges_short_sentences(self):
        chunks = chunk_text("One. Two. Three.")
        self.assertEqual(chunks, ["One. Two. Three."])

    def test_never_exceeds_hard_max(self):
        text = " ".join(f"Sentence number {i} has some words in it." for i in range(60))
        chunks = chunk_text(text)
        self.assertGreater(len(chunks), 1)
        self.assertTrue(all(len(c) <= 300 for c in chunks))

    def test_very_long_sentence_split(self):
        text = "word " * 200 + "end."
        chunks = chunk_text(text.strip())
        self.assertTrue(all(len(c) <= 300 for c in chunks))
        self.assertGreater(len(chunks), 1)

    def test_bengali_danda(self):
        sentences = split_sentences("আমি বাংলায় কথা বলি। তুমি কেমন আছো? ভালো আছি।")
        self.assertEqual(len(sentences), 3)

    def test_hindi_danda(self):
        sentences = split_sentences("यह एक परीक्षण है। दूसरा वाक्य यहाँ है।")
        self.assertEqual(len(sentences), 2)

    def test_word_limit(self):
        self.assertEqual(MAX_WORDS_PER_GENERATION, 2000)
        self.assertEqual(count_words(""), 0)
        self.assertEqual(count_words("one two  three\nfour"), 4)
        self.assertEqual(count_words("আমি বাংলায় কথা বলি"), 4)

    def test_estimate(self):
        self.assertEqual(estimate_seconds(""), 0.0)
        self.assertGreater(estimate_seconds("x" * 130), 9)


if __name__ == "__main__":
    unittest.main()
