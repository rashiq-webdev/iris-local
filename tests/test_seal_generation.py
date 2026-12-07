"""Rollback (replay) protection for the sealed trust records: a monotonic generation lives inside the sealed payload and
in the credential that holds the seal key. An older validly sealed copy must fail closed; existing sealed files with no
generation are accepted once and re-sealed as generation 1."""
import json
import unittest

from jarvis_core import model_import, model_trust, record_seal, state
from tests.test_core import IsolatedState
from tests.test_phase6_close_findings import COMMUNITY, DIGEST, LEGACY_READ_ONLY, pass_everything, trust_file, write_import_record

TRUST_KEY = "model-trust-seal"
IMPORTS_KEY = "model-imports-seal"


def imports_file():
    return state.ROOT / "model-imports.json"


def seal_old_format(seal, path, payload, key):
    """What the beta wrote before generations existed: sealed, with no `gen`, and a credential holding the bare key."""
    sealed = dict(payload, seal=1)
    sealed["mac"] = seal._mac(key, sealed)
    path.write_text(json.dumps(sealed), encoding="utf-8")


class TrustReplay(IsolatedState):
    def grant_then_snapshot(self):
        pass_everything()
        model_trust.grant(COMMUNITY, DIGEST, confirmed_by_user=True)
        return trust_file().read_text(encoding="utf-8")

    def test_every_write_raises_the_generation_in_file_and_credential(self):
        pass_everything()  # five evidence writes
        first = json.loads(trust_file().read_text(encoding="utf-8"))["gen"]
        model_trust.grant(COMMUNITY, DIGEST, confirmed_by_user=True)
        second = json.loads(trust_file().read_text(encoding="utf-8"))["gen"]
        self.assertGreater(second, first)
        self.assertTrue(self.seal_keys.values[TRUST_KEY].endswith(":%d" % second))

    def test_the_key_itself_is_still_not_in_the_file(self):
        self.grant_then_snapshot()
        key = self.seal_keys.values[TRUST_KEY].split(":")[0]
        self.assertNotIn(key, trust_file().read_text(encoding="utf-8"))

    def test_an_older_sealed_copy_does_not_restore_a_revoked_grant(self):
        old = self.grant_then_snapshot()
        self.assertEqual(model_trust.level(COMMUNITY, DIGEST), model_trust.TOOLS)
        model_trust.revoke(COMMUNITY)
        self.assertEqual(model_trust.level(COMMUNITY, DIGEST), model_trust.CHAT_ONLY)
        trust_file().write_text(old, encoding="utf-8")  # replay: validly sealed, but older
        self.assertEqual(model_trust.level(COMMUNITY, DIGEST), model_trust.CHAT_ONLY)
        info = model_trust.integrity()
        self.assertFalse(info["verified"])
        self.assertEqual(info["state"], "rolledback")
        self.assertIn("older", info["message"].lower())
        self.assertEqual(model_trust.evidence(COMMUNITY, DIGEST)["cancellation"], "untested")

    def test_the_newest_file_still_verifies_after_a_replay_is_put_away(self):
        old = self.grant_then_snapshot()
        model_trust.revoke(COMMUNITY)
        new = trust_file().read_text(encoding="utf-8")
        trust_file().write_text(old, encoding="utf-8")
        self.assertFalse(model_trust.integrity()["verified"])
        trust_file().write_text(new, encoding="utf-8")
        self.assertTrue(model_trust.integrity()["verified"])

    def test_the_owner_can_reconfirm_a_rolled_back_file_and_it_is_sealed_newer(self):
        old = self.grant_then_snapshot()
        model_trust.revoke(COMMUNITY)
        trust_file().write_text(old, encoding="utf-8")
        info = model_trust.integrity()
        self.assertTrue(info["can_reconfirm"])
        self.assertEqual([item["model"] for item in info["unverified_records"]], [COMMUNITY])
        with self.assertRaises(model_trust.TrustError):
            model_trust.adopt_unsigned(confirmed_by_user=False)
        self.assertEqual(model_trust.level(COMMUNITY, DIGEST), model_trust.CHAT_ONLY)
        model_trust.adopt_unsigned(confirmed_by_user=True)
        self.assertTrue(model_trust.integrity()["verified"])
        self.assertEqual(model_trust.level(COMMUNITY, DIGEST), model_trust.TOOLS)
        replay_again = old
        trust_file().write_text(replay_again, encoding="utf-8")  # the same old copy can not be replayed twice
        self.assertFalse(model_trust.integrity()["verified"])

    def test_a_revoke_while_rolled_back_replaces_the_file_and_cannot_be_undone(self):
        old = self.grant_then_snapshot()
        model_trust.revoke(COMMUNITY)
        trust_file().write_text(old, encoding="utf-8")
        model_trust.revoke(COMMUNITY)
        self.assertTrue(model_trust.integrity()["verified"])
        self.assertEqual(model_trust.level(COMMUNITY, DIGEST), model_trust.CHAT_ONLY)
        trust_file().write_text(old, encoding="utf-8")
        self.assertFalse(model_trust.integrity()["verified"])

    def test_a_file_one_ahead_of_the_credential_is_accepted_and_the_credential_catches_up(self):
        """A crash between the two stores must not lock the owner out."""
        self.grant_then_snapshot()
        saved = json.loads(trust_file().read_text(encoding="utf-8"))
        key = self.seal_keys.values[TRUST_KEY].split(":")[0]
        self.seal_keys.values[TRUST_KEY] = "%s:%d" % (key, saved["gen"] - 1)
        self.assertEqual(model_trust.level(COMMUNITY, DIGEST), model_trust.TOOLS)
        self.assertTrue(self.seal_keys.values[TRUST_KEY].endswith(":%d" % saved["gen"]))

    def test_a_forged_generation_breaks_the_seal(self):
        self.grant_then_snapshot()
        saved = json.loads(trust_file().read_text(encoding="utf-8"))
        saved["gen"] += 50
        trust_file().write_text(json.dumps(saved), encoding="utf-8")
        self.assertEqual(model_trust.integrity()["state"], "tampered")
        self.assertEqual(model_trust.level(COMMUNITY, DIGEST), model_trust.CHAT_ONLY)

    def test_stripping_the_generation_is_tampering_or_rollback_never_a_free_pass(self):
        self.grant_then_snapshot()
        saved = json.loads(trust_file().read_text(encoding="utf-8"))
        del saved["gen"]
        trust_file().write_text(json.dumps(saved), encoding="utf-8")
        self.assertFalse(model_trust.integrity()["verified"])
        self.assertEqual(model_trust.level(COMMUNITY, DIGEST), model_trust.CHAT_ONLY)

    def test_a_failed_file_write_does_not_leave_the_credential_ahead(self):
        self.grant_then_snapshot()
        before = self.seal_keys.values[TRUST_KEY]
        from unittest import mock
        with mock.patch.object(state, "atomic_write", side_effect=OSError("disk full")):
            with self.assertRaises(OSError):
                model_trust.revoke(COMMUNITY)
        self.assertEqual(self.seal_keys.values[TRUST_KEY], before)
        self.assertTrue(model_trust.integrity()["verified"])


class MigrationOfExistingSealedFiles(IsolatedState):
    def old_sealed_trust(self):
        key = "ab" * 32
        self.seal_keys.values[TRUST_KEY] = key  # the beta stored the bare key
        seal_old_format(model_trust._SEAL, trust_file(),
                        {"evidence": {}, "grants": {COMMUNITY: {"digest": DIGEST, "scope": "read-only-approved"}}}, key)
        return trust_file().read_text(encoding="utf-8")

    def test_a_pre_generation_sealed_file_is_accepted_once_and_becomes_generation_one(self):
        old = self.old_sealed_trust()
        self.assertEqual(model_trust.level(COMMUNITY, DIGEST), model_trust.READ_ONLY)
        self.assertTrue(model_trust.integrity()["verified"])
        self.assertEqual(json.loads(trust_file().read_text(encoding="utf-8"))["gen"], 1)
        self.assertTrue(self.seal_keys.values[TRUST_KEY].endswith(":1"))
        trust_file().write_text(old, encoding="utf-8")  # a second acceptance of the generation-less file is refused
        self.assertEqual(model_trust.integrity()["state"], "rolledback")
        self.assertEqual(model_trust.level(COMMUNITY, DIGEST), model_trust.CHAT_ONLY)

    def test_the_pre_generation_file_survives_a_normal_write_before_any_read(self):
        self.old_sealed_trust()
        model_trust.record_evidence(COMMUNITY, DIGEST, "cancellation", True, "unit-test")
        self.assertTrue(model_trust.integrity()["verified"])
        self.assertEqual(model_trust.level(COMMUNITY, DIGEST), model_trust.READ_ONLY)

    def test_a_pre_generation_imports_file_migrates_the_same_way(self):
        key = "cd" * 32
        self.seal_keys.values[IMPORTS_KEY] = key
        item = {"kind": "ollama", "tag": "someone/model:7b", "name": "m"}
        seal_old_format(model_import._SEAL, imports_file(), {"schema": 1, "models": {"imp1": item}}, key)
        self.assertEqual([r["tag"] for r in model_import.records()], ["someone/model:7b"])
        self.assertEqual(json.loads(imports_file().read_text(encoding="utf-8"))["gen"], 1)


class ImportsReplay(IsolatedState):
    def test_an_older_import_list_is_not_restored(self):
        write_import_record()
        old = imports_file().read_text(encoding="utf-8")
        model_import._remember({"id": "imp2", "kind": "ollama", "tag": "someone/other:7b", "name": "n"})
        self.assertEqual(len(model_import.records()), 2)
        imports_file().write_text(old, encoding="utf-8")
        self.assertEqual(model_import.records(), [])
        info = model_import.integrity()
        self.assertFalse(info["verified"])
        self.assertEqual(info["state"], "rolledback")
        self.assertTrue(info["can_reconfirm"])
        model_import.adopt_unsigned(confirmed=True)
        self.assertEqual(len(model_import.records()), 1)
        imports_file().write_text(old, encoding="utf-8")
        self.assertFalse(model_import.integrity()["verified"])


class LegacyUnsignedStillWorks(IsolatedState):
    def test_the_unsigned_legacy_reconfirm_path_is_unchanged(self):
        trust_file().write_text(json.dumps({"evidence": {}, "grants": LEGACY_READ_ONLY}), encoding="utf-8")
        self.assertEqual(model_trust.integrity()["state"], "legacy")
        model_trust.adopt_unsigned(confirmed_by_user=True)
        self.assertEqual(model_trust.level(COMMUNITY, DIGEST), model_trust.READ_ONLY)
        self.assertEqual(json.loads(trust_file().read_text(encoding="utf-8"))["gen"], 1)


if __name__ == "__main__":
    unittest.main()
