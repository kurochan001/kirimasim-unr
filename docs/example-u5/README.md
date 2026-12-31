# 機能カバレッジとレビュー記録の照合

前半はテストベンチで測った bin と cross の分類、探索、到達例の再生（C14）です。後半では DUT の分岐で見つけた到達不能の候補を回帰の測定に照らします（C05）。どちらもリポジトリのルートで実行します。出力ディレクトリには新しい名前を使ってください。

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

## 未達の bin に届く入力を探して再生する

先ほどの `+once` の出力を使います。`FORK`、`NATIVE` はそれぞれフォーク、独自版の実行ファイルです。下の [探索用の計画](plan-search.json) には、[測定用の計画](plan.json) と同じ8点に加え、探索の手掛かりとなる `bin_search` を書いています。

```bash
python3 -m kirimasim_unr analyze docs/example-u5/plan-search.json \
  --rerun-baseline --out runs/example-u5/search
```

| 点 | 判定 | 到達例を元のテストベンチに渡す引数 | 直前と達成時のヒット数 |
|---|---|---|---|
| `gated_low` | `REACHABLE` | `+stim=1110 +edges=3` | 1 → 2 |
| `gated_high` | `REACHABLE` | `+stim=1111 +edges=4` | 1 → 2 |
| `pairs_low_low`、`pairs_high_high` | `INCONCLUSIVE` | 深さ4で未達 | — |
| 残り4点 | `NOT_RUN` | `+once` で既達 | — |

未決着の2点があるので**終了値は4**です。除外候補はありません。`+stim=1110` の最後の0は埋め草で、先頭3ビットが同じ `1111` でも `gated_low` に届きます。測定時の1ヒットを探索の初期値には使いません。

### 別のテストベンチに合わせるとき

1. クロック以外の入力を `formal.inputs` の順に並べます。テストベンチは `+stim` のビットを左から入力し、各立ち上がりの直前に1回だけサンプルします。`+edges` で実行回数を0から指定できるようにします。`stimulus_width` は受け取る総ビット数です。1サンプルの入力幅の倍数で、探索の深さが収まり、最大65,536ビットとします。
2. `conditions` は coverpoint の対象 ID ごとに、同時に成立すべき DUT の信号と値を列挙します。入力ポートにはその幅に収まる符号なし整数（最大64ビット）、他の信号には1ビットの0か1を指定します。たとえば `gated_low` の `{"en": 1, "q": 0}` は、`iff` が有効かつ値が low という条件です。`crosses` には同じインスタンスの別々の coverpoint の対象 ID を **cross に書いた順** に指定します。各成分の**その時点のヒット**を組み合わせ、累積回数は使いません。
3. `--rerun-baseline` を指定すると、元の引数で再実行した波形から各条件の成立回数を数え、元のカバレッジと比較します。条件の誤りが原因で探索から漏れる場合にも、不一致を検出できます。回数が合ってもすべての入力での一致は保証できません。
4. 検証器は `evidence/bins/search.sv` の条件を使って入力列を探します。元のテストベンチで再生するときは、測定時の引数のうち `+stim` と `+edges` を置き換え、ほかの刺激引数と種を保ちます。波形で DUT の入力と状態、サンプル直前の信号、実測した各 bin の回数を照合します。条件に一致するだけでは到達と判定しません。
5. `report.json` の `results[].bin_replay` に入力と回数、`backends.<検証器名>.check` が指すディレクトリの `check.json` に両方の再生記録があります。検証器のサンプル番号は0から始まり、サンプル2が3回目の立ち上がりに対応します。

この例では `<low,low>` の2成分を入れ替えても、名前もヒット数も変わりません。`--rerun-baseline` は本体が展開した設計と測定の `design` が一致するとき、単純な自動 cross について参照先と順序、ビン番号も照合します。`report.json` の `analysis.baseline.bin_search.catalog` で、照合できた場合は `CHECKED` と各点の番号、展開出力がない場合や未対応の構築命令では `UNAVAILABLE` と理由を確認できます。

さらに `catalog.sampling` で、展開した採取処理と `conditions` の照合結果を確認できます。この例の `gated_low` は `iff` の `en=1` とビンの `q=0`、`inverse_low` は反転をたどって `q=1` です。基準実行が0クロックでも、`iff` を抜かしたり 0 と 1 を取り違えたりすると終了値2で止まります。cross を指定しない計画も検査できます。

- `CHECKED` は、直結したポートの採取条件、採取箇所（`sample`）と直後にクロックへ 1 を書く箇所（`clock_write`）の順序を確認できた場合です。位置はファイル番号、行、列の順です。1ビットの信号とその否定、入力ベクトル全体と既知の定数の等値条件を使った採取の許可に対応します。
- 採取箇所が複数ある、直後の代入が確認できない、式が対応範囲を超えるといった場合は `UNAVAILABLE` を記録し、実測と再生を続けます。

`sampling.pulse` はクロックの駆動を別に検査します。この例では初期値0の宣言が2行目、採取前の待ち時間が5、クロックを高く保つ時間が5、0に戻す代入が34行目です。単位は本体が展開した設計の時間精度です。初期値が1、ほかにもクロックへの書き込みがある、途中から採取を飛ばせるといった場合はクロックの確認を保留します。この検査は入力系列全体での採取回数を保証しません。各条件の成立回数と実測値、到達前後の波形は引き続き確認します。

入力が `en`、`advance` の2本で各1ビットなら、深さ4で `stimulus_width` は8です。1回目に `{en, advance} = 2'b11`、2回目に `2'b10` を駆動する引数は `+stim=11100000 +edges=2` です。テストベンチでは次のように左から2ビットずつ取り出せます。

```systemverilog
{en, advance} = stimulus[7-2*i -: 2];
```

2ビットの入力ポート1本でも同じ並びで再生できます。`logic [0:1] cmd` の左端は `cmd[0]` です。条件 `{"cmd": 2}` は `cmd == 2'b10` を表します。[実行試験](../../tests/test_binsearch.py)で両方の形と、順序を誤ったときの波形の不一致を確認できます。

回帰用の `--regress-out` を指定すると、再生済みのビンは波形付きの `reached` になります。手書きの条件で見つからなかった入力が本来のサンプル条件でも存在しないとは言えません。回帰側で未達を期待するルールを誤って満たさないよう、この場合は `unknown` にします。

`bin_search` は任意です。対応する条件がない未達点は `NO_FORMAL_TARGET`、`no-bins` と記録された項目は `UNMEASURED` です。default bin は分母に入らず、別インスタンスのヒットも合算しません。手書きの条件は到達不能の根拠に使えないため、`proof` と併用できません。

### 短い入力列で条件の誤りを探す

基準入力で一度も起きないヒットは、条件を書き間違えても基準再実行だけでは見逃すことがあります。小さな回路では [比較スクリプト](../../tests/run_bin_samples.py) に探索用の計画を渡すと、`KIRIMASIM` だけで長さ0から順に照合できます。上の測定後、新しい出力先を指定してください。

```bash
PYTHONPATH=. python3 tests/run_bin_samples.py docs/example-u5/plan-search.json \
  runs/example-u5/samples --four-state
```

この例では入力 `0`、`1`、`x`、`z` を使い、長さ4までの341通りで8点の回数を照合します。`--four-state` を外すと2値の31通りです。総数が1,024通りを超える場合は `--depth` で短くします。テストベンチに渡したビットが DUT に届いたことも確かめます。

`summary.json` の `first` に各点が初めて必要回数に届いた入力例が残ります。不一致があればそこで停止し、`failure` に再現用の入力と実行先を記録します。回数の差は `measured` と `predicted`、実際の信号は実行先の `wave.vcd` で確認できます。この検査で分かるのは指定した深さ、初期状態、種での動作です。到達不能の証明には使いません。

比較スクリプトでは、cross のない計画でも採取条件を照合します。計画の条件と展開後の条件が異なるときは `catalog.status` が `MISMATCH` になります。その場合も実際の入力で差を再現できるか調べます。たとえば `gated_low` から `"en": 1` を外すと、`+stim=0000 +edges=1` で実測0回、予測1回となり、終了値1で再現例を残します。`--depth 0` で回数の差を再現できなくても、条件の不一致を報告して終了値2を返します。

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
