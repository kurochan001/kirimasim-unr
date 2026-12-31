# 機能カバレッジとレビュー記録の照合

U5 の例は2つあります。前半はテストベンチで測った bin と cross の分類（C14）、後半は DUT の分岐で見つけた到達不能の候補を回帰の測定に照らす手順（C05）です。どちらもリポジトリのルートで実行します。出力ディレクトリには新しい名前を使ってください。

## bin の必要回数と cross の同時性を確かめる

[テストベンチ](tb.sv) は4回の立ち上がりの直前に `seen.sample(en, q, !q)` を呼びます。`gated` は `en` が真のときだけ `q` を数え、必要回数は各2回です。`inverse` は常に `!q` を数えます。`pairs` の必要回数は各1回です。ソース名と bin 名を出力する本体（ここでは 0.7.5）を `KIRIMASIM` に指定します。

```bash
mkdir -p runs/example-u5
"$KIRIMASIM" --top=tb --state=4 --coverage=runs/example-u5/once.json \
  --result=runs/example-u5/once-result.json docs/example-u5/pulse.sv docs/example-u5/tb.sv +once
python3 -m kirimasim_unr scan docs/example-u5/plan.json --out runs/example-u5/scan
```

[計画](plan.json) の最初の対象は次のとおりです。

```json
{
  "id": "gated_low", "kind": "coverpoint-bin",
  "name": "tb.observations", "source": [0, 7, 5],
  "bin": {
    "instance": [0, 7, 0, 0, 0], "point": 0, "index": 0,
    "label": "gated", "name": "low", "at_least": 2
  }
}
```

`name` は `instances[].type`、`bin.instance` はその `id`、`bin.index` は `points[].bin` です。番号は0から始まります。`simulation.source_names` はカバレッジの `sources` の順に指定します。ソースのコンパイル順と異なる場合があります。生成命令の位置や実行順が変わるとインスタンス ID も変わり得るため、別の設計に流用する前に実測の行を照合します。

| 入力 | gated の low / high | inverse の low / high | pairs の low,high / high,low | 既達 | 未達 |
|---|---|---|---|---:|---:|
| `+disabled` | 0 / 0 | 0 / 4 | 0 / 0 | 1 | 7 |
| `+once` | 1 / 1 | 1 / 3 | 1 / 1 | 4 | 4 |
| `+twice` | 2 / 2 | 2 / 2 | 2 / 2 | 6 | 2 |

`+once` で `gated_low` は1回ヒットしても `MISS` です。`pairs` は同一サンプルで成立した組のカウンターを直接読みます。どの入力でも `<low,low>` と `<high,high>` は0回です。[試験](../../tests/test_u5.py) は表の3種類の入力に加え、0、1、X、Z の長さ0〜4の入力列をすべて試します。341通りで8個のカウンターと独立に計算した値を照合します。

`+stim` は左から順に与える4ビット、`+edges` は使う先頭のビット数（0〜4）です。次の例で `gated_low` は3サンプル目に初めて2回に達します。`gated_high` はまだ1回で、`+edges=4` で初めて2回になります。

```bash
"$KIRIMASIM" --top=tb --state=4 --coverage=runs/example-u5/prefix.json \
  --result=runs/example-u5/prefix-result.json docs/example-u5/pulse.sv docs/example-u5/tb.sv +stim=1111 +edges=3
```

入力列を長さ4まで調べても到達しなかった点には、それ以降の到達の有無は分かりません。

この計画で `analyze` を実行すると未達の bin は `NO_FORMAL_TARGET` になります。テストベンチのサンプル条件や必要回数の達成を証明する処理は未実装です。default bin はどの割合にも入れず、別インスタンスのヒットも加算しません。

## 同じ行の分岐を区別してレビューする

[branch.sv](branch.sv) には5個の `if` があります。`+drive` の分岐は10方向のうち8方向が既達です。8行目の5列目と31列目の真側だけが未達で、本体はどちらにも常に偽の条件であると警告します。[両検証器と証明書の検査器](../../README.ja.md#u2b-の証明を動かす)と [生成器](../../tools/targets/README.md)を準備し、`KIRIMASIM`、`FORK`、`NATIVE`、`PROOF_TOOLS`、`UNR_TARGETS` を指定します。

```bash
mkdir -p runs/example-u5
for mode in idle drive; do
  "$KIRIMASIM" --top=tb --state=4 --code-coverage=line,branch \
    --coverage="runs/example-u5/$mode.json" --result="runs/example-u5/$mode-result.json" \
    docs/example-u5/branch.sv docs/example-u5/tb_branch.sv "+$mode"
done
"$UNR_TARGETS" branch_demo clk docs/example-u5/branch.sv >runs/example-u5/targets.json
for name in reviewed current; do
  python3 -m kirimasim_unr analyze docs/example-u5/plan-review.json \
    --rerun-baseline --out "runs/example-u5/$name"
done
```

実運用では最初の解析をレビュー用に保存し、適用の検討時に同じ計画から最新の解析を作ります。上の例では同じ環境で続けて実行します。`reviewed/review-candidates.json` の `branch_5` と `branch_31` はそれぞれ `PENDING` で、`regress.point` は別の値です。

### 人が記入した除外1件と照合する

`audit` は回帰側の `coverage.exclude` の1行を JSON オブジェクトで受け取ります。6欄は `build`、`kind`、`point`、`reason`、`evidence`、`approved_by` です。ビルドと理由、承認者は実際のレビュー記録に従います。`kind` と `point` は候補の `regress` から写します。`counted=false` の区分は選べません。

この開発版では `evidence` の値に次の書式を提案しています。回帰側に新しいフィールドを要求しません。

```text
reviewed/manifest.json#sha256=<manifest.json の SHA-256>&point_key=<候補の point_key>
```

2つの値は各64桁の小文字の16進数です。パスは除外の JSON ファイルの親からの相対パスで、`..` やシンボリックリンクは使えません。以下は `row.json` と回帰の `coverage/code.json` が別途ある場合の使い方です。

```bash
python3 -m kirimasim_unr audit runs/example-u5/current \
  --code "$REGRESSION_DIR/coverage/code.json" \
  --exclusion runs/example-u5/row.json --build demo
```

- `MATCHED`（終了0）は、両解析の出力と証拠のハッシュ、3つのキー、測定条件、検査済み証明、回帰の対象点が整合し、集計と対象の本実行で未達だったことを示します。
- `RECHECK`（終了4）は再確認が必要な理由を返します。別の分岐、証拠の欠落、設計や検証条件の変更、部分実行、中断、実測のヒットなどが該当します。

`audit` はファイルを変更しません。承認者の本人確認、承認期限の管理、指定した解析が最新であることの保証はレビュー運用側に残ります。実際に集計へ適用するのは kirimasim-regress です。

[連携試験](../../tests/test_review.py) は本体の測定結果と試験専用の除外行を使い、回帰側で集計、保存、再読込、要約を行います。生の値は常に8/10、調整後は候補だけで8/10、試験用の1件を適用して8/9、証拠の変更を検出してその行を外すと8/10です。実際の承認行は作成しません。

```bash
REGRESS=../kirimasim-regress NATIVE_VECTORS="$NATIVE" \
  python3 -m unittest discover -s tests -p test_review.py -v
```
