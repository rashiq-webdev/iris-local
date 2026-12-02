import json
import os
import tempfile
import unittest
from copy import deepcopy
from pathlib import Path

from jarvis_core import model_catalog as catalog


class CatalogTests(unittest.TestCase):
    def setUp(self):
        self.entry = catalog.load()["models"][0]
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / "catalog.json"

    def write(self, value):
        self.path.write_text(json.dumps(value), encoding="utf-8")

    def test_shipped_catalog_and_lookups(self):
        shipped = catalog.load()
        self.assertEqual(shipped["schema"], 1)
        entries = catalog.models()
        self.assertEqual(entries, shipped["models"])
        ids = [entry["id"] for entry in entries]
        self.assertEqual(len(ids), len(set(ids)))
        for entry in entries:
            with self.subTest(model=entry["id"]):
                tag = entry["engines"]["ollama"]["tag"]
                self.assertFalse(any(p == "cloud" or p.endswith("-cloud")
                                     for p in tag.split(":")))
                self.assertEqual(catalog.by_id(entry["id"]), entry)
                self.assertEqual(catalog.by_tag(tag), entry)
        self.assertIsNone(catalog.by_id("unknown"))
        self.assertIsNone(catalog.by_tag("unknown"))

    def test_schema_and_structure(self):
        for value in ([], {}, {"schema": True}, {"schema": 2, "models": []},
                      {"schema": 1, "models": {}}, {"schema": 1, "models": [None]}):
            with self.subTest(value=value):
                self.write(value)
                with self.assertRaises(catalog.CatalogError):
                    catalog.load(self.path)

    def test_invalid_fields(self):
        cases = {
            "id": [None, "", "UPPER", ".start", "a_b", "a" * 65],
            "engines.ollama.tag": [
                None, "", "-start", "name:", "name::v", "ns/name", "a" * 65,
                "name:" + "a" * 65, "cloud", "name-cloud", "name:v-cloud",
                "name:cloud", "name\n",
            ],
            "params_b": [None, 0, -1, True, "1", float("nan")],
            "engines.ollama.download_gb": [None, 0, -1, False, float("inf")],
            "license.commercial": [None, 1, "true"],
            "purposes": ["voice", ["unknown"], [None]],
            "status": [None, "retired"],
        }
        for field, values in cases.items():
            for value in values:
                with self.subTest(field=field, value=value):
                    entry = deepcopy(self.entry)
                    parent = entry
                    *keys, last = field.split(".")
                    for key in keys:
                        parent = parent[key]
                    parent[last] = value
                    self.write({"schema": 1, "models": [entry]})
                    with self.assertRaises(catalog.CatalogError):
                        catalog.load(self.path)

    def test_missing_id_and_duplicates(self):
        missing = deepcopy(self.entry)
        del missing["id"]
        same_tag = dict(self.entry, id="another-id")
        for entries, message in (
            ([missing], "id"),
            ([self.entry, self.entry], "duplicate id"),
            ([self.entry, same_tag], "duplicate Ollama tag"),
        ):
            with self.subTest(message=message):
                self.write({"schema": 1, "models": entries})
                with self.assertRaisesRegex(catalog.CatalogError, message):
                    catalog.load(self.path)

    def test_cache_isolation_and_invalidation(self):
        self.write({"schema": 1, "models": [self.entry]})
        before = self.path.stat().st_mtime_ns
        catalog.load(self.path)["models"].clear()
        self.assertEqual(len(catalog.load(self.path)["models"]), 1)
        self.write({"schema": 2, "models": []})
        after = before + 2_000_000_000
        os.utime(self.path, ns=(after, after))
        with self.assertRaisesRegex(catalog.CatalogError, "schema"):
            catalog.load(self.path)

    def test_estimate_arithmetic(self):
        entry = {"memory": {"weights_gb": 3.2, "kv_gb_per_8k": 1.2, "overhead_gb": 0.4}}
        for tokens, expected in ((2048, 3.9), (4096, 4.2), (8192, 4.8)):
            with self.subTest(tokens=tokens):
                self.assertAlmostEqual(catalog.estimate_gb(entry, tokens), expected, places=1)
