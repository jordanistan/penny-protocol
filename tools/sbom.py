"""Emit a deterministic CycloneDX 1.5 SBOM for the runtime image.

Penny Protocol has no third-party Python dependencies; the SBOM records the
pinned base image and every application file copied into it, with SHA-256.
"""

import hashlib
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def runtime_files(dockerfile):
    files = []
    for line in dockerfile.splitlines():
        if line.startswith("COPY "):
            sources = line.split()[1:-1]
            for source in sources:
                path = ROOT / source
                files.extend(sorted(p for p in path.rglob("*") if p.is_file()) if path.is_dir() else [path])
    return files


def build(root=ROOT):
    dockerfile = (root / "Dockerfile").read_text()
    match = re.search(r"^FROM\s+([^\s@]+):([^\s@]+)@(sha256:[0-9a-f]{64})", dockerfile, re.M)
    if not match:
        raise SystemExit("Dockerfile base image must be pinned by digest")
    image, tag, digest = match.groups()
    components = [{
        "type": "container", "name": image, "version": tag, "bom-ref": "base-image",
        "purl": f"pkg:docker/library/{image}@{digest}", "hashes": [{"alg": "SHA-256", "content": digest[7:]}],
    }]
    for path in runtime_files(dockerfile):
        rel = path.relative_to(root).as_posix()
        components.append({"type": "file", "name": rel, "bom-ref": f"file:{rel}",
                           "hashes": [{"alg": "SHA-256", "content": hashlib.sha256(path.read_bytes()).hexdigest()}]})
    return {"bomFormat": "CycloneDX", "specVersion": "1.5", "version": 1,
            "metadata": {"component": {"type": "application", "name": "penny-protocol", "bom-ref": "app"},
                         "properties": [{"name": "third-party-python-packages", "value": "0"}]},
            "components": components,
            "dependencies": [{"ref": "app", "dependsOn": [c["bom-ref"] for c in components]}]}


if __name__ == "__main__":
    json.dump(build(), sys.stdout, indent=2, sort_keys=True)
    sys.stdout.write("\n")
