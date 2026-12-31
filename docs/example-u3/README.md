# U3 の基準回路：cover のない FSM の行と分岐

2026年12月17日 · [受け入れ試験の「U3 の基準回路」](../acceptance.ja.md#コードカバレッジの解析試験) · [仕様の第7節](../spec.ja.md#u3a目標と測定点の対応) · [開発の手順](../development-priorities.ja.md#コードカバレッジの解析手順)

[例題 L0](../example/README.md) と同じ初期状態 `00`、遷移、入力 `en` を持ち、手書きの `cover property` を持たない DUT です。L0 の2つの cover の代わりに、`always_ff` の中の2つの `if` が状態 `10` と `11` を見ます。行と分岐の点から到達の目標を作り（U3a）、探して再生し（U3b）、到達不能を証明する（U3c）ための基準にします。L0 とその固定入力は変えていません。

| ファイル | 内容 |
|---|---|
| [fsm_seen.sv](fsm_seen.sv) | DUT `fsm_seen`。12行目 `if (hi && !lo) seen10 <= 1'b1;`、13行目 `if (hi && lo) seen11 <= 1'b1;`。`seen10`・`seen11` は状態遷移に影響しない |
| [tb.sv](tb.sv) | L0 と同じテストベンチ。4回の立ち上がりで、`+drive` なら `en=1`、そうでなければ `en=0` |
| [plan.json](plan.json) | `idle` 用の計画。対象は2つの `if` の真側（`branch`）と代入文（`line`）の4点。`code_targets` で対応表を指す（U3b） |
| [plan-proof.json](plan-proof.json) | U3c の計画。`plan.json` に `proof` と、対応表の回数を比べる2つ目の実行（`drive`、`code_target_runs`）を足した |
| [targets.json](targets.json) | 自動生成の結果と照合する手書きの対応表（`kirimasim-unr.targets/1`）。クロックの立ち上がりで実行する文と分岐の13点。`if` の中の代入文は、囲む向きを `parent` に書く |

## 再現手順

kirimasim は P12 M1 以降（`--code-coverage` があるもの）を使います。リポジトリのルートで実行します。

```bash
mkdir -p runs/example-u3
for mode in idle drive; do
  "$KIRIMASIM" --state=4 --top=tb --code-coverage=line,branch \
    --coverage=runs/example-u3/$mode.json --result=runs/example-u3/$mode-result.json \
    docs/example-u3/fsm_seen.sv docs/example-u3/tb.sv +$mode
done
python3 -m kirimasim_unr scan docs/example-u3/plan.json --out runs/example-u3/scan-idle
```

## 期待値と確認記録

期待値は kirimasim ではなく、回路を手で写したモデルから決めます（[tests/test_u3a.py](../../tests/test_u3a.py) の `model` と `reachable`）。状態 `00` から、どの入力列でもたどれる状態は `{00, 01, 10}` で、`11` には届きません。`en=1` を4回続けると、立ち上がり直前の状態は `00, 01, 10, 00` です。

| 点 | `idle` | `drive` | 到達できるか |
|---|---:|---:|---|
| `seen10_branch`（12行目の `if` の真側） | 0 | 1 | できる（`drive` の3回目の立ち上がり） |
| `seen10_line`（`seen10 <= 1'b1`） | 0 | 1 | できる |
| `seen11_branch`（13行目の `if` の真側） | 0 | 0 | できない（状態 `11` に届かない） |
| `seen11_line`（`seen11 <= 1'b1`） | 0 | 0 | できない |

2026年12月14日に、kirimasim main（b88a32a6 の作業用ビルド）で実行し、対応表の13点の回数がすべてモデルと一致しました。`scan` は `idle` で4点とも `MISS`、`drive` で `seen10` の2点が `HIT`、`seen11` の2点が `MISS` です。出力は `timing` を0にして [tests/fixtures/u3a](../../tests/fixtures/u3a) に置きました。kirimasim は `if` に else がなくても偽側（暗黙の else、番号1）を数えます。

## プロパティと子モジュールがある例

[別の DUT](fsm_hierarchy.sv) では、既定値のパラメーターで有効にした回路が `wire` の宣言時に `advance` を駆動し、子の `decode` が状態 `10` を判定します。入力が有効なときの状態遷移は元の例と同じです。アサーション、環境の仮定 `am`、必須の cover `cp` も含みます。

[本体の生成器の開発版 0.4](../../tools/targets/README.md#本体の開発版-04) を `UNR_TARGETS` に指定します。`KIRIMASIM`、`FORK`、`NATIVE`、`PROOF_TOOLS` を設定し、UNR のルートで実行します。[計画](plan-extended.json) の出力先は元の例と分けています。

```bash
d=docs/example-u3
out=runs/example-u3/extended
mkdir -p "$out"
"$UNR_TARGETS" --with-properties --skip-conditional --top-only \
  fsm_seen clk "$d/fsm_hierarchy.sv" > "$out/targets.json"
for mode in idle drive; do
  "$KIRIMASIM" --state=4 --top=tb --code-coverage=line,branch \
    --coverage="$out/$mode.json" --result="$out/$mode-result.json" \
    "$d/fsm_hierarchy.sv" "$d/tb.sv" "+$mode"
done
python3 -m kirimasim_unr analyze "$d/plan-extended.json" --rerun-baseline --out "$out/analysis"
```

7点のうち次の3点を判定対象外として残すため、最後のコマンドの終了値は **4** です。仮定の下でも `cp` に到達することを確認します。

| 対象 | 結果 |
|---|---|
| `seen10_branch`、`seen10_line` | 両検証器のサンプル2の到達例を元の回路で再生 |
| `seen11_branch`、`seen11_line` | 証明書を独立に検査し、レビュー候補に記録 |
| `mux_true`、`mux_false` | `CONDITIONAL_NOT_SUPPORTED`。12行16列の `?` は X・Z のときに両側を数えうるため |
| `child_branch` | `NO_FORMAL_TARGET`。子の分岐は測定しますが、この表には子の目標がないため |

## 対応表

対応表は、測定の点ごとに、その点を実行する条件を、クロックの立ち上がりでサンプルした値の式で書きます。点は DUT の中の位置（`instance` は DUT 直下なら空、`line`、`column`）、`ordinal`、`arm` で表し、表は `top`、`clock`、DUT のソースの SHA-256（`source_sha256`）で DUT に結び付けます。生成器の名前と版も持ちます。分岐文には、各向き（暗黙の else を含む）の目標と、文そのものの `line` の目標（文を実行する条件）を置きます。分岐の向きの中にある文は、その向きの目標を `parent` に書きます（U3c で、文から `always_ff` の直下の文までをたどるため）。

```json
{"id": "if_10_true", "kind": "branch", "instance": "", "line": 12, "column": 5, "ordinal": 0, "arm": "true", "condition": "hi && !lo"},
{"id": "seen10_set", "kind": "line", "instance": "", "line": 12, "column": 20, "ordinal": 0, "arm": "", "condition": "hi && !lo", "parent": "if_10_true"}
```

UNR は SystemVerilog の式を評価しません。対応表も信頼せず、次のことを確かめます（`kirimasim_unr/targets.py`）。

1. 対応表がこの DUT のもので、すべての目標が測定にある点を指し、`arm` が測定と同じこと。分岐文の向きがすべてそろい、文の `line` の目標もあること。
2. DUT の写しの `endmodule` の直前（同じ行）に、目標ごとの `cover property` と、文の構造の `cover property`（`unr_x_<文の目標>`）を加え、同じ試験をもう一度動かすこと。構造の監視は、分岐文では「文を実行するときに、ちょうど1つの向きが成り立つ」が、`parent` のある文では「文の条件と親の向きの条件が等しい」が崩れたら成り立ちます。目標の cover の成功数が点の `count` と等しく、`unr_x_` は一度も成り立たず、DUT の元の点の回数が変わらないこと。計画に `code_target_runs` があれば、その実行でも同じことを確かめます。

試験用に、間違った対応表を3つ用意しました（[tests/fixtures/u3a](../../tests/fixtures/u3a)）。

| 負例 | 変えたところ | 見つけ方 |
|---|---|---|
| `targets-swapped.json` | 12行目の `if` の真側と偽側の条件を入れ替えた | 位置と `arm` は正しいので対応の検査は通る。回数で見つかる（`idle` で真側の監視が4回、本体の `count` は0）。代入文と親の向きの一致の監視 `unr_x_seen10_set` も毎回成り立つ。分岐の目標と、その文の下の目標を使わない |
| `targets-shifted.json` | 同じ `if` の真側と偽側の `ordinal` を入れ替えた | 測定の `arm` と違うので `ARM_MISMATCH`。その文の目標をすべて使わない |
| `targets-narrow.json` | 真側の条件に `&& en` を足して狭くした | どの試験でも状態 `10` は `en=1` のときにしか来ないので、回数の検査も `unr_x_` も通る。状態 `10` で `en=0` になる入力列は、検証器の探索でしか見つからない（U3b で `unr_x_if_10` の到達として見つける） |

3つ目が、生成器の誤りをシミュレーションだけでは見つけられない例です。狭い目標を到達不能と証明すると、通るはずの点を到達不能と誤るので、U3b・U3c では `unr_x_` の cover も検証器で探し、証明にかけます。

## 探索と再生（U3b）

検証器もある場合は、[L0 の再現手順](../example/README.md)の `FORK`、`NATIVE`、`KIRIMASIM` を設定して続けます。

```bash
python3 -m kirimasim_unr analyze docs/example-u3/plan.json --out runs/example-u3/analyze-d3
```

`analyze` は対応表を検査（上の1と2）した後、監視を加えた DUT の写し（`evidence/targets/dut.sv`）を検証器に探させ、目標の cover `unr_t_<目標>` の到達例を、監視のない元の DUT に `--code-coverage` を付けて再生します。到達例のサンプルを `s` として、その点の `count` が立ち上がり `s` 回までで0、`s+1` 回までで1なら `REACHABLE` です（[仕様の第7節](../spec.ja.md#u3b元の測定点での再生)）。

2026年12月14日に、フォーク（2e6dd928）、独自版（78069b3 のソース）、kirimasim main（b88a32a6 の作業用ビルド）で確かめました（受け入れ試験 C09）。

| 計画 | `seen10_branch`・`seen10_line` | `seen11_branch`・`seen11_line` | 終了値 |
|---|---|---|---:|
| 深さ2 | `INCONCLUSIVE`（独自版は `NOT_REACHED_WITHIN_DEPTH`） | `INCONCLUSIVE` | 4 |
| 深さ3 | `REACHABLE`。両方の検証器でサンプル2。再生の `count` は2回で0、3回で1 | `INCONCLUSIVE`（独自版は深さまで探して未達） | 4 |
| 深さ3、`targets-narrow.json` | `MAPPING_ERROR`（`DECISION_VIOLATED`。両方の検証器が `unr_x_if_10` と `unr_x_seen10_set` にサンプル2で到達） | `INCONCLUSIVE` | 2 |

狭い目標は、試験の実行（U3a）では見つからず、検証器の探索で見つかりました。代入文 `seen10_line` の到達例は再生できますが、狭くした向きの下にあるので、その文の目標と同じく使いません。どの計画でもレビュー候補は0件です。`seen11` の2点の到達不能は、次の U3c で証明にかけます。

## 証明とレビュー候補（U3c）

検査器（[tools/build-proof-tools.sh](../../tools/build-proof-tools.sh)）も用意して、`PROOF_TOOLS` を設定します。

```bash
python3 -m kirimasim_unr analyze docs/example-u3/plan-proof.json --rerun-baseline --out runs/example-u3/analyze-proof
```

上流シェルは、検証器が探したのと同じ監視付きの写しのすべての cover を証明にかけます。点の目標が到達不能と確かめられても、それだけでは点の到達不能になりません。対応表の目標が RTL の点を正しく表したことは、次の「錨」で確かめます（[仕様の第7節](../spec.ja.md#u3c証明の対象とレビュー候補)）。

- 対応表の回数を2つ以上の実行で比べた（`plan-proof.json` は `idle` と `drive`）。下の入れ替えのように、`idle` だけでは見分けられない誤りがあるため。
- 行か分岐の目標の到達例を元の DUT で再生して、点の回数が合わなかったことがない。
- 対応表の行と分岐のすべての目標が、どれかの実行でその点に到達したか、その点の到達例を再生できたか、到達不能と証明された（形式検証では到達するのに何も確かめていない目標は、別の点の条件を持っているかもしれないため。独立レビューの指摘）。
- 点の文から `parent` をたどって、`always_ff` の直下の文（条件 `1'b1`）まで、途中の構造の監視 `unr_x_` がすべて、検査器が認めた証明書で到達不能。`seen11_line` なら `unr_x_seen11_set`（代入文と `if` の真側の一致）と `unr_x_if_11`（`if` の網羅と排他）。

2026年12月14日に、フォーク（2e6dd928）と同梱の上流シェル、独自版（78069b3 のソース）、検査器の固定版、kirimasim main（b88a32a6 の作業用ビルド）で確かめました（受け入れ試験 C11、C12）。

| 計画 | `seen10_branch`・`seen10_line` | `seen11_branch`・`seen11_line` | 終了値 | 候補 |
|---|---|---|---:|---:|
| `plan-proof.json` | `REACHABLE`（サンプル2） | `UNREACHABLE`（`CERTIFICATE_CHECKED`）。不変条件は `!(lo & hi)` で、基準再実行と再生のすべての波形で破れない | 0 | 2 |
| 同上、`code_target_runs` なし | `REACHABLE` | `INCONCLUSIVE`（`MAPPING_NOT_PROVEN`、回数を1つの実行でしか比べていない） | 4 | 0 |
| 同上、基準再実行なし | `REACHABLE` | `UNREACHABLE` | 0 | 0（`BASELINE_NOT_RERUN`） |
| `targets-proof-swapped.json` | `MAPPING_ERROR`（`TARGET_COUNT_MISMATCH`、`drive` の回数） | `MAPPING_ERROR`（同じ） | 2 | 0 |
| 同上、`code_target_runs` なし | `INCONCLUSIVE`（`MAPPING_NOT_PROVEN`） | `ERROR`（`REACH_TIME_MISMATCH`。入れ替えた目標の到達例を再生しても点が数えられない） | 3 | 0 |

`targets-proof-swapped.json`（[tests/fixtures/u3c](../../tests/fixtures/u3c)）は、12行目と13行目の `if` の向きと代入文の条件を、文ごと入れ替えた対応表です。構造は保たれているので構造の監視は成り立たず、`idle` では真側がどちらも0回なので回数も合います。`idle` だけで証明に進むと、到達できる `seen10` の2点の目標（実は `hi && lo`）が到達不能と証明されます。2つ目の実行の回数か、入れ替えた目標の到達例の再生で見つかり、どちらもなければ錨がそろわないので、`UNREACHABLE` にはしません。

候補の `exclude_draft` には元の測定点（`tb.dut`、位置、`ordinal`、`arm`）、`target` には目標、`table` には対応表のハッシュ・生成器・回数を比べた実行、`structure` には錨の記録が入ります。`checked_scope` には、向きの条件そのもの（RTL の `if` の条件の書き換え）は生成器を信頼し、試験の実行の回数でだけ確かめたことを書きます。

## トグル（U4a）

`targets-toggle.json` は、4つのレジスタ（`hi`、`lo`、`seen10`、`seen11`）の `rise@0` と `fall@0` の目標です。目標の条件は、立ち上がりでサンプルした値で「その立ち上がりがビットをその向きに変える」ときに成り立ちます（次の値と今の値の比較）。

| 目標 | 条件 | 意味 |
|---|---|---|
| `hi_rise` | `!hi && en && lo` | `en` のとき `hi <= !hi && lo` が0から1にする |
| `hi_fall` | `hi && en` | `hi` が1なら次の値は0 |
| `lo_rise`、`lo_fall` | `!lo && en && !hi`、`lo && en` | 同様 |
| `seen10_rise` | `!seen10 && hi && !lo` | 状態 `10` で初めて1になる |
| `seen10_fall`、`seen11_fall` | `seen10 && !((hi && !lo) \|\| seen10)` など | 1から0にはならない（充足不能） |
| `seen11_rise` | `!seen11 && hi && lo` | 状態 `11` に届かないので到達不能 |

`plan-toggle.json` は `idle` の実行で `seen10`・`seen11` の4つのトグルと入力 `en` の `rise@0` を選び、`drive` を2つ目の実行にします。トグルを測るには `--code-coverage=toggle` で実行します（測定定義 `code-2`）。

```bash
for mode in idle drive; do
  "$KIRIMASIM" --state=4 --top=tb --code-coverage=toggle \
    --coverage=runs/example-u3/$mode-toggle.json --result=runs/example-u3/$mode-toggle-result.json \
    docs/example-u3/fsm_seen.sv docs/example-u3/tb.sv +$mode
done
python3 -m kirimasim_unr analyze docs/example-u3/plan-toggle.json --rerun-baseline --out runs/example-u3/analyze-toggle
```

対応表の検査は行・分岐と同じく、監視を加えた写しで両方の実行の回数を比べます。加えて、目標ごとのトグルの監視 `unr_x_<目標>` が、1つ前の立ち上がりの目標と、その間のビットの実際の変化を比べます（影のレジスタ `unr_v_`、`unr_p_`、`unr_s_`）。検証器が探す写しには影のレジスタを入れず（到達例を元の DUT の状態で再生するため）、トグルの監視は試験を流した写しで上流シェルの別の実行にかけます（[仕様の第7節](../spec.ja.md#u4au4c測定種別ごとの拡張)）。

2026年12月14日に、U3c と同じ版で確かめました（受け入れ試験 C02、C07、C13）。

| 点 | 判定 | 根拠 |
|---|---|---|
| `seen10_rise` | `REACHABLE` | 両方の検証器がサンプル2で到達し、再生で `rise@0` の回数が立ち上がり2回で0、3回で1 |
| `seen10_fall`、`seen11_rise`、`seen11_fall` | `UNREACHABLE`、候補3件 | 目標の証明書と、トグルの監視（8つすべて）の証明書を検査。探索だけなら `INCONCLUSIVE` |
| `en_rise` | `UNSUPPORTED`（`NO_FORMAL_TARGET`） | 入力には目標がない。目標を書いても、立ち上がりの間に変わる信号なので `TOGGLE_NOT_EDGE_SAMPLED` |

C02 の回路（[tests/fixtures/u4a/c02](../../tests/fixtures/u4a/c02)）では、本体は同じ時刻で戻るパルス（ブロッキング代入の1と0）を数えず、2ビットの `q` が同じ立ち上がりで逆向きに変わる回数と、初期値のない `r` の X からの変化（数えない）を測ります。対応表の回数はどちらの実行でも本体と一致し、パルスと `assign` のネットは `UNSUPPORTED`、X から1になる到達例は `WITNESS_NEEDS_INITIAL_STATE` です。

## 対応範囲と今後の課題

- [生成器の試作](../../tools/targets/README.md)では `targets.json` と同じ13点を作れます。2026年12月23日に、生成器は kirimasim の付属ツールにすると決めました。以後の拡張は本体で行います。
- DUT の下の階層の点。対応表は DUT 直下の点だけを受け付けます。`case` の項目と `default`、同じ行の複数の文、入れ子の `if`（C01）は、[C01 の回路](../../tests/fixtures/u3a/c01)で確かめました。`?:` の向きは `UNSUPPORTED` です。監視はモジュールの末尾に書くので、generate の構文、関数、名前を宣言するブロックの中の文と信号も `UNSUPPORTED` です（同じ名前の別の信号を読むおそれがあるため。U4a の独立レビュー）。
- 入力、`assign` のネット、時刻スロットの途中で変わる信号のトグル。クロックの立ち上がりの観測では本体の測定を再現できないので `UNSUPPORTED` です。
- 乱数刺激を含む複数の実行での回数の比較（C07）。いまは `idle` と `drive` の2つの実行で確かめています。2つの実行がどの誤りを見分けられるかは、試験の作り方に依存します。
- 向きの条件を RTL の `if` の条件と照らす検査。いまは生成器を信頼し、回数と到達例の再生でだけ確かめています。
