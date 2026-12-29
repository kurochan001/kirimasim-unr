# 最小例で未達と到達不能を区別する

この例は既存の kirimasim と検証器を直接実行します。手順4で、同じ出力を UNR の `scan` と `analyze` に渡します。[plan.json](plan.json) は2つの検証器を使う両方式の計画です（U1b）。[plan-informal.json](plan-informal.json) は検証器をフォークだけにした計画です（U1a）。

## 回路と期待値

[fsm.sv](fsm.sv) の状態は `{hi,lo}` です。宣言初期値は `00` です。`en=0` なら保持し、`en=1` なら `00 → 01 → 10 → 00` と遷移します。[tb.sv](tb.sv) は4回クロックを立ち上げます。`+idle` は入力停止、`+drive` は毎回有効です。

![例題の FSM の状態遷移。初期状態は 00 で、en=1 のとき 00 から 01、01 から 10、10 から 00 へ進み、en=0 のときは同じ状態にとどまります。状態 11 は en=1 で 00 に移りますが、ほかの状態から 11 に入る矢印はありません。cp_10（状態 10）は en=1 を2回続けるとサンプル2で成り立ち、cp_11（状態 11）は初期状態から決して成り立ちません。](../diagrams/fsm-example.ja.svg)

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

2026年12月13日に [仕様書の固定版](../spec.ja.md) で確認した結果です。上流の IC3 が `cp_11` に `unreachable` を返しました。これは独自の不変条件と整合します。上流の生 JSON を直接、除外許可として扱うことはできません。UNR は U2b で、上流シェルの証明書を独立の検査器で確かめてから判定します（手順5）。証明器の採用条件とレビューは仕様書を参照してください。

### 4. UNR で解析する

手順1の `runs/example` を使います。出力先は毎回新しい名前にします。

```bash
python3 -m kirimasim_unr scan docs/example/plan.json --out runs/scan-01
python3 -m kirimasim_unr analyze docs/example/plan.json --out runs/analyze-01 --rerun-baseline
python3 -m kirimasim_unr analyze docs/example/plan-informal.json --out runs/analyze-02
```

`scan` は2点とも `MISS`、終了値0です。`analyze` は `KIRIMASIM`、`FORK`、`NATIVE`（`plan-informal.json` では `NATIVE` は不要）を使います。深さ3では、どちらの計画でも `state_10` がサンプル2で `REACHABLE`、`state_11` が `INCONCLUSIVE`、終了値4です。`state_11` の理由は、両方式では独自版が深さ3まで探し終えたことを示す `NOT_REACHED_WITHIN_DEPTH`、フォークだけでは `NO_WITNESS_WITHIN_BUDGET` です。到達例の検査と再生の記録は `runs/analyze-01/evidence/` にあります。深さを2にすると2点とも `INCONCLUSIVE` です。

### 5. 到達不能を証明する（U2b）

[plan-proof.json](plan-proof.json) は、`plan.json` に `formal.assumption_roles`（仮定がないので `{}`）と `proof` の節を足した計画です。`PROOF_TOOLS` に証明書の検査器を置いたディレクトリを指定します（[README](../../README.ja.md#u2b-の証明を動かす)）。

```bash
python3 -m kirimasim_unr analyze docs/example/plan-proof.json --out runs/proof-01 --rerun-baseline
```

2026年12月14日、フォーク 2e6dd928、kirimasim 0.6.1（7576f3bf）、固定版の検査器（AIGER 039ec1a、Certifaiger b540f0c、Kissat 8af8e56）で、`state_10` が `REACHABLE`、`state_11` が `UNREACHABLE`（`CERTIFICATE_CHECKED`）、終了値0、レビュー候補1件でした。上流シェルの IC3 が `cp_11` の不変条件の証明書を出し、Certifaiger の9つの条件を Kissat がすべて充足不能と答えました。不変条件は `!(hi && lo)` そのものです（[U2a の調査記録](../notes/u2a-investigation-2026-12-14.ja.md#3-不変条件を-rtl-の名前に戻す)）。証拠は `runs/proof-01/evidence/<proof_key>/` にあります。

宣言初期値を外した DUT（`logic hi;`）では、2値のモデルが `11` から始まれるので、シェルは `cp_11` を到達と答え、`state_11` は `UNREACHABLE` になりません（受け入れ試験 P03）。

### 6. 行と分岐を分類する（U3 の入口）

`--code-coverage` のある kirimasim（P12 M2 までの 7576f3bf や、トグルも入った main の 93613a0b）では、手順1に `--code-coverage=line,branch` を足すと、カバレッジに行と分岐の点（`code` の欄）が加わります。

```bash
for mode in idle drive; do
  "$KIRIMASIM" --state=4 --top=tb --code-coverage=line,branch \
    --coverage=runs/example/$mode-code.json --result=runs/example/$mode-code-result.json \
    docs/example/fsm.sv docs/example/tb.sv +$mode
done
python3 -m kirimasim_unr scan docs/example/plan-code.json --out runs/scan-code-01
```

[plan-code.json](plan-code.json) は、cover の2点に、`if (en)`（6行5列）の `true` 側（番号0）と `false` 側（番号1）、その中の2つの代入（7行と8行）を加えた計画です。`idle` では `false` 側だけが `HIT` で、`true` 側と2行は `MISS` です。`drive` では逆になります。`--code-coverage` を付けると `design` は `5fc592976079b1779d5e1dada68e11ff4da2ca1b3178452d22b6f03a8d05b73d` に変わります（計測情報を含むため）。宣言の初期化（2行と3行）は数えない点で、`unmeasured` に理由 `initializer` で並びます。`analyze` では、未達の行と分岐は探索の目標がまだないので `UNSUPPORTED`（`NO_FORMAL_TARGET`）です。

## 確認記録

2026年12月30日に macOS で kirimasim 0.7.5（`b6266ce0efea`）を使い、手順1と手順6の実出力を確認しました。待機時と駆動時の cover の判定は従来どおりです。行・分岐の測定では、`fsm.sv` の12・13行目の cover に付いていた回数0の余分な `line` がなくなりました。固定入力は旧版の記録として残し、試験では次の `design` と測定点を照合します。

| 測定 | kirimasim 0.7.5 の `design` |
|---|---|
| 手順1 | `2a58e4e488c38b35458dc2b7cd7595633b05b6016549c33c0808dc97f89dcb90` |
| 行・分岐 | `46edc0be80bce23e17bb5d611096eaeae2e31b0ad83992458c53a2f20d206e65` |

2026年12月13日の[計画レビュー](../notes/plan-review-2026-12-13.ja.md)で、手順1と、手順2の独自版の部分を別の環境で再現しました。フォークの追加 CLI と上流シェル（手順2のフォーク側と手順3）は再現していません。下の値は UNR の固定入力を作るときの照合に使えます。生の出力はコミットしていません。

| 項目 | 内容 |
|---|---|
| 環境 | Ubuntu 24.04.5 LTS、x86-64、2コア、GCC 13.3.0、CMake 3.28.3、Ninja 1.11.1、Python 3.13.18 |
| kirimasim | 2772e55f をソースからビルド。Debug 構成、最適化なし、`KIRIMASIM_WITH_Z3=OFF`、`KIRIMASIM_WITH_DPI=OFF`。版の表示は `kirimasim 0.6.1 (commit 2772e55f5980)` |
| 独自版 | 550c7ce。slang 1340a98f、z3-solver 5.3.3.0。CTest の `native-smoke` に合格 |

| 確認したこと | 結果 |
|---|---|
| 手順1 `idle` | 2点とも `attempts=4`、`successes=0`、`vacuous=0`。`exit_code=0`、`end.reason=finish`、終了時刻 40 ns |
| 手順1 `drive` | `cp_10` は `successes=1`、`cp_11` は0。他は `idle` と同じ |
| `source` | `tb.dut.cp_10` は `[0,12,3]`、`tb.dut.cp_11` は `[0,13,3]` |
| `design` | 2つの実行とも `2ccfb185e4faa153e1f02e0459244db8c4994e512126fb9152716fd6eed558b4`。ソースの指定順を逆にしても同じ値 |
| `args`、`files.coverage` | コマンドラインに与えたとおりの相対パス。実行ディレクトリの記録はない |
| 手順2 独自版、深さ2 | 2点とも `NOT_REACHED`、全体 `INCONCLUSIVE`、終了値4 |
| 手順2 独自版、深さ3・20 | `cp_10` は `COVERED`、`sample=2`。`trace` は `en`・`hi`・`lo` の3信号で、入力と状態の区別はない。`cp_11` は `NOT_REACHED`、終了値4 |

2026年12月13日には、UNR の試験 `tests/test_example_kirimasim.py` で手順1を別の環境（macOS、Apple Silicon、AppleClang 21）で再実行しました。kirimasim 0.6.1 の 1210d784（2772e55f の49コミット前）と 7576f3bf（16コミット後）のどちらでも、上の手順1の値と `design` が一致し、実出力で S01・S02 に合格しました。2つの版とも、結果ファイルとカバレッジは UNR の固定入力と `tool.commit`・`timing` 以外が同じでした。7576f3bf 以降は、`--code-coverage` を指定したときだけカバレッジに `code` の欄が加わります。U0 はこのオプションを含む結果を受理しません。

仕様 0.2 の根拠にした追加の実測です。UNR の実装ではなく、確認用の手作業のスクリプトで行いました。

| 操作 | 結果 | 仕様での扱い |
|---|---|---|
| 独自版の到達例（`en` は 1、1、0）を元の DUT で再生。立ち上がり3回と2回 | 3回では `attempts=3`、`successes=1`。2回では `attempts=2`、`successes=0`。全サンプルで `en`・`hi`・`lo` が到達例と一致し、警告0 | BMC-02 の再生と到達時点の確認 |
| 2つの宣言初期値を外した DUT を独自版の深さ3で探索し、再生 | 2点とも時点0で `COVERED`、全体 `COVERED`、終了値0。再生では時点0の `hi`・`lo` が `x` で成功0 | `WITNESS_NEEDS_INITIAL_STATE` |
| テストベンチの `clk` の宣言に初期値 `1'b0` を追加 | DUT は同じでも cover の `source` が `[1,12,3]`、`[1,13,3]` に変化。`design` も変化 | IN-04 のファイル番号の扱い |
| 2つの宣言初期値を外した DUT と元のテストベンチ | cover のファイル番号が1 | 同上 |
| DUT に `assume property (@(posedge clk) !en)` を足し、`en=1` で立ち上がり3回 | `--fail-on-error` なしでは `exit_code=0`、`end.reason=finish` のまま `assertion_failures=3`。付けると終了値1 | IN-02 の `reports` の検査 |
| 再生用のテストベンチで `en` を未接続にする | 警告 `-Wunconnected-input-port` が出て `diagnostics.warnings=1` | BMC-02 の入力の書き漏れの検出 |

2026年12月14日に、U1a の `analyze` で手順2のフォーク側と同じ探索を、macOS（Apple Silicon）で実行しました。フォークは固定版 2e6dd928 を `cargo build --locked --release -p informal-cli` でビルドし（CaDiCaL c6073042）、再生には kirimasim 0.6.1 の 7576f3bf を使いました。

| 確認したこと | 結果 |
|---|---|
| フォーク、深さ2 | 2点とも `INCONCLUSIVE`、全体 `INCONCLUSIVE`、終了値4。UNR は2点とも `INCONCLUSIVE`（`NO_WITNESS_WITHIN_BUDGET`）、終了値4 |
| フォーク、深さ3・20 | `cp_10` はサンプル2で `COVERED`、到達例は `work/fsm.cp_10.vcd`（3サイクル、`en` は 1、1、1）。`cp_11` は `INCONCLUSIVE`、終了値4 |
| UNR の再生 | 立ち上がり2回で `attempts=2`、`successes=0`。3回で `attempts=3`、`successes=1`。全サンプルで `en`・`hi`・`lo` が到達例と一致し、警告0。`state_10` は `REACHABLE` |
| 到達例の VCD の形 | 先頭に `informal trace of fsm.cp_10: 3 cycles` の注記。トップのスコープに `clk` が wire と reg で2つあり、到達フラグはスコープ `informal` の `fsm.cp_10`。サンプル t は時刻 10t |
| 基準再実行 | 手順1の `+idle` を同じ引数で再実行し、`design` とカバレッジが一致 |

同じ日に、U1b の `analyze` で両方式の計画（[plan.json](plan.json)）を実行しました。独自版は macOS の手順でビルドしたもの（ソースは 78069b3）です。

| 確認したこと | 結果 |
|---|---|
| 両方式、深さ3 | `state_10` は両方の到達例（フォークの VCD と独自版の `trace`）を再生し、どちらもサンプル2で `REACHABLE`。`state_11` はフォークが `INCONCLUSIVE`、独自版が `NOT_REACHED` で、UNR は `INCONCLUSIVE`（`NOT_REACHED_WITHIN_DEPTH`）。終了値4 |
| 両方式、深さ2 | 独自版が2点とも `NOT_REACHED` で、UNR は2点とも `INCONCLUSIVE`（`NOT_REACHED_WITHIN_DEPTH`）、終了値4 |
| 独自版の到達例 | `en` は 1、1、0。最後のサンプルの `en` は到達に関係しないが、そのまま再生に使い、状態の照合も通る |
| 食い違いと時間切れ | 例題では2つの検証器は食い違わず、時間切れも起きない。`DISAGREEMENT` と片方の時間切れは偽の検証器の試験（B05、B07）で確かめた |
