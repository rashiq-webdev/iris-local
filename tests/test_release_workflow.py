"""Static checks on .github/workflows/release-windows.yml (the signed Windows release build).

GitHub Actions cannot run here, so this only proves the workflow's shape: actions pinned to commits, no
pull_request trigger, signing gated off by default, draft releases only, minimal permissions, no secret echoed.
"""
import re
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
WORKFLOW = ROOT / ".github" / "workflows" / "release-windows.yml"
SIGNPATH_XML = ROOT / ".github" / "signpath" / "artifact-configuration.xml"


class ReleaseWorkflowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.text = WORKFLOW.read_text(encoding="utf-8")
        cls.data = yaml.safe_load(cls.text)
        cls.jobs = cls.data["jobs"]

    def steps(self):
        for name, job in self.jobs.items():
            for step in job["steps"]:
                yield name, step

    def test_actions_are_pinned_to_commit_shas(self):
        uses = [step["uses"] for _, step in self.steps() if "uses" in step]
        self.assertGreaterEqual(len(uses), 7)
        for ref in uses:
            self.assertRegex(ref, r"^[\w.-]+/[\w.-]+@[0-9a-f]{40}$", ref)

    def test_triggers_are_tag_and_manual_only(self):
        triggers = self.data[True]  # YAML 1.1 reads the key "on" as True
        self.assertEqual(set(triggers), {"push", "workflow_dispatch"})
        self.assertEqual(triggers["push"], {"tags": ["v*"]})
        self.assertNotIn("pull_request", triggers)
        self.assertNotIn("pull_request_target", triggers)

    def test_permissions_are_minimal(self):
        self.assertEqual(self.data["permissions"], {"contents": "read"})
        for name, job in self.jobs.items():
            perms = job.get("permissions", {})
            self.assertNotIn("id-token", perms, name)
            extra = set(perms) - {"contents", "actions"}
            self.assertFalse(extra, f"{name}: {extra}")
            if name != "release":
                self.assertEqual(perms.get("contents"), "read", name)
        self.assertEqual(self.jobs["release"]["permissions"], {"contents": "write"})
        self.assertEqual(self.jobs["build"]["permissions"], {"contents": "read"})

    def test_build_job_has_no_secrets(self):
        build = yaml.dump(self.jobs["build"])
        self.assertNotIn("secrets.", build)
        self.assertNotIn("SIGNPATH", build)

    def test_signing_is_gated_and_never_on_forks(self):
        sign = self.jobs["sign"]
        self.assertIn("vars.SIGNPATH_ENABLED == 'true'", sign["if"])
        self.assertIn("github.repository == 'rashiq-webdev/iris-local'", sign["if"])
        signing_steps = [s for n, s in self.steps() if "SignPath/" in s.get("uses", "")]
        self.assertEqual(len(signing_steps), 1)
        for name, job in self.jobs.items():
            for step in job["steps"]:
                if "secrets." in yaml.dump(step):
                    self.assertEqual(name, "sign")
                    self.assertTrue(step.get("uses", "").startswith("SignPath/"))
        # signing happens before the verify step, which must check Valid and the signer
        names = [s.get("name", "") for s in sign["steps"]]
        self.assertLess(next(i for i, n in enumerate(names) if n.startswith("Submit")),
                        next(i for i, n in enumerate(names) if n.startswith("Verify")))
        verify = next(s for s in sign["steps"] if s.get("name", "").startswith("Verify"))["run"]
        self.assertIn("Get-AuthenticodeSignature", verify)
        self.assertIn("'Valid'", verify)
        self.assertIn("SignerCertificate.Subject", verify)

    def test_release_is_draft_only_from_tags_after_signing(self):
        release = self.jobs["release"]
        self.assertIn("github.ref_type == 'tag'", release["if"])
        self.assertIn("needs.sign.result == 'success'", release["if"])
        runs = "\n".join(s.get("run", "") for s in release["steps"])
        self.assertIn("gh release create", runs)
        self.assertIn("--draft", runs)
        self.assertNotRegex(runs, r"--draft=false|gh release edit|--latest|--prerelease=false")
        self.assertEqual(self.text.count("gh release"), 1)

    def test_no_secret_is_echoed_or_inlined_into_scripts(self):
        for name, step in self.steps():
            run = step.get("run", "")
            self.assertNotIn("secrets.", run, name)
            # untrusted values (tag name, repo) reach scripts through env, never ${{ }} inside run:
            self.assertNotRegex(run, r"\$\{\{\s*github\.(ref_name|head_ref|event)", name)
            self.assertNotRegex(run, r"(?i)(echo|write-host|write-output)\b.*token")

    def test_build_matches_the_local_release_build(self):
        build = self.jobs["build"]
        runs = "\n".join(s.get("run", "") for s in build["steps"])
        envs = yaml.dump([s.get("env", {}) for s in build["steps"]])
        self.assertIn("cargo build --release --manifest-path native/Cargo.toml -p jarvis-video", runs)
        self.assertIn("npx tauri build", runs)
        self.assertIn("JARVIS_STAGE_NATIVE", envs)
        self.assertIn("--remap-path-prefix", envs)
        self.assertIn("npm ci", runs)
        script = (ROOT / "scripts" / "build-release.ps1").read_text(encoding="utf-8")
        self.assertIn("cargo build --release --manifest-path", script)
        self.assertIn("npx tauri build", script)
        self.assertEqual(build["runs-on"], "windows-latest")

    def test_artifact_configuration_is_valid_xml_with_one_signed_installer(self):
        root = ET.parse(SIGNPATH_XML).getroot()
        ns = "{http://signpath.io/artifact-configuration/v1}"
        self.assertEqual(root.tag, ns + "artifact-configuration")
        pe = root.findall(f"{ns}zip-file/{ns}pe-file")
        self.assertEqual(len(pe), 1)
        self.assertEqual(pe[0].get("path"), "*-setup.exe")
        self.assertEqual(len(pe[0].findall(ns + "authenticode-sign")), 1)

    def test_version_files_agree(self):
        version = (ROOT / "VERSION").read_text(encoding="utf-8").strip()
        self.assertTrue(re.fullmatch(r"\d+\.\d+\.\d+", version))
        self.assertIn(f'"version": "{version}"', (ROOT / "desktop/src-tauri/tauri.conf.json").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
