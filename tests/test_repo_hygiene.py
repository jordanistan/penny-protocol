"""Guards for the paper-only and no-secrets boundaries, plus the SBOM."""
import ast
import json
import re
import subprocess
import sys
import tempfile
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


# tools/ and release-evidence/ hold operator tooling that never ships in the image (see Dockerfile COPY).
NOT_RUNTIME = {"tests", "tools", "release-evidence", "__pycache__", "node_modules", "venv"}


def runtime_python_files(root=ROOT):
    """Every .py that can ship or run, at any depth, except tests/, tools/ and hidden or cache dirs."""
    return sorted(p for p in root.rglob("*.py")
                  if not any(part in NOT_RUNTIME or part.startswith(".") for part in p.relative_to(root).parts[:-1]))


def local_modules(root=ROOT):
    return {p.stem for p in root.glob("*.py")} | {p.parent.name for p in root.glob("*/__init__.py")}


BANNED_MODULES = {"importlib", "pickle", "marshal", "shelve", "ctypes", "subprocess", "pty", "builtins",
                  "multiprocessing", "code", "codeop", "runpy"}
BANNED_NAMES = {"eval", "exec", "compile", "__import__", "__builtins__", "breakpoint"}
BANNED_OS = re.compile(r"^(system|popen|exec\w*|spawn\w*|posix_spawn\w*|fork\w*|kill\w*)$")


def forbidden_apis(source):
    """AST ban on dynamic code, dynamic imports, deserialisation and process control."""
    found = []
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            found += [a.name for a in node.names if a.name.split(".")[0] in BANNED_MODULES]
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            top = node.module.split(".")[0]
            if top in BANNED_MODULES:
                found.append(node.module)
            elif top == "os":
                found += [f"os.{a.name}" for a in node.names if BANNED_OS.match(a.name)]
        elif isinstance(node, ast.Name) and node.id in BANNED_NAMES:
            found.append(node.id)
        elif isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name) and node.value.id == "os" \
                and BANNED_OS.match(node.attr):
            found.append(f"os.{node.attr}")
    return found


def non_stdlib_imports(source, local):
    """Absolute imports that are neither standard library nor a local module."""
    allowed = set(sys.stdlib_module_names) | set(local)
    found = []
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            found += [a.name for a in node.names if a.name.split(".")[0] not in allowed]
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module.split(".")[0] not in allowed:
            found.append(node.module)
    return found


def _yaml_list(lines, key):
    """Items of every `key:` list in a compose file, inline ([a, b]) or block (- a) style."""
    items = []
    for i, line in enumerate(lines):
        match = re.match(rf"^(\s*){key}:\s*(.*)$", line)
        if not match:
            continue
        indent, rest = len(match.group(1)), match.group(2).strip()
        if rest.startswith("["):
            items += [v.strip().strip("'\"") for v in rest.strip("[]").split(",") if v.strip()]
            continue
        for follow in lines[i + 1:]:
            if not follow.strip() or follow.strip().startswith("#"):
                continue
            if len(follow) - len(follow.lstrip()) <= indent:
                break
            if follow.lstrip().startswith("- "):
                items.append(follow.lstrip()[2:].strip().strip("'\""))
    return items


COMPOSE_BANNED_KEYS = re.compile(r"(?m)^\s*(network_mode|pid|ipc|uts|userns_mode|privileged|cap_add|devices|"
                                 r"device_cgroup_rules|cgroup_parent|sysctls)\s*:")
NAMED_VOLUME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]*:/[^:]*(:ro|:rw)?$")


def compose_problems(text):
    """Structural compose check: loopback-only port, named volumes only, no host namespaces or privileges."""
    lines = text.splitlines()
    problems = [f"forbidden key {m.group(1)}" for m in COMPOSE_BANNED_KEYS.finditer(text)]
    ports = _yaml_list(lines, "ports")
    if ports != ["127.0.0.1:8080:8080"]:
        problems.append(f"ports must be exactly 127.0.0.1:8080:8080, got {ports}")
    for volume in _yaml_list(lines, "volumes"):
        if not NAMED_VOLUME.match(volume):
            problems.append(f"host bind or unsupported volume {volume!r}")
    for token in ("docker.sock", "unconfined"):
        if token in text:
            problems.append(f"forbidden token {token}")
    return problems


def workflow_files():
    return sorted([*(ROOT / ".github/workflows").glob("*.yml"), *(ROOT / ".github/workflows").glob("*.yaml")])


def workflow_jobs(text):
    """Map job id -> job body text for a workflow (two-space job indentation)."""
    body = text.split("\njobs:\n", 1)[1]
    parts = re.split(r"(?m)^  ([A-Za-z_][\w-]*):\s*$", body)
    return dict(zip(parts[1::2], parts[2::2]))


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


EVASIONS = {
    "dynamic import of subprocess": "__import__('sub' + 'process').run(['id'])",
    "importlib": "import importlib\nimportlib.import_module('subprocess')",
    "from importlib": "from importlib import import_module",
    "pickle": "import pickle\npickle.loads(b'')",
    "marshal": "import marshal",
    "ctypes": "import ctypes",
    "os.execv": "import os\nos.execv('/bin/sh', ['sh'])",
    "os.spawnlp": "import os\nos.spawnlp(os.P_WAIT, 'sh', 'sh')",
    "os.posix_spawn": "import os\nos.posix_spawn('/bin/sh', ['sh'], {})",
    "from os import execv": "from os import execv",
    "os.popen": "import os\nos.popen('id')",
    "getattr builtins eval": "getattr(__builtins__, 'ev' + 'al')('1')",
    "import builtins": "import builtins",
    "compile()": "compile('1', 'x', 'eval')",
    "exec": "exec('1')",
    "pty": "import pty",
}


class StructuralGuardTests(unittest.TestCase):
    """SEC-10: structural (AST) checks that string-splitting cannot evade."""

    def test_runtime_scan_covers_everything_the_image_ships(self):
        copy = next(l for l in (ROOT / "Dockerfile").read_text().splitlines() if l.startswith("COPY") and "app.py" in l)
        files = runtime_python_files()
        for name in copy.split()[1:-1]:
            self.assertIn(ROOT / name, files, name)

    def test_forbidden_api_checker_catches_evasions(self):
        for name, source in EVASIONS.items():
            self.assertTrue(forbidden_apis(source), name)
        for benign in ("import re\nre.compile('x')", "import os\nos.getenv('PENNY_DB')",
                       "x = {'exec': 1}\nx.get('exec')", "import json\njson.loads('1')"):
            self.assertEqual(forbidden_apis(benign), [], benign)

    def test_runtime_code_uses_no_dynamic_code_or_process_apis(self):
        files = runtime_python_files()
        self.assertIn(ROOT / "app.py", files)
        for path in files:
            self.assertEqual(forbidden_apis(path.read_text()), [], path.relative_to(ROOT))

    def test_runtime_scan_includes_subpackages_but_not_tests_or_tools(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for rel in ("app.py", "pkg/__init__.py", "pkg/deep/mod.py", "tests/test_x.py", "tools/t.py",
                        ".venv/lib/x.py", "pkg/__pycache__/c.py"):
                (root / rel).parent.mkdir(parents=True, exist_ok=True)
                (root / rel).write_text("import os\n")
            found = {p.relative_to(root).as_posix() for p in runtime_python_files(root)}
        self.assertEqual(found, {"app.py", "pkg/__init__.py", "pkg/deep/mod.py"})

    def test_non_stdlib_import_checker(self):
        local = {"engine", "protocol"}
        self.assertEqual(non_stdlib_imports("import json, os.path\nfrom engine import x\nfrom . import y\n"
                                            "from __future__ import annotations", local), [])
        for source in ("import ccxt", "from requests import get", "import numpy.linalg", "import yaml"):
            self.assertTrue(non_stdlib_imports(source, local), source)

    def test_runtime_code_imports_only_stdlib_and_local_modules(self):
        local = local_modules()
        self.assertIn("engine", local)
        for path in runtime_python_files():
            self.assertEqual(non_stdlib_imports(path.read_text(), local), [], path.relative_to(ROOT))

    def test_compose_checker_catches_host_escapes(self):
        good = (ROOT / "compose.yaml").read_text()
        self.assertEqual(compose_problems(good), [])
        hostile = {
            "network_mode": "    network_mode: host\n",
            "privileged": "    privileged: true\n",
            "cap_add": '    cap_add: ["SYS_ADMIN"]\n',
            "pid": "    pid: host\n",
            "ipc": "    ipc: host\n",
            "devices": '    devices: ["/dev/kvm"]\n',
            "unconfined": '    security_opt: ["seccomp:unconfined"]\n',
        }
        for name, line in hostile.items():
            text = good.replace("    mem_limit: 256m\n", "    mem_limit: 256m\n" + line)
            self.assertNotEqual(text, good, name)
            self.assertTrue(compose_problems(text), name)
        for name, old, new in (
                ("extra port", '["127.0.0.1:8080:8080"]', '["127.0.0.1:8080:8080", "0.0.0.0:8081:8080"]'),
                ("non-loopback port", '["127.0.0.1:8080:8080"]', '["8080:8080"]'),
                ("block-style extra port", 'ports: ["127.0.0.1:8080:8080"]',
                 'ports:\n      - "127.0.0.1:8080:8080"\n      - "8081:8080"'),
                ("docker.sock", '["ledger:/app/data"]', '["ledger:/app/data", "/var/run/docker.sock:/s"]'),
                ("host root", '["ledger:/app/data"]', '["ledger:/app/data", "/:/host"]'),
                ("relative bind", '["ledger:/app/data"]', '["ledger:/app/data", "./:/src"]'),
                ("block-style bind", 'volumes: ["ledger:/app/data"]',
                 'volumes:\n      - ledger:/app/data\n      - type: bind\n        source: /\n        target: /h')):
            self.assertIn(old, good, name)
            self.assertTrue(compose_problems(good.replace(old, new)), name)

    def test_every_workflow_pins_actions_by_commit(self):
        workflows = workflow_files()
        self.assertIn(ROOT / ".github/workflows/screenshots.yml", workflows)
        self.assertIn(ROOT / ".github/workflows/ci.yml", workflows)
        for workflow in workflows:
            uses = re.findall(r"uses:\s*(\S+)", workflow.read_text())
            self.assertTrue(uses, workflow.name)
            for ref in uses:
                self.assertRegex(ref, r"@[0-9a-f]{40}$", f"{workflow.name}: {ref}")

    def test_every_workflow_uses_the_python_version_the_image_ships(self):
        image = re.search(r"^FROM python:(\d+\.\d+)-", (ROOT / "Dockerfile").read_text(), re.M).group(1)
        for workflow in workflow_files():
            for version in re.findall(r"python-version:\s*['\"]?(\d+\.\d+)", workflow.read_text()):
                self.assertEqual(version, image, f"{workflow.name} tests Python {version}, image ships {image}")

    def test_screenshots_job_with_write_token_runs_no_third_party_code(self):
        # SEC-19: pip/playwright run without a write token; the committing job installs nothing.
        text = (ROOT / ".github/workflows/screenshots.yml").read_text()
        self.assertRegex(text, r"(?m)^permissions:\n  contents: read$")
        jobs = workflow_jobs(text)
        self.assertGreaterEqual(len(jobs), 2)
        for name, body in jobs.items():
            if "contents: write" in body:
                for token in ("pip ", "playwright", "python ", "setup-python", "npm ", "apt-get", "apt install"):
                    self.assertNotIn(token, body, f"job {name} holds a write token and runs {token!r}")
            else:
                self.assertNotIn("git push", body, name)
                for step in re.split(r"\n\s+- ", body):
                    if "actions/checkout@" in step:
                        self.assertIn("persist-credentials: false", step, f"job {name} keeps checkout credentials")
        self.assertTrue(any("contents: write" in b for b in jobs.values()), "commit job missing")
        self.assertTrue(any("playwright" in b for b in jobs.values()), "capture job missing")


class BanditGuardExecutionTests(unittest.TestCase):
    """SEC-8 reviewer note: run the ci.yml fail-closed guard itself, not just look for its text."""

    def guard(self):
        lines = [l for l in (ROOT / ".github/workflows/ci.yml").read_text().splitlines()
                 if "bandit" in l and "-f json" in l and "| python -c" in l]
        self.assertEqual(len(lines), 1, "exactly one bandit JSON guard line expected")
        self.assertNotIn("#", lines[0].split("bandit", 1)[0], "guard line is commented out")
        code = re.search(r"\| python -c '([^']*)'\s*$", lines[0])
        self.assertIsNotNone(code, lines[0])
        return code.group(1)

    def run_guard(self, stdin):
        return subprocess.run([sys.executable, "-c", self.guard()], input=stdin, capture_output=True,
                              text=True, timeout=30).returncode

    def test_guard_fails_when_bandit_reports_errors(self):
        report = {"errors": [{"filename": "./app.py", "reason": "exception while scanning file"}], "results": []}
        self.assertNotEqual(self.run_guard(json.dumps(report)), 0)

    def test_guard_fails_on_empty_or_garbage_output(self):
        for stdin in ("", "Traceback (most recent call last):", "{}", "[]"):
            self.assertNotEqual(self.run_guard(stdin), 0, repr(stdin))

    def test_guard_passes_a_clean_scan(self):
        report = {"errors": [], "results": [], "metrics": {"_totals": {"loc": 10}}}
        self.assertEqual(self.run_guard(json.dumps(report)), 0)


if __name__ == "__main__":
    unittest.main()
