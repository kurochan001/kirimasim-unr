# 最小例で未達と到達不能を区別する

この例は既存の kirimasim と検証器を直接実行します。UNR 製品の動作試験は実装後に行います。[plan.json](plan.json) はそのための入力案です。

## 回路と期待値

[fsm.sv](fsm.sv) の状態は `{hi,lo}` です。宣言初期値は `00` です。`en=0` なら保持し、`en=1` なら `00 → 01 → 10 → 00` と遷移します。[tb.sv](tb.sv) は4回クロックを立ち上げます。`+idle` は入力停止、`+drive` は毎回有効です。

| 点 | 停止時の成功数 | 有効時の成功数 | 有界検査の期待値 |
|---|---:|---:|---|
| `tb.dut.cp_10` | 0 | 1 | 深さ2では未達、深さ3でサンプル2に到達 |
| `tb.dut.cp_11` | 0 | 0 | 深さ2・3・20のいずれでも到達例なし |

**独立した検算**　初期状態は `11` ではありません。入力を止めれば状態は変化しません。入力を有効にすると、次の上位ビットは `!hi && lo`、下位ビットは `!hi && !lo` なので両方が1になることはありません。従ってこの初期条件では `11` は不変条件により排除されます。宣言初期値を削除して初期値を任意にすると、時点0で `11` が許されます。

## 再現手順

Bash でリポジトリのルートから実行します。ビルド済みの各実行ファイルを環境変数で指定します。例のディレクトリ配置が異なる場合は手元の絶対パスに読み替えてください。`INFORMAL_SHELL` はフォークでビルドした元の `informal` です。`FORK` は別の追加コマンドです。

```bash
export KIRIMASIM="$PWD/../kirimasim/build/src/driver/kirimasim"
export FORK="$PWD/../kirimasim-formal/target/release/kirimasim-formal"
export NATIVE="$PWD/../kirimasim-formal-native/build/kirimasim-formal-native"
export INFORMAL_SHELL="$PWD/../kirimasim-formal/target/release/informal"
```

### 1. 実シミュレーション

結果の混在を避けるため出力先 `runs/example` が存在すると停止します。再実行時は過去の出力を別名で保存してください。

```bash
set -eu
out=runs/example
mkdir -p runs
mkdir "$out"
for mode in idle drive; do
  "$KIRIMASIM" --state=4 --top=tb --coverage="$out/$mode.json" \
    --result="$out/$mode-result.json" docs/example/fsm.sv docs/example/tb.sv "+$mode"
done
```

`idle.json` と `drive.json` で同じ `design` を確認し、`directives` の `attempts` と `successes` を比較します。入力の `+drive` はテスト刺激です。フォーマル側の `en` は自由入力にします。停止時の刺激を仮定にすると `10` まで到達不能になり、テスト不足を見落とします。

### 2. 両方の BMC で探索

```bash
set -eu
out=runs/example
for depth in 2 3 20; do
  for engine in informal native; do
    exe="$FORK"
    if [ "$engine" = native ]; then exe="$NATIVE"; fi
    rc=0
    "$exe" fsm "$depth" docs/example/fsm.sv "$out/$engine-$depth" || rc=$?
    test "$rc" -eq 4
  done
done
```

ここでは `cp_11` が必須 cover なので、全ての実行で全体は `INCONCLUSIVE`、終了値4です。個別の `cp_10` は深さ3・20で到達します。証拠はフォーク側の `work/fsm.cp_10.vcd` と独自版の `report.json` の `trace` に残ります。`cp_11` は独自版が `NOT_REACHED`、フォーク側が `INCONCLUSIVE` です。

### 3. 参考実験と結果照合

[probe.tcl](probe.tcl) は単体の上流シェルを使い、深さを指定せずに探索します。BMC 入力との違いはこの実験の範囲だけです。上流ログの `the design has no assertions` はこの設計に assert がなく cover だけがある旨です。必ず出力に期待する2個の cover が存在することを確認します。

```bash
set -eu
out=runs/example
"$INFORMAL_SHELL" shell docs/example/probe.tcl \
  --workdir "$out/probe" --report-json "$out/probe.json"
python3 - <<'PY'
import json
from pathlib import Path

def read(name):
    return json.loads((Path("runs/example") / name).read_text())

plan = json.loads(Path("docs/example/plan.json").read_text())
assert read("idle.json")["design"] == read("drive.json")["design"]
for mode in ("idle", "drive"):
    cov, res = read(mode+".json"), read(mode+"-result.json")
    assert res["exit_code"] == 0 and res["stage"] == "simulation"
    assert (cov["schema"], cov["definitions"]) == ("kirimasim.coverage/1", "functional-1")
    assert len(cov["directives"]) == 2
    rows = {p["name"]: p for p in cov["directives"]}
    for target in plan["targets"]:
        row = rows[target["name"]]
        assert row["kind"] == target["kind"] and row["source"] == target["source"]
        hit = int(mode == "drive" and target["id"] == "state_10")
        assert (row["attempts"], row["successes"], row["vacuous"]) == (4, hit, 0)
for depth in (2, 3, 20):
    for eng in ("informal", "native"):
        rep = read(f"{eng}-{depth}/report.json")
        assert rep["status"] == "INCONCLUSIVE" and rep["assumptions"] == []
        assert len(rep["properties"]) == 2 and rep["depth"] == depth
        props = {p["id"]: p for p in rep["properties"]}
        missing = "NOT_REACHED" if eng == "native" else "INCONCLUSIVE"
        assert props["cp_11"]["status"] == missing
        if depth == 2:
            assert props["cp_10"]["status"] == missing
        else:
            assert props["cp_10"]["status"] == "COVERED" and props["cp_10"]["sample"] == 2
raw = read("probe.json")
assert raw["schema"] == "informal.shell/1" and len(raw["properties"]) == 2
assert {p["name"]: p["status"] for p in raw["properties"]} == {
    "fsm.cp_10": "covered", "fsm.cp_11": "unreachable"}
print("OK: 2 simulations, 6 bounded runs, 1 upstream probe")
PY
```

2026年12月13日に [仕様書の固定版](../spec.ja.md) で確認した結果です。上流の IC3 が `cp_11` に `unreachable` を返しました。これは独自の不変条件と整合します。上流の生 JSON を直接、除外許可として扱うことはできません。証明器の採用条件とレビューは仕様書を参照してください。
