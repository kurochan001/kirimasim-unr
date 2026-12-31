"""Read-only comparison with one kirimasim-regress code exclusion (G2, C05).

A regression point ID names a location, not a proof. Bind the human's row
to a reviewed manifest by digest and require a matching current analysis
and an unhit point in the regression. This module never applies exclusions.
"""

from dataclasses import dataclass
from pathlib import Path
import re
from typing import Any

from .errors import InputError
from .jsonutil import U64, digest, load_json, sha256_hex

HASH = re.compile(r"[0-9a-f]{64}")
FIELDS = ("build", "kind", "point", "reason", "evidence", "approved_by")
SCHEMAS = {"report.json": "kirimasim-unr.report/1", "points.json": "kirimasim-unr.points/1",
           "review-candidates.json": "kirimasim-unr.review/1"}


def code_reference(row: dict[str, Any]) -> dict[str, Any] | None:
    """M3c uses the logical filename, not the file number or the UNR point key."""
    filename = row.get("source_name")
    if "ordinal" not in row or not filename:
        return None
    kind, arm = row["kind"], row["arm"]
    _, line, column = row["source"]["coverage"]
    point = digest([kind, row["name"], filename, line, column, row["ordinal"], arm])
    counted = True
    if kind == "expression":
        kind = "expr"
        counted = arm.partition("@")[0] in ("true", "false")
    elif kind == "fsm":
        kind = "fsm_arc" if arm.startswith("arc@") else "fsm_state"
        counted = not arm.endswith(("@other", "@unknown"))
    return {"kind": kind, "point": point, "counted": counted}


class Stale(Exception):
    """The reviewed exclusion must not be used for this measurement."""


def _require(ok: bool, message: str) -> None:
    if not ok:
        raise Stale(message)


def _one(items: list, what: str) -> dict:
    _require(len(items) == 1, f"{what} を1件に特定できません（{len(items)} 件）")
    return items[0]


def _file(root: Path, relative: str) -> Path:
    """Evidence must stay in its own bundle, including intermediate directories."""
    _require(isinstance(relative, str) and bool(relative) and not Path(relative).is_absolute()
             and all(part not in ("", ".", "..") for part in relative.split("/")), "証拠の相対パスが不正です")
    current = root
    for part in relative.split("/"):
        current = current / part
        _require(not current.is_symlink(), f"証拠がシンボリックリンクです（{relative}）")
    _require(current.is_file(), f"証拠がありません（{relative}）")
    return current


@dataclass
class Analysis:
    candidate: dict
    point: dict
    simulation: dict
    tool: dict


def _analysis(root: Path, point_id: str, expected: str | None = None) -> Analysis:
    data = _file(root, "manifest.json").read_bytes()
    if expected is not None:
        _require(sha256_hex(data) == expected, "レビュー時の manifest.json のハッシュと違います")
    manifest = load_json(data, "manifest.json")
    _require(manifest["schema"] == "kirimasim-unr.manifest/1" and manifest["complete"] is True
             and manifest["command"] == "analyze" and type(manifest["exit_code"]) is int
             and manifest["exit_code"] in (0, 4), "完了した解析の記録が必要です")
    hashes = {}
    docs = {}
    for output in manifest["outputs"]:
        name = output["path"]
        _require(name not in hashes, f"出力 {name} が重複しています")
        content = _file(root, name).read_bytes()
        hashes[name] = sha256_hex(content)
        _require(output["sha256"] == hashes[name], f"出力 {name} のハッシュが違います")
        if name in SCHEMAS:
            doc = load_json(content, name)
            _require(doc["schema"] == SCHEMAS[name], f"{name} の版が違います")
            docs[name] = doc
    _require(docs.keys() == SCHEMAS.keys(), "解析結果が揃っていません")
    candidate = _one([c for c in docs["review-candidates.json"]["candidates"]
                      if c.get("regress", {}).get("point") == point_id], "この測定点のレビュー候補")
    ref = candidate["regress"]
    _require(ref["counted"] is True, "回帰の分母に入らない区分です")
    _require(candidate["review"] == "PENDING" and candidate["verdict"] == "UNREACHABLE"
             and candidate["structure"]["anchored"] is True, "構造を照合した到達不能の候補ではありません")
    _require(bool(candidate["evidence"]), "候補の証拠が空です")
    for item in candidate["evidence"]:
        _require(item["path"] in hashes and hashes[item["path"]] == item["sha256"], "候補の証拠が記録と違います")
    point = _one([p for p in docs["points.json"]["points"] if p["id"] == candidate["id"]], "測定点")
    report = docs["report.json"]
    result = _one([r for r in report["results"] if r["id"] == candidate["id"]], "判定")
    _require(result["verdict"] == "UNREACHABLE" and result["candidate"] is True
             and result["proof"]["check"] == "VALID" and point["scan"] == "MISS"
             and point["counters"]["count"] == 0 and code_reference(point) == ref, "測定点、証明、候補が一致しません")
    for key in ("point_key", "model_key", "run_key"):
        _require(HASH.fullmatch(candidate[key]) is not None and point[key] == candidate[key], f"{key} が一致しません")
    return Analysis(candidate, point, report["simulation"], manifest["tool"])


def _observations(document: dict, row: dict, slot: int) -> None:
    """A zero in the aggregate must also be zero in each credited case."""
    indices, paths = [], set()
    for number, observation in enumerate(document["observations"], start=1):
        if observation["configuration"] != row["build"]:
            continue
        indices.append(number)
        _require(type(observation["diagnostic"]) is bool, "診断実行かどうか不明です")
        if observation["diagnostic"]:
            continue
        _require(observation["incomplete"] is False, "回帰の測定に欠落があります")
        for case in observation["cases"]:
            eligible = observation["result"] == case["result"] == "pass" and case["kind"] == "functional"
            _require(case["eligible"] is eligible, "集計対象の実行が一致しません")
            if not eligible:
                continue
            _require(observation["simulator"] == "kirimasim" and observation["version"] == row["version"]
                     and case["configuration"] == row["build"] and case["fingerprint"] == row["fingerprint"]
                     and type(case["point_set"]) is int and case["point_set"] == row["point_set"],
                     "本実行と集計の測定条件が違います")
            path = case["path"]
            _require(isinstance(path, str) and path and path not in paths and HASH.fullmatch(case["sha256"]) is not None,
                     "本実行のカバレッジが重複しているか記録がありません")
            paths.add(path)
            counts = case["counts"]
            _require(isinstance(counts, list) and len(counts) == len(row["counts"])
                     and type(counts[slot]) is int and counts[slot] == 0, "本実行で未達と確認できません")
    _require(bool(paths) and row["evidence"] == indices and all(type(n) is int for n in row["evidence"]),
             "集計した本実行の記録を確認できません")


def _measurement(document: dict, build: str, analysis: Analysis) -> None:
    _require(document["schema"] == "kirimasim-regress.code-coverage/2", "回帰のコードカバレッジの版が違います")
    _require(document["kind"] == "code" and document["partial"] is False and document["interrupted"] is False
             and document["unselected_builds"] == [], "未完了または一部の回帰結果です")
    row = _one([m for m in document["measurements"] if m["build"] == build], "ビルドの測定")
    sim = analysis.simulation
    tool = sim["tool"]
    _require(row["simulator"] == "kirimasim" and row["error"] is None, "本体の正常な測定がありません")
    _require(row["fingerprint"] == sim["design"], "回帰の設計識別値が違います")
    _require(row["version"] == f"kirimasim {tool['version']} (commit {tool['commit']})", "本体の版が違います")
    index = row["point_set"]
    _require(type(index) is int and 0 <= index < len(document["point_sets"]), "回帰の測定点一覧がありません")
    catalog, counts = document["point_sets"][index], row["counts"]
    _require(isinstance(catalog, list) and isinstance(counts, list) and len(catalog) == len(counts)
             and all(type(n) is int and 0 <= n <= U64 for n in counts), "測定点と回数が対応していません")
    ref, point = analysis.candidate["regress"], analysis.point
    rows = [(i, r) for i, r in enumerate(catalog) if r["id"] == ref["point"]]
    _require(len(rows) == 1, "回帰の点の識別子がないか重複しています")
    slot, found = rows[0]
    _, line, column = point["source"]["coverage"]
    _require(found["counted"] is True and found["kind"] == ref["kind"] and found["hierarchy"] == point["name"]
             and found["source"] == point["source_name"] and type(found["line"]) is int and type(found["column"]) is int
             and (found["line"], found["column"]) == (line, column)
             and found["label"] == (point["arm"] or "statement"), "回帰の点の種類、位置、向きが違います")
    _require(counts[slot] == 0, f"回帰で {counts[slot]} 回測定されています")
    _observations(document, row, slot)


def audit(current: Path, regression: Path, exclusion: Path, build: str) -> dict[str, Any]:
    """Check one existing six-column exclusion row. No human identity is authenticated here."""
    try:
        entry = load_json(exclusion.read_bytes(), "除外の行")
        _require(isinstance(entry, dict) and set(entry) == set(FIELDS)
                 and all(isinstance(entry[k], str) and entry[k].strip() for k in FIELDS),
                 "人が記入したビルド・種類・点・理由・根拠・承認者の6欄が必要です")
        _require(entry["build"] == build and re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_.-]{0,99}", build) is not None
                 and HASH.fullmatch(entry["point"]) is not None,
                 "除外のビルドか点の識別子が違います")
        name, _, binding = entry["evidence"].rpartition("#sha256=")
        expected, _, key = binding.partition("&point_key=")
        _require(HASH.fullmatch(expected) is not None and HASH.fullmatch(key) is not None
                 and Path(name).name == "manifest.json",
                 "根拠には manifest.json の相対パスと #sha256=、&point_key= の値が必要です")
        path = _file(exclusion.parent, name)
        previous = _analysis(path.parent, entry["point"], expected)
        _require(previous.candidate["point_key"] == key, "承認記録の根拠は別の測定点のものです")
        latest = _analysis(current, entry["point"])
        _require(previous.tool == latest.tool and previous.simulation == latest.simulation, "ツールか測定の条件が変わりました")
        _require(previous.candidate["regress"] == latest.candidate["regress"]
                 and entry["kind"] == latest.candidate["regress"]["kind"], "測定点の種類が違います")
        for key in ("point_key", "model_key", "run_key"):
            _require(previous.candidate[key] == latest.candidate[key], f"再解析で {key} が変わりました")
        _measurement(load_json(regression.read_bytes(), "回帰の測定"), build, latest)
    except (Stale, InputError, OSError, KeyError, TypeError, ValueError, AttributeError, IndexError) as error:
        return {"status": "RECHECK", "message": f"除外を再確認してください（{error}）"}
    return {"status": "MATCHED", "build": build, "point": entry["point"], "kind": entry["kind"],
            "id": latest.candidate["id"], "manifest_sha256": expected}
