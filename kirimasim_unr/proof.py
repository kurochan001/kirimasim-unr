"""Running the upstream shell for proofs and reading what it wrote (U2b, spec PR-01 route A).

UNR copies the DUT into the run's evidence directory and writes a Tcl
script for the fork's upstream shell (``informal shell``): the DUT alone, its
clock, no reset of the shell's own (the DUT's reset assumption gives the
first cycle), every cover proven with BMC and IC3, and a certificate for
each answer (``--certificate``). The disabled assumptions, if any, are
switched off in the script; that is the run without the environment
assumptions of spec PR-01.

The shell's report (``informal.shell/1``) and its lists of properties are
checked against the plan and the simulation. Each certificate summary must
name a Btor2 model of this run whose only bad property is one cover of the
DUT and whose constraints are exactly the enabled assumptions, and its files
must be the ones the shell derives from that model's name (so a summary
cannot borrow another cover's certificate); then the independent tools of
``certificates`` check the certificate.

Each model also says where the two-valued proof may miss four-valued
behaviour: free inputs that are not ports of the DUT (an X or Z literal, an
undriven signal) and states without an initial value. ``unreachable`` holds
back the review candidates on them (spec PR-02).
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from . import certificates, invariant, procs
from .backends import Problem, remove_unsafe
from .certificates import INVALID, TIMEOUT, VALID, CheckTools, ModelError
from .errors import EXIT_FAILURE, EXIT_UNDECIDED
from .jsonutil import JsonError, dump_document, load_json_strict, sha256_hex
from .report import write_file

SHELL_SCHEMA = "informal.shell/1"
CERTIFICATE_VERSION = 1
# k-induction with k >= 2 writes no certificate, so the proof uses BMC and IC3 only.
ENGINES = ("informal-bmc", "informal-ic3")
# The shell stops itself at proof.timeout_s; UNR stops it from outside at twice that and a little,
# which leaves time for the elaboration and the certificates.
GRACE_S = 5
MARK = "UNR-"
NONE = "NONE"  # A decided property without a certificate.
CERT_JSON = re.compile(r"prop_[0-9]+\.btor2\.cert\.json")
BTOR2 = re.compile(r"prop_[0-9]+\.btor2")
# A register InFormal makes for $past, |=> and ## of a property. The DUT has no such register.
HISTORY = re.compile(r"informal_past_[0-9]+")
PLAIN_NAME = re.compile(r"[A-Za-z0-9_.-]+")


@dataclass
class ShellProperty:
    """One cover as the shell decided it, and the check of its certificate."""

    label: str
    status: str
    engine: str | None = None
    depth: int | None = None
    summary: str | None = None        # certs/<name>.cert.json, relative to the run.
    evidence_kind: str | None = None  # invariant, k-induction or trace.
    check: str | None = None          # VALID, INVALID, TIMEOUT, NONE; None when not checked.
    detail: str = ""
    check_dir: str | None = None      # check/<name>/, relative to the run.
    files: list[str] = field(default_factory=list)  # Certificate and model, relative to the run.
    model: str | None = None          # prop_N.btor2, the name of the model in work/.
    free_inputs: list[str] = field(default_factory=list)     # Model inputs that are not DUT ports.
    uninitialized: list[str] = field(default_factory=list)   # Model states without an initial value.
    # Those of them that InFormal made for a property that is neither this cover nor an assumption.
    unrelated: list[str] = field(default_factory=list)
    widths: dict[str, int] = field(default_factory=dict)      # Width of each model state, by Btor2 name.
    invariant: dict[str, Any] | None = None  # The checked invariant over RTL names, for the review only.
    certificate: invariant.Certificate | None = field(default=None, repr=False)  # Read back, not recorded.

    def open_states(self) -> list[str]:
        """The states without an initial value that may matter to the proof (spec PR-02)."""
        return [name for name in self.uninitialized if name not in self.unrelated]

    def record(self) -> dict[str, Any]:
        out: dict[str, Any] = {"status": self.status}
        for key in ("engine", "depth", "summary", "evidence_kind", "check", "check_dir"):
            value = getattr(self, key)
            if value is not None:
                out[key] = value
        if self.files:
            out["files"] = list(self.files)
        if self.model is not None:
            out["free_inputs"] = list(self.free_inputs)
            out["uninitialized_states"] = list(self.uninitialized)
            out["unrelated_states"] = list(self.unrelated)
        if self.invariant is not None:
            out["invariant"] = self.invariant
        if self.detail:
            out["detail"] = self.detail
        return out


@dataclass
class ProofRun:
    directory: Path
    evidence: str                     # evidence/<key>/, relative to the output.
    disabled: tuple[str, ...]
    checked: bool
    execution: procs.Execution | None = None
    problem: Problem | None = None
    properties: dict[str, ShellProperty] = field(default_factory=dict)
    needs_inventory: bool = False
    inventory: dict[str, Any] | None = None

    def summary(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "evidence": self.evidence,
            "disabled_assumptions": list(self.disabled),
            "certificates_checked": self.checked,
            "exit_code": self.execution.returncode if self.execution else None,
            "timed_out": self.execution.timed_out if self.execution else False,
            "properties": {label: p.record() for label, p in sorted(self.properties.items())},
        }
        if self.inventory is not None:
            out["inventory"] = self.inventory
        if self.problem:
            out["problem"] = {"verdict": self.problem.verdict, "reason": self.problem.reason,
                              "message": self.problem.message}
        return out


def script(top: str, clock: str, disabled: tuple[str, ...], timeout_s: int) -> str:
    # The name of a property in a generate loop has brackets (dut.counts[2].cp). Tcl would run them as a command,
    # so a name goes in braces, and join takes away those that a Tcl list puts around it.
    lines = [
        "analyze -sv12 dut.sv",
        f"elaborate -top {top} -disable_auto_bbox",
        f"clock {clock}",
        "reset -none",
        *(f"assume -disable {{{top}.{label}}}" for label in disabled),
        f"set_engines {' '.join(ENGINES)}",
        "set_prove_cache off",
        f'puts "{MARK}PROPERTIES [join [get_property_list]]"',
        f'puts "{MARK}ASSUMPTIONS [join [get_property_list -include {{type assume}}]]"',
        f'puts "{MARK}ENABLED [join [get_property_list -include {{type assume disabled 0}}]]"',
        # -all also produces certificates for unrelated assertions, which
        # cannot be matched to a cover. Keep the full cover inventory.
        "prove -property [join [get_property_list -include {type cover}]] "
        f"-time_limit {timeout_s}s -total_time_limit {timeout_s}s",
    ]
    return "\n".join(lines) + "\n"


def run(shell: Path, tools: CheckTools | None, top: str, clock: str, ports: tuple[str, ...], dut: bytes,
        assumptions: tuple[str, ...], disabled: tuple[str, ...], covers: set[str], labels: list[str],
        directory: Path, evidence: str, timeout_s: int) -> ProofRun:
    """One shell run in ``directory``; with ``tools`` every certificate is checked too.

    ``ports`` are the DUT's inputs as the plan gives them (``formal.clock`` and
    ``formal.inputs``): any other free input of a model is a value that the
    two-valued model chose for an X.
    """
    directory.mkdir(parents=True)
    (directory / "dut.sv").write_bytes(dut)
    (directory / "prove.tcl").write_text(script(top, clock, disabled, timeout_s), encoding="utf-8")
    result = ProofRun(directory, evidence, disabled, tools is not None)
    argv = ["shell", "prove.tcl", "--workdir", "work", "--report-json", "probe.json", "--certificate", "certs"]
    result.execution = procs.run([str(shell), *argv], directory, 2 * timeout_s + GRACE_S,
                                 directory / "stdout.txt", directory / "stderr.txt", ["informal", *argv])
    unsafe = remove_unsafe(directory)
    if unsafe:
        result.problem = Problem(
            "ERROR", "EVIDENCE_UNSAFE", EXIT_FAILURE,
            f"上流シェルの出力先に通常のファイルでないもの（{', '.join(unsafe)}）がありました。"
            "消して、この実行の結果を使いません")
        return result
    result.problem = _read(result, top, {f"{top}.{p}" for p in ports}, dut, assumptions, disabled, covers, labels)
    if result.problem is None and tools is not None:
        result.problem = _check_all(result, tools, top, timeout_s)
        if result.problem is None and result.needs_inventory:
            _inventory(result, shell, top, ports, assumptions, timeout_s)
    return result


def _inventory(result: ProofRun, shell: Path, top: str, ports: tuple[str, ...],
               assumptions: tuple[str, ...], timeout_s: int) -> None:
    """Restore PR-02 checks for shells which project each certificate onto its cone.

    'lower' retains the DUT and the assumptions, with assertions as bad
    outputs. Its bad outputs are not the cover being checked. Only the
    constraints can add relevant assertion history here. The certificate,
    its bit counts and the independent check still use the original file.
    """
    directory = result.directory
    metadata = directory / "inventory.svmeta.json"
    args = ["lower", "--top", top, "--emit-svmeta", metadata.name, "dut.sv"]
    model = directory / "inventory.btor2"
    execution = procs.run([str(shell), *args], directory, timeout_s, model,
                          directory / "inventory.stderr.txt", ["informal", *args])
    record: dict[str, Any] = {"status": "UNAVAILABLE", "execution": execution.record()}
    result.inventory = record
    if remove_unsafe(directory) or execution.timed_out or execution.returncode != 0:
        record["problem"] = "informal lower で設計全体の入力と状態を確認できません"
        return
    try:
        # lower parses the complete model and hashes it before writing it
        # to stdout. A truncated stream could still contain every port.
        meta = load_json_strict(metadata.read_bytes())
        checksum = sha256_hex(model.read_bytes())
        if (not isinstance(meta, dict) or meta.get("schema") != "svmeta/v1"
                or meta.get("top") != top or meta.get("model_sha256") != checksum):
            record["problem"] = "informal lower の設計名かモデルのハッシュが記録と違います"
            return
        full = certificates.read_btor2(model, assumptions_only=True)
    except (OSError, UnicodeDecodeError, ValueError, ModelError, JsonError) as error:
        record["problem"] = f"設計全体のモデルか記録を読めません（{error}）"
        return
    expected = {f"{top}.{name}" for name in ports}
    names = {name for name, _ in full.inputs}
    if not expected <= names or sorted(full.constraints) != sorted(f"{top}.{a}" for a in assumptions):
        record["problem"] = "informal lower の入力または仮定の一覧が計画と一致しません"
        return
    record.update(status="CHECKED", model=model.name, metadata=metadata.name, sha256=checksum)
    free = names - expected
    opened = set(full.uninitialized)
    related = opened.difference(full.unrelated)
    for prop in result.properties.values():
        if prop.model is None:
            continue
        # Never discard a dependency present in either model.
        used = related.union(prop.open_states())
        prop.free_inputs = sorted(free.union(prop.free_inputs))
        prop.uninitialized = sorted(opened.union(prop.uninitialized))
        prop.unrelated = [n for n in prop.uninitialized if n not in used and HISTORY.fullmatch(n)]
        prop.widths = dict(full.states) | prop.widths


def _problem(reason: str, message: str) -> Problem:
    return Problem("ERROR", reason, EXIT_FAILURE, message)


def _read(result: ProofRun, top: str, ports: set[str], dut: bytes, assumptions: tuple[str, ...],
          disabled: tuple[str, ...], covers: set[str], labels: list[str]) -> Problem | None:
    execution = result.execution
    assert execution is not None
    directory = result.directory
    if execution.timed_out:
        return Problem("INCONCLUSIVE", "PROOF_TIMEOUT", EXIT_UNDECIDED,
                       "上流シェルが proof.timeout_s の2倍と5秒の間に終わらず、外から止めました。結果は使いません")
    if sha256_hex((directory / "dut.sv").read_bytes()) != sha256_hex(dut):
        return _problem("INPUT_CHANGED", "上流シェルが読んだ DUT が、UNR が読んだ DUT と違います")
    if execution.returncode != 0:
        return _problem("PROOF_FAILED", f"上流シェルが終了値 {execution.returncode} で終わりました。"
                        "stderr.txt を見てください")
    lists = _marked_lists(directory / "stdout.txt")
    if isinstance(lists, str):
        return _problem("PROOF_REPORT_INVALID", lists)
    names = {f"{top}.{a}": a for a in assumptions}
    if sorted(lists["ASSUMPTIONS"]) != sorted(names):
        return _problem("ASSUMPTIONS_MISMATCH",
                        f"上流シェルの仮定 {sorted(lists['ASSUMPTIONS'])} が計画の formal.assumptions "
                        f"{sorted(names)} と違います")
    enabled = sorted(f"{top}.{a}" for a in assumptions if a not in disabled)
    if sorted(lists["ENABLED"]) != enabled:
        return _problem("ASSUMPTIONS_MISMATCH",
                        f"上流シェルで有効な仮定 {sorted(lists['ENABLED'])} が {enabled} と違います")
    try:
        report = load_json_strict((directory / "probe.json").read_bytes())
    except FileNotFoundError:
        return _problem("PROOF_REPORT_INVALID", "上流シェルが probe.json を書いていません")
    except (OSError, JsonError) as error:
        return _problem("PROOF_REPORT_INVALID", f"probe.json を読めません（{error}）")
    message = _read_report(result, report, top, set(lists["PROPERTIES"]))
    if message:
        return _problem("PROOF_REPORT_INVALID", message)
    found = set(result.properties)
    if found != covers:
        missing, extra = sorted(covers - found), sorted(found - covers)
        return _problem("PROPERTY_INVENTORY_MISMATCH",
                        f"上流シェルの cover の一覧が合いません（シェルにない: {missing}、カバレッジにない: {extra}）")
    absent = [label for label in labels if label not in found]
    if absent:
        return _problem("PROPERTY_INVENTORY_MISMATCH", f"計画の対象 {', '.join(absent)} が上流シェルの結果にありません")
    return _read_certificates(result, top, enabled, ports)


def _marked_lists(path: Path) -> dict[str, list[str]] | str:
    lists: dict[str, list[str]] = {}
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        if not line.startswith(MARK):
            continue
        key, _, rest = line[len(MARK):].partition(" ")
        if key in lists:
            return f"stdout.txt に {MARK}{key} が2回あります"
        lists[key] = rest.split()
    missing = [k for k in ("PROPERTIES", "ASSUMPTIONS", "ENABLED") if k not in lists]
    if missing:
        return f"stdout.txt に {', '.join(MARK + k for k in missing)} がありません。Tcl が途中で止まりました"
    return lists


def _read_report(result: ProofRun, report: Any, top: str, listed: set[str]) -> str | None:
    if not isinstance(report, dict):
        return "probe.json がオブジェクトではありません"
    if report.get("schema") != SHELL_SCHEMA:
        return f"probe.json の schema が {report.get('schema')!r} です（{SHELL_SCHEMA} だけを受理します）"
    if report.get("top") != top:
        return f"probe.json の top が {report.get('top')!r} で、計画の {top!r} と違います"
    properties = report.get("properties")
    if not isinstance(properties, list):
        return "probe.json の properties が配列ではありません"
    seen: set[str] = set()
    for i, prop in enumerate(properties):
        where = f"probe.json の properties[{i}]"
        if not isinstance(prop, dict):
            return f"{where} がオブジェクトではありません"
        name, kind, status = prop.get("name"), prop.get("kind"), prop.get("status")
        if type(name) is not str or not name.startswith(top + ".") or name in seen:
            return f"{where} の name {name!r} が {top}. で始まる一意の名前ではありません"
        seen.add(name)
        if name not in listed:
            return f"{where} の {name} が {MARK}PROPERTIES にありません"
        if type(status) is not str:
            return f"{where}（{name}）の status がありません"
        if kind != "cover":
            continue
        label = name[len(top) + 1:]
        depth = prop.get("depth")
        if depth is not None and (type(depth) is not int or depth < 0):
            return f"{where}（{name}）の depth {depth!r} が0以上の整数ではありません"
        engine = prop.get("engine")
        result.properties[label] = ShellProperty(label, status, engine if type(engine) is str else None, depth)
    return None


def _inside(directory: Path, text: Any) -> Path | None:
    if type(text) is not str or not PLAIN_NAME.fullmatch(text):
        return None
    path = directory / text
    return path if path.is_file() else None


def _read_certificates(result: ProofRun, top: str, enabled: list[str], ports: set[str]) -> Problem | None:
    directory = result.directory
    certs, work = directory / "certs", directory / "work"
    for path in sorted(certs.iterdir()) if certs.is_dir() else []:
        if not path.name.endswith(".cert.json"):
            continue
        where = f"certs/{path.name}"
        if not CERT_JSON.fullmatch(path.name):
            return _problem("PROOF_REPORT_INVALID", f"{where} の名前が想定と違います")
        try:
            summary = load_json_strict(path.read_bytes())
        except (OSError, JsonError) as error:
            return _problem("PROOF_REPORT_INVALID", f"{where} を読めません（{error}）")
        if not isinstance(summary, dict) or summary.get("informal_certificate") != CERTIFICATE_VERSION:
            return _problem("PROOF_REPORT_INVALID", f"{where} は informal_certificate {CERTIFICATE_VERSION} の要約ではありません")
        model_text = summary.get("model")
        model_name = Path(model_text).name if type(model_text) is str else ""
        btor2 = work / model_name
        if (not BTOR2.fullmatch(model_name) or not btor2.is_file()
                or os.path.realpath(model_text) != os.path.realpath(btor2)):
            return _problem("PROOF_REPORT_INVALID", f"{where} の model {model_text!r} がこの実行の work/ のモデルではありません")
        if path.name != model_name + ".cert.json":
            return _problem("PROOF_REPORT_INVALID", f"{where} の名前が model {model_name} と対応しません")
        try:
            model = certificates.read_btor2(btor2)
        except (OSError, UnicodeDecodeError, ValueError, ModelError) as error:
            return _problem("PROOF_REPORT_INVALID", f"work/{model_name} を読めません（{error}）")
        if len(model.bad) != 1 or not model.bad[0].startswith(top + "."):
            return _problem("CERTIFICATE_MODEL_MISMATCH",
                            f"work/{model_name} の bad が {list(model.bad)} で、cover 1つではありません")
        label = model.bad[0][len(top) + 1:]
        prop = result.properties.get(label)
        if prop is None:
            return _problem("CERTIFICATE_MODEL_MISMATCH", f"work/{model_name} の bad {model.bad[0]} は DUT の cover ではありません")
        if prop.summary is not None:
            return _problem("PROOF_REPORT_INVALID", f"cover {label} の証明書が2つあります（{prop.summary}、{where}）")
        if sorted(model.constraints) != enabled:
            return _problem("ASSUMPTIONS_MISMATCH",
                            f"work/{model_name} の制約 {sorted(model.constraints)} が有効な仮定 {enabled} と違います")
        verdict = summary.get("verdict")
        expected = {"unreachable": "safe", "covered": "unsafe"}.get(prop.status)
        if expected is None or verdict != expected:
            return _problem("PROOF_REPORT_INVALID",
                            f"{where} の verdict {verdict!r} が cover {label} の状態 {prop.status} と合いません")
        prop.summary = where
        prop.model = model_name
        prop.free_inputs = sorted(name for name, _ in model.inputs if name not in ports)
        # A backward-cone projection drops every unused input. In a
        # single-clock design the full model normally retains the clock
        # as an unused input. If we cannot tell, check the full inventory.
        if prop.status == "unreachable" and model.needs_inventory(ports):
            result.needs_inventory = True
        prop.uninitialized = sorted(model.uninitialized)
        # Only InFormal's own registers: a register of the DUT holds the point back even outside the cone.
        prop.unrelated = sorted(name for name in model.unrelated if HISTORY.fullmatch(name))
        prop.widths = dict(model.states)
        prop.engine = prop.engine or (summary.get("engine") if type(summary.get("engine")) is str else None)
        prop.evidence_kind = summary.get("evidence") if type(summary.get("evidence")) is str else None
        if summary.get("file") is None:
            prop.check = NONE
            prop.detail = str(summary.get("note") or "証明書がありません")
            continue
        # The shell names every file after the model; anything else could be another cover's certificate.
        names = {"bit_level_model": model_name + ".model.aig",
                 "file": model_name + {"safe": ".cert.aig", "unsafe": ".trace"}[verdict]}
        wrong = [f"{key} {summary.get(key)!r}（{name} のはず）" for key, name in names.items()
                 if summary.get(key) != name]
        if wrong:
            return _problem("CERTIFICATE_MODEL_MISMATCH",
                            f"{where} の {', '.join(wrong)} がモデル {model_name} のファイルではありません")
        aig = _inside(certs, summary.get("bit_level_model"))
        cert = _inside(certs, summary.get("file"))
        if aig is None or cert is None:
            return _problem("PROOF_REPORT_INVALID", f"{where} の file か bit_level_model が certs/ のファイルではありません")
        checker = {"safe": "certifaiger", "unsafe": "aigsim"}[verdict]
        if summary.get("checker") != checker:
            return _problem("PROOF_REPORT_INVALID", f"{where} の checker {summary.get('checker')!r} が {checker} ではありません")
        try:
            header = certificates.read_aiger_header(aig)
        except (OSError, ModelError) as error:
            return _problem("PROOF_REPORT_INVALID", f"certs/{aig.name} を読めません（{error}）")
        link = certificates.check_model_link(model, header)
        if link:
            return _problem("CERTIFICATE_MODEL_MISMATCH",
                            f"certs/{aig.name} と work/{model_name} の数が合いません（{link}）")
        prop.files = [f"certs/{cert.name}", f"certs/{aig.name}", f"work/{model_name}"]
    for label, prop in result.properties.items():
        if prop.status in ("covered", "unreachable") and prop.summary is None:
            prop.check = NONE
            prop.detail = "上流シェルが証明書の要約を書きませんでした"
    return None


def _check_all(result: ProofRun, tools: CheckTools, top: str, timeout_s: int) -> Problem | None:
    directory = result.directory
    invalid: list[str] = []
    for label, prop in sorted(result.properties.items()):
        if prop.check is not None or not prop.files:
            continue
        cert, aig = directory / prop.files[0], directory / prop.files[1]
        assert prop.model is not None
        stem = prop.model.split(".", 1)[0]  # One model per summary, so one directory per cover.
        work = directory / "check" / stem
        prop.check_dir = f"check/{stem}/"
        if prop.status == "unreachable":
            outcome = certificates.check_invariant(tools, aig, cert, work, timeout_s)
        else:
            outcome = certificates.check_trace(tools, aig, cert, work, timeout_s)
        prop.check, prop.detail = outcome.state, outcome.detail
        _write_steps(work, outcome)
        if outcome.state == VALID and prop.status == "unreachable":
            # Only a display: a certificate this cannot read was still checked above.
            try:
                model = certificates.read_btor2(directory / "work" / prop.model)
            except (OSError, certificates.ModelError):
                model = None
            loaded = invariant.load(model, aig, cert, top) if model is not None else None
            if loaded is not None:
                prop.certificate = loaded
                prop.invariant = invariant.describe(loaded)
        if outcome.state == INVALID:
            invalid.append(label)
    if invalid:
        return _problem("CERTIFICATE_INVALID",
                        f"独立の検査器が上流シェルの証明書を認めませんでした（{', '.join(invalid)}）。"
                        "この実行の結論はどれも使いません")
    return None


def _write_steps(work: Path, outcome: certificates.CheckResult) -> None:
    write_file(work / "check.json", dump_document({"state": outcome.state, "detail": outcome.detail,
                                                   "steps": outcome.steps}))


__all__ = ["ENGINES", "NONE", "ProofRun", "ShellProperty", "TIMEOUT", "VALID", "run", "script"]
