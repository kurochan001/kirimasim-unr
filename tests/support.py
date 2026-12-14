"""Shared helpers: a temporary copy of the example and a way to run the CLI."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

REPO = Path(__file__).resolve().parents[1]
EXAMPLE = REPO / "docs" / "example"
FIXTURES = REPO / "tests" / "fixtures" / "l0"
PLAN = "docs/example/plan.json"
HEX64 = "0123456789abcdef"
OUTPUT_FILES = {"manifest.json", "points.json", "report.json", "review-candidates.json"}


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def is_hex64(value: Any) -> bool:
    return isinstance(value, str) and len(value) == 64 and all(c in HEX64 for c in value)


class Tree:
    """A copy of docs/example and the fixed simulation outputs in runs/example.

    The simulator ran in ``root``: the fixed result files name their paths
    relative to it, as the reproduction steps do.
    """

    def __init__(self, root: Path, fixtures: bool = True):
        self.root = root
        self.example = root / "docs" / "example"
        self.runs = root / "runs" / "example"
        self.example.mkdir(parents=True)
        self.runs.mkdir(parents=True)
        for name in ("plan.json", "fsm.sv", "tb.sv"):
            shutil.copyfile(EXAMPLE / name, self.example / name)
        if fixtures:
            for path in sorted(FIXTURES.glob("*.json")):
                shutil.copyfile(path, self.runs / path.name)

    def path(self, relative: str) -> Path:
        return self.root / relative

    def read(self, relative: str) -> Any:
        return json.loads(self.path(relative).read_text(encoding="utf-8"))

    def write(self, relative: str, document: Any) -> None:
        self.path(relative).write_text(json.dumps(document, indent=2) + "\n", encoding="utf-8")

    def edit(self, relative: str, change: Callable[[Any], Any]) -> None:
        """Change the JSON document in place; what ``change`` returns is ignored."""
        document = self.read(relative)
        change(document)
        self.write(relative, document)

    def edit_text(self, relative: str, old: str, new: str) -> None:
        path = self.path(relative)
        text = path.read_text(encoding="utf-8")
        if old not in text:
            raise AssertionError(f"{relative} に {old!r} がありません")
        path.write_text(text.replace(old, new, 1), encoding="utf-8")

    def use_mode(self, mode: str, plan: str = PLAN) -> None:
        """Point the plan at the drive or idle run (both result and coverage)."""
        def change(doc: dict) -> None:
            doc["simulation"]["result"] = f"../../runs/example/{mode}-result.json"
            doc["simulation"]["coverage"] = f"../../runs/example/{mode}.json"
        self.edit(plan, change)

    def snapshot(self) -> dict[str, str]:
        """Hashes of every input file; outputs under out/ are left out."""
        hashes = {}
        for path in sorted(self.root.rglob("*")):
            relative = path.relative_to(self.root)
            if relative.parts[0] == "out" or not path.is_file():
                continue
            hashes[str(relative)] = sha256_file(path)
        return hashes


@dataclass(frozen=True)
class Run:
    code: int
    stdout: str
    stderr: str


class ScanCase(unittest.TestCase):
    """A test with its own temporary copy of the example."""

    fixtures = True
    directory_name = "work"

    def setUp(self) -> None:
        self._temporary = tempfile.TemporaryDirectory(prefix="unr-test-")
        self.addCleanup(self._temporary.cleanup)
        self.tree = Tree(Path(self._temporary.name) / self.directory_name, fixtures=self.fixtures)

    def run_unr(self, *args: str, cwd: Path | None = None) -> Run:
        """Run ``python -m kirimasim_unr`` and check that no input changed."""
        return self._run_python(["-m", "kirimasim_unr", *args], cwd)

    def run_python(self, code: str, *args: str, cwd: Path | None = None) -> Run:
        """Run a Python snippet that drives the CLI, with the same checks."""
        return self._run_python(["-c", code, *args], cwd)

    def _run_python(self, arguments: list[str], cwd: Path | None) -> Run:
        before = self.tree.snapshot()
        environment = dict(os.environ)
        environment["PYTHONPATH"] = os.pathsep.join(
            [str(REPO)] + ([environment["PYTHONPATH"]] if environment.get("PYTHONPATH") else []))
        environment["PYTHONDONTWRITEBYTECODE"] = "1"
        environment["PYTHONIOENCODING"] = "utf-8"
        environment.update(getattr(self, "extra_env", {}))
        process = subprocess.run(
            [sys.executable, *arguments],
            cwd=cwd or self.tree.root,
            env=environment,
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=120,
        )
        self.assertEqual(before, self.tree.snapshot(), "入力ファイルの SHA-256 が変わりました")
        return Run(process.returncode, process.stdout, process.stderr)

    def scan(self, out: str = "scan", plan: str = PLAN, cwd: Path | None = None) -> Run:
        return self.run_unr("scan", plan, "--out", f"out/{out}", cwd=cwd)

    def out(self, name: str = "scan") -> Path:
        return self.tree.root / "out" / name

    def documents(self, name: str = "scan") -> dict[str, Any]:
        out = self.out(name)
        return {
            "manifest": json.loads((out / "manifest.json").read_text(encoding="utf-8")),
            "points": json.loads((out / "points.json").read_text(encoding="utf-8")),
            "report": json.loads((out / "report.json").read_text(encoding="utf-8")),
            "review": json.loads((out / "review-candidates.json").read_text(encoding="utf-8")),
        }

    def assert_rejected(self, run: Run, code: int, *needles: str, out: str = "scan") -> None:
        """A rejected run: its exit code, the cause on stderr and no output."""
        self.assertEqual(run.code, code, run.stderr)
        for needle in needles:
            self.assertIn(needle, run.stderr)
        self.assertFalse(self.out(out).exists(), "拒否した実行が出力先を作りました")

    def assert_complete(self, code: int, name: str = "scan", plan: str = PLAN) -> dict[str, Any]:
        """The four documents of a finished scan and their cross-checks."""
        out = self.out(name)
        self.assertEqual({p.name for p in out.iterdir()}, OUTPUT_FILES)
        docs = self.documents(name)
        manifest, report, points, review = (docs[k] for k in ("manifest", "report", "points", "review"))

        self.assertEqual(manifest["schema"], "kirimasim-unr.manifest/1")
        self.assertIs(manifest["complete"], True)
        self.assertEqual(manifest["command"], "scan")
        self.assertEqual(manifest["exit_code"], code)
        self.assertEqual(manifest["plan"]["sha256"], sha256_file(self.tree.path(plan)))
        self.assertEqual({o["path"] for o in manifest["outputs"]}, OUTPUT_FILES - {"manifest.json"})
        for output in manifest["outputs"]:
            self.assertEqual(output["sha256"], sha256_file(out / output["path"]), output["path"])
        plan_dir = self.tree.path(plan).parent
        for item in manifest["inputs"]:
            self.assertEqual(item["sha256"], sha256_file(plan_dir / item["path"]), item["path"])

        plan_ids = [t["id"] for t in self.tree.read(plan)["targets"]]
        self.assertEqual(report["schema"], "kirimasim-unr.report/1")
        self.assertEqual(report["mode"], "scan")
        self.assertEqual(report["exit_code"], code)
        self.assertEqual(report["selected"], len(plan_ids))
        self.assertEqual(sum(report["scan_counts"].values()), report["selected"])
        self.assertEqual(sum(report["verdict_counts"].values()), report["selected"])
        self.assertEqual([r["id"] for r in report["results"]], plan_ids)
        self.assertEqual(len(set(plan_ids)), len(plan_ids))
        breakdown = report["unselected_by_kind"]
        self.assertEqual(report["unselected"], sum(sum(v.values()) for v in breakdown.values()))
        for result in report["results"]:
            self.assertEqual(result["backends"], {})
            self.assertEqual(result["evidence"], [])

        self.assertEqual(points["schema"], "kirimasim-unr.points/1")
        self.assertEqual([p["id"] for p in points["points"]], plan_ids)
        for point in points["points"]:
            self.assertTrue(is_hex64(point["model_key"]))
            mapped = point["source"]["coverage"] is not None
            if point["scan"] == "MAPPING_ERROR":
                self.assertFalse(mapped, point["id"])
            self.assertEqual(is_hex64(point["point_key"]), mapped, point["id"])
            self.assertEqual(is_hex64(point["run_key"]), mapped, point["id"])
            self.assertEqual(point["counters"] is not None, mapped, point["id"])

        self.assertEqual(review, {"schema": "kirimasim-unr.review/1", "candidates": []})
        return docs

    @staticmethod
    def by_id(docs: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
        results = {r["id"]: r for r in docs["report"]["results"]}
        points = {p["id"]: p for p in docs["points"]["points"]}
        return results, points


FAKES = REPO / "tests" / "fakes"
U1_FIXTURES = REPO / "tests" / "fixtures" / "u1"


class AnalyzeCase(ScanCase):
    """A test of analyze with the fake fork and the fake kirimasim of tests/fakes.

    The plan's ``formal.backends`` becomes ``backends``: the fork alone for
    U1a, both checkers for U1b. The fakes log every call, so a test can
    count the launches.
    """

    backends: tuple[str, ...] = ("informal",)

    def setUp(self) -> None:
        super().setUp()
        self.base = Path(self._temporary.name)
        self.bin = self.base / "bin"
        self.bin.mkdir()
        for name, script in (("kirimasim-formal", "fake_fork.py"), ("kirimasim", "fake_kirimasim.py"),
                             ("kirimasim-formal-native", "fake_native.py")):
            path = self.bin / name
            target = str(FAKES / script)
            path.write_text(f"#!{sys.executable}\nimport runpy, sys\nsys.argv[0] = {target!r}\n"
                            f"runpy.run_path({target!r}, run_name='__main__')\n", encoding="utf-8")
            path.chmod(0o755)
        for name, script in (("informal", "fake_shell.py"),):
            path = self.bin / name
            target = str(FAKES / script)
            path.write_text(f"#!{sys.executable}\nimport runpy, sys\nsys.argv[0] = {target!r}\n"
                            f"runpy.run_path({target!r}, run_name='__main__')\n", encoding="utf-8")
            path.chmod(0o755)
        self.tools = self.base / "tools"
        checker = str(FAKES / "fake_checker.py")
        for tool, relative in (("certifaiger", "certifaiger/bin/certifaiger"), ("aigsim", "aiger/aigsim"),
                               ("aigsplit", "aiger/aigsplit"), ("aigtocnf", "aiger/aigtocnf"),
                               ("kissat", "kissat/build/kissat")):
            path = self.tools / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(f"#!{sys.executable}\nimport runpy, sys\nsys.argv[:1] = [{checker!r}, {tool!r}]\n"
                            f"runpy.run_path({checker!r}, run_name='__main__')\n", encoding="utf-8")
            path.chmod(0o755)
        self.shell_log = self.base / "shell.log"
        self.checker_log = self.base / "checkers.log"
        self.fork_log = self.base / "fork.log"
        self.native_log = self.base / "native.log"
        self.sim_log = self.base / "kirimasim.log"
        self.extra_env = {
            "FORK": str(self.bin / "kirimasim-formal"),
            "NATIVE": str(self.bin / "kirimasim-formal-native"),
            "KIRIMASIM": str(self.bin / "kirimasim"),
            "FAKE_FORK_LOG": str(self.fork_log),
            "FAKE_NATIVE_LOG": str(self.native_log),
            "FAKE_KIRIMASIM_LOG": str(self.sim_log),
            "PROOF_TOOLS": str(self.tools),
            "FAKE_SHELL_LOG": str(self.shell_log),
            "FAKE_CHECKERS_LOG": str(self.checker_log),
        }
        self.tree.edit(PLAN, lambda doc: doc["formal"].update(backends=list(self.backends)))

    def fork_scenario(self, **changes: Any) -> None:
        path = self.base / "fork.json"
        path.write_text(json.dumps(changes), encoding="utf-8")
        self.extra_env["FAKE_FORK"] = str(path)

    def native_scenario(self, **changes: Any) -> None:
        path = self.base / "native.json"
        path.write_text(json.dumps(changes), encoding="utf-8")
        self.extra_env["FAKE_NATIVE"] = str(path)

    def shell_scenario(self, **changes: Any) -> None:
        path = self.base / "shell.json"
        path.write_text(json.dumps(changes), encoding="utf-8")
        self.extra_env["FAKE_SHELL"] = str(path)

    def checker_scenario(self, **changes: Any) -> None:
        path = self.base / "checkers.json"
        path.write_text(json.dumps(changes), encoding="utf-8")
        self.extra_env["FAKE_CHECKERS"] = str(path)

    def sim_scenario(self, **changes: Any) -> None:
        path = self.base / "kirimasim.json"
        path.write_text(json.dumps(changes), encoding="utf-8")
        self.extra_env["FAKE_KIRIMASIM"] = str(path)

    def set_formal(self, **fields: Any) -> None:
        self.tree.edit(PLAN, lambda doc: doc["formal"].update(fields))

    def launches(self, log: Path) -> list[list[str]]:
        if not log.exists():
            return []
        return [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines()]

    def out(self, name: str = "analyze") -> Path:
        return super().out(name)

    def analyze(self, *extra: str, out: str = "analyze", plan: str = PLAN) -> Run:
        return self.run_unr("analyze", plan, "--out", f"out/{out}", *extra)

    def assert_analyzed(self, run: Run, code: int, name: str = "analyze") -> dict[str, Any]:
        """A finished analyze: exit code, manifest hashes of every file, no candidates."""
        self.assertEqual(run.code, code, run.stdout + run.stderr)
        out = self.out(name)
        docs = self.documents(name)
        manifest, report = docs["manifest"], docs["report"]
        self.assertIs(manifest["complete"], True)
        self.assertEqual(manifest["command"], "analyze")
        self.assertEqual(manifest["exit_code"], code)
        files = {p.relative_to(out).as_posix() for p in out.rglob("*") if p.is_file()}
        self.assertEqual({o["path"] for o in manifest["outputs"]}, files - {"manifest.json"})
        for output in manifest["outputs"]:
            self.assertEqual(output["sha256"], sha256_file(out / output["path"]), output["path"])
        self.assertEqual(report["mode"], "analyze")
        self.assertEqual(report["exit_code"], code)
        self.assertEqual(sum(report["verdict_counts"].values()), report["selected"])
        for result in report["results"]:
            for path in result["evidence"]:
                self.assertTrue((out / path).is_dir(), path)
        self.assertEqual(docs["review"], {"schema": "kirimasim-unr.review/1", "candidates": []})
        self.assertNotIn("UNREACHABLE", {r["verdict"] for r in report["results"]})
        return docs

    def verdicts(self, docs: dict[str, Any]) -> dict[str, tuple[str, str]]:
        return {r["id"]: (r["verdict"], r["reason"]) for r in docs["report"]["results"]}
