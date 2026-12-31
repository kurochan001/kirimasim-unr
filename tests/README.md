# U0〜U5 の試験

標準ライブラリの `unittest` だけを使います。リポジトリのルートで実行します。

```bash
python3 -m unittest discover -s tests -v   # 単体試験
./check.sh                                 # 単体試験と例題の scan
```

検証器もシミュレータも要りません。`analyze` の試験は、[tests/fakes](fakes) の偽のフォーク、偽の独自版、偽の kirimasim、偽の上流シェルと検査器を使います（下の「偽の検証器とシミュレータ」と「U2b の試験」）。

各試験は一時ディレクトリに例題（`docs/example`）と[固定入力](fixtures/README.md)を複製して実行します。実行の前後で入力ファイルの SHA-256 が変わらないことも毎回検査します。リポジトリの `runs/` には書き込みません（`check.sh` の出力を除く）。

## U5 の分類と回帰結果の照合

[U5 の手順](../docs/example-u5/README.md)に沿って `KIRIMASIM`、`UNR_TARGETS`、`FORK`、`PROOF_TOOLS`、`NATIVE_VECTORS` と、ローカルの kirimasim-regress のルート `REGRESS` を指定します。

- `test_u5.py` は C14 の3種類の入力と、4値・長さ0〜4の全341通りの入力列で8個のビンの回数と必要回数を確認します。インスタンスの取り違えや項目の欠落を含む負例もあります。
- `test_binsample.py` は、0クロックの測定でも展開したサンプルの条件と計画を照合します。採取許可の欠落、反転、昇順2ビットの値、ポート名が違う接続、採取箇所の重複とクロック代入後の採取を検査します。クロックの初期値、待ち時間、余分な駆動、採取を飛ばす経路の試験は `KIRIMASIM` だけで動きます。
- `test_binsearch.py` は `KIRIMASIM`、`FORK`、`NATIVE` を使い、両検証器で C14 の必要回数1〜3と同時に成立する cross を探索します。波形と実測の照合は4値の全341通りでも行います。複数入力、`NATIVE_VECTORS` 指定時の昇順ベクトル、`REGRESS` 指定時の実際の回帰判定も確認します。再生では空の入力列、サンプル時点のずれ、誤った条件、再生結果の欠落、`no-bins` などを検査します。
- `test_review.py` は C05 で同じ行の別の分岐、集計と各本実行の不一致、証拠の改変などを検査します。実機試験は本体の出力を回帰側の集計処理で読み、試験用の除外1件の有無で保存と再読込後の要約を比べます。
- `test_error_places.py` は本体がエラー箇所を出す版と出さない版の正常終了を受け入れ、エラー件数と矛盾した記録を拒否します。

### C14 の探索を全列挙と比べる

任意の小さな `bin_search` の計画で [入力列を列挙する手順](../docs/example-u5/README.md#短い入力列で条件の誤りを探す) には `KIRIMASIM` だけが必要です。`test_binsearch.py` では基準入力で気づけない条件の誤り、刺激が届かない場合、同じ名前の cross の順序違い、3項目の cross も検査します。

通常の単体試験とは別に、[比較用スクリプト](run_bin_matrix.py) で初期値2通り、サンプルを有効にする入力値2通り、第2の coverpoint の反転の有無、`gated` の必要回数1〜4、`pairs` の必要回数1〜3を組み合わせます。`KIRIMASIM`、`FORK`、`NATIVE` を指定し、新しい出力ディレクトリを使います。

```bash
python3 tests/run_bin_matrix.py runs/u5-matrix
```

各回路で0と1の長さ0〜4の入力列31通りを実行し、独立に計算した8個のカウンターと比較します。入力を与えない測定から8点すべてを探索し、本体の展開結果と自動 cross 4点の対応、両検証器で初めて必要回数に達するサンプルと再生時のカウンターを照合します。到達例がなければ未決着であることも検査します。回路と計画、解析の証拠は各 `case-*` の下に、全96通りの検査結果は `summary.json` に残します。

## 独自版の開発版と共通試験の回路

既存の `KIRIMASIM`、`FORK`、`NATIVE`、`PROOF_TOOLS` に加えて、対応する機能を持つ実行ファイルと手元の [kirimasim-formal-tests](https://github.com/kurochan001/kirimasim-formal-tests) を指定します。パスは絶対パスで指定します。共通試験の固定版の独自版には、これらの機能が揃っていません。未指定の機能の実機試験はスキップします。

```bash
export NATIVE_VECTORS="$NATIVE"    # 多ビットの signals と trace
export NATIVE_DETAILS="$NATIVE"    # --details、1問と全体の時間予算
export NATIVE_ANTECEDENTS="$NATIVE" # --antecedents、次周期の仮定と $rose
export NATIVE_MEMORY="$NATIVE"     # 1次元メモリーと --antecedents
export NATIVE_SEQUENCES="$NATIVE"  # 固定遅延、連続反復、可変ビット選択と --antecedents
export NATIVE_INDUCTION="$NATIVE"  # --induct、--invariant
export NATIVE_K_INDUCTION="$NATIVE" # 1周期の履歴を扱える --k-induct
export FORMAL_TESTS="$PWD/../kirimasim-formal-tests"
./check.sh
```

- `test_native_vectors.py`、`test_example_l1.py` は多ビットの宣言、入力と状態の区別、再生を照合します。`test_native_budget.py`、`test_example_formal.py` は途中まで検査した範囲、打ち切り前の到達例、矛盾する報告を調べます。
- `test_formal_legality.py` はカウンターの仮定を変え、先頭から0〜3サンプルの経路がある場合を調べます。フォークの `legal_samples` と独自版の `first_illegal`、サンプル0の到達例の有無を確認します。旧版のフォークでは `assumption_depth_raw=0` の場合に長さを未確定とします。
- L1 の4構成では 独自版の開発版（`9269ff2`）の `tests/l1.py` と同じ30点を確認します。機能モードと過剰な制約の例では、通常の基準実行で既達の `g_add` も検査するため、一時ディレクトリでリセットだけを行う基準実行を追加します。2つの構成でそれぞれ8点を有界検査し、到達した6点と5点の最短時点と再生を照合します。教材の DUT と元のテストベンチは変更しません。
- `test_native_sequences.py` は独自版 ac34740 時点の固定遅延と連続反復を使います。違反はサンプル1と2で観測できますが、前件の診断に必要な最後の観測はサンプル4です。深さ4と5での違いを検査します。可変ビット選択では各書き込みを波形から検算します。本体 0.6.2（00e538d1f030）は `cover` のサンプル式に直接書いた `q[addr]` を受理しないため、RTL では選択結果を wire に出して観測します。検査対象の cover は引き続き1サンプルの条件です。
- `test_native_memory.py` は2ワードのメモリーの同時読み書きで、読み出し値が更新前の値と合うことを各クロックで検算します。負の添字と昇順の宣言も調べます。リセットで初期化した版はサンプル3で再生でき、初期値が自由な版ではサンプル2で得た到達例を保留します。独自版 c52e401 時点の実行ファイルで確認しました。
- `test_native_antecedents.py` は前件の診断だけが時間切れになった場合と、後件の時点やトレースが矛盾する場合を検査します。独自版の fbdcd74 時点の実行ファイルでは、次周期の仮定の下で同じ周期に調べる前件、翌周期までの経路が必要な前件、深さ5では届かない前件の3種類を確認しました。
- `FORMAL_TESTS` の [vacuity.py](https://github.com/kurochan001/kirimasim-formal-tests/blob/43058a8/vacuity.py) があれば、FIFO とバス制御の通常版・リセット保持版でも前件を調べます。前件の成立時に記録した信号値を共通試験の `triggers` で検算し、未達の集合を `vacuous_labels` と比較します。1段 FIFO では2件目を保持する条件が成立しません。3段版では成立を確認します。
- `test_induction.py`、`test_example_proof.py` は検査済みの証明書に1ビットの帰納的検査を加えます。P12 の回路では帰納ステップの反例が出ますが、補助不変条件自体を証明できると候補になります。同じ回路を手書きの式と証明書から自動で作った式の両方で調べます。
- `test_formal_machines.py` は指定先の `machines.py` を読み込んで実行します。共通試験の 43058a8 で確認しました。遷移表から幅優先探索で求めた最短時点と、2通りの RTL（1ビットのレジスター2本と2ビットのレジスター1本）に対する両検証器の再生時点を照合します。遷移先の1ビットを変え、違反する遷移と通れない遷移を区別します。未達の状態では、証明書を独立に検査し、候補の一覧が幅優先探索で到達しない状態と一致することを確かめます。アサーションが使う `$past` の内部状態は `unrelated_states` に入ります。リセットが効いた後も1クロックだけ X が残るレジスターを足すと、独自版の帰納的検査を通っても候補を保留します。

- `NATIVE_K_INDUCTION` も指定すると、同じ遷移表の故障を `--k-induct ap_next` で調べます。k=1 の `STEP_SAT` は任意状態からの反例で、初期状態からの到達例には使えません。k=4 の `BASE_FAILED` は元の DUT に入力だけを与えて再生し、両検証器の有界検査と同じサンプル4で初めて違反することを確認します。この試験はアサーション用です。cover の証明に使う `--induct` とは区別します。

### 遷移表の組を再検査する

[`sweep_machines.py`](sweep_machines.py) は1つの遷移表から2通りの RTL を作り、深さ5で両検証器の最短到達時点、元の DUT での再生、独自版の検査済みサンプル数、未達の証明書を検査します。1ビット2本の版では証明書から不変条件の候補を取り込んで帰納的にも検査します。上の変数を設定し、`NATIVE_VECTORS` と `NATIVE_INDUCTION` はどちらも `--details` に対応したものを使います。

```bash
python3 tests/sweep_machines.py --pairs 2
python3 tests/sweep_machines.py --table 0x0fa5
python3 tests/sweep_machines.py --table 0x0fa5 --flip 8
python3 tests/sweep_machines.py --pairs 1 --all-flips
```

`--pairs N` は Python の `random.Random(20261217).sample(range(65536), 4096)` の先頭 N 組を順に検査します。最大の4096組には時間がかかります。各組で両方の RTL が検査に合格したら、遷移表の整数値と `cp_q1`〜`cp_q3` の最短サンプルを JSON で1行ずつ出力します。`null` は到達不能を証明した状態です。初回リセット後の `cp_q0` は基準実行で既達です。誤りがあればその表で停止し、表の値と回路名を標準エラーに出力します。

`--flip 0`〜`--flip 15` は、DUT の遷移先だけを1ビット反転します。アサーション `ap_next` は元の遷移表を検査します。故障版は深さ6で検査し、出力にビット番号 `flip` と、初めて違反するサンプル `ap_next` を追加します。`--table 0xa50f --flip 4` の場合、サンプル4で初めて状態1に入り、そこからの遷移で初めて違反するのがサンプル5です。`ap_next` の `null` はこの範囲で違反なしを表します。`--all-flips` は各表について正常版と16種類の故障版をこの順に調べます。

### 例題 L2

[`test_example_l2.py`](test_example_l2.py) は、信頼できる `FORMAL_TESTS` の [RTL](https://github.com/kurochan001/kirimasim-formal-tests/tree/43058a8/rtl) を一時ディレクトリへ複製し、同じ版の [`oracle.reference`](https://github.com/kurochan001/kirimasim-formal-tests/blob/43058a8/oracle.py) を別プロセスで実行します。`KIRIMASIM`、`FORK`、`NATIVE_VECTORS`、`FORMAL_TESTS` を上の手順で指定すると、この試験だけを実行できます。

```bash
python3 -m unittest discover -s tests -p test_example_l2.py -v
```

基準のシミュレーションではリセットを保持し、検証では最初のサンプルだけリセットを仮定します。両検証器の最短到達時点とアサーションの初回違反を参照計算と比べ、到達例はそれぞれ元の DUT で再生します。サンプルは 0 から数えます。

| 試験 | 照合する結果の例 |
|---|---|
| `add2`、`sign_extend`、`asc2`、`patch4`、`wide65` | 入力2本の加算、符号拡張、昇順の添字、部分更新、65ビットの桁上がりをそれぞれ正常版と故障版で比較します。 |
| `counter2` | `cp_wrap` は 4。飽和させる変更で `ap_count` が 5、保持を壊す変更で `ap_hold` が 3 で違反します。 |
| `occupancy` | 満杯での同時読み書きは1段で 2、3段で 4。満杯時に書き込む変更と、入れ替え時に要素を減らす変更を分けて検出します。 |
| `fifo_data` | 4回目の読み出しは1段で 8、3段で 5。その直前までの検査は `INCONCLUSIVE` です。3段版で先頭の代わりに2番目を読むと、4 で `ap_data` に違反します。 |

`occupancy` は満杯での同時要求で入れ替えを許し、`fifo_data` は読み出しだけを受け付けます。両者で異なる受付条件を使います。

## 対応表の生成器

開発版 0.4 の [U3 の例](../docs/example-u3/README.md#プロパティと子モジュールがある例) と手引きのリセット例は `test_target_extensions.py` で検査します。仮定の漏れ、強すぎる仮定、UTF-8 のコメントがある行の `?` の位置、子の分岐とトップの目標の区別、式と FSM の表を同じ設定で再生成する処理も含みます。全件の実行には生成器、本体、両検証器、証明書の検査器を指定します。

測定に使う本体と同じ版の `unr-targets` の絶対パスを、`UNR_TARGETS` に指定します。通常の試験では未指定で構いません。本体 0.7.1 までは[試作ツール](../tools/targets/README.md)をビルドします。それより後の本体には付属しているので、対応表の版と照合するソースも指定します。

```bash
export UNR_TARGETS="$PWD/runs/build-targets/unr-targets"
python3 -m unittest discover -s tests -p test_target_producer.py -v
./check.sh
```

```bash
# unr-targets を含む本体を使うとき
export UNR_TARGETS="$PWD/../kirimasim/build/release/src/driver/unr-targets"
export UNR_TARGETS_SOURCE="$PWD/../kirimasim/src/targets/producer.cpp"
```

`test_target_producer.py` は手書きの2表と、位置、分岐先、親子関係を照合します。非対応の入力を途中で検出した場合も、標準出力が空であることを確かめます。`KIRIMASIM` があれば、入れ子の分岐を固定入力と乱数入力で動かし、元の DUT の各点の実測回数と、出力された条件の成立回数、入力列から計算した分岐先の選択回数を比較します。`&`、`|`、`^`、`~` の条件は、`&&`、`||`、`!=`、`!` の表と演算子だけが違うことを確かめ、回数を4値の真理値表から計算した値とも比べます。`&` と `|` では、もう一方の値で隠れる X を含む入力も使います。`q[1]` のような選択は、降順・昇順・0から始まらない範囲で、2つのビットを取り違えると回数が変わる回路を使います。代入の右辺の式は、右辺を `c` だけにした回路と表が同じことと、`c` の値を調べる分岐の回数が計算値と同じことを確かめます。右辺だけで使える式を条件に書いた例と、右辺の `?:`、副作用のある式、X を作りうる式は断ります。条件の比較、リダクション、範囲の選択は、出力した条件の書き方と、入力列から計算した回数の両方を比べます。`c != 0` のような定数を相手の幅に直す例と、直すと意味が変わる `~en == 0` などを断る例もあります。`localparam` は、名前を同じ長さの値に置き換えた回路と表が同じことを確かめます。enum は、名前を同じ長さの値に置き換えた回路と表が同じことと、`case` の各項目の回数が計算値と同じことを確かめます。`assign` は、`?:` を含む右辺から計算した分岐の回数を実測と比べ、`assign` の行に目標がないことも確かめます。`always_comb` も同じ方法で比べ、本体が数える中の点に目標がないことを確かめます。ラッチになる書き方、代入より先に読む書き方、組み合わせループを断る例は、同じ形の受け付ける例と対にしています。条件そのものが X になると、`if` は偽側に進み、生成した条件は成立しません。この差が回数の比較に現れることも確かめます。

`test_u3c.py` の C01、C11 は `KIRIMASIM`、`FORK`、`PROOF_TOOLS` も指定すると、自動生成した表から証明まで実行します。C01 は `NATIVE_VECTORS`、C11 は `NATIVE` があれば両検証器を使います。C11 は、基準回路を4つのビット演算子で書き直した回路と、2つのレジスタを `logic [1:0] s` にまとめた回路、それを加算か減算のカウンター、または連結かシフトのシフトレジスターにした回路、状態に `localparam` の名前を付けて条件を `assign` に移した回路、大小比較とリダクションで書いた回路、状態を `typedef enum` にした回路、次の状態を `always_comb` で決める回路でも、測定からやり直して同じ判定と候補になることを確かめます。`[0:1]` では判定は同じで、不変条件を波形に照らせないので候補は `FOUR_STATE_GAP` で保留になります。シフトを使う回路は、独自版が断るのでフォークだけで探します。C01 も状態を enum にした回路で試し、名前のない値でだけ通る `default` が、元の回路と同じ候補になることを確かめます。

本体の生成器 0.2 では、`test_generated_inputs.py` が enum 入力、`test_u3c.py` が値パラメーターと `wire` の接続、`test_u4a.py` が自動生成のトグルの表で C02 と C13 を照合します。旧版では 0.2 固有の実機試験をスキップします。

`test_example_u4.py` は両検証器の到達例を使い、式・FSM の初回のヒットを本体で再測定します。シェルの `check_cov` を比較する `run_check_cov.py` は独立して実行します。[F8 の記録](../docs/notes/check-cov-2026-12-30.ja.md)に環境変数とコマンドがあります。

## 受け入れ試験との対応

[受け入れ試験](../docs/acceptance.ja.md)の S01〜S15 は `test_u0_acceptance.py` にあります。試験名の先頭が ID です。

| ID | 試験 | 確かめること |
|---|---|---|
| S01 | `test_s01_idle_scan_reports_two_misses` | `idle` で MISS 2点、NOT_RUN、終了0、4つの JSON とハッシュ |
| S02 | `test_s02_drive_scan_reports_one_hit_and_one_miss` | `drive` で `state_10` が HIT、`state_11` が MISS |
| S03 | `test_s03_one_selected_point_with_reversed_rows` | 1点だけ選び、行の順序を逆にしても同じ対応。計画外1件 |
| S04 | `test_s04_zero_attempts_is_no_attempt_with_exit_4` | 試行0回は NO_ATTEMPT、終了4 |
| S05 | `test_s05_vacuous_successes_are_a_miss_with_a_warning` | 空成功だけの点は MISS と警告。`vacuous` を差し引かない |
| S06 | `test_s06_*`（3件） | 従来の `label` による bin・cross、cover sequence、未計測は計画外の件数だけが変わる。選んだら UNSUPPORTED、終了4。選んだ bin は計画外の件数に残り、警告が出る |
| S07 | `test_s07_*`（5件） | 別インスタンスの同名点では対応が変わらない。行の削除、行・列のずれ、種類の違いは MAPPING_ERROR、終了2 |
| S08 | `test_s08_*`（5件） | 計画の不備（13種）、重複キー、カウンターの範囲外・負・真偽値は終了2。入力と欄を示し、出力先を作らない |
| S09 | `test_s09_*`（5件） | 終了理由、失敗、中断、別トップ、終了0のままのアサーション失敗、受理しないオプション（`-D`、未知の種類や重複のある `--code-coverage`、`--code-coverage` のない `--coverage-scope` など）、`--seed` と `seed` の不一致、別ディレクトリの同名ファイル、別の DUT は終了2。`--seed` と `--fail-on-error` は受理して記録する |
| S10 | `test_s10_*`（7件） | 別の場所から実行、絶対パスの計画、空白を含むパス、`./` を含む `--result`、すべて絶対パスの引数。`--result` が絶対パスで他が相対、`..` を含む `--result` は終了2 |
| S11 | `test_s11_*`（3件） | 既存の出力先（ディレクトリ・ファイル）は変えずに終了2。書き込み中の SIGINT は終了130で manifest.json なし |
| S12 | `test_s12_keys_follow_their_parts` | 出力先だけではキーが変わらない。depth・timeout_s・backends は run_key だけ、RTL・仮定・入力は model_key も変わる |
| S13 | `test_s13_*`（2件） | `successes + vacuous > attempts` と、試行0回で成功ありは終了2 |
| S14 | `test_s14_source_changed_after_simulation_is_not_detected` | シミュレーション後の RTL 変更は U0 では検出できない。manifest に変更後のハッシュ、report に警告 |
| S15 | `test_s15_*`（2件） | ファイル番号だけの違いは SOURCE_FILE_NUMBER_CHANGED の警告で終了0。同じ種類と名前の行が2つなら MAPPING_ERROR、終了2 |

`test_cli.py` は S01〜S15 以外の CLI の基本動作（検証器の実行ファイルがない `analyze` が終了2で止まること、使い方の誤り、版の表示）と JSON の読み方を確かめます。

## U1 の受け入れ試験

B01〜B16 は `test_u1_acceptance.py` にあります。クラス名の先頭が ID です。下の表の試験は、計画の `formal.backends` を `["informal"]` に変えてフォーク単独で動かします（U1a）。両方式（U1b）の試験は表の後にあります。

| ID | 試験 | 確かめること |
|---|---|---|
| B01 | `B01ShortDepth` | 深さ2で2点とも `INCONCLUSIVE`（`NO_WITNESS_WITHIN_BUDGET`）、終了4。検証器の起動1回、再生0回。到達不能の根拠にしないと書く |
| B02 | `B02Reached`（2件） | 深さ3と20で `state_10` がサンプル2で `REACHABLE`、`state_11` は `INCONCLUSIVE`、終了4。立ち上がり2回と3回の再生で `successes` が0と1。全サンプルの値、再生の DUT が元のファイルと同じこと、`--state=4` と `--fail-on-error` |
| B03 | `B03SelectedOnly` | `state_10` だけを選ぶと、検証器の全体の終了値は4でも UNR は終了0 |
| B04 | `B04AlreadyHit` | `drive` で既達の点だけなら、検証器も再生も起動せず `ALREADY_HIT`、終了0。`FORK` が壊れていても動く |
| B06 | `B06BrokenEvidence`（8件） | 到達例の削除、範囲外のパス、出力先の外へのリンク、状態・入力・サンプルの改変、到達フラグを1周期ずらす、0/1以外の値。どれも `ERROR`、終了3 |
| B08 | `B08Assumptions`（3件） | 合法な経路が途中で途切れると `INCONSISTENT`、終了2で、途切れる前の到達例は再生して残す。報告から仮定が欠けると `ASSUMPTIONS_MISMATCH`、壊れた報告は `REPORT_INVALID`、どちらも終了3 |
| B09 | `B09BadReport`（9件） | 空の `properties`、ラベルの重複、別のトップ、別の深さ、終了値の不整合、検証器の実行失敗、cover の欠落と余分、実行中の DUT の書き換え。どれも `ERROR`、終了3 |
| B10 | `B10AssertAndCover`（3件） | assert の違反は `analysis.findings` に記録し、cover は自分の到達例で `REACHABLE`。再生で `assume` が破れたら `WITNESS_VIOLATES_ASSUMPTION`、ラベルの分からない失敗は `REPLAY_FAILED`、どちらも終了3 |
| B11 | `B11Unsupported`（6件） | 明示的な X は `FOUR_STATE_DIFFERENCE`、2つ目のクロック（非同期リセット。括弧で囲んだものも）は `CLOCK_NOT_SUPPORTED`、`` `include `` のある DUT は `SOURCE_NOT_SELF_CONTAINED` で検証器を起動しない、未解決モジュールは `BACKEND_REJECTED_INPUT`、`##1` を使う cover は `COVER_NOT_SINGLE_SAMPLE`。どれも `UNSUPPORTED`、終了4 |
| B12 | `B12FreeInitialState` | 宣言初期値を外すと、時点0の X で `INCONCLUSIVE`（`WITNESS_NEEDS_INITIAL_STATE`）、終了4 |
| B13 | `B13FormalInputs`（4件） | `en` を外すと再生の未接続ポートの警告、存在しない入力は構造検査で `MAPPING_ERROR`（`FORMAL_INPUTS_MISMATCH`）、終了2。幅2は計画の検査で終了2 |
| B14 | `B14ReachTime`（5件） | 成功数の差が0や2、差が1でも打ち切った再生で既に成功している、`attempts` が立ち上がりの回数と違うと `REACH_TIME_MISMATCH`、終了3。負の回数などのありえない値は `REPLAY_FAILED` |
| B15 | `B15Baseline`（3件） | `--rerun-baseline` で同じ結果なら証拠を残して解析。テストベンチの変更（`design` の違い）と、カウンターの違いは終了2で何も書かず、検証器も起動しない |
| B16 | `B16InternalBudget`（2件） | 内部予算（3秒、25秒）を `report.json` と `invocation.json` に記録し、`timeout_s` の長さを表示しない。`timeout_s` を超えた検証器はプロセスグループごと止めて `TIMEOUT`、終了4 |

両方式（`formal.backends` が `["informal", "native"]`）の試験は次のとおりです。

| ID | 試験 | 確かめること |
|---|---|---|
| B05 | `B05Timeouts`（2件） | フォークだけが時間切れなら、独自版の到達例で `REACHABLE` のまま、`notices` に `TIMEOUT` を残して終了4。両方が時間切れなら2点とも `INCONCLUSIVE`（`TIMEOUT`）、終了4 |
| B07 | `B07Disagreement`（4件） | フォークの到達例を再生できたのに、独自版が同じ深さで `NOT_REACHED` なら `DISAGREEMENT`、終了3。独自版の `INCONCLUSIVE`、フォークの `INCONCLUSIVE`、再生できない到達例では不一致にしない |
| B01〜B04、B06、B08〜B16 | `BothCheckers`（19件） | 深さ2で2点とも `NOT_REACHED_WITHIN_DEPTH`。深さ3で両方の到達例を再生して `REACHABLE`。片方だけ・両方の `INCONSISTENT`、もう一方が失敗した `INCONSISTENT`（終了3）。合法な経路の後の到達例、独自版の報告の不整合（`first_illegal` の誤用、短い `trace`、0/1以外や真偽値の値、フォークの欄や状態）。両方の assert の所見。独自版が明示的な X を断る場合。片方・両方の壊れた到達例。入力の書き漏らし、到達時点、基準再実行、2つの内部予算 |

`Executables` は、選んだ検証器の実行ファイルがないと何も起動せずに終了2で止まることと、オプションが環境変数より優先されることを確かめます。`test_u1_units.py` は VCD の読み取り、DUT の文字列の検査（cover の形、条件が使うマクロと `let` の定義、クロックのイベントの書き方、バイト単位の列、アサーションのラベル）、終了値の優先順位の単体試験です。`test_processes.py` は、時間切れ・正常終了・SIGTERM のどの場合にも検証器の子プロセスが残らないことと、出力先にリンクや名前付きパイプがあれば公開しないことを確かめます。

## U1c の試験

`test_u1c.py` は、例題 L1 で決めた規則を偽のシミュレータと単体試験で確かめます。

| 試験 | 確かめること |
|---|---|
| `InitialStateOverwritten`（5件） | 偽のシミュレータが時点0だけ `hi`・`lo` を X にすると（リセットで上書きされる初期値の代わり）、`REACHABLE` のまま `initial_unknown` に記録する。時点0の X の後に、0と1の違い、X、到達時点の不一致があれば `WITNESS_NEEDS_INITIAL_STATE`。時点0の X がない0と1の違いは `ERROR`（`REPLAY_MISMATCH`） |
| `CompareBits` | 多ビットの値をビットごとに比べる。どこかのビットの0と1の違いは、他のビットの X より優先する |
| `VectorRanges`（2件） | VCD の `[7:0]`・`[0:3]` のような幅全体の範囲は変数名から外し、`[2]` のような選択は名前に残す。値の左への拡張 |

`test_example_l1.py` は、環境変数 `FORK` と `KIRIMASIM` を指定したときだけ、[例題 L1](../docs/example-l1/README.md) の4つの計画を実際のフォークと kirimasim で実行します（L01〜L03）。基礎試験のシミュレーションも試験の中で行います。2026年12月14日に、フォーク 2e6dd928 と kirimasim 0.6.1 の 7576f3bf で4件とも合格しました。

## U2b の試験

`test_u2b.py` は、偽の上流シェルと偽の検査器で、証明の経路 A の判定を確かめます。計画には `formal.assumption_roles` と `proof`（`timeout_s` は5秒）を加えます。

| 試験 | ID | 確かめること |
|---|---|---|
| `Proven`（4件） | P02、P11、P13 | `cp_11` の証明書を確かめて `UNREACHABLE`、候補1、`PENDING`、3つのキー、`checked_scope`、根拠のハッシュ、入力は不変。シェルの起動1回、Certifaiger 1回、`aigsim` 1回。基準再実行なしと、`parameter` のある DUT で申告がないときは候補にしない |
| `NotProven`（3件） | P01 | 証明書のない到達不能は `NO_CERTIFICATE`。シェルが到達と答えた点は `SHELL_COVERED`、決着しない点は `NOT_PROVEN`。U1 の答えは `search` に残る |
| `WrongProofs`（4件） | P05 | 条件が充足可能、Certifaiger の拒否、到達のトレースの不一致は `CERTIFICATE_INVALID`（終了3、既達の `state_10` には `notices`）。検査の時間切れは `CERTIFICATE_CHECK_TIMEOUT` |
| `Contradictions`（3件） | P06、P09 | 再生できた到達例、再生に失敗した検証器の到達例、シミュレーションの既達と、シェルの到達不能は `DISAGREEMENT`。同じ実行の他の点は `RUN_HAS_PROBLEMS` で候補にしない |
| `Assumptions`（6件） | P04、P08 | DUT に `en=0` の仮定（`environment`）を足し、必須の `cp_10` が到達不能なら `OVERCONSTRAINED`、終了2。仮定を外した2回目の実行（`assume -disable`）で `cp_10` は到達。環境の仮定が2つなら1つずつ外した実行が2回加わり（シェルの起動4回）、`without_each` の `leans_on` は外すと到達する仮定だけ。1つなら2回目の実行がそのまま `without_each`。確かめられなければ `REQUIRED_NOT_CONFIRMED`。条件付きの候補の適用範囲。`environment` の仮定で `formal.required` が空なら終了2 |
| `RequiredWithoutAssumptions` | P07 | 仮定なしで必須の cover が到達不能なら所見に残し、その点は `REQUIRED_BEHAVIOUR` で候補にしない |
| `ModelIdentity`（7件） | P10 | 別の cover・DUT にない名前の `bad`、別の制約、数の合わないビットレベルのモデル、別の実行のモデル、実行中の DUT の書き換え、仮定の一覧の違いは `ERROR` |
| `ShellFailures`（4件） | — | シェルの終了値、報告の欠落、一覧の欠落、時間切れ |
| `Soundness`（7件）、`SoundnessBothCheckers` | — | 2026年12月14日の独立レビューの指摘。別の cover の証明書やビットレベルのモデルを借りた要約は `CERTIFICATE_MODEL_MISMATCH`。`reset` の仮定でも `formal.required` がなければ終了2。対象外の既達の cover を到達不能と答えた実行は、所見と全点への通知で終了3、候補0。`ERROR` の通知がある実行と、`#(int W = 1)` のパラメーターは候補にしない。`certs/` のない実行、決着していない cover の要約は異常終了しない |
| `FourStateGap`（15件） | P14、P16 | モデルの自由な入力（`informal_x_0`）と、他の点の再生の `FOUR_STATE_DIFFERENCE` は `FOUR_STATE_GAP`。初期値のない状態は、`reset` の仮定がなければ `UNINITIALIZED_STATE`、あれば候補の `uninitialized_states`。`reset` の仮定があっても、基準再実行でリセットが効いた後に X なら（後で値が入っても）、また波形が読めなければ `UNINITIALIZED_STATE`（`states_after_reset`）。リセット前だけの X はこの規則では止めない。仮定があるときの既達の cover の未確認は `REQUIRED_NOT_CONFIRMED`。展開した DUT に組み合わせループがあるか、展開の出力が得られなければ `FOUR_STATE_GAP`。理由の文は3件までで、残りは件数を書く。候補の根拠に `evidence/elaboration/` を含む。モデルに `informal_past_N` を足し、アサーションだけが読むなら候補のまま、制約が読むなら `UNINITIALIZED_STATE`。別の名前の状態と DUT のレジスタは、どこからも読まれなくても保留する |
| `InvariantAgainstSimulation`（5件） | P15 | 証明書の不変条件 `hi & lo` を基準再実行と再生の波形に照らす。どこでも破れなければ `CONSISTENT`（基準再実行は `--wave-scope=tb.dut` で波形を書く）。基準の波形で `hi` と `lo` を1にすると `DISAGREEMENT`（`INVARIANT_AGAINST_SIMULATION`）、X にすると `FOUR_STATE_GAP`。仮定 `!en` の外に出たクロックから後は照らさない。基準再実行がなければ再生の波形だけ |
| `PlanChecks`（8件） | — | 役割の欠落、経路 `induction`、cover でない必須の動作、空でない `parameter_overrides`、`proof` の未知の欄、検査器の欠落は終了2で何も書かない。`proof` のない計画では証明しない |

偽の上流シェル（[fakes/fake_shell.py](fakes/fake_shell.py)）は、`prove.tcl` と `dut.sv` を読み、例題について実際のシェルと同じく `cp_10` を到達（トレース）、`cp_11` を到達不能（不変条件）と答えます。モデルの入力（`fsm.clk`、`fsm.en`）、状態（`fsm.hi`、`fsm.lo`）、初期値も実際の L0 のモデルと同じです。証明書とトレースには `label=<cover>` を書きます。偽の検査器（[fakes/fake_checker.py](fakes/fake_checker.py)）は、その名前で cover ごとに答えを変えられます。どちらも `FAKE_SHELL`、`FAKE_CHECKERS` の JSON で壊し方を指定し、起動を記録します。検査器は `PROOF_TOOLS` の配置（`certifaiger/bin/certifaiger`、`aiger/aigsim` など）で一時ディレクトリに置きます。

偽のシェルは、実際の L0 と同じ形の AIGER も書きます。ビットレベルのモデルは入力 `clk`・`en`（と自由な入力）、保持するだけのラッチ `hi`・`lo`、制約 `!en` で、到達不能の証明書は `hi & lo` を bad に持ちます（`cert_bad` で `hi` か `lo` だけにできます）。偽の検査器は、ファイルの末尾のコメントの `label=<cover>` で答えを決めます。偽の kirimasim は、基準再実行で `--wave` を受けると、例題の4クロックの波形を書きます（`baseline_flip` で値を変えられます）。`test_invariant.py` は、手で書いた AIGER と VCD で、不変条件の表示（AND・OR・否定、多ビットの状態、証明書だけのラッチ、2進形式、壊れたファイル、大きな回路の切り詰め）と、波形への照らし合わせ（立ち上がりの数え方、上位ビットから並ぶ値、X、昇順の範囲・欠けた名前・幅の違い、仮定の外、波形やクロックがない場合）を確かめます。

`test_btor2.py` は、手で書いた Btor2 のモデルで、目標と仮定が依存しない状態の求め方を確かめます（P16）。別の状態の次の値や初期値を通る依存、否定された引数、`slice` の範囲や定数のように節点でない数、定義のない節点、同じ名前の2つの状態を含みます。

`test_modelgap.py` は、展開した DUT を調べる `kirimasim_unr/modelgap.py` の試験です。短い DUT ごとに、見つけるはずの種類（`LOOP`、`STALE` など）か、何も見つけないことを表 `CASES` に書いています。`KIRIMASIM` を指定するとすべてを実際に展開して調べます。指定しないときは、`fixtures/modelgap/` に記録した9つの展開結果だけを使います。記録は、次のコマンドで作り直せます。

```bash
PYTHONPATH="$PWD/tests:$PWD" python3 tests/test_modelgap.py --record
```

`test_example_proof.py` は、`FORK`、`KIRIMASIM`、`PROOF_TOOLS` を指定したときだけ、例題 L0 と L1 と [4値と2値の差の DUT](fixtures/u2b/README.md) を実際の上流シェルと固定版の検査器で確かめます（P02、P03、P14、P16、L04、L05）。`test_history_of_a_property` は、`$past` をアサーションだけが使う DUT と、仮定も使う3つの DUT を証明にかけます。`test_model_gap` は、組み合わせループなど6種の違いを1つずつ入れた DUT を証明にかけ、`+drive` で到達する点が候補にならないことと、違いのない DUT では候補のままであることを確かめます。テストベンチで `WIDTH` を与える I05 も、実際の `kirimasim inspect` で確かめます。機能モードに2つ目の環境の仮定 `b != 15` を足した例で、`gu-test` が `as_functional_mode` だけに頼り、`gu-guard` はどちらにも頼らないこと（`without_each`）も確かめます。2026年12月14日に、フォーク 2e6dd928、kirimasim 0.6.1 の 7576f3bf と main の 93613a0b、検査器（AIGER 039ec1a、Certifaiger b540f0c、Kissat 8af8e56）で9件とも合格しました。L0 の候補の `invariant` は `lo & hi`、L1 の `gu-guard` は IC3 が見つけた `held` の上限です。

```bash
tools/build-proof-tools.sh /path/to/proof-tools   # 検査器がまだなければ
FORK=/path/to/kirimasim-formal KIRIMASIM=/path/to/kirimasim PROOF_TOOLS=/path/to/proof-tools ./check.sh
```

## U3a の試験

`test_u3a.py` は、[cover のない基準回路](../docs/example-u3/README.md)と対応表の検査（`kirimasim_unr/targets.py`）を確かめます。

| クラス | 確かめること |
|---|---|
| `ExpectedValues`（3件） | 手で写したモデルの到達集合が `{00, 01, 10}`。対応表の13点の `idle`・`drive` の回数が、固定入力とモデルで一致。`scan` が `idle` で4点とも `MISS`、`drive` で `seen10` の2点が `HIT` |
| `TableForm`（2件） | 対応表の形の誤り（`parent` の5種と、本体の名前でない分岐の `arm` の2種を含む24種）と、別の DUT の対応表（`top`、`clock`、`source_sha256`、ラベルの衝突）は入力不備 |
| `Structure`（3件） | `parent` をたどった文の列（`chain`）、構造の監視が成り立ったときに使わない目標（`affected`）、構造の監視の条件（分岐文の網羅・排他と、親の向きとの一致）、DUT の4値の書き方の検出 |
| `Mapping`（5件） | 例の対応表は通る。番号のずれは `ARM_MISMATCH` でその文の全目標。向きの入れ替えは対応の検査では見つからない。欠けた向き、文の `line` の目標の欠落は `DECISION_INCOMPLETE`、測定にない点は `TARGET_NOT_FOUND` |
| `Monitors`（8件） | 監視の cover は `endmodule` の行に入り、他の行は動かない。注釈や文字列の中の `module`・`endmodule` には入れない。作った監視の実行で、例は `CONSISTENT`、向きの入れ替えは分岐の全目標が `TARGET_COUNT_MISMATCH`、元の点の回数が変われば `MONITOR_CHANGED_DESIGN`、`unr_x_` が成り立てば、その文と向きと代入文が `DECISION_VIOLATED`、実行できなければ `NOT_RUN` |
| `RealMonitors`（2件） | `KIRIMASIM` を指定したときだけ。実行し直した出力が固定入力と同じ。実際に監視を加えて、例と狭い目標は通り、入れ替えと番号のずれは通らない |
| `CaseC01`（7件） | C01。[C01 の回路](fixtures/u3a/c01)（`en` が偽のときの入れ子の `if`、同じ行の2つの代入、`default` を書いた `case`）の18目標の回数が、固定入力と手で写したモデルで一致。`scan` で7点とも `MISS`。`case` の項目の番号を入れ替えると `ARM_MISMATCH`、`default` を外すと `DECISION_INCOMPLETE`。文の列と `case` の網羅・排他の監視（4つの向き、6つの組）。分岐の目標は `if` 文か `case` 文（`unique`・`priority` を含む）の位置だけで、`?:` の条件の位置や注釈の中の `if` は違う。文はモジュールの直下の手続きのブロックの中だけ（generate、関数、名前を宣言するブロックの中は `SCOPE_NOT_SUPPORTED`） |
| `RealCaseC01`（9件） | `KIRIMASIM` を指定したときだけ。`CaseC01` に加えて、実行し直した出力が固定入力と同じ。実際に監視を加えて、例は通り、項目0と1の条件の入れ替えは通らない |

2026年12月14日に、kirimasim main の b88a32a6 の作業用ビルドで合格しました。

## U3b の試験

`test_u3b.py` は、計画の対応表（`code_targets`）による行・分岐の探索と、元の DUT の `count` による再生を確かめます。偽のフォーク・独自版は監視の cover をすべて報告し、基準回路では状態 `10` の真側と代入文（`unr_t_if_10_true`、`unr_t_seen10_set`）にサンプル2で、L0 では `if (en)` の真側と2つの代入にサンプル0で到達します（`covered` で足せます）。偽の kirimasim は、監視の条件を FSM のサンプルで評価して回数を書き、`--code-coverage` の再生では `always_ff` の中のコードの点を数えます。

| クラス | 確かめること |
|---|---|
| `Search`（5件） | C09。深さ3で `seen10` の2点が `REACHABLE`（サンプル2、`count` は2回で0、3回で1、再生は `--code-coverage=<種類>`）、`seen11` の2点が `INCONCLUSIVE`。深さ2は4点とも `INCONCLUSIVE`。検証器は `evidence/targets/dut.sv` を探し、再生は元の DUT。対応表がなければ `NO_FORMAL_TARGET`、対応表にない点も `NO_FORMAL_TARGET`。`formal.json` に `reached` |
| `WrongTables`（5件） | 番号のずれ（`ARM_MISMATCH`）、向きの入れ替え（`seen10` の2点は代入文と親の向きの一致の監視で `DECISION_VIOLATED`、`seen11_branch` は `TARGET_COUNT_MISMATCH`）、狭い目標（検証器が `unr_x_if_10` と `unr_x_seen10_set` に到達して、到達例を再生できる代入文も `DECISION_VIOLATED`）、代入文の監視だけの到達（親の文の下の目標をすべて使わない）は `MAPPING_ERROR`。別の DUT の対応表は終了2で何も書かない |
| `Replay`（4件） | C10。到達時点のずれは `ERROR`（`REACH_TIME_MISMATCH`）、再生で対応する点が2つあれば `REPLAY_POINT_AMBIGUOUS`、向きが違えば `REPLAY_ARM_MISMATCH`。報告に監視がなければ `PROPERTY_INVENTORY_MISMATCH` |
| `Mixed`（1件） | L0 の cover と `if (en)` の点を混ぜた計画（[targets-fsm.json](fixtures/u3b/targets-fsm.json)）。cover の判定は U1 のまま、コードの点はサンプル0で `REACHABLE`。検証器はそれぞれ1回 |
| `ReachTime`（3件） | `check_code_reach_time` の単体試験 |
| `RealSearch`、`RealMixed`（3件） | `FORK` と `KIRIMASIM`（`NATIVE` があれば両方式も）を指定したときだけ。C09、狭い目標、混在の計画を実際のツールで |

2026年12月14日に、フォーク 2e6dd928、独自版 78069b3、kirimasim main の b88a32a6 の作業用ビルドで合格しました。

## U3c の試験

`test_u3c.py` は、行・分岐の目標の証明と、目標と元の測定点の対応の錨（仕様第7節の U3c）を確かめます。計画は [plan-proof.json](../docs/example-u3/plan-proof.json)（`idle` と、回数を比べる2つ目の実行 `drive`）です。偽のシェルは `endmodule` の行の監視も cover として答え、状態 `11` の目標（`unr_t_if_11_true`、`unr_t_seen11_set`）と構造の監視 `unr_x_` をすべて到達不能、他の目標を到達とします。

| クラス | 確かめること |
|---|---|
| `Proven`（5件） | C11。`seen11` の2点が `UNREACHABLE` で候補2件（`exclude_draft` に位置・`ordinal`・`arm`、`target`、`table`、`structure`、目標と錨の監視の証明書のハッシュ）。シェルは1回で、検証器と同じ写しを証明する。2つ目の実行の監視は `monitors-2`。証明書がなければ `NO_CERTIFICATE`。C12 の基準再実行なし・4値との差・波形との不一致は候補0件 |
| `Anchoring`（8件） | 回数を1つの実行でしか比べていない、構造の監視の証明書がない・決着しない、`parent` がなく根の文の条件が `1'b1` でない、行か分岐の目標の到達例の再生で回数が合わない（行と分岐の両方の点が止まる）、シェルだけが到達し何も確かめていない目標がある（錨 (b2)）、のどれでも `MAPPING_NOT_PROVEN`。検査器が監視の証明書を認めなければ `CERTIFICATE_INVALID` |
| `FourState`（1件） | DUT に X のリテラルがあれば、コードの点は `UNREACHABLE` のまま候補0件（`FOUR_STATE_GAP`） |
| `Contradictions`（6件） | シェルが構造の監視に到達したら `DECISION_VIOLATED`。C12 の文ごと入れ替えた対応表は `drive` の回数で `MAPPING_ERROR`、`drive` がなければ再生の食い違いと錨で `UNREACHABLE` にしない。`idle` をもう一度流した同じ回数の実行と `seen10` の2点だけでも、錨 (b2) で `UNREACHABLE` にしない。既達の点の目標の到達不能は所見、`code_target_runs` で到達した計画の点なら `DISAGREEMENT` |
| `Changes`（3件） | C12。生成器の版や目標を変えると、証明の場所・run_key・対応表のハッシュが変わり、シェルを動かし直す。測定定義の違う対応表は終了2 |
| `Plans`（3件） | `code_target_runs` の検査（`code_targets` なし、違う設計の実行、同じファイル） |
| `Assumptions`（1件） | C12 の P08。L0 の `fsm.sv` に `en=0` の仮定を足し、`cp_10` を必須動作にすると、cover の点が `OVERCONSTRAINED`。コードの点は `drive`（`code_target_runs`）で到達しているので `DISAGREEMENT`（偽の kirimasim は仮定を検査しない。実際の本体なら `drive` の実行が仮定に反して断られる） |
| `Real`（18件） | `FORK`、`KIRIMASIM`、`PROOF_TOOLS`（`NATIVE` があれば両方式）を指定したときだけ。生成器を使う11件は `UNR_TARGETS` も必要。C11、1つの実行、入れ替えた対応表（`drive` あり・なし・同じ回数の2つ目の実行）を実際のツールで。C01 の回路では、入れ子の真側・その代入・`default`・その代入が `UNREACHABLE`（候補4件）、`default` と項目2の条件を入れ替えると到達不能は出ず終了2 |

2026年12月14日に、フォーク 2e6dd928 と同梱の上流シェル、独自版 78069b3、検査器の固定版、kirimasim main の b88a32a6 の作業用ビルドで合格しました。

## U4a の試験

`test_u4a.py` は、トグルの目標の探索・再生・証明（仕様第7節の U4a、受け入れ試験 C02、C07、C13）を確かめます。計画は [plan-toggle.json](../docs/example-u3/plan-toggle.json)（`idle` と2つ目の実行 `drive`、`--code-coverage=toggle`）、対応表は [targets-toggle.json](../docs/example-u3/targets-toggle.json) です。偽の kirimasim は基準回路のレジスタのトグルを FSM のサンプルで数え、トグルの監視の影のレジスタを連続するサンプルで評価します。偽のシェルは `seen10` の `fall@0` と `seen11` の2方向の目標を到達不能と答えます。

| クラス | 確かめること |
|---|---|
| `Table`（7件） | 対応表のトグルの形（`code-2` だけ、`arm`、添字のない `signal`、`parent` なし）、ビットを最下位ビットからの位置で読む監視の文（`((q) >> 3) & 1'b1`）、レジスタの検査（ポート、代入の種類と場所、`force`・`++`・`.*`、構造体のメンバー・入れ子の括弧・連結・呼び出しの引数・ポートの接続への書き込み、文字列の中の `endmodule` や `//`、関数・generate の中、遅延、他のイベント。読むだけの使い方・比較・注釈は通る）、宣言がモジュールの直下にあること（generate の中の同じ名前）、宣言との照合 |
| `Toggles`（9件） | C13。`seen10_rise` が `REACHABLE`（再生で `rise@0` の回数が2回で0、3回で1）、他の3点が `UNREACHABLE` で候補3件（トグルの監視の証明書と試験を流した写しを証拠に持つ）、`en` は `NO_FORMAL_TARGET`。シェルは2回（探す写しと、影のレジスタのある写し）。探索だけなら未決着。C07 の誤った目標（回数で種類全体が `MAPPING_ERROR`、1つ遅い立ち上がり）。シェルがトグルの監視に到達すれば `DECISION_VIOLATED`、監視が決着しなければ `MAPPING_NOT_PROVEN`、1つの実行だけでも同じ。入力の目標は `TOGGLE_NOT_EDGE_SAMPLED`。`drive` で到達した点の到達不能の証明は `DISAGREEMENT` |
| `Real`（6件） | `FORK`、`KIRIMASIM`、`PROOF_TOOLS` を指定したときだけ。C13（証明あり・なし）、C07、C02（[c02 の回路](fixtures/u4a/c02)を kirimasim で実行し、同じ時刻で戻るパルス・逆向きのビット・X からの変化の回数を本体の測定と照合）、[offsets の回路](fixtures/u4a/offsets)（`logic [4:3]` と `byte` のトグルが到達し、到達不能の2点が候補。`[0:1]` にして添字で書いた条件は `MAPPING_ERROR`） |

2026年12月14日に、U3c と同じ版の実ツールで合格しました。

## RTL の文字列の読み取りの試験

`test_rtl.py` は、対応表の検査が使う DUT の文字列の読み取り（`kirimasim_unr/rtl.py`）を確かめます。読めないものは断り、読めたものだけを受け付けるので、断る側と受け付ける側の両方を固定します。

| クラス | 確かめること |
|---|---|
| `Blank`（1件） | 注釈と文字列の中身を空白にし、位置と改行を保つ |
| `Items`（6件） | モジュールの項目（宣言、`assign`、手続きのブロックとそのイベント制御、`if`-`else` の続く文、属性）、generate・関数・タスク・プロパティの構文、文の読み飛ばし（ラベル、`unique case`、`for`、即時の `assert`）、ブロックの中の宣言（`logic`、ユーザーの型、パッケージの型、パックした次元、`automatic`、`var`）と文の区別、入れ子のモジュール・クラス・閉じない括弧やブロックを断る。バイト単位の列から位置を求める |
| `Uses`（3件） | 名前の使われ方。読むだけ（右辺、比較、連結、添字、条件、`case`、イベント、`$past`、assert、宣言の初期値）、別の名前（メンバー、パッケージ、インスタンスのポート名）、書く（左辺、添字・メンバー・連結・ストリーミングの左辺、`+=`、`++`、呼び出しの引数、`$readmemh`、位置・名前・省略形のポート接続、`for` の見出し、`case` のラベル）。トップの名前か `$root` から始まる階層名は、この信号とみなす |

## U1d の試験

`test_u1d.py` は、偽の検証器と偽の kirimasim で、`analyze --regress-out` が書く回帰向けの `formal.json` を確かめます（受け入れ試験 R01、R02）。

| クラス | 確かめること |
|---|---|
| `R01Statuses`（5件） | フォーク単独の深さ3で `state_10` が `reached`（深さ、エンジン、秒数、`out/` からの相対の再生の波形）、`state_11` が `unknown`。両方式では `state_11` が深さ3の `unreached`（エンジン `native`）。フォークに到達例がなければ独自版の再生の波形。時間切れは `timeout`、`DISAGREEMENT` は `error`、既達の点は `unknown`。道具の一覧。指定しなければ書かない |
| `R01Refused`（3件） | `--regress-out` がない、出力先がその下にない、ID が回帰のチェックの名前にならない（101文字）なら、終了2で何も書かず、検証器も起動しない |
| `R02SameAsReport` | 証明で `UNREACHABLE` になり候補が出た実行でも、チェックの名前と順序は `report.json` と同じで、`state_11` は探索の答え（`unreached`）。証明・候補・除外の語を書かない |
| `R01RegressReader` | `REGRESS` に M8 のある kirimasim-regress（main の 0ff3547 以降。[PR #2](https://github.com/kurochan001/kirimasim-regress/pull/2) の d9702782 と同じツリー）のチェックアウトを指定したときだけ。回帰の試行の `out/` の下に出力し、回帰の `run/formal.py` で読み、`reached` と `min_depth` 3 の `unreached` の規則が合格、`min_depth` 4 なら不合格、`min_depth` のない `unreached` の規則は回帰の計画が拒む |

2026年12月14日に、PR #2 の d9702782 の `run/formal.py` で合格しました。同じ日にマージされた後の `main`（1ecc11f）でも、10件すべてが通りました。実ツールでは `test_example_formal.py` の B02 が `--regress-out` を付けて `formal.json` の状態とトレースを確かめます。

```bash
REGRESS=/path/to/kirimasim-regress ./check.sh
```

## 計画と設計の照合の試験

`test_inspect.py` は、偽の kirimasim の `inspect` で、受け入れ試験 I01〜I06（`analyze` が `kirimasim inspect` で計画をインスタンスと DUT 単独の展開に照らすこと）を確かめます。偽の kirimasim はソースの ANSI のポート宣言から照会の出力を作り、`FAKE_KIRIMASIM` の `inspect_exit`、`inspect_definition`、`inspect_file`、`inspect_ports`、`inspect_parameters` で1か所ずつ変えられます。`inspect_children` は、`--depth=all` の照会に下位のインスタンス（`defparam` の届いた `u`、`bind` の `c` など）を加えます。照会は `FAKE_KIRIMASIM_LOG` に `-inspect` を付けたファイルに記録します。B13 と P13 の一部は、`inspect_exit` で照会を止めて、照会できない本体での振る舞いを確かめます。

## generate ブロックの中のプロパティの試験

`test_generate.py` は、受け入れ試験 B17（`counts[2].cp` のような階層のある名前）を確かめます。

| 試験 | 確かめること |
|---|---|
| `Names` | 計画と報告で受け付ける名前と、受け付けない名前（`counts[2]`、`counts[02].cp`、`a..b` など） |
| `Block`（4件） | DUT の文字列で、cover がトップの generate ブロックの中にあり、クロックがトップの入力ポートだと言えるかの検査。ブロックの中のクロックと同じ名前の宣言、マクロ、`import`、下の階層のモジュールは断る |
| `Reports`（7件） | 偽のツールで、例題に generate と下の階層の cover を足す。例題の2点の答えは変わらない。検証器とシェルの一覧の欠け・余りは `PROPERTY_INVENTORY_MISMATCH`。テストベンチの `bind` の cover は一覧から除き、必須の cover にもできない。既達の cover の到達不能は、階層があっても所見になる。下の階層の対象は `SCOPE_NOT_SUPPORTED` |
| `Real`（3件） | `KIRIMASIM`、`FORK`、`NATIVE`、`PROOF_TOOLS` を指定したときだけ。[fixtures/generate](fixtures/generate) の4つの cover を独自版で探し、上流シェルで証明する。繰り返しの3回目は `REACHABLE`、4回目は `UNREACHABLE` で候補になる。繰り返しの中の仮定を1つずつ外す証明と、計画に書き漏らした仮定も確かめる |

## U3 の入口の試験

`test_u3.py` は、例題を `--code-coverage=line,branch` で実行した[固定入力](fixtures/README.md)と [plan-code.json](../docs/example/plan-code.json) で、`scan` がコードカバレッジの行と分岐を読んで分類することを確かめます（受け入れ試験 E01〜E05）。トグルの読み取り試験（U4 の入口）は E06 です。

| クラス | 確かめること |
|---|---|
| `Scan` | E01、E03、E06。`idle` と `drive` の分類、カウンター `{"count": n}`、計画外の件数、`--coverage-scope` の実行、未計測の点（`UNMEASURED`）、`toggle` を含む `code-2` の実行（U4 の入口。`toggle` の点も回数で分類し、計画とカバレッジの `arm` は `rise@<ビット>`・`fall@<ビット>`、未計測の宣言は空）、cover の点のキーが U0 と同じこと |
| `Mapping` | E02。番号・列・インスタンス・種類・`arm` の違い、`code` のない実行、ファイル番号だけの違い |
| `Rejected` | E04。計画と入力の不備（11種）、範囲と種類の食い違い |
| `Analyze`、`MixedAnalyze` | E05。コードの点だけの計画は検証器を起動せず、未達の行と分岐は `NO_FORMAL_TARGET`。cover と混ぜた計画では、偽の検証器が cover だけを1回ずつ探す |
| `RealKirimasim` | `KIRIMASIM` を指定したときだけ。例題をコードカバレッジ付きで実行して固定入力と照合し、`scan` と基準再実行（`code` の比較）を確かめる。`toggle` を計測できる本体（main 93613a0b 以降）では `toggle` の点も確かめる（E06） |

2026年12月14日に、kirimasim 0.6.1 の 7576f3bf（P12 M2 まで。`toggle` の試験は skip）と main の 93613a0b（P12 M3 まで）で合格しました。どちらの実出力も固定入力と `tool` と `timing` 以外が同じでした。

## 偽の検証器とシミュレータ

`AnalyzeCase`（[support.py](support.py)）は、一時ディレクトリに `kirimasim-formal`、`informal`、`kirimasim-formal-native`、`kirimasim` の実行ファイルを作り、環境変数 `FORK`、`NATIVE`、`KIRIMASIM` でそれを指定します。中身は次の3つの Python スクリプトです。

| ファイル | 動作 |
|---|---|
| [fakes/fake_fork.py](fakes/fake_fork.py) | 例題について実際のフォークと同じ答えを返します。深さ3以上で `cp_10` がサンプル2で `COVERED`（到達例は[例題の3サンプルから作るテスト用 VCD](fixtures/u1/README.md)）、`cp_11` は `INCONCLUSIVE`、終了4です。環境変数 `FAKE_FORK` の JSON で、報告・到達例・終了値などを1か所ずつ壊せます |
| [fakes/fake_native.py](fakes/fake_native.py) | 例題について実際の独自版と同じ答えを返します。深さ3以上で `cp_10` がサンプル2で `COVERED`（`trace` の `en` は 1、1、0）、`cp_11` は `NOT_REACHED`、終了4です。深さ2では2点とも `NOT_REACHED` です。範囲外の入力は、実物と同じく出力先を作らずに終了2にできます。`FAKE_NATIVE` の JSON で報告などを壊せます |
| [fakes/fake_kirimasim.py](fakes/fake_kirimasim.py) | 再生では、生成されたテストベンチを読み、例題の FSM を手書きした4値のモデルで動かして、kirimasim の形式の結果・カバレッジ・波形を書きます。宣言初期値のない DUT は X から始まり、`1'bx` の代入も X にします。基準再実行では L0 の固定入力を写し、ソースが例題と違えば `design` を変えます。`inspect` では、ソースの ANSI のポート宣言から `kirimasim.introspect/1` を書きます。`--dump-sir=1` には中身のない設計を答え、`sir` と `sir_exit` で変えられます。`FAKE_KIRIMASIM` の JSON で成功数や警告、照会の答えなどを変えられます |

どちらも起動のたびに引数を記録するので、試験は起動の回数と引数も確かめます。

## 実際の検証器で確かめる試験

`test_example_formal.py` は、環境変数 `FORK` にフォークの `kirimasim-formal`（同じディレクトリに `informal`）、`KIRIMASIM` に kirimasim 0.6.1 を指定したときだけ実行します。例題で B01・B02・B15 を、[手書きの4つの変種](fixtures/u1/README.md)で B08（仮定の矛盾）、B10（assert の違反）、B11（明示的な X）、B12（初期値なし）を確かめます。さらに `NATIVE` に独自版の `kirimasim-formal-native` を指定すると、同じ6件を両方式でも確かめます。2026年12月14日に、フォーク 2e6dd928、独自版（ソース 78069b3）、kirimasim 0.6.1 の 7576f3bf で12件とも合格しました。

```bash
FORK=/path/to/kirimasim-formal NATIVE=/path/to/kirimasim-formal-native KIRIMASIM=/path/to/kirimasim ./check.sh
```

`test_example_counter.py` は、[使い方の手引き](../docs/user-guide.ja.md)の例を確かめます。計画と対応表が DUT に合うことは、ツールなしで調べます。`FORK`、`NATIVE`、`KIRIMASIM`、`PROOF_TOOLS` をすべて指定すると、手引きの結果と「条件を変えたときの答え」の表も確かめます。DUT を変えたら、対応表を作り直してください。

## 実際の kirimasim で確かめる試験

`test_example_kirimasim.py` は、環境変数 `KIRIMASIM` に kirimasim 0.6.1 の実行ファイルを指定したときだけ実行します。例題の手順1を一時ディレクトリで実行し、[確認記録](../docs/example/README.md#確認記録)と照合してから、実出力で S01・S02 を確かめます。指定がないときは「未実施」として skip します。2026年12月13日に kirimasim 0.6.1 の 1210d784、64047b27、7576f3bf で3件とも合格しました。

```bash
KIRIMASIM=/path/to/kirimasim ./check.sh
```

`runs/example` に手順1の実出力があるときは、`check.sh` の例題の scan もその実出力を使います。

## 自動化していない試験: S11 のキーボードからの割り込み

自動試験は、出力ファイルを書く直前に scan が自分に SIGINT を送ります。キーボードの Ctrl-C は、1秒もかからない scan の書き込み中に合わせられないため自動化していません。手動では、`report.json` を書く前に30秒待つようにして実行し、その間に Ctrl-C を押します。

```bash
python3 -c '
import sys, time
from kirimasim_unr import cli, report
real_write = report.write_file
def slow_write(path, data):
    if path.name == "report.json":
        print("report.json の前で30秒待ちます。Ctrl-C を押してください", file=sys.stderr, flush=True)
        time.sleep(30)
    real_write(path, data)
report.write_file = slow_write
sys.exit(cli.main(sys.argv[1:]))
' scan docs/example/plan.json --out runs/s11-manual
echo "終了値 $?"          # 130
ls runs/s11-manual        # points.json だけ。manifest.json はない
```

例題の `runs/example` が必要です（ない場合は `tests/fixtures/l0` の4ファイルを `runs/example` に複製します）。2026年12月13日に、同じ手順を外部から SIGINT を送って確かめました。

## 式・状態の生成と証明用モデルの縮小

本体の開発版 0.3 を使うときは上の環境変数のほかに `UNR_TARGETS` と `UNR_TARGETS_SOURCE` を指定します。テストは [U4 の例](../docs/example-u4/README.md)の計画を一時ディレクトリで実行します。

```bash
export UNR_TARGETS="$PWD/../kirimasim/build/release/src/driver/unr-targets"
export UNR_TARGETS_SOURCE="$PWD/../kirimasim/src/targets/producer.cpp"
PYTHONPATH=tests python3 -m unittest -v test_target_runs test_inventory test_u4b test_u4c
```

- `test_target_runs` は同じ測定をコピーした2回目と、追加の実行でだけ条件が外れる例を検査します。
- `test_u4b` は論理積と論理和を代入と条件文に使い、0・1・X・Z の全組み合わせと乱数を流して全11点を照合します。測定だけでは見分けられない項の差し替えと再生成できない場合も検査します。
- `test_u4c` は初期値、保持、上書き、X での偽側、数値順の状態、同じ回数の遷移を入れ替えた例を検査します。式と FSM はどちらも証明の有無による差と両検証器での初回到達時点を検査します。
- `test_inventory` は縮小された証明モデルと、設計全体の入力・状態の情報を組み合わせる検査です。入力や仮定が欠けたときと、制限時間内に情報を取得できないときも候補が出ないことを確かめます。
