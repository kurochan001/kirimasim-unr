# U3 の基準回路：cover のない FSM の行と分岐

2026年12月14日 · [受け入れ試験の「U3 の基準回路」](../acceptance.ja.md#コードカバレッジの解析試験) · [仕様の第7節](../spec.ja.md#u3a目標と測定点の対応) · [開発の手順](../development-priorities.ja.md#コードカバレッジの解析手順)

[例題 L0](../example/README.md) と同じ初期状態 `00`、遷移、入力 `en` を持ち、手書きの `cover property` を持たない DUT です。L0 の2つの cover の代わりに、`always_ff` の中の2つの `if` が状態 `10` と `11` を見ます。行と分岐の点から到達の目標を作り（U3a）、探して再生し（U3b）、到達不能を証明する（U3c）ための基準にします。L0 とその固定入力は変えていません。

| ファイル | 内容 |
|---|---|
| [fsm_seen.sv](fsm_seen.sv) | DUT `fsm_seen`。12行目 `if (hi && !lo) seen10 <= 1'b1;`、13行目 `if (hi && lo) seen11 <= 1'b1;`。`seen10`・`seen11` は状態遷移に影響しない |
| [tb.sv](tb.sv) | L0 と同じテストベンチ。4回の立ち上がりで、`+drive` なら `en=1`、そうでなければ `en=0` |
| [plan.json](plan.json) | `idle` 用の計画。対象は2つの `if` の真側（`branch`）と代入文（`line`）の4点。`code_targets` で対応表を指す（U3b） |
| [targets.json](targets.json) | 生成器の出力の代わりに手で書いた対応表（`kirimasim-unr.targets/1`）。DUT のすべての文と分岐の13点 |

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

## 対応表

対応表は、測定の点ごとに、その点を実行する条件を、クロックの立ち上がりでサンプルした値の式で書きます。点は DUT の中の位置（`instance` は DUT 直下なら空、`line`、`column`）、`ordinal`、`arm` で表し、表は `top`、`clock`、DUT のソースの SHA-256（`source_sha256`）で DUT に結び付けます。生成器の名前と版も持ちます。分岐文には、各向き（暗黙の else を含む）の目標と、文そのものの `line` の目標（文を実行する条件）を置きます。

```json
{"id": "if_10_true", "kind": "branch", "instance": "", "line": 12, "column": 5, "ordinal": 0, "arm": "true", "condition": "hi && !lo"}
```

UNR は SystemVerilog の式を評価しません。対応表も信頼せず、次のことを確かめます（`kirimasim_unr/targets.py`）。

1. 対応表がこの DUT のもので、すべての目標が測定にある点を指し、`arm` が測定と同じこと。分岐文の向きがすべてそろい、文の `line` の目標もあること。
2. DUT の写しの `endmodule` の直前（同じ行）に、目標ごとの `cover property` と、分岐文ごとに「文を実行するときに、ちょうど1つの向きが成り立つ」が崩れたら成り立つ `cover property`（`unr_x_<文の目標>`）を加え、同じ試験をもう一度動かすこと。目標の cover の成功数が点の `count` と等しく、`unr_x_` は一度も成り立たず、DUT の元の点の回数が変わらないこと。

試験用に、間違った対応表を3つ用意しました（[tests/fixtures/u3a](../../tests/fixtures/u3a)）。

| 負例 | 変えたところ | 見つけ方 |
|---|---|---|
| `targets-swapped.json` | 12行目の `if` の真側と偽側の条件を入れ替えた | 位置と `arm` は正しいので対応の検査は通る。回数で見つかる（`idle` で真側の監視が4回、本体の `count` は0）。分岐の目標をすべて使わない |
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
| 深さ3、`targets-narrow.json` | `seen10_branch` は `MAPPING_ERROR`（`DECISION_VIOLATED`。両方の検証器が `unr_x_if_10` にサンプル2で到達）、`seen10_line` は `REACHABLE` | `INCONCLUSIVE` | 2 |

狭い目標は、試験の実行（U3a）では見つからず、検証器の探索で見つかりました。到達例を再生できた `seen10_branch` も、その文の目標を使わないので `MAPPING_ERROR` です。どの計画でもレビュー候補は0件です。`seen11` の2点の到達不能は、U3c で証明にかけます。

## まだないもの

- 生成器。置き場所（独自版の N3 か本体の付属ツール）は保守者の判断を待っています（D6）。それまで `targets.json` は手で書いた例です。
- 行と分岐の点の証明（U3c）。`proof` の節があっても、コードの点は探索の答えのままです。
- DUT の下の階層の点、`case`、同じ行の複数の文、入れ子（C01）。対応表は DUT 直下の点だけを受け付けます。
- 乱数刺激を含む複数の実行での回数の比較（C07）。いまは `idle` と `drive` の2つの実行で確かめています。
