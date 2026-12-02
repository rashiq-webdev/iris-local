"""Windows AI Hub inventory, including partial failures and multi-adapter PCs."""
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from jarvis_core import hardware


GIB = 2**30
INTEL = ("Intel Graphics", 0x8086, GIB // 8, 8 * GIB, (0, 1), 0)
RX = ("AMD Radeon RX 7900 XTX", 0x1002, 24 * GIB, 16 * GIB, (0, 2), 0)


def nvidia(size):
    return (f"NVIDIA {size} GB", 0x10DE, size * GIB, 8 * GIB, (1, size), 0)


def failed(*args):
    raise OSError("probe unavailable\nsecond line")


def snapshot(rows=(), ram=8, settings=None, **changes):
    readers = {
        "os": lambda: {"name": "Windows", "version": "10.0.26200", "build": 26200,
                       "release": "11", "arch": "AMD64"},
        "cpu": lambda: {"name": "Intel CPU", "vendor": "intel", "arch": "x64",
                        "cores_physical": 4, "cores_logical": 8,
                        "features": dict.fromkeys(("sse4_2", "avx", "avx2", "avx512f"), None)},
        "memory": lambda: {"total_gb": ram, "available_gb": ram / 2},
        "adapters": lambda: rows,
        "nvml": lambda: [(row[0], float(index + 1), "555.99")
                         for index, row in enumerate(r for r in rows if r[1] == 0x10DE)],
        "storage": lambda: {"model_dir": "C:/models", "free_gb": 32.0, "total_gb": 128.0},
        "on_battery": lambda: True, "battery_percent": lambda: 75,
        "version": lambda: "1.0", "models": list, "loaded": list,
    }
    return hardware.inventory(settings={} if settings is None else settings, readers={**readers, **changes})


class HardwareInventoryTests(unittest.TestCase):
    def test_configurations(self):
        cases = [
            ("CPU-only laptop", [], 8, None),
            ("Intel laptop", [INTEL], 16, None),
            ("hybrid laptop", [INTEL, nvidia(8)], 32, 1),
            ("AMD workstation", [RX], 64, 0),
            ("dual NVIDIA", [nvidia(12), nvidia(24)], 64, 1),
        ]
        for name, rows, ram, primary in cases:
            with self.subTest(name=name):
                result = snapshot(rows, ram)
                self.assertEqual(result["errors"], [])
                self.assertEqual(result["primary_gpu"], primary)
                self.assertEqual(result["memory"]["total_gb"], ram)
                self.assertEqual([g["name"] for g in result["gpus"]], [row[0] for row in rows])
                for gpu in result["gpus"]:
                    if gpu["vendor"] == "intel":
                        self.assertTrue(gpu["integrated"])
                        self.assertEqual((gpu["dedicated_vram_gb"], gpu["shared_memory_gb"]), (0.1, 8.0))
                    if gpu["vendor"] == "amd":
                        self.assertEqual(gpu["acceleration"], ["vulkan", "rocm"])
                devices = [g for g in result["gpus"] if g["vendor"] == "nvidia"]
                for index, gpu in enumerate(devices):
                    self.assertEqual((gpu["free_vram_gb"], gpu["driver"]), (index + 1, "555.99"))

    def test_hybrid_laptop_lists_its_nvidia_gpu_once(self):
        # Seen on the RTX 4070 laptop (2026-12-02): DXGI listed the NVIDIA GPU twice with different LUIDs; NVML has
        # one device. One GPU, with its free memory read.
        twin = ("NVIDIA GeForce RTX 4070 Laptop GPU", 0x10DE, 8 * GIB, 16 * GIB, (5, 1), 0)
        copy = ("NVIDIA GeForce RTX 4070 Laptop GPU", 0x10DE, 8 * GIB, 16 * GIB, (6, 1), 0)
        result = snapshot([INTEL, twin, copy], 32,
                          nvml=lambda: [("NVIDIA GeForce RTX 4070 Laptop GPU", 6.1, "596.36")])
        self.assertEqual([g["vendor"] for g in result["gpus"]], ["intel", "nvidia"])
        self.assertEqual(result["primary_gpu"], 1)
        self.assertEqual((result["gpus"][1]["free_vram_gb"], result["gpus"][1]["driver"]), (6.1, "596.36"))
        self.assertEqual(result["errors"], [])

    def test_two_identical_nvidia_cards_stay_two(self):
        card = ("NVIDIA RTX 4090", 0x10DE, 24 * GIB, 32 * GIB, (7, 1), 0)
        other = ("NVIDIA RTX 4090", 0x10DE, 24 * GIB, 32 * GIB, (8, 1), 0)
        result = snapshot([card, other], 128,
                          nvml=lambda: [("NVIDIA RTX 4090", 20.0, "596"), ("NVIDIA RTX 4090", 23.0, "596")])
        self.assertEqual([g["free_vram_gb"] for g in result["gpus"]], [20.0, 23.0])

    def test_descriptor_conversion(self):
        basic = ("Basic Render", 0x1414, GIB, 0, (2, 0), 0)
        software = ("Software", 0x8086, GIB, 0, (2, 1), 2)
        # Both discrete sizes round to the same value.
        larger = ("Discrete", 0x8086, GIB + 1, 0, (2, 2), 0)
        gpus, primary = hardware._adapter_inventory([basic, software, INTEL, INTEL, nvidia(1), larger])
        self.assertEqual(primary, 2)
        self.assertEqual([g["vendor"] for g in gpus], ["intel", "nvidia", "intel"])
        self.assertEqual([g["integrated"] for g in gpus], [True, False, False])
        self.assertEqual([g["acceleration"] for g in gpus], [["vulkan"], ["cuda", "vulkan"], ["vulkan"]])

    def test_failed_readers(self):
        for probe, section, expected in (
            ("memory", "memory", {"total_gb": None, "available_gb": None}),
            ("adapters", "gpus", []),
            ("models", "models", []),
            ("loaded", "loaded", None),
        ):
            with self.subTest(probe=probe):
                result = snapshot(**{probe: failed})
                self.assertEqual(result[section], expected)
                self.assertEqual(result["errors"], [f"{probe}: probe unavailable second line"])
        result = snapshot([nvidia(8)], nvml=failed)
        self.assertEqual(result["primary_gpu"], 0)
        self.assertIsNone(result["gpus"][0]["free_vram_gb"])
        self.assertIsNone(result["gpus"][0]["driver"])

    def test_offline(self):
        result = snapshot(version=failed, models=failed, loaded=failed)
        self.assertFalse(result["engines"]["ollama"]["running"])
        self.assertIsNone(result["engines"]["ollama"]["version"])
        self.assertEqual(result["models"], [])
        self.assertIsNone(result["loaded"])
        self.assertEqual(len(result["errors"]), 3)

    def test_configured_engines_are_independent(self):
        result = snapshot(settings={"llamacpp_url": "http://example.org", "colibri_url": "http://localhost:11437/"})
        self.assertEqual(result["engines"]["llamacpp"], {"configured": False, "endpoint": None})
        self.assertEqual(result["engines"]["colibri"], {"configured": True, "endpoint": "http://localhost:11437"})
        self.assertTrue(result["errors"][0].startswith("llamacpp:"))

    def test_local_model_metadata(self):
        local = {"name": "a", "size": 4 * GIB, "digest": "abc", "details": {
            "parameter_size": "7B", "quantization_level": "Q4", "family": "llama"}}
        items = [local, {**local, "remote_model": "a"}, {**local, "remote_host": "host"},
                 {**local, "size": 0}, {**local, "name": 123}, None]
        with patch.object(hardware, "_ollama_json", return_value={"models": items}):
            # File sizes are decimal GB (like the Ollama library): 4 GiB = 4.3 GB.
            self.assertEqual(hardware._read_models(), [{"name": "a", "size_gb": 4.3, "digest": "abc",
                              "parameter_size": "7B", "quantization": "Q4", "family": "llama"}])

    def test_real_inventory_shape(self):
        result = hardware.inventory(settings={})
        self.assertEqual(result["schema"], 1)
        self.assertEqual(set(result), {"schema", "os", "cpu", "memory", "gpus", "primary_gpu", "storage",
                                       "power", "engines", "models", "loaded", "errors"})
        json.dumps(result, allow_nan=False)


if __name__ == "__main__":
    unittest.main()
