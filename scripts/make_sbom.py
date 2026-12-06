"""Write a CycloneDX 1.5 JSON SBOM for Jarvis from its lockfiles and catalogs (release-candidate prep).

    python scripts/make_sbom.py [--out FILE] [--python VENV_PYTHON] [--root DIR] [--no-cargo-metadata] [--no-dev]
                                [--gradle-deps TREE.txt] [--gradle-cache DIR]

Sources (all local, no network): requirements.lock (+ licences from the interpreter given with --python, read with
`python -I`), native/Cargo.lock and desktop/src-tauri/Cargo.lock (licences from `cargo metadata --offline` when the
crates are in the local cache), desktop/package-lock.json, the direct Gradle dependencies in android/app/build.gradle.kts,
tracked binary assets, and the model catalogs. Without --out the SBOM goes to stdout.

Deterministic: no timestamp, the serial number is a UUIDv5 of the component list, components and keys are sorted,
output is UTF-8 with LF. It carries no absolute paths, host names or user names: package URLs are built from
name and version only. Licences are what each source declares; this is not a legal review (see
docs/release/LICENSE_AUDIT.md). The component list is flat (no dependency graph).
"""
import argparse
import hashlib
import json
import sys
import uuid
from pathlib import Path
from urllib.parse import quote

sys.path.insert(0, str(Path(__file__).resolve().parent))
import supply_chain as sc  # noqa: E402

ROOT = sc.ROOT
NAMESPACE = uuid.UUID("5d2b9f56-6a4e-4c1e-9a53-0a7b0d8b5e11")  # fixed: only used to derive the serial number

_TYPE = {"pypi": "library", "cargo": "library", "npm": "library", "maven": "library", "asset": "file",
         "model": "machine-learning-model"}
_SCOPE = {"shipped": "required", "build": "required", "user-installed": "required", "dev": "excluded",
          "optional": "optional", "downloaded": "optional"}


def purl(item):
    """Package URL from name and version only (never a path or host). Empty for assets and models."""
    eco, name, version = item["ecosystem"], item["name"], item["version"]
    suffix = f"@{quote(version, safe='')}" if version and version != "bom-managed" else ""
    if eco == "pypi":
        return f"pkg:pypi/{quote(sc.norm_py(name), safe='')}{suffix}"
    if eco == "cargo":
        return f"pkg:cargo/{quote(name, safe='')}{suffix}"
    if eco == "npm":
        if name.startswith("@") and "/" in name:
            scope, _, rest = name.partition("/")
            return f"pkg:npm/{quote(scope, safe='')}/{quote(rest, safe='')}{suffix}"
        return f"pkg:npm/{quote(name, safe='')}{suffix}"
    if eco == "maven":
        return f"pkg:maven/{quote(item['group'], safe='')}/{quote(name, safe='')}{suffix}"
    return ""


def bom_ref(item):
    return purl(item) or f"{item['ecosystem']}:{item['name']}" + (f"@{item['version']}" if item["version"] else "")


def to_cyclonedx_component(item):
    category = sc.classify(item["licence"], item["ecosystem"])
    properties = {
        "jarvis:licence-class": category,
        "jarvis:licence-source": item["licence_source"] or "none",
        "jarvis:origin": item["origin"],
        "jarvis:scope": item["scope"],
    }
    if item["note"]:
        properties["jarvis:note"] = item["note"]
    entry = {
        "type": _TYPE[item["ecosystem"]],
        "bom-ref": bom_ref(item),
        "name": item["name"],
        "scope": _SCOPE.get(item["scope"], "optional"),
        "properties": [{"name": k, "value": v} for k, v in sorted(properties.items())],
    }
    if item["group"]:
        entry["group"] = item["group"]
    if item["version"] and item["version"] != "bom-managed":
        entry["version"] = item["version"]
    if purl(item):
        entry["purl"] = purl(item)
    licences = sc.cyclonedx_licence(item["licence"], item["ecosystem"])
    if licences:
        entry["licenses"] = licences
    if item["hash"]:
        entry["hashes"] = [{"alg": item["hash"][0], "content": item["hash"][1]}]
    return entry


def build_sbom(components, version="0.0.0"):
    """The CycloneDX 1.5 document (a dict) for a list of supply_chain components."""
    entries = [to_cyclonedx_component(item) for item in components]
    entries.sort(key=lambda e: (e["type"], e["bom-ref"], e["scope"]))
    unique, seen = [], set()
    for entry in entries:  # bom-ref must be unique; the first (sorted) wins
        if entry["bom-ref"] in seen:
            continue
        seen.add(entry["bom-ref"])
        unique.append(entry)
    digest = hashlib.sha256(json.dumps(unique, sort_keys=True).encode("utf-8")).hexdigest()
    return {
        "$schema": "http://cyclonedx.org/schema/bom-1.5.schema.json",
        "bomFormat": "CycloneDX",
        "specVersion": "1.5",
        "serialNumber": f"urn:uuid:{uuid.uuid5(NAMESPACE, digest)}",
        "version": 1,
        "metadata": {
            "tools": {"components": [{"type": "application", "name": "jarvis make_sbom.py"}]},
            "component": {
                "type": "application", "bom-ref": "jarvis", "name": "jarvis", "version": version,
                "licenses": [{"license": {"id": "Apache-2.0"}}],
            },
        },
        "components": unique,
    }


def render(document):
    return json.dumps(document, indent=1, sort_keys=True, ensure_ascii=False) + "\n"


def validate(document):
    """Structural checks of what this script emits against CycloneDX 1.5. Returns a list of problems."""
    problems = []
    if document.get("bomFormat") != "CycloneDX" or document.get("specVersion") != "1.5":
        problems.append("bomFormat/specVersion")
    if not str(document.get("serialNumber", "")).startswith("urn:uuid:"):
        problems.append("serialNumber")
    refs = ["jarvis"]
    for component in document.get("components", []):
        name = component.get("name", "?")
        if component.get("type") not in ("library", "file", "machine-learning-model", "application"):
            problems.append(f"{name}: type")
        if not component.get("name") or not component.get("bom-ref"):
            problems.append(f"{name}: name/bom-ref")
        refs.append(component.get("bom-ref"))
        if component.get("scope") not in (None, "required", "optional", "excluded"):
            problems.append(f"{name}: scope")
        for licence in component.get("licenses", []):
            keys = set(licence)
            if keys == {"expression"}:
                if not licence["expression"]:
                    problems.append(f"{name}: empty expression")
            elif keys == {"license"}:
                inner = licence["license"]
                if set(inner) not in ({"id"}, {"name"}):
                    problems.append(f"{name}: license needs exactly one of id/name")
            else:
                problems.append(f"{name}: licenses entry shape")
        for h in component.get("hashes", []):
            if h.get("alg") not in ("SHA-1", "SHA-256", "SHA-512") or not h.get("content"):
                problems.append(f"{name}: hash")
    if len(refs) != len(set(refs)):
        problems.append("duplicate bom-ref")
    return problems


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--out")
    parser.add_argument("--root", default=str(ROOT))
    parser.add_argument("--python", help="interpreter of the Jarvis venv, to read Python licences (run with -I)")
    parser.add_argument("--no-cargo-metadata", action="store_true")
    parser.add_argument("--gradle-deps", help="saved output of `gradlew --offline :app:dependencies --configuration releaseRuntimeClasspath`")
    parser.add_argument("--gradle-cache", help="Gradle files-2.1 cache folder for POM licences (default: ~/.gradle)")
    parser.add_argument("--no-dev", action="store_true", help="leave out dev-only npm/Gradle dependencies")
    args = parser.parse_args(argv)
    root = Path(args.root)
    tree = Path(args.gradle_deps).read_text(encoding="utf-8-sig", errors="replace") if args.gradle_deps else None
    components, findings, notes = sc.collect_all(root, args.python, not args.no_cargo_metadata, True, tree,
                                                 args.gradle_cache)
    if args.no_dev:
        components = [c for c in components if c["scope"] != "dev"]
    version_file = root / "VERSION"
    version = version_file.read_text(encoding="utf-8").strip() if version_file.is_file() else "0.0.0"
    document = build_sbom(components, version)
    problems = validate(document)
    text = render(document)
    if args.out:
        Path(args.out).parent.mkdir(parents=True, exist_ok=True)
        Path(args.out).write_bytes(text.encode("utf-8"))
        print(f"wrote {Path(args.out).name}: {len(document['components'])} components, {len(text.encode('utf-8'))} bytes",
              file=sys.stderr)
    else:
        sys.stdout.write(text)
    for line in [*notes, *findings]:
        print(f"note: {line}", file=sys.stderr)
    for problem in problems:
        print(f"INVALID: {problem}", file=sys.stderr)
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
