"""The output documents and their publication (spec CLI-01, OUT-01, OUT-02)."""

from __future__ import annotations

import os
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .coverage import (
    HIT,
    MAPPING_ERROR,
    MISS,
    NO_ATTEMPT,
    POINT_KINDS,
    SCAN_CLASSES,
    UNMEASURED_KINDS,
    UNSELECTED_MAY_INCLUDE_TARGET,
    UNSUPPORTED,
    PointResult,
)
from .errors import EXIT_INPUT, EXIT_OK, EXIT_UNDECIDED, InputError
from .jsonutil import dump_document, sha256_hex
from .plan import CODE_KINDS, DIRECTIVE_KINDS, TABLE_KINDS

POINTS_SCHEMA = "kirimasim-unr.points/1"
REPORT_SCHEMA = "kirimasim-unr.report/1"
REVIEW_SCHEMA = "kirimasim-unr.review/1"
MANIFEST_SCHEMA = "kirimasim-unr.manifest/1"

VERDICTS = (
    "REACHABLE",
    "UNREACHABLE",
    "INCONCLUSIVE",
    "INCONSISTENT",
    "UNSUPPORTED",
    "DISAGREEMENT",
    "ERROR",
    "NOT_RUN",
    "MAPPING_ERROR",
)
SCAN_ONLY = "SCAN_ONLY"
SOURCE_CHANGE_NOT_DETECTABLE = "SOURCE_CHANGE_NOT_DETECTABLE"
SOURCE_CHANGE_MESSAGE = (
    "結果ファイルは入力の内容のハッシュを持たないので、シミュレーションの後で RTL が"
    "書き換えられても U0 は検出できません。manifest.json のハッシュは読んだ時点の値です。"
    "この結果を証明の根拠に使わないでください"
)
UNSELECTED_MESSAGE = (
    "U0 は bin の対象をカバレッジの行と照合しないので、計画外の件数（unselected_by_kind の points と"
    " unmeasured）にこれらの対象の行が含まれることがあります。照合の規則は U5 で決めます"
)

OUTPUT_NAMES = ("points.json", "report.json", "review-candidates.json")


def verdict_of(point: PointResult) -> tuple[str, str]:
    """The scan verdict and reason; anomalies keep their own reason."""
    if point.scan in (HIT, MISS):
        return "NOT_RUN", SCAN_ONLY
    if point.scan == NO_ATTEMPT:
        return "NOT_RUN", NO_ATTEMPT
    if point.scan == UNSUPPORTED:
        return UNSUPPORTED, point.reason or UNSUPPORTED
    return MAPPING_ERROR, point.reason or MAPPING_ERROR


def exit_code_of(points: list[PointResult]) -> int:
    """OUT-02 for scan: mapping errors (2) before undecided points (4)."""
    classes = {p.scan for p in points}
    if MAPPING_ERROR in classes:
        return EXIT_INPUT
    if classes & {NO_ATTEMPT, UNSUPPORTED}:
        return EXIT_UNDECIDED
    return EXIT_OK


def unselected_by_kind(unselected: dict[str, Counter]) -> dict[str, dict[str, int]]:
    # Keep the existing report shape for runs made before P12 M4.
    code = [k for k in CODE_KINDS if k in TABLE_KINDS or k in unselected["code"]]
    known = {"directives": DIRECTIVE_KINDS, "points": POINT_KINDS, "unmeasured": UNMEASURED_KINDS,
             "code": code, "code_unmeasured": code}
    return {
        array: {kind: unselected[array].get(kind, 0) for kind in kinds}
        for array, kinds in known.items()
    }


@dataclass(frozen=True)
class Documents:
    points: dict[str, Any]
    report: dict[str, Any]
    review: dict[str, Any]


def build_documents(
    mode: str,
    exit_code: int,
    point_rows: list[dict[str, Any]],
    points: list[PointResult],
    unselected: dict[str, Counter],
    simulation: dict[str, Any],
    outcomes: dict[str, dict[str, Any]] | None = None,
    extra: dict[str, Any] | None = None,
    candidates: list[dict[str, Any]] | None = None,
) -> Documents:
    """The three documents. ``outcomes`` gives analyze's verdict of each point by ID;
    without it every point gets the scan verdict."""
    by_kind = unselected_by_kind(unselected)
    scan_counts = {name: 0 for name in SCAN_CLASSES}
    verdict_counts = {name: 0 for name in VERDICTS}
    results = []
    for point in points:
        verdict, reason = verdict_of(point)
        row: dict[str, Any] = {"backends": {}, "evidence": []}
        if outcomes is not None:
            row = dict(outcomes[point.target.id])
            verdict, reason = row.pop("verdict"), row.pop("reason")
            row.pop("exit_code", None)
        scan_counts[point.scan] += 1
        verdict_counts[verdict] += 1
        results.append({
            "id": point.target.id,
            "scan": point.scan,
            "verdict": verdict,
            "reason": reason,
            "backends": row.pop("backends", {}),
            "evidence": row.pop("evidence", []),
            "warnings": [w["code"] for w in point.warnings],
            **row,
        })
    report = {
        "schema": REPORT_SCHEMA,
        "mode": mode,
        "exit_code": exit_code,
        "selected": len(points),
        "unselected": sum(sum(counts.values()) for counts in by_kind.values()),
        "unselected_by_kind": by_kind,
        "scan_counts": scan_counts,
        "verdict_counts": verdict_counts,
        "results": results,
        "simulation": simulation,
        **(extra or {}),
        "warnings": [{"code": SOURCE_CHANGE_NOT_DETECTABLE, "message": SOURCE_CHANGE_MESSAGE}],
    }
    unmapped = [p.target.id for p in points
                if any(w["code"] == UNSELECTED_MAY_INCLUDE_TARGET for w in p.warnings)]
    if unmapped:
        report["warnings"].append(
            {"code": UNSELECTED_MAY_INCLUDE_TARGET, "message": UNSELECTED_MESSAGE, "ids": unmapped})
    return Documents(
        points={"schema": POINTS_SCHEMA, "points": point_rows},
        report=report,
        review={"schema": REVIEW_SCHEMA, "candidates": list(candidates or [])},
    )


class OutputDirectory:
    """A new directory whose manifest.json is published last.

    Every file is written under a temporary name and renamed when complete,
    so an interrupted run leaves no manifest.json and cannot pass for a
    finished output.
    """

    def __init__(self, text: str):
        self.text = text
        self.path = Path(os.path.abspath(text))
        self.display = f"出力先 {text}"

    def check_absent(self) -> None:
        if os.path.lexists(self.path):
            raise InputError(self.display, None, "既にあります。新しいディレクトリを指定してください")

    def create(self) -> None:
        self.check_absent()
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.path.mkdir()
        except FileExistsError:
            raise InputError(self.display, None, "既にあります。新しいディレクトリを指定してください") from None
        except OSError as error:
            raise InputError(self.display, None, f"作れません（{error.strerror}）") from None

    def write(self, name: str, document: Any) -> str:
        data = dump_document(document)
        write_file(self.path / name, data)
        return sha256_hex(data)


def write_file(path: Path, data: bytes) -> None:
    """Write ``data`` to ``path`` through a temporary file in the same directory."""
    temporary = path.with_name(path.name + ".tmp")
    try:
        with open(temporary, "xb") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    except BaseException:
        try:
            os.unlink(temporary)
        except OSError:
            pass
        raise


def publish(
    out: OutputDirectory,
    documents: Documents,
    manifest: dict[str, Any],
) -> None:
    """Write the documents, then the manifest that lists their hashes and every
    other file already in the output directory (the evidence)."""
    outputs = []
    for path in sorted(p for p in out.path.rglob("*") if p.is_symlink() or not p.is_dir()):
        relative = path.relative_to(out.path).as_posix()
        if path.is_symlink() or not path.is_file():
            raise OSError(f"出力先に通常のファイルでないもの {relative} があります")
        outputs.append({"path": relative, "sha256": sha256_hex(path.read_bytes())})
    for name, document in zip(OUTPUT_NAMES, (documents.points, documents.report, documents.review)):
        outputs.append({"path": name, "sha256": out.write(name, document)})
    manifest = dict(manifest, outputs=outputs)
    out.write("manifest.json", manifest)
