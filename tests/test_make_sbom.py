"""scripts/make_sbom.py: CycloneDX 1.5 output is valid in shape, deterministic and free of local paths."""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))
import make_sbom  # noqa: E402


def make_root(folder):
    root = Path(folder)

    def write(relative, text):
        path = root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")

    write("VERSION", "9.9.9\n")
    write("requirements.lock", "alpha==1.0\nBeta_Pkg==2.5\n")
    write("native/Cargo.toml", "[workspace]\n")
    write("native/Cargo.lock", '[[package]]\nname = "own"\nversion = "0.1.0"\n'
                               '[[package]]\nname = "serde"\nversion = "1.0.1"\nsource = "registry+x"\nchecksum = "%s"\n' % ("cd" * 32))
    write("desktop/package-lock.json", json.dumps({"packages": {
        "node_modules/react": {"version": "19.0.0", "license": "MIT", "integrity": "sha512-AAEC"},
        "node_modules/@scope/tool": {"version": "1.0.0", "license": "MIT OR Apache-2.0", "dev": True}}}))
    write("android/app/build.gradle.kts", 'implementation("com.squareup.okhttp3:okhttp:4.12.0")\n'
                                          'implementation(platform("androidx.compose:compose-bom:2024.10.01"))\n')
    write("config/model_catalog.json", json.dumps({"models": [
        {"id": "g", "name": "Gemma 2B", "license": {"name": "Gemma Terms of Use", "commercial": True}}]}))
    return root


def sbom_for(root):
    import supply_chain as sc
    comps, _f, _n = sc.collect_all(root, use_cargo_metadata=False, include_declared=False)
    return make_sbom.build_sbom(comps, "9.9.9")


class SbomTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = make_root(self._tmp.name)
        self.doc = sbom_for(self.root)

    def test_header_and_validity(self):
        self.assertEqual(self.doc["bomFormat"], "CycloneDX")
        self.assertEqual(self.doc["specVersion"], "1.5")
        self.assertTrue(self.doc["serialNumber"].startswith("urn:uuid:"))
        self.assertNotIn("timestamp", self.doc["metadata"])
        self.assertEqual(self.doc["metadata"]["component"]["version"], "9.9.9")
        self.assertEqual(make_sbom.validate(self.doc), [])

    def test_purls_are_name_and_version_only(self):
        purls = {c["name"]: c.get("purl") for c in self.doc["components"]}
        self.assertEqual(purls["alpha"], "pkg:pypi/alpha@1.0")
        self.assertEqual(purls["Beta_Pkg"], "pkg:pypi/beta-pkg@2.5")
        self.assertEqual(purls["serde"], "pkg:cargo/serde@1.0.1")
        self.assertEqual(purls["react"], "pkg:npm/react@19.0.0")
        self.assertEqual(purls["@scope/tool"], "pkg:npm/%40scope/tool@1.0.0")
        self.assertEqual(purls["okhttp"], "pkg:maven/com.squareup.okhttp3/okhttp@4.12.0")
        self.assertEqual(purls["compose-bom"], "pkg:maven/androidx.compose/compose-bom@2024.10.01")
        self.assertNotIn("Gemma 2B", [n for n, p in purls.items() if p])

    def test_licence_shapes(self):
        by_name = {c["name"]: c for c in self.doc["components"]}
        self.assertEqual(by_name["react"]["licenses"], [{"license": {"id": "MIT"}}])
        self.assertEqual(by_name["@scope/tool"]["licenses"], [{"expression": "MIT OR Apache-2.0"}])
        self.assertEqual(by_name["Gemma 2B"]["licenses"], [{"license": {"name": "Gemma Terms of Use"}}])
        self.assertNotIn("licenses", by_name["serde"])  # nothing declared: no entry, never a guess
        self.assertEqual(by_name["Gemma 2B"]["type"], "machine-learning-model")

    def test_scope_hash_and_flags(self):
        by_name = {c["name"]: c for c in self.doc["components"]}
        self.assertEqual(by_name["@scope/tool"]["scope"], "excluded")
        self.assertEqual(by_name["Gemma 2B"]["scope"], "optional")
        self.assertEqual(by_name["react"]["hashes"], [{"alg": "SHA-512", "content": "000102"}])
        props = {p["name"]: p["value"] for p in by_name["Gemma 2B"]["properties"]}
        self.assertEqual(props["jarvis:licence-class"], "restricted-terms")

    def test_validate_catches_bad_documents(self):
        bad = json.loads(json.dumps(self.doc))
        bad["components"][0]["licenses"] = [{"license": {"id": "MIT", "name": "MIT"}}]
        bad["components"].append(dict(bad["components"][1]))
        problems = make_sbom.validate(bad)
        self.assertTrue(any("id/name" in p for p in problems))
        self.assertIn("duplicate bom-ref", problems)

    def test_two_runs_from_different_working_directories_are_identical(self):
        outputs = []
        with tempfile.TemporaryDirectory() as cwd_a, tempfile.TemporaryDirectory() as cwd_b:
            for cwd in (cwd_a, cwd_b):
                out = Path(cwd) / "sbom.json"
                done = subprocess.run([sys.executable, str(SCRIPTS / "make_sbom.py"), "--root", str(self.root),
                                       "--no-cargo-metadata", "--out", str(out)], cwd=cwd, capture_output=True, text=True)
                self.assertEqual(done.returncode, 0, done.stderr)
                outputs.append(out.read_bytes())
        self.assertEqual(outputs[0], outputs[1])
        self.assertNotIn(b"\r\n", outputs[0])
        json.loads(outputs[0])

    def test_no_local_paths_in_output(self):
        text = make_sbom.render(self.doc)
        for needle in (str(self.root), self.root.as_posix(), os.path.expanduser("~"), "AppData", "Users\\"):
            self.assertNotIn(needle, text)

    def test_serial_number_follows_content(self):
        other = json.loads(json.dumps(self.doc))
        self.assertEqual(sbom_for(self.root)["serialNumber"], self.doc["serialNumber"])
        (self.root / "requirements.lock").write_text("alpha==1.1\n", encoding="utf-8")
        self.assertNotEqual(sbom_for(self.root)["serialNumber"], other["serialNumber"])


if __name__ == "__main__":
    unittest.main()
