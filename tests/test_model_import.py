"""Bring-your-own-model import: GGUF validation, the Ollama blob/create flow, adopting Ollama models, local endpoints."""
import hashlib
import json
import struct
import unittest
from unittest import mock

import httpx

from jarvis_core import community_catalog, model_choice, model_import, model_trust, state
from tests.test_core import IsolatedState


def s(text):
    raw = text.encode()
    return struct.pack("<Q", len(raw)) + raw


def kv(key, kind, payload):
    return s(key) + struct.pack("<I", kind) + payload


def gguf(version=3, tensors=1, pairs=None, tensor_offset=0, dims=2, pad=model_import.MIN_BYTES, magic=b"GGUF",
         claim_pairs=None):
    pairs = pairs if pairs is not None else [
        kv("general.architecture", 8, s("llama")),
        kv("general.name", 8, s("Test Model 1B")),
        kv("general.file_type", 4, struct.pack("<I", 15)),
        kv("general.license", 8, s("apache-2.0")),
        kv("llama.context_length", 4, struct.pack("<I", 8192)),
        kv("tokenizer.chat_template", 8, s("{% for m in messages %}{{ m }}{% endfor %}")),
        kv("tokenizer.ggml.tokens", 9, struct.pack("<IQ", 8, 3) + s("a") + s("b") + s("c")),
    ]
    head = magic + struct.pack("<I", version) + struct.pack("<Q", tensors) + struct.pack("<Q", claim_pairs or len(pairs))
    body = b"".join(pairs)
    table = b"".join(s(f"blk.{i}.w") + struct.pack("<I", dims) + struct.pack("<Q", 4) * dims + struct.pack("<I", 0)
                     + struct.pack("<Q", tensor_offset) for i in range(tensors))
    data = head + body + table
    return data + b"\0" * max(0, pad - len(data))


class Files(IsolatedState):
    def put(self, name="model.gguf", data=None):
        path = self.root / name
        path.write_bytes(data if data is not None else gguf())
        return path


class InspectGguf(Files):
    def test_a_valid_file_is_summarized_without_keeping_its_template(self):
        info = model_import.inspect_gguf(self.put())
        self.assertEqual((info["architecture"], info["quantization"], info["context_max"], info["license"]),
                         ("llama", "Q4_K_M", 8192, "apache-2.0"))
        self.assertEqual(info["name"], "Test Model 1B")
        self.assertNotIn("chat_template", json.dumps(info))
        self.assertNotIn("for m in messages", json.dumps(info))
        self.assertTrue(info["warnings"])  # tells the user the file's own template is not passed on
        self.assertNotIn(str(self.root).replace("\\", "\\\\"), json.dumps(info))  # no path

    def test_damaged_or_hostile_files_are_refused(self):
        cases = {
            "wrong signature": gguf(magic=b"GGUX"), "unknown version": gguf(version=9),
            "too many tensors": gguf(tensors=model_import._MAX_TENSORS + 1),
            "too many pairs": gguf(claim_pairs=model_import._MAX_KV + 1),
            "tensor past the end": gguf(tensor_offset=1 << 40), "too many dimensions": gguf(dims=9),
            "truncated header": gguf()[:40], "too small": gguf(pad=100),
            "oversized string": gguf(pairs=[kv("general.name", 8, struct.pack("<Q", 5 << 20))]),
            "unknown value type": gguf(pairs=[kv("x.y", 99, b"")]),
            "no architecture": gguf(pairs=[kv("general.name", 8, s("only a name"))]),
            "huge list": gguf(pairs=[kv("x.list", 9, struct.pack("<IQ", 4, model_import._MAX_ARRAY + 1))]),
        }
        for label, data in cases.items():
            with self.subTest(label), self.assertRaises(model_import.ModelImportError):
                model_import.inspect_gguf(self.put(data=data))

    def test_only_local_regular_gguf_files_are_accepted(self):
        self.put()
        for bad in ("\\\\server\\share\\model.gguf", "\\\\?\\C:\\x\\model.gguf", "//server/share/m.gguf", "model.gguf",
                    "", str(self.root / "missing.gguf")):
            with self.subTest(bad), self.assertRaises((model_import.ModelImportError, FileNotFoundError)):
                model_import.inspect_gguf(bad)
        with self.assertRaises(model_import.ModelImportError):
            model_import.inspect_gguf(self.put("model.bin"))
        with self.assertRaises(model_import.ModelImportError):
            model_import.inspect_gguf(self.root)


class FakeOllama:
    def __init__(self, installed=None):
        self.requests, self.blobs, self.installed = [], {}, installed or []
        self.tags = []

    def client(self):
        return httpx.Client(transport=httpx.MockTransport(self.handle), base_url="http://127.0.0.1:11436")

    def handle(self, request):
        path = request.url.path
        body = request.read()
        self.requests.append((request.method, path, body))
        if path.startswith("/api/blobs/"):
            self.blobs[path.rsplit("/", 1)[1]] = body
            return httpx.Response(201)
        if path == "/api/create":
            tag = json.loads(body)["model"]
            self.tags.append({"name": tag, "digest": "a1b2c3d4e5f6" * 5, "size": 2 << 30})
            return httpx.Response(200, json={"status": "success"})
        if path == "/api/tags":
            return httpx.Response(200, json={"models": self.installed + self.tags})
        if path == "/api/show":
            return httpx.Response(200, json={"system": "You are a pirate.", "details": {}})
        if path == "/api/delete":
            return httpx.Response(200)
        return httpx.Response(404)


class ImportJob(Files):
    def setUp(self):
        super().setUp()
        self.ollama = FakeOllama()
        self.enterContext(mock.patch.object(model_import, "_client", lambda: self.ollama.client()))
        self.enterContext(mock.patch("jarvis_core.model_downloads._free_gb", return_value=500.0))

    def test_the_file_goes_to_ollama_as_a_blob_with_no_modelfile_text(self):
        path = self.put()
        content = path.read_bytes()
        sha = hashlib.sha256(content).hexdigest()
        model_import.start_gguf_import(str(path), "My Model!", confirmed=True, background=False)
        self.assertEqual(model_import.status()["state"], "done", model_import.status())
        self.assertEqual(self.ollama.blobs[f"sha256:{sha}"], content)
        create = next(json.loads(body) for method, route, body in self.ollama.requests if route == "/api/create")
        self.assertEqual(create["model"], f"imported/my-model:{sha[:12]}")
        self.assertEqual(create["files"], {"model.gguf": f"sha256:{sha}"})
        for forbidden in ("template", "system", "parameters", "modelfile", "adapters", "from", "messages"):
            self.assertNotIn(forbidden, create)
        record = model_import.by_tag(create["model"])
        self.assertEqual((record["kind"], record["sha256"], record["file_name"]), ("gguf", sha, "model.gguf"))
        self.assertNotIn(str(self.root).replace("\\", "\\\\"), json.dumps(record))
        self.assertEqual(model_trust.level(create["model"], record["digest"]), model_trust.CHAT_ONLY)

    def test_confirmation_and_space_checks(self):
        path = str(self.put())
        with self.assertRaises(model_import.ModelImportError):
            model_import.start_gguf_import(path, confirmed=False)
        with mock.patch("jarvis_core.model_downloads._free_gb", return_value=0.0), \
                self.assertRaises(model_import.ModelImportError):
            model_import.start_gguf_import(path, confirmed=True)
        self.assertEqual(self.ollama.requests, [])

    def test_a_failing_ollama_is_reported_and_nothing_is_recorded(self):
        path = str(self.put())
        self.ollama.handle = lambda request: httpx.Response(500)
        model_import.start_gguf_import(path, confirmed=True, background=False)
        self.assertEqual(model_import.status()["state"], "failed")
        self.assertEqual(model_import.records(), [])

    def test_cancel_stops_the_job(self):
        path = str(self.put())
        original = model_import._hash

        def cancelling(target, size, key):
            model_import.cancel()
            return original(target, size, key)

        with mock.patch.object(model_import, "_hash", cancelling):
            model_import.start_gguf_import(path, confirmed=True, background=False)
        self.assertEqual(model_import.status()["state"], "cancelled")
        self.assertEqual(model_import.records(), [])

    def test_removing_forgets_the_model_revokes_tools_and_can_delete_the_weights(self):
        model_import.start_gguf_import(str(self.put()), "keep", confirmed=True, background=False)
        record = model_import.records()[0]
        with self.assertRaises(model_import.ModelImportError):
            model_import.remove(record["id"], confirmed=False)
        for check in model_trust.REQUIRED_CHECKS:
            model_trust.record_evidence(record["tag"], record["digest"], check, True, "unit-test")
        model_trust.grant(record["tag"], record["digest"], confirmed_by_user=True)
        result = model_import.remove(record["id"], confirmed=True, delete_weights=True)
        self.assertTrue(result["weights_deleted"])
        self.assertEqual(model_import.records(), [])
        self.assertEqual(model_trust.level(record["tag"], record["digest"]), model_trust.CHAT_ONLY)
        self.assertIn("/api/delete", [route for _, route, _ in self.ollama.requests])


class AdoptOllama(IsolatedState):
    def setUp(self):
        super().setUp()
        self.ollama = FakeOllama(installed=[
            {"name": "someone/their-model:7b", "digest": "9" * 64, "size": 4 << 30,
             "details": {"family": "llama", "parameter_size": "7B", "quantization_level": "Q4_K_M"}},
            {"name": "cloudy:latest", "digest": "8" * 64, "size": 0, "remote_model": "x", "remote_host": "https://h"},
        ])
        self.enterContext(mock.patch.object(model_import, "_client", lambda: self.ollama.client()))

    def test_an_installed_model_is_adopted_with_a_warning_about_its_built_in_instructions(self):
        record = model_import.register_ollama("someone/their-model:7b")
        self.assertEqual((record["kind"], record["architecture"], record["parameter_size"]), ("ollama", "llama", "7B"))
        self.assertTrue(any("instructions" in warning for warning in record["warnings"]))
        self.assertNotIn("pirate", json.dumps(record))  # the model's own text is never stored

    def test_refusals(self):
        for tag in ("qwen3.5:9b", community_catalog.models()[0]["ollama_tag"], "not installed:1b", "Bad Name",
                    "x/y:z-cloud", "cloudy:latest", None):
            with self.subTest(tag), self.assertRaises(model_import.ModelImportError):
                model_import.register_ollama(tag)

    def test_an_adopted_model_can_be_the_everyday_model_only_by_explicit_choice(self):
        record = model_import.register_ollama("someone/their-model:7b")
        self.assertEqual(model_choice.everyday_model({}), model_choice.DEFAULT)
        self.assertEqual(model_choice.everyday_model({model_choice.COMMUNITY_SETTING: record["tag"]}), record["tag"])
        self.assertEqual(model_trust.level(record["tag"], "9" * 64), model_trust.CHAT_ONLY)


class LocalEndpoint(IsolatedState):
    def test_only_a_plain_local_address_is_accepted(self):
        for url in ("http://127.0.0.1:8080/v1", "http://localhost:1234", "http://[::1]:9000/v1/"):
            self.assertTrue(model_import.validate_endpoint_url(url).startswith("http://"), url)
        for url in ("https://127.0.0.1:8080/v1", "http://192.168.1.5:8080/v1", "http://example.com:80/v1",
                    "http://user:pw@127.0.0.1:8080/v1", "http://127.0.0.1/v1", "http://127.0.0.1:8080/v1?x=1",
                    "http://127.0.0.1:99999/v1", "file:///etc/passwd", "http://127.0.0.1:8080/a b", None, 5,
                    "http://localhost.evil.com:80/v1", "http://127.0.0.1:8080/../x"):
            with self.subTest(url), self.assertRaises(model_import.ModelImportError):
                model_import.validate_endpoint_url(url)

    def test_an_endpoint_is_stored_chat_only_and_never_runnable_as_the_everyday_model(self):
        record = model_import.register_endpoint("http://127.0.0.1:8080/v1", "my-local-model", probe=False)
        self.assertFalse(record["tools"])
        self.assertEqual(model_choice.everyday_model({model_choice.COMMUNITY_SETTING: record["tag"]}),
                         model_choice.DEFAULT)

    def test_a_server_that_is_not_running_is_refused(self):
        with self.assertRaises(model_import.ModelImportError):
            model_import.register_endpoint("http://127.0.0.1:9/v1", "m")
        self.assertEqual(model_import.records(), [])

    def test_the_registry_survives_a_damaged_file(self):
        model_import.register_endpoint("http://127.0.0.1:8080/v1", "m", probe=False)
        (state.ROOT / "model-imports.json").write_text("{nope", encoding="utf-8")
        self.assertEqual(model_import.records(), [])


if __name__ == "__main__":
    unittest.main()
