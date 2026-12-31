# 式の短絡と状態遷移を確かめる小回路

[ring.sv](ring.sv) のレジスター `q` は初期値が0で、`en` が1の立ち上がりに `0 → 1 → 2 → 0` と進みます。`ready` に代入する式は `en && (q == 2'd1)` です。[tb.sv](tb.sv) はクロックを4回立ち上げます。

最初の例で UNR が照合・再生・証明する対象は [plan.json](plan.json) に書いた8個の名前付き `cover property` です。下表の式と FSM の回数は P12 M4・M5 の測定値を照合するための期待値です。これらの専用カウンターは kirimasim 0.7.1 からあり、[実出力と一致](#071-の実出力との照合)しました。続いて[本体の式・FSM カウンターを直接解析](#本体の式fsm-カウンターを直接解析する)します。2026年12月30日に、[両検証器の到達例と元のカウンターの照合](../notes/check-cov-2026-12-30.ja.md#元のカウンターで確認した初回到達)を追加しました。

## 動かし方

リポジトリのルートで、[本体と2つの検証器](../../README.ja.md#u1-の-analyze-を動かす)、[証明書の検査器](../../README.ja.md#u2b-の証明を動かす) を準備します。独自版は多ビットと `case` に対応した版を使います。出力先には新しいディレクトリを使います。

```bash
mkdir -p runs/example-u4
for mode in idle drive unknown; do
  "$KIRIMASIM" --top=tb --state=4 --code-coverage=expression,fsm \
    --coverage="runs/example-u4/$mode.json" --result="runs/example-u4/$mode-result.json" \
    docs/example-u4/ring.sv docs/example-u4/tb.sv "+$mode"
done
python3 -m kirimasim_unr analyze docs/example-u4/plan.json --rerun-baseline --out runs/example-u4/proof
```

`+idle` を基準にすると、`cp_skipped` は既達です。両検証器で `cp_rhs_false` と `cp_arc_01` はサンプル0、`cp_rhs_true` と `cp_arc_12` は1、`cp_arc_20` は2で初めて到達します。`cp_arc_21` と `cp_state_3` は到達不能です。前者では `2'd2` の分岐の中で `q[0]` が1にならず、後者では初期値と各代入先に3がありません。

## 本体の式・FSM カウンターを直接解析する

2026年12月31日の開発版 `unr-targets` 0.3 で、[式の計画](plan-expression.json)と [FSM の計画](plan-fsm.json)を実行できます。先に [生成器のビルド手順](../../tools/targets/README.md)で本体側の `unr-targets` を用意し、実行ファイルの絶対パスを環境変数 `UNR_TARGETS` に指定します。アーカイブ版の生成器にはこの機能がありません。上の名前付き cover の例と同じ環境変数を使います。

先の手順で作った3つの測定結果を使います。

```bash
for kind in expression fsm; do
  "$UNR_TARGETS" "--$kind" ring clk docs/example-u4/ring.sv >"runs/example-u4/targets-$kind.json"
  python3 -m kirimasim_unr analyze "docs/example-u4/plan-$kind.json" \
    --rerun-baseline --out "runs/example-u4/proof-$kind" || test "$?" -eq 4
done
```

両方とも解析対象外の点が残るため、終了値は4です。基準は `+idle` で、`+drive` と `+unknown` を対応表の回数の検査に使います。探索の深さは4です。

| 測定 | 既達 | 両検証器で到達例を再生した点と初回サンプル | 証明書を独立検査したレビュー候補 | 判定対象外 |
|---|---|---|---|---|
| 式 | `false@0`、`skipped@1` | 0 で `true-masked@0`、`false@1`。1 で `true@0`、`true@1` | `false-masked@0`、`false-masked@1` | `unknown@0`、`unknown@1`、`true-masked@1` |
| FSM | `state@0` | 0 で `state@1`、`arc@0-1`。1 で `state@2`、`arc@1-2`。2 で `arc@2-0` | `state@3`、`arc@2-1`、`arc@3-0` | `state@unknown`、`arc@other` |

計画から `proof` を外すと、候補の欄の5点はすべて `INCONCLUSIVE` です。各点の到達時点は監視を加える前の DUT のカウンターで確認します。候補の状態は `PENDING` で、測定値と集計の分母は変わりません。

`report.json` の `analysis.targets.check` には、各実行の測定との比較、種類ごとに異なる回数の組がいくつあったかを示す `distinct_counts`、証明時に元の DUT から再生成した表との比較 `regeneration` が残ります。入力ファイル名だけ変えた同一測定を2回使っても、証明の根拠になりません。

## 式の期待値

各立ち上がりの直前の `en` と `q` を使います。各項で、表の回数の和は4です。省略した区分の回数は0です。

| 入力 | 第0項の `en` | 第1項の `q == 2'd1` |
| --- | --- | --- |
| `+idle`、0 | `false@0` が4回 | `skipped@1` が4回 |
| `+drive`、1 | `true@0` が1回、`true-masked@0` が3回 | `true@1` が1回、`false@1` が3回 |
| `+unknown`、X | `unknown@0` が4回 | `false@1` が4回 |

`en` が X でも第1項は評価され、`q` が0なら式の値を偽に決めます。一方、`cp_rhs_false` の条件 `en && (q != 2'd1)` はこの入力で X です。2値で同じ意味の cover から4値の測定回数を推定すると、この差を落とします。

## 状態と遷移の期待値

時刻0の値を含め、各時刻スロットで更新が終わった値を使います。値が変わらなければ状態と遷移の回数を増やしません。

| 入力 | 変化を含む観測列 | 状態の回数 | 遷移の回数 |
| --- | --- | --- | --- |
| `+idle` と `+unknown` | 0, 0, 0, 0, 0 | `state@0` が1回 | すべて0回 |
| `+drive` | 0, 1, 2, 0, 1 | `state@0`、`state@1` が各2回、`state@2` が1回 | `arc@0-1` が2回、`arc@1-2`、`arc@2-0` が各1回 |

`state@3` と `arc@2-1` はどの入力でも0回です。[試験](../../tests/test_example_u4.py) は波形から期待値を確認します。立ち上がり以外で `q` が変わらないこの回路に限り、初期値と立ち上がり後の値を使います。

```bash
NATIVE_VECTORS="$NATIVE" python3 -m unittest discover -s tests -p test_example_u4.py -v
```

## 0.7.1 の実出力との照合

2026年12月22日に、公式の macOS 配布物の kirimasim 0.7.1（`e7a1e0c8ec14`）で上の2つの表を確かめました。3つの入力すべてで、`tb.dut` の式の項、状態、遷移の回数が表と一致し、表にない区分は0回でした。次の手順で回数を表示できます。

```bash
mkdir -p runs/example-u4-code
for mode in idle drive unknown; do
  "$KIRIMASIM" --top=tb --state=4 --code-coverage=expression,fsm \
    --coverage="runs/example-u4-code/$mode.json" --result="runs/example-u4-code/$mode-result.json" \
    docs/example-u4/ring.sv docs/example-u4/tb.sv "+$mode"
done
python3 - <<'EOF'
import json
for mode in ("idle", "drive", "unknown"):
    points = json.load(open(f"runs/example-u4-code/{mode}.json"))["code"]["points"]
    for kind in ("expression", "fsm"):
        print(mode, kind, {p["arm"]: p["count"] for p in points if p["kind"] == kind and p["instance"] == "tb.dut" and p["count"]})
EOF
```

`idle` の実出力から作った計画（式11点、FSM 11点）は UNR の `scan` で読め、既達3点、未達19点に分類されました。[試験](../../tests/test_example_u4.py) の `test_code_counters` は、同じ照合と `scan` を3つの入力すべてで自動で実行します。式と FSM を計測しない 0.7.1 より前の本体では、理由を付けてスキップします。
