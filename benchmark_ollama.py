"""Measure one local Qwen generation without using proxy settings."""
import argparse
from http.client import HTTPConnection
import json
from time import perf_counter


def request(connection, path, payload=None):
    body = None if payload is None else json.dumps(payload)
    connection.request("GET" if body is None else "POST", path, body, {"Content-Type": "application/json"})
    response = connection.getresponse()
    if response.status != 200:
        raise RuntimeError(f"Ollama {path} returned HTTP {response.status}")
    return json.loads(response.read())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", choices=("qwen3.5:9b", "qwen3.5:4b"), default="qwen3.5:9b")
    args = parser.parse_args()
    connection = HTTPConnection("127.0.0.1", 11436, timeout=150)
    try:
        catalog = request(connection, "/api/tags")
        if not any(item.get("name") == args.model and item.get("size", 0) > 0
                   and not item.get("remote_model") and not item.get("remote_host")
                   for item in catalog["models"]):
            raise RuntimeError(f"Model is missing locally: {args.model}")
        info = request(connection, "/api/show", {"model": args.model})
        start = perf_counter()
        result = request(connection, "/api/generate", {
            "model": args.model, "prompt": "Explain why rainbows look like arcs in three sentences.",
            "stream": False, "think": False, "keep_alive": "5m",
            "options": {"num_ctx": 4096, "num_predict": 128, "temperature": 0.3},
        })
        elapsed = perf_counter() - start
        metrics = {}
        for key in ("prompt_eval", "eval"):
            duration = result.get(f"{key}_duration", 0)
            metrics[key] = result[f"{key}_count"] * 1e9 / duration if duration else None
        print(json.dumps({
            "model": args.model, "quantization": info.get("details", {}).get("quantization_level"),
            "capabilities": info.get("capabilities"), "total_seconds": elapsed,
            "load_seconds": result["load_duration"] / 1e9, "tokens_per_second": metrics,
            "loaded_models": request(connection, "/api/ps")["models"],
            "response": result["response"],
        }, indent=2))
    finally:
        connection.close()


if __name__ == "__main__":
    main()
