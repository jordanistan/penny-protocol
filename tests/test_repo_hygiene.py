"""Guards for the paper-only and no-secrets boundaries, plus the SBOM."""
import json
import re
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

SECRET_PATTERNS = [
    re.compile(r"-----BEGIN (RSA |EC |OPENSSH )?PRIVATE KEY-----"),
    re.compile(r"\b(AKIA|ASIA)[0-9A-Z]{16}\b"),
    re.compile(r"\bgh[pousr]_[A-Za-z0-9]{36,}\b"),
    re.compile(r"\bsk-[A-Za-z0-9_\-]{20,}\b"),
    re.compile(r"(?i)(api[_-]?secret|passphrase|private[_-]?key)\s*[:=]\s*['\"][^'\"]{8,}"),
]
# Authenticated exchange access or order submission must never appear in runtime code.
FORBIDDEN_RUNTIME = [re.compile(p) for p in (
    r"CB-ACCESS-(KEY|SIGN|PASSPHRASE)", r"api\.coinbase\.com/api/v3/brokerage", r"/orders\b", r"\bhmac\b",
    r"subprocess|os\.system|eval\(|exec\(", r"docker\.sock")]


def tracked():
    out = subprocess.run(["git", "ls-files"], cwd=ROOT, capture_output=True, text=True, check=True).stdout
    return [ROOT / p for p in out.splitlines() if (ROOT / p).is_file()]


class HygieneTests(unittest.TestCase):
    def test_no_secrets_in_tracked_files(self):
        for path in tracked():
            if path.name == "test_repo_hygiene.py":
                continue
            text = path.read_text(errors="ignore")
            for pattern in SECRET_PATTERNS:
                self.assertIsNone(pattern.search(text), f"{path}: {pattern.pattern}")

    def test_runtime_code_has_no_authenticated_or_order_paths(self):
        for path in ROOT.glob("*.py"):
            text = path.read_text()
            for pattern in FORBIDDEN_RUNTIME:
                self.assertIsNone(pattern.search(text), f"{path.name}: {pattern.pattern}")

    def test_no_invisible_or_bidi_characters_in_source(self):
        # Trojan Source (CWE-838): zero-width and bidi controls must be written as escapes.
        hidden = {*range(0x200B, 0x2010), *range(0x202A, 0x202F), *range(0x2060, 0x2065), 0xFEFF}
        for path in tracked():
            if path.suffix not in {".py", ".html", ".js", ".css", ".md", ".yml", ".yaml", ".toml"}:
                continue
            text = path.read_text(encoding="utf-8", errors="ignore")
            found = sorted({hex(ord(c)) for c in text if ord(c) in hidden})
            self.assertEqual(found, [], f"{path.relative_to(ROOT)} contains {found}")

    def test_image_contains_every_local_module_the_app_imports(self):
        import ast
        copy = next(l for l in (ROOT / "Dockerfile").read_text().splitlines() if l.startswith("COPY") and "app.py" in l)
        shipped = {w for w in copy.split()[1:-1]}
        local = {p.name for p in ROOT.glob("*.py")}
        for name in shipped:
            tree = ast.parse((ROOT / name).read_text())
            for node in ast.walk(tree):
                mods = [a.name for a in node.names] if isinstance(node, ast.Import) else \
                       [node.module] if isinstance(node, ast.ImportFrom) and node.module else []
                for mod in mods:
                    if f"{mod.split('.')[0]}.py" in local:
                        self.assertIn(f"{mod.split('.')[0]}.py", shipped, f"{name} imports {mod}, missing from Dockerfile")

    def test_compose_stays_loopback_and_unprivileged(self):
        compose = (ROOT / "compose.yaml").read_text()
        self.assertIn('"127.0.0.1:8080:8080"', compose)
        for flag in ("read_only: true", 'cap_drop: ["ALL"]', "no-new-privileges:true", "mem_limit: 256m"):
            self.assertIn(flag, compose)
        self.assertNotIn("privileged", compose)
        self.assertNotIn("docker.sock", compose)
        self.assertIn("USER penny", (ROOT / "Dockerfile").read_text())
        # The runtime is stdlib-only; no package installer ships in the image.
        self.assertRegex((ROOT / "Dockerfile").read_text(), r"pip uninstall -y pip\b")

    def test_ci_actions_pinned_by_commit(self):
        workflow = (ROOT / ".github/workflows/ci.yml").read_text()
        uses = re.findall(r"uses:\s*(\S+)", workflow)
        self.assertTrue(uses)
        for ref in uses:
            self.assertRegex(ref, r"@[0-9a-f]{40}$", ref)

    def test_ci_tests_the_python_version_the_image_ships(self):
        # REL-1: a Dependabot base-image bump must not leave CI testing an older Python.
        image = re.search(r"^FROM python:(\d+\.\d+)-", (ROOT / "Dockerfile").read_text(), re.M)
        ci = re.search(r"python-version:\s*['\"]?(\d+\.\d+)", (ROOT / ".github/workflows/ci.yml").read_text())
        self.assertTrue(image and ci)
        self.assertEqual(ci.group(1), image.group(1), "update python-version in ci.yml to match the Dockerfile")

    def test_sbom_covers_every_runtime_file(self):
        from tools import sbom
        bom = sbom.build()
        names = {c["name"] for c in bom["components"] if c["type"] == "file"}
        for source in ("app.py", "engine.py", "protocol.py", "research.py", "web/index.html"):
            self.assertIn(source, names)
        self.assertEqual(bom["components"][0]["type"], "container")
        self.assertIn("@sha256:", bom["components"][0]["purl"])
        json.dumps(bom)


if __name__ == "__main__":
    unittest.main()
