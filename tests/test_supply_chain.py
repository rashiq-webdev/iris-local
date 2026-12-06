"""scripts/supply_chain.py: licence classification, CycloneDX licence shape and the lockfile collectors, using only
temporary files (no cargo, no network, no real venv)."""
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import supply_chain as sc  # noqa: E402


class ClassifyTest(unittest.TestCase):
    def check(self, text, expected, ecosystem=""):
        self.assertEqual(sc.classify(text, ecosystem), expected, text)

    def test_permissive(self):
        for text in ("MIT", "Apache-2.0", "BSD-3-Clause", "MIT License", "Apache Software License", "ISC", "Zlib",
                     "Unicode-3.0", "OFL-1.1", "BSD License", "Apache-2.0 WITH LLVM-exception", "CC0-1.0"):
            self.check(text, sc.PERMISSIVE)

    def test_or_picks_the_most_permissive_choice(self):
        self.check("MIT OR Apache-2.0 OR LGPL-2.1-or-later", sc.PERMISSIVE)
        self.check("GPL-3.0-only OR MIT", sc.PERMISSIVE)
        self.check("(MIT OR GPL-2.0) AND BSD-3-Clause", sc.PERMISSIVE)

    def test_and_picks_the_most_restrictive(self):
        self.check("MIT AND GPL-3.0-or-later", sc.STRONG)
        self.check("MPL-2.0 AND MIT", sc.WEAK)
        self.check("MIT AND (Apache-2.0 OR GPL-3.0) AND LGPL-3.0", sc.WEAK)

    def test_a_note_in_brackets_can_only_tighten(self):
        self.check("MIT (GPL-3.0 for bundled parts)", sc.STRONG)
        self.check("ISC License (ISCL)", sc.PERMISSIVE)
        self.check("MIT License (MIT)", sc.PERMISSIVE)
        self.check("Bespoke (Foo)", sc.UNKNOWN)

    def test_lgpl_is_weak_not_strong(self):
        for text in ("LGPL-3.0-or-later", "LGPL-2.1-or-later", "LGPLv3", "GNU Lesser General Public License v3 (LGPLv3)"):
            self.check(text, sc.WEAK)
        for text in ("GPL-3.0", "GPL-2.0-only", "GNU General Public License v3 or later (GPLv3+)", "AGPL-3.0-only"):
            self.check(text, sc.STRONG)

    def test_non_commercial_and_restricted(self):
        self.check("CC BY-NC 4.0 - non-commercial", sc.NONCOMMERCIAL)
        self.check("CC-BY-NC-SA-4.0", sc.NONCOMMERCIAL)
        self.check("Qwen Research License (non-commercial)", sc.NONCOMMERCIAL)
        self.check("Gemma Terms of Use", sc.RESTRICTED)
        self.check("LicenseRef-NVIDIA-Proprietary", sc.RESTRICTED)
        self.check("LLAMA 3.1 COMMUNITY LICENSE AGREEMENT", sc.RESTRICTED)

    def test_unknown(self):
        for text in ("", "   ", "see the package", "UNKNOWN", "Something Bespoke 7", "MIT AND", "(MIT", "MIT)",
                     "x" * 200, "MIT License\n\nPermission is hereby granted"):
            self.check(text, sc.UNKNOWN)

    def test_cargo_slash_means_or(self):
        self.check("MIT/Apache-2.0", sc.PERMISSIVE, "cargo")
        self.check("Unlicense/MIT", sc.PERMISSIVE, "cargo")

    def test_flagged(self):
        self.assertFalse(sc.is_flagged(sc.PERMISSIVE))
        for category in (sc.WEAK, sc.STRONG, sc.NONCOMMERCIAL, sc.RESTRICTED, sc.UNKNOWN):
            self.assertTrue(sc.is_flagged(category))


class CycloneDxLicenceTest(unittest.TestCase):
    def test_shapes(self):
        self.assertEqual(sc.cyclonedx_licence("MIT"), [{"license": {"id": "MIT"}}])
        self.assertEqual(sc.cyclonedx_licence("mit"), [{"license": {"id": "MIT"}}])
        self.assertEqual(sc.cyclonedx_licence("MIT OR Apache-2.0"), [{"expression": "MIT OR Apache-2.0"}])
        self.assertEqual(sc.cyclonedx_licence("MIT/Apache-2.0", "cargo"), [{"expression": "MIT OR Apache-2.0"}])
        self.assertEqual(sc.cyclonedx_licence("Apache-2.0 WITH LLVM-exception"),
                         [{"expression": "Apache-2.0 WITH LLVM-exception"}])
        self.assertEqual(sc.cyclonedx_licence("Gemma Terms of Use"), [{"license": {"name": "Gemma Terms of Use"}}])
        self.assertEqual(sc.cyclonedx_licence("MIT OR Bespoke-9"), [{"license": {"name": "MIT OR Bespoke-9"}}])

    def test_id_newer_than_the_cyclonedx_1_5_enum_goes_in_name(self):
        self.assertEqual(sc.cyclonedx_licence("Unicode-3.0"), [{"license": {"name": "Unicode-3.0"}}])
        self.assertEqual(sc.cyclonedx_licence("MIT AND Unicode-3.0"), [{"expression": "MIT AND Unicode-3.0"}])

    def test_nothing_declared_or_licence_text_gives_no_entry(self):
        self.assertEqual(sc.cyclonedx_licence(""), [])
        self.assertEqual(sc.cyclonedx_licence("x" * 300), [])
        self.assertEqual(sc.cyclonedx_licence("MIT License\nbody"), [])


class CollectorTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)

    def write(self, relative, text):
        path = self.root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")

    def test_parse_lock(self):
        pins = sc.parse_lock("# comment\nFoo_Bar==1.2 ; python_version>'3'\nbaz==2\n\n")
        self.assertEqual(pins, {"foo-bar": ("Foo_Bar", "1.2"), "baz": ("baz", "2")})

    def test_python_without_interpreter_leaves_licence_empty(self):
        self.write("requirements.lock", "alpha==1.0\n")
        rows, findings = sc.python_components(self.root)
        self.assertEqual(findings, [])
        self.assertEqual((rows[0]["name"], rows[0]["licence"], rows[0]["licence_source"]), ("alpha", "", "lockfile-only"))

    def test_python_licence_order(self):
        self.assertEqual(sc._py_licence({"expr": "MIT", "license": "x"}), ("MIT", "metadata"))
        self.assertEqual(sc._py_licence({"license": "BSD"}), ("BSD", "metadata"))
        self.assertEqual(sc._py_licence({"license": "y" * 200, "classifiers": ["License :: OSI Approved :: MIT License"]}),
                         ("MIT License", "classifier"))
        self.assertEqual(sc._py_licence({"licfile": "MIT License"}), ("MIT License", "licence-file"))
        self.assertEqual(sc._py_licence({}), ("", "none"))

    def test_cargo_lock_skips_workspace_members_and_keeps_checksums(self):
        self.write("ws/Cargo.toml", "[workspace]\n")
        self.write("ws/Cargo.lock", '''version = 4
[[package]]
name = "mine"
version = "0.1.0"
[[package]]
name = "serde"
version = "1.0.1"
source = "registry+https://github.com/rust-lang/crates.io-index"
checksum = "%s"
''' % ("ab" * 32))
        rows, note = sc.cargo_components(self.root / "ws", "ws", self.root, use_metadata=False)
        self.assertEqual([r["name"] for r in rows], ["serde"])
        self.assertEqual(rows[0]["hash"], ("SHA-256", "ab" * 32))
        self.assertEqual(rows[0]["licence"], "")
        self.assertEqual(rows[0]["origin"], "ws/Cargo.lock")
        self.assertIn("not used", note)

    def test_npm_scopes_and_hash(self):
        self.write("desktop/package-lock.json", json.dumps({"packages": {
            "": {"name": "app"},
            "node_modules/a": {"version": "1.0.0", "license": "MIT", "integrity": "sha512-AAEC"},
            "node_modules/@s/b": {"version": "2.0.0", "license": "MPL-2.0", "dev": True},
            "node_modules/a/node_modules/c": {"version": "3.0.0"},
        }}))
        rows = sc.npm_components(self.root / "desktop" / "package-lock.json", self.root)
        by_name = {r["name"]: r for r in rows}
        self.assertEqual(by_name["a"]["scope"], "shipped")
        self.assertEqual(by_name["a"]["hash"], ("SHA-512", "000102"))
        self.assertEqual(by_name["@s/b"]["scope"], "dev")
        self.assertEqual(by_name["c"]["licence"], "")

    def test_gradle_direct_dependencies(self):
        deps = sc.parse_gradle_deps('''
            implementation(platform("androidx.compose:compose-bom:2024.10.01"))
            implementation("androidx.compose.ui:ui")
            implementation("com.squareup.okhttp3:okhttp:4.12.0")
            testImplementation("junit:junit:4.13.2")
            // implementation("not.this:one:1")
        ''')
        self.assertEqual([(d[2], d[3], d[4], d[1]) for d in deps], [
            ("androidx.compose", "compose-bom", "2024.10.01", True),
            ("androidx.compose.ui", "ui", "", False),
            ("com.squareup.okhttp3", "okhttp", "4.12.0", False),
            ("junit", "junit", "4.13.2", False)])

    def test_android_components_scope_and_bom(self):
        self.write("android/app/build.gradle.kts", '''
            implementation(platform("androidx.compose:compose-bom:2024.10.01"))
            implementation("androidx.compose.ui:ui")
            testImplementation("junit:junit:4.13.2")
        ''')
        rows = {r["name"]: r for r in sc.android_components(self.root)}
        self.assertEqual(rows["ui"]["version"], "bom-managed")
        self.assertEqual(rows["ui"]["licence"], "Apache-2.0")
        self.assertEqual(rows["junit"]["scope"], "dev")
        self.assertIn("transitive", rows["ui"]["note"])

    def test_gradle_tree_and_pom_licences(self):
        tree = """releaseRuntimeClasspath - Runtime classpath
+--- org.jetbrains.kotlin:kotlin-stdlib:2.0.21
|    +--- org.jetbrains:annotations:13.0 -> 23.0.0
+--- androidx.compose.ui:ui -> 1.7.5 (*)
\--- com.squareup.okhttp3:okhttp:4.12.0 (c)
(*) - Indicates repeated occurrences
"""
        self.assertEqual(sc.parse_gradle_tree(tree), {
            ("org.jetbrains.kotlin", "kotlin-stdlib", "2.0.21"), ("org.jetbrains", "annotations", "23.0.0"),
            ("androidx.compose.ui", "ui", "1.7.5"), ("com.squareup.okhttp3", "okhttp", "4.12.0")})
        cache = self.root / "cache"
        pom = cache / "org.jetbrains" / "annotations" / "23.0.0" / "abc"
        pom.mkdir(parents=True)
        (pom / "annotations-23.0.0.pom").write_text(
            "<project><licenses><license><name>The Apache Software License, Version 2.0</name></license></licenses></project>",
            encoding="utf-8")
        child = cache / "g" / "child" / "1" / "h"
        child.mkdir(parents=True)
        (child / "child-1.pom").write_text("<project><parent><groupId>g</groupId><artifactId>par</artifactId>"
                                           "<version>2</version></parent></project>", encoding="utf-8")
        parent = cache / "g" / "par" / "2" / "h"
        parent.mkdir(parents=True)
        (parent / "par-2.pom").write_text("<project><licenses><license><name>MIT</name></license></licenses></project>",
                                          encoding="utf-8")
        self.assertEqual(sc.pom_licence(cache, "org.jetbrains", "annotations", "23.0.0"),
                         "The Apache Software License, Version 2.0")
        self.assertEqual(sc.pom_licence(cache, "g", "child", "1"), "MIT")
        self.assertEqual(sc.pom_licence(cache, "nope", "nope", "1"), "")
        direct = [sc.component("maven", "okhttp", "4.12.0", "Apache-2.0", "declared", "shipped", "x", group="com.squareup.okhttp3"),
                  sc.component("maven", "annotations", "bom-managed", "", "none", "shipped", "x", group="org.jetbrains")]
        sc.overlay_direct(direct, tree, cache)
        self.assertEqual(direct[0]["version"], "4.12.0")  # no POM cached: keeps its declared licence
        self.assertEqual(direct[1]["version"], "23.0.0")  # resolved from the tree
        self.assertEqual(direct[1]["licence_source"], "pom")
        rows = sc.android_transitive(tree, cache, direct={("com.squareup.okhttp3", "okhttp")})
        by_name = {r["name"]: r for r in rows}
        self.assertNotIn("okhttp", by_name)
        self.assertEqual(by_name["annotations"]["licence_source"], "pom")
        self.assertEqual(by_name["ui"]["licence"], "Apache-2.0")  # no POM cached: the declared table, labelled
        self.assertEqual(by_name["ui"]["licence_source"], "declared")

    def test_model_catalogs(self):
        self.write("requirements/speech-models.json", json.dumps({"models": [
            {"licence": "Whisper base (faster-whisper conversion), MIT"}, {"licence": "Whisper base (faster-whisper conversion), MIT"}]}))
        self.write("config/model_catalog.json", json.dumps({"models": [
            {"id": "m", "name": "M", "license": {"name": "Qwen Research License", "commercial": False}}]}))
        rows = sc.model_components(self.root)
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0]["licence"], "MIT")
        self.assertEqual(sc.classify(rows[1]["licence"]), sc.NONCOMMERCIAL)

    def test_collect_all_merges_duplicates(self):
        for folder in ("native", "desktop/src-tauri"):
            self.write(f"{folder}/Cargo.toml", "[workspace]\n")
            self.write(f"{folder}/Cargo.lock", '[[package]]\nname = "dup"\nversion = "1.0.0"\nsource = "registry+x"\n')
        rows, findings, notes = sc.collect_all(self.root, use_cargo_metadata=False, include_declared=False)
        cargo = [r for r in rows if r["ecosystem"] == "cargo"]
        self.assertEqual(len(cargo), 1)
        self.assertIn("native/Cargo.lock", cargo[0]["origin"])
        self.assertIn("desktop/src-tauri/Cargo.lock", cargo[0]["origin"])
        self.assertEqual(len(notes), 3)  # two workspaces + the Android note


if __name__ == "__main__":
    unittest.main()
