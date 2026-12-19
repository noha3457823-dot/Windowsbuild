import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parents[1]))

from voiceforge_engine.errors import EngineError
from voiceforge_engine.packs import (
    CATALOG, get_pack, is_pinned, pack_total_bytes, validate_pack)
from voiceforge_engine.voices import VoiceStore


class PackTests(unittest.TestCase):
    def test_catalog_has_five_packs(self):
        ids = [p.id for p in CATALOG]
        self.assertEqual(ids, ["english-light", "english-pro", "multilingual",
                               "hindi-special", "bangla-beta"])

    def test_multilingual_has_23_languages_no_bangla(self):
        pack = get_pack("multilingual")
        self.assertEqual(len(pack.languages), 23)
        self.assertIn("hi", pack.languages)
        self.assertNotIn("bn", pack.languages)

    def test_bangla_is_experimental_with_warning(self):
        pack = get_pack("bangla-beta")
        self.assertTrue(pack.experimental)
        self.assertTrue(pack.warning)

    def test_english_light_manifest_is_fully_pinned(self):
        pack = get_pack("english-light")
        self.assertEqual(validate_pack(pack), [])
        self.assertTrue(is_pinned(pack))
        names = [f.name for f in pack.files]
        # Exactly the files ChatterboxTurboTTS.from_local(nano=True) reads.
        self.assertEqual(names, [
            "t3_nano_v1.safetensors", "s3gen_meanflow.safetensors",
            "ve.safetensors", "conds.pt", "tokenizer_config.json",
            "vocab.json", "merges.txt", "added_tokens.json",
            "special_tokens_map.json"])
        self.assertNotIn("s3gen.safetensors", names)  # ~1 GB saved
        self.assertEqual(pack_total_bytes(pack), 1_942_099_748)
        for f in pack.files:
            self.assertIn("71ccd1d0081b430592cea481f4307e764e07bc64", f.url)
            self.assertEqual(len(f.sha256), 64)

    def test_other_packs_still_unpinned_and_refused(self):
        for pack_id in ("english-pro", "multilingual", "hindi-special",
                        "bangla-beta"):
            pack = get_pack(pack_id)
            self.assertFalse(is_pinned(pack), pack_id)
            problems = validate_pack(pack)
            self.assertTrue(any("URL not pinned" in p for p in problems))
            self.assertTrue(any("checksum not pinned" in p for p in problems))

    def test_unknown_pack(self):
        with self.assertRaises(EngineError):
            get_pack("klingon")


class VoiceStoreTests(unittest.TestCase):
    def test_add_list_delete_and_consent(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = VoiceStore(Path(tmp))
            with self.assertRaises(EngineError) as ctx:
                store.add("Mine", "/tmp/a.wav", 20, consent_confirmed=False)
            self.assertEqual(ctx.exception.code, "CONSENT_REQUIRED")

            profile = store.add("Mine", "/tmp/a.wav", 20, consent_confirmed=True)
            self.assertEqual([v.name for v in store.list()], ["Mine"])
            self.assertEqual(store.get(profile.id).name, "Mine")
            store.delete(profile.id)
            self.assertEqual(store.list(), [])

    def test_too_short_sample_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = VoiceStore(Path(tmp))
            with self.assertRaises(EngineError):
                store.add("Mine", "/tmp/a.wav", 1.5, consent_confirmed=True)


if __name__ == "__main__":
    unittest.main()
