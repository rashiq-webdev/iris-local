import importlib.util
import json
import tempfile
import unittest
from pathlib import Path

from jarvis_core import community_catalog as cc
from jarvis_core import model_catalog, recommend


def entry(**changes):
    value = {
        "id": "example-abliterated-8b",
        "name": "Example Abliterated 8B",
        "category": "abliterated",
        "modification": "abliterated",
        "publisher": "example_publisher",
        "base_model": {"name": "Example 8B", "publisher": "Example Lab", "url": "https://ollama.com/library/example"},
        "params_b": 8,
        "moe": False,
        "active_params_b": None,
        "quantization": "Q4_K_M",
        "download_gb": 4.9,
        "context_max": 32768,
        "ollama_tag": "example_publisher/example-abliterated:8b",
        "hf_repo": None,
        "listing_digest": "0123456789ab",
        "source_url": "https://ollama.com/example_publisher/example-abliterated:8b",
        "inputs": ["text"],
        "tools": True,
        "thinking": False,
        "license": {"name": "Apache-2.0", "url": None, "commercial": True, "restrictions": ""},
        "known_limitations": ["Safety training removed by the publisher."],
        "verified": {"date": "2026-12-04", "source": "ollama.com tag page"},
    }
    value.update(changes)
    return value


def catalog(*entries):
    return {"schema": 1, "version": "test", "models": list(entries)}


class CommunityCatalogRules(unittest.TestCase):
    def test_a_valid_entry_passes(self):
        cc.validate(catalog(entry()))

    def test_rejects_unknown_category_and_modification(self):
        for changes in ({"category": "official"}, {"modification": "magic"}):
            with self.assertRaises(cc.CommunityCatalogError):
                cc.validate(catalog(entry(**changes)))

    def test_community_models_are_never_automatic(self):
        for flag in ("auto_download", "onboarding", "recommended"):
            with self.assertRaises(cc.CommunityCatalogError, msg=flag):
                cc.validate(catalog(entry(**{flag: True})))
        with self.assertRaises(cc.CommunityCatalogError):
            cc.validate(catalog(entry(status="supported")))

    def test_needs_a_source_a_license_and_an_upstream_model(self):
        for changes in ({"ollama_tag": None, "hf_repo": None}, {"license": {"name": "", "commercial": True}},
                        {"base_model": {"publisher": "x"}}, {"source_url": "https://example.com/model"},
                        {"source_url": "http://ollama.com/x/y"}, {"listing_digest": "xyz"},
                        {"ollama_tag": "bad tag with spaces"}, {"ollama_tag": "ns/model:8b-cloud"},
                        {"download_gb": 0}, {"download_gb": True}, {"inputs": ["audio"]}):
            with self.assertRaises(cc.CommunityCatalogError, msg=str(changes)):
                cc.validate(catalog(entry(**changes)))

    def test_rejects_duplicates(self):
        with self.assertRaises(cc.CommunityCatalogError):
            cc.validate(catalog(entry(), entry(ollama_tag="example_publisher/other:8b")))
        with self.assertRaises(cc.CommunityCatalogError):
            cc.validate(catalog(entry(), entry(id="other")))

    def test_rejects_a_collision_with_the_official_catalog(self):
        official = model_catalog.models()[0]
        official_tag = official["engines"]["ollama"]["tag"]
        with self.assertRaises(cc.CommunityCatalogError):
            cc.validate(catalog(entry(ollama_tag=official_tag)))
        with self.assertRaises(cc.CommunityCatalogError):
            cc.validate(catalog(entry(id=official["id"])))

    def test_describe_shows_everything_the_screen_needs_and_grants_nothing(self):
        shown = cc.describe(entry())
        for key in ("base_model", "publisher", "modification", "license", "download_gb", "engines",
                    "tool_calling", "known_limitations", "experimental"):
            self.assertIn(key, shown)
        self.assertEqual(shown["tag"], "example_publisher/example-abliterated:8b")
        self.assertTrue(shown["experimental"])
        self.assertFalse(shown["may_download_automatically"])
        self.assertEqual(shown["starts_in"], "chat-only")
        self.assertFalse(shown["tool_calling"]["verified_by_jarvis"])  # a listing's badge is a claim, not a test

    def test_activation_needs_the_users_exact_choice(self):
        item = entry()
        self.assertTrue(cc.may_activate(item, "example-abliterated-8b"))
        for chosen in (None, "", "example", "example-abliterated-8b ", 5):
            self.assertFalse(cc.may_activate(item, chosen))
        self.assertEqual(cc.onboarding_candidates(), [])

    def test_loads_from_a_file_and_hands_out_copies(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "community.json"
            path.write_text(json.dumps(catalog(entry())), encoding="utf-8")
            first = cc.load(path)
            first["models"][0]["name"] = "changed"
            self.assertEqual(cc.load(path)["models"][0]["name"], "Example Abliterated 8B")
            path.write_text("{not json", encoding="utf-8")
            with self.assertRaises(cc.CommunityCatalogError):
                cc.load(path)


class BundledCommunityCatalog(unittest.TestCase):
    def test_the_bundled_file_is_valid_and_experimental(self):
        data = cc.load()
        self.assertGreater(len(data["models"]), 0)
        for item in data["models"]:
            self.assertTrue(cc.describe(item)["experimental"])
            self.assertIn(item["category"], cc.CATEGORIES)

    def test_community_models_stay_out_of_the_official_catalog_and_recommendations(self):
        official_ids = {item["id"] for item in model_catalog.models()}
        official_tags = {item["engines"]["ollama"]["tag"] for item in model_catalog.models()
                         if "ollama" in item["engines"]}
        for item in cc.models():
            self.assertNotIn(item["id"], official_ids)
            self.assertNotIn(item.get("ollama_tag"), official_tags)
            self.assertIsNone(model_catalog.by_tag(item.get("ollama_tag")))
        source = Path(recommend.__file__).read_text(encoding="utf-8")
        self.assertNotIn("community_catalog", source)

    def test_every_bundled_entry_was_verified_on_a_live_page(self):
        for item in cc.models():
            self.assertTrue(item["verified"]["date"].startswith("2026-"))
            self.assertTrue(item["source_url"].startswith("https://"))
            self.assertTrue(item["license"]["name"])


def _script(name):
    path = Path(__file__).resolve().parents[1] / "scripts" / f"{name}.py"
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class GeneratedCopiesStayInSync(unittest.TestCase):
    """The website data and the document are generated from the config file: they must never drift from it."""

    def test_website_data_matches_the_catalog(self):
        root = Path(__file__).resolve().parents[1]
        made = _script("website_catalog").site_community(cc.load())
        saved = json.loads((root / "website" / "data" / "community_catalog.json").read_text(encoding="utf-8"))
        self.assertEqual(saved, made, "run: python scripts/website_catalog.py")

    def test_the_document_matches_the_catalog(self):
        root = Path(__file__).resolve().parents[1]
        made = _script("model_catalog_docs").community_doc(cc.load())
        saved = (root / "docs" / "intelligence" / "COMMUNITY_CATALOG.md").read_text(encoding="utf-8")
        self.assertEqual(saved.splitlines(), made.splitlines(), "run: python scripts/model_catalog_docs.py")


if __name__ == "__main__":
    unittest.main()
