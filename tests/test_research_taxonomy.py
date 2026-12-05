import sys
from pathlib import Path
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import my_toolkit as kit


class TaxonomyEvidenceTests(unittest.TestCase):
    def test_catalog_has_exactly_one_primary_owner(self):
        pins, categories, _, known = kit.inventory()
        owners = [ident for row in categories.values() for ident in row["tools"]]
        self.assertCountEqual(owners, pins.keys())
        self.assertEqual(set(pins), {ident for ident, row in known.items()
                                    if row["admission"] == "PINNED_CATALOG"})
        for category, row in categories.items():
            for ident in row["tools"]:
                self.assertEqual(known[ident]["primary"], category)

    def test_annotations_cannot_restate_ownership_or_admission(self):
        register = kit.json_file(kit.CANDIDATES)
        pins = kit.core.load_catalog(kit.core.DEFAULT_CATALOG)
        self.assertLessEqual(set(register["catalogAnnotations"]), set(pins))
        self.assertNotIn("counts", register)
        self.assertTrue(set(pins).isdisjoint(row["id"] for row in register["tools"]))
        self.assertEqual(len(register["tools"]), len({r["id"] for r in register["tools"]}))
        for ident, annotation in register["catalogAnnotations"].items():
            with self.subTest(ident=ident):
                self.assertFalse({"id", "primary", "admission"} & annotation.keys())
                self.assertTrue(annotation["source"].startswith("https://"))
                size = annotation["verifiedCompressedBytes"]
                if size is None:
                    self.assertEqual(annotation["sizeMethod"], "NOT_MEASURED")
                else:
                    self.assertGreater(size, 0)
                    self.assertIn(annotation["sizeMethod"],
                                  ("github_release_asset_metadata", "official_download_measured"))
        for row in register["tools"]:
            self.assertIn(row["admission"], ("OS_BUILTIN", "RESEARCH_ONLY"))
            self.assertTrue(row["source"].startswith("https://"))
            self.assertIsNone(row["verifiedCompressedBytes"])
            self.assertEqual(row["sizeMethod"], "NOT_MEASURED")


if __name__ == "__main__":
    unittest.main()
