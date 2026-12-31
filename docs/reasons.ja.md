# 理由コード一覧

2026年12月23日 · [使い方の手引き](user-guide.ja.md) · [用語集](glossary.ja.md) · [FAQ](faq.ja.md) · [要求・動作仕様](spec.ja.md)

`report.json` に出る理由（`reason`）の意味と、次にすることの一覧です。各点の `message` には、信号名や行番号を含む具体的な説明があります。先にそちらを読み、足りないときにこの一覧を引いてください。

[見る場所](#見る場所) · [正常な答え](#正常な答え) · [計画とカバレッジの照合](#計画とカバレッジの照合) · [対応範囲の外](#対応範囲の外) · [対応表の検査](#対応表の検査) · [到達例の探索](#到達例の探索) · [到達例の検査と再生](#到達例の検査と再生) · [到達不能の証明](#到達不能の証明) · [独自版の帰納的検査](#独自版の帰納的検査) · [候補にしない理由](#候補にしない理由) · [2値のモデルとの差](#2値のモデルとの差) · [警告](#警告) · [記録の中の状態](#記録の中の状態)

## 見る場所

| 知りたいこと | `report.json` の場所 |
|---|---|
| 点の判定と理由 | `results[].verdict`、`reason`、`message` |
| 検証器ごとの答え | `results[].backends` |
| 証明が判定を決めた点の、探索の答え | `results[].search` |
| 判定を変えなかった別の問題 | `results[].notices` |
| `UNREACHABLE` なのに候補でない理由 | `results[].withheld` |
| DUT の `assert` の違反など | `analysis.findings` |

1つの点の終了値は、下の表の値です。`notices` があると、その分だけ重くなることがあります。全体の終了値は、点の中で最も重いものです（重い順に 3、2、4、0）。

計画や入力の形が誤っているときは、理由コードを出さず、標準エラーに原因を書いて終了値2で止まります。出力先は作りません。

## 正常な答え

| 理由 | 判定 | 終了値 | 意味 |
|---|---|---:|---|
| `SCAN_ONLY` | `NOT_RUN` | 0 | `scan` が既達か未達に分けました。探索はしていません |
| `ALREADY_HIT` | `NOT_RUN` | 0 | 既達なので、`analyze` は探しません |
| `WITNESS_REPLAYED` | `REACHABLE` | 0 | 到達例を元の DUT で再生し、到達する時点も確かめました |
| `CERTIFICATE_CHECKED` | `UNREACHABLE` | 0 | 到達不能の証明書を、独立の検査器で確かめました |

## 計画とカバレッジの照合

| 理由 | 判定 | 終了値 | 意味 | 次にすること |
|---|---|---:|---|---|
| `NO_ATTEMPT` | `NOT_RUN` | 4 | cover を一度も調べていません | クロック、無効化、実行時間、計測の設定を確かめる |
| `NOT_FOUND` | `MAPPING_ERROR` | 2 | カバレッジに計画の点がありません | 名前と位置を写し直す。コードの点なら `--code-coverage` の種類も確かめる |
| `KIND_MISMATCH` | `MAPPING_ERROR` | 2 | 同じ名前の点がありますが、種類が違います | 計画の `kind` を直す |
| `SOURCE_MISMATCH` | `MAPPING_ERROR` | 2 | ファイル、行、列のどれかが違います | 新しいカバレッジから `source` を写し直す |
| `ARM_MISMATCH` | `MAPPING_ERROR` | 2 | 位置と番号は合いますが、方向が違います | `ordinal` と `arm` を組で写し直す |
| `DUPLICATE_NAME` | `MAPPING_ERROR` | 2 | 当てはまる行が2つ以上あります | 名前の重複をなくす。ファイルが違うだけなら `source_names` を書く |
| `BIN_DEFINITION_MISMATCH` | `MAPPING_ERROR` | 2 | bin の型、名前、必要回数や項目の一覧が合いません | 同じ実行の `instances` と `points` を確認する |
| `DEFAULT_BIN` | `UNSUPPORTED` | 4 | default bin は割合の分母に入りません | ヒット数は参考にする |
| `UNSUPPORTED_KIND` | `UNSUPPORTED` | 4 | `cover sequence` や `bin` を指定しない従来の bin・cross などです | [名前と番号を指定できる bin](example-u5/README.md) は計画を更新する |
| `UNMEASURED` | `UNSUPPORTED` | 4 | kirimasim が数えない点です（宣言の初期化、ビンが残らない項目の `no-bins` など） | `message` にある kirimasim の理由を見る |

## 対応範囲の外

判定はどれも `UNSUPPORTED`、終了値は4です。検証器を起動する前に決まります。

| 理由 | 意味 | 次にすること |
|---|---|---|
| `BIN_INSTANCE_UNCONFIRMED` | 元の測定のインスタンスと DUT 単独の情報を照合できません | `kirimasim inspect` の実行結果と [U5 の再生手順](example-u5/README.md)を確認する |
| `NO_FORMAL_TARGET` | コードの点に対応表がないか、対応表にその点がありません。機能 bin・cross に探索条件がありません | 機能 bin は[探索条件](example-u5/plan-search.json)を指定する。コードの点は `unr-targets` で対応表を作る。式・FSM は[種類を明示した計画](example-u4/README.md)を使う。`always_comb` 内の点は対象外 |
| `FOUR_STATE_ONLY` | 式の項の区分が X・Z のあるときだけ成立します | 4値シミュレーションで確認する |
| `FSM_UNCLASSIFIED` | 状態・遷移の `unknown` または `other` です | 初期値と実際の状態の変化を波形で調べる |
| `FSM_NOT_EDGE_SAMPLED` | 状態レジスタが立ち上がりの間に変わる可能性があります | レジスタの宣言位置と全代入のイベントを確認する |
| `SOURCE_NOT_SELF_CONTAINED` | DUT が `` `include `` で別のファイルを読みます | 1つのファイルにまとめる |
| `SOURCE_NOT_IN_DUT` | 点が `formal.source` とは別のファイルにあります | DUT のファイルにある点を選ぶ |
| `CLOCK_NOT_SUPPORTED` | `posedge clk` 以外のイベントで動く部分があります。非同期リセットも含みます。generate の中の cover では、ブロックの中に `clk` という名前の宣言があるか、ないと確かめられないときも出ます | 対応外。同期リセットの設計なら、クロックを名前で書いているか確かめる |
| `COVER_NOT_SINGLE_SAMPLE` | cover の条件が、1つのサンプルでは決まらないか、確かめられません | `##`、`\|->`、`$past`、関数、名前付きの sequence を使わない形に書き直す |
| `PORT_NOT_SUPPORTED` | 再生で駆動できない入力があります（`inout`、interface など） | 対応外。ビットのベクターの入力にした写しで調べる |
| `HIERARCHY_DIFFERS` | テストベンチの中と DUT 単独で、下の階層が違います。入力だけの `bind` は、観測とみなして許します | DUT の外から階層を変えない構成で流す |
| `PARAMETERS_OVERRIDDEN` | テストベンチが、パラメーターを DUT の既定値と違う値にしています | 調べたい値を既定値にした DUT で流す |
| `TARGET_PARAMETERS_UNCONFIRMED` | 対応表に記録した既定値を確認できないか、同じ値の上書きがあります | `inspect` を使える本体で、上書きを外して測定し、同じ DUT から対応表を作り直す |
| `CONDITIONAL_NOT_SUPPORTED` | 分岐の点が `if` 文でも `case` 文でもありません（`?:` など） | `if` に書き直すか、未達のまま残す |
| `SCOPE_NOT_SUPPORTED` | 行・分岐の文が、トップのモジュール直下の手続きブロックにありません（generate の中など）。cover なら、トップの generate ブロックの中にあると確かめられません（下の階層のインスタンスの中など） | 対応外。下の階層の cover は、そのモジュールを `formal.top` にして調べる |
| `TOGGLE_NOT_EDGE_SAMPLED` | トグルの信号が、クロックで更新するレジスタだと確かめられません | 入力、`assign` のネット、組み合わせの信号は対応外 |

## 対応表の検査

判定はどれも `MAPPING_ERROR`、終了値は2です。生成器で作り直すと直ることが多く、直らなければ生成器か手書きの対応表の誤りです。`NO_FORMAL_TARGET` は上の表、位置と方向の食い違い（`SOURCE_MISMATCH`、`ARM_MISMATCH`、`DUPLICATE_NAME`）は照合の表と同じ意味です。

| 理由 | 意味 | 次にすること |
|---|---|---|
| `TARGET_NOT_FOUND` | 対応表の目標に当たる測定点が、カバレッジにありません | DUT と `--code-coverage` の種類が、対応表と合っているか確かめる |
| `DECISION_INCOMPLETE` | 分岐の向きが足りないか、分岐文そのものの行の目標がありません | 暗黙の `else` と `default` も含めて書く |
| `TARGET_COUNT_MISMATCH` | 目標が成り立った回数と、測定点の回数が違います | `analysis.targets` で合わない点を調べる。条件が誤っているか、入力の X で条件が X になっています |
| `DECISION_VIOLATED` | 分岐の向きが重なる、足りない、または囲む向きと条件が合わない状態に、検証器が到達しました | 対応表の条件を直す |
| `MONITOR_CHANGED_DESIGN` | 監視を加えたら、元の測定点の回数が変わりました | 監視と名前が衝突していないか調べる。再現するなら UNR の不具合として報告する |

## 到達例の探索

| 理由 | 判定 | 終了値 | 意味 | 次にすること |
|---|---|---:|---|---|
| `NOT_REACHED_WITHIN_DEPTH` | `INCONCLUSIVE` | 4 | 独自版が、深さまでのすべてのサンプルを調べ終えました。その先は分かりません | `depth` を上げるか、`proof` を加える |
| `NO_WITNESS_WITHIN_BUDGET` | `INCONCLUSIVE` | 4 | 到達例がありません。深さまで調べ終えたのか、内部の時間制限で止まったのかは区別できません | 独自版も使う。`proof` を加える |
| `TIMEOUT` | `INCONCLUSIVE` | 4 | `formal.timeout_s` で止めました | 時間を延ばす。設計を小さくする |
| `BACKEND_REJECTED_INPUT` | `UNSUPPORTED` | 4 | 検証器が DUT を受け付けません | `evidence/` の `stderr.txt` で構文を調べる。もう一方の検証器も試す |
| `LEGAL_PATHS_END` | `INCONSISTENT` | 2 | 仮定を満たす経路が、途中で途切れます | 仮定どうしの矛盾を直す |
| `WITNESS_AGAINST_BOUNDED_MISS` | `DISAGREEMENT` | 3 | 一方の到達例は再生できましたが、もう一方は同じ深さで「届かない」と答えました | 証拠を残し、検証器の不具合として調べる |
| `BACKEND_FAILED` | `ERROR` | 3 | 検証器が異常終了しました | `stderr.txt` を見る。フォークの `unexpected hierarchy` は、generate ブロックか下の階層にプロパティがあるときに出ます。[`backends` を `["native"]` にする](user-guide.ja.md#cover-property-を調べる) |
| `REPORT_MISSING`、`REPORT_INVALID` | `ERROR` | 3 | 検証器の報告がないか、形が違います | 検証器の版を確かめる |
| `ASSUMPTIONS_MISMATCH` | `ERROR` | 3 | 検証器が使った仮定と、計画の `assumptions` が違います | DUT の仮定をすべて計画に書く |
| `PROPERTY_INVENTORY_MISMATCH` | `ERROR` | 3 | 検証器の cover の一覧が、カバレッジと違います | DUT とカバレッジの組み合わせを確かめる |
| `INPUT_CHANGED` | `ERROR` | 3 | 実行中に DUT が書き換わりました | 編集を終えてから流し直す |
| `EVIDENCE_UNSAFE` | `ERROR` | 3 | 検証器の出力先に、リンクや特殊ファイルがありました | 検証器と出力先を確かめる |

`ASSUMPTIONS_MISMATCH` から `EVIDENCE_UNSAFE` までは、証明の実行でも同じ意味で出ます。1回の実行全体の問題なので、その実行で調べた点すべてに付きます。

## 到達例の検査と再生

| 理由 | 判定 | 終了値 | 意味 | 次にすること |
|---|---|---:|---|---|
| `WITNESS_NEEDS_INITIAL_STATE` | `INCONCLUSIVE` | 4 | 到達例が未初期化の状態に依存しています。時点0で仮定が X になる場合もあります | [リセットの仮定](user-guide.ja.md#リセットで初期化する設計)と、初期化後に cover が有効になることを確認する |
| `FOUR_STATE_DIFFERENCE` | `UNSUPPORTED` | 4 | 再生で0か1が X・Z になったか、独自版が `unknown_reads` を報告しました | 指摘されたサンプルの未初期化の読み出し、未接続信号、実行順序を調べる |
| `FORMAL_INPUTS_MISMATCH` | `MAPPING_ERROR` | 2 | `formal.inputs` が DUT の入力と合いません | 名前と幅を直す |
| `REPLAY_POINT_NOT_FOUND`、`REPLAY_POINT_AMBIGUOUS`、`REPLAY_ARM_MISMATCH` | `MAPPING_ERROR` | 2 | 再生のカバレッジで、元の行・分岐・トグルの点を1つに決められません | 対応表と DUT の組み合わせを確かめる |
| `WITNESS_MISSING`、`WITNESS_OUTSIDE`、`WITNESS_INVALID` | `ERROR` | 3 | 到達例のファイルがない、出力先の外を指す、または形が違います | 検証器の版を確かめる |
| `WITNESS_VIOLATES_ASSUMPTION` | `ERROR` | 3 | 再生で仮定が失敗し、時点0の初期値依存とも確認できません | 仮定の有効条件と再生波形を照合する |
| `REPLAY_FAILED`、`REPLAY_WARNINGS` | `ERROR` | 3 | 再生が正常に終わらないか、警告が出ました | `replay/replay-N/stderr.txt` を見る |
| `REPLAY_SIGNAL_MISSING` | `ERROR` | 3 | 到達例にある信号が、再生の波形にありません | ベクターの一部だけを書く設計で起こる既知の制限です |
| `REPLAY_MISMATCH` | `ERROR` | 3 | 同じサンプルの値が、0と1で食い違います | `check.json` の `states` で、最初に食い違う信号を調べる |
| `REACH_TIME_MISMATCH` | `ERROR` | 3 | 到達例が示すサンプルで、点の回数が0から1になりません | 対応表の条件か、検証器の答えを疑う |

再生の手順は[内部構造の「再生」](architecture.ja.md#到達例の再生)に図があります。

## 到達不能の証明

計画に `proof` があるときに出ます。

| 理由 | 判定 | 終了値 | 意味 | 次にすること |
|---|---|---:|---|---|
| `SHELL_COVERED` | `INCONCLUSIVE` | 4 | 上流シェルは到達すると答えました。再生できる到達例はまだありません | `depth` を、`message` にある深さより大きくする |
| `NOT_PROVEN` | `INCONCLUSIVE` | 4 | 到達も到達不能も示せませんでした | `proof.timeout_s` を延ばす |
| `PROOF_TIMEOUT` | `INCONCLUSIVE` | 4 | 上流シェルが時間内に終わりません | 同じ |
| `NO_CERTIFICATE` | `INCONCLUSIVE` | 4 | 到達不能という答えに、検査できる証明書がありません | 答えだけでは使いません。フォークの版を確かめる |
| `CERTIFICATE_CHECK_TIMEOUT` | `INCONCLUSIVE` | 4 | 証明書の検査が時間内に終わりません | `proof.timeout_s` を延ばす |
| `MAPPING_NOT_PROVEN` | `INCONCLUSIVE` | 4 | 目標の証明はできましたが、目標が測定点を正しく表すことを確かめきれません | `message` にある欠けた条件を満たす。測定回数が異なる `code_target_runs` を用意する。式・FSM は `UNR_TARGETS` を設定して再生成の成否も確認する（[錨](code-coverage.ja.md#錨目標の証明を点の判定に使う条件)） |
| `REQUIRED_NOT_CONFIRMED` | `INCONCLUSIVE` | 4 | 必須の cover か既達の cover に、仮定の下で到達することを確かめられません | 時間を延ばす。cover が仮定と合っているか調べる |
| `OVERCONSTRAINED` | `INCONSISTENT` | 2 | 必須の cover が、仮定の下で到達不能です | 仮定を弱める |
| `PROOF_AGAINST_WITNESS`、`PROOF_AGAINST_SIMULATION` | `DISAGREEMENT` | 3 | 到達例か既達の記録があるのに、証明は到達不能を示しました | 証拠を残し、モデルの違いを調べる |
| `INVARIANT_AGAINST_SIMULATION` | `DISAGREEMENT` | 3 | 証明の不変条件が、シミュレーションの通った状態で偽になりました | `proof.simulation` の波形とクロックを調べる |
| `CERTIFICATE_INVALID` | `ERROR` | 3 | 検査器が証明書を認めませんでした | `evidence/<proof_key>/check/` の `check.json` で、失敗した検査器を調べる |
| `CERTIFICATE_MODEL_MISMATCH` | `ERROR` | 3 | 証明書のモデルが、この DUT や cover のものではありません | 同じ。出力先を使い回していないか確かめる |
| `PROOF_FAILED`、`PROOF_REPORT_INVALID` | `ERROR` | 3 | 上流シェルが異常終了したか、報告の形が違います | `stderr.txt` とフォークの版を確かめる |

## 独自版の帰納的検査

`proof.routes` に `induction` を加えたときに出ます。証明書を確かめた点だけを対象にし、この検査でも通らなければ `UNREACHABLE` にしません。

| 理由 | 判定 | 終了値 | 意味 | 次にすること |
|---|---|---:|---|---|
| `INVARIANT_REJECTED` | `INCONCLUSIVE` | 4 | 不変条件が、初期状態・遷移・目標の排除のどれかで成り立ちません | `proof.invariants` に、より強い式を書く |
| `INVARIANT_UNAVAILABLE` | `INCONCLUSIVE` | 4 | 証明書から不変条件を取り込めません | `proof.invariants` に手で書く |
| `INDUCTION_INCONCLUSIVE`、`INDUCTION_TIMEOUT` | `INCONCLUSIVE` | 4 | 検査が時間内に決まりません | `proof.timeout_s` を延ばす |
| `INDUCTION_UNSUPPORTED` | `UNSUPPORTED` | 4 | 独自版が DUT を受け付けません。信号は1ビットに限ります | `induction` を外す |
| `INDUCTION_FAILED`、`INDUCTION_REPORT_INVALID`、`INDUCTION_EVIDENCE_INVALID` | `ERROR` | 3 | 独自版の異常終了、報告の誤り、実行中の入力の変化です | `evidence/<run_key>/induction/` を見る |

## 候補にしない理由

`UNREACHABLE` の点を候補にしなかった理由は、`withheld` に `code` と `message` の組で入ります。判定と終了値は変わりません。

![証明書を確かめた UNREACHABLE の点について、6つの条件を調べます。必須の動作の点ではないこと（違えば REQUIRED_BEHAVIOUR）、同じ実行にエラーや食い違いがないこと（RUN_HAS_PROBLEMS）、元のシミュレーションを再現したこと（BASELINE_NOT_RERUN）、パラメーターの値を確かめたこと（PARAMETERS_UNCONFIRMED）、4値の動作を取りこぼさないこと（FOUR_STATE_GAP）、状態の初期値が決まっていること（UNINITIALIZED_STATE）です。全部を満たせばレビュー候補として review-candidates.json に PENDING で出します。1つでも欠ければ候補にせず、判定は UNREACHABLE のまま、withheld に理由を全部残します。](diagrams/candidate-gate.ja.svg)

| `code` | 意味 | 次にすること |
|---|---|---|
| `REQUIRED_BEHAVIOUR` | 計画が必須の動作とした点です | 除外せず、RTL の不具合として調べる |
| `RUN_HAS_PROBLEMS` | 同じ実行に `ERROR` や `DISAGREEMENT` などの点があります | その点を先に解決する |
| `BASELINE_NOT_RERUN` | 元のシミュレーションを再現していません | `--rerun-baseline` を付ける |
| `PARAMETERS_UNCONFIRMED` | DUT にパラメーターがあり、上書きされていないことを確かめられません | `inspect` のある kirimasim を使う。または `parameter_overrides` に `{}` と書く |
| `FOUR_STATE_GAP` | 2値の証明が、シミュレーションの動作を取りこぼすおそれがあります | 下の表と `message` を見て RTL を直す |
| `UNINITIALIZED_STATE` | 初期値のない状態が X のまま残ることがあります | 初期値を宣言するか、リセットで必ず決まるようにする。`message` の状態が `informal_past_N` なら、仮定から `$past`、`\|=>`、`##` をなくす |

`informal_past_N` は、アサーションや仮定の `$past`、`|=>`、`##` のために InFormal が作るレジスタです。DUT にも波形にもないので、仮定が使うものは値を確かめられません。目標にも仮定にも影響しないものは、この理由にならず、`unrelated_states` に名前だけが残ります。

## 2値のモデルとの差

`FOUR_STATE_GAP` のうち、DUT の書き方が原因のものは `analysis.elaboration.gaps` に種類ごとに並びます。

| `kind` | 見つけたもの | 直し方の例 |
|---|---|---|
| `LOOP` | 組み合わせループ | ループを切る |
| `STALE` | 読む信号が変わっても、再評価されない処理 | `always_comb` にする。代入してから読む |
| `NEVER_RUN` | 待っている信号が変わらず、一度も動かないことがある処理 | `always @(*)` を `always_comb` にする |
| `ORDER` | ブロッキング代入で、同じクロックの別の処理に渡す値 | ノンブロッキング代入（`<=`）にする |
| `INITIAL` | 別の信号の値で決まる初期値 | 定数で初期化する |
| `ACTION` | アサーションの動作文が書く信号 | 動作文で設計の信号を書かない |
| `MAKES_X` | 既知の値から X を作りうる演算（0になりうる除数など） | 0の場合を分ける。定数の除数にする |
| `UNREADABLE` | 読み取れない書き方。問題がないとは言えません | `message` にある処理を簡単にする |
| `UNAVAILABLE` | 展開した設計を調べられませんでした | `--dump-sir=1` の使える kirimasim か確かめる |

これ以外の `FOUR_STATE_GAP` は、X・Z のリテラル、未接続の信号、X を区別する演算（`===`、`casez` など）、他の点の再生で見つかった X が原因です。実例は[行・分岐・トグルの調べ方](code-coverage.ja.md#証明が見落とす動作)にあります。

## 警告

判定も終了値も変えません。`report.json` の `warnings` か、点の `warnings` に入ります。

| 警告 | 意味 | 次にすること |
|---|---|---|
| `SOURCE_CHANGE_NOT_DETECTABLE` | シミュレーションの後に RTL が変わっても、`scan` では気付けません。毎回出ます | `analyze --rerun-baseline` で確かめる |
| `SOURCE_FILE_NUMBER_CHANGED` | ファイル番号だけが計画と違います | 気になるなら `source` を写し直す |
| `VACUOUS_SUCCESSES_ONLY` | 含意の前件が一度も成り立たず、空虚な成功しかありません | 前件を起こすテストを足す |
| `UNSELECTED_MAY_INCLUDE_TARGET` | 計画の bin に当たる行を決められず、計画外の件数に残しました | 未達のまま残す |

## 記録の中の状態

判定ではありませんが、証拠を読むときに出てくる値です。

| 場所 | 値 | 意味 |
|---|---|---|
| `proof.simulation.state`、候補の `simulation_check.state` | `CONSISTENT` | 不変条件が、試験の通ったすべてのクロックで成り立ちました |
| | `VIOLATED` | 破れたクロックがあります（`INVARIANT_AGAINST_SIMULATION`） |
| | `UNDETERMINED` | X・Z のため評価できないクロックがあります（`FOUR_STATE_GAP`） |
| | `NOT_RUN` | 照らせる波形がありません |
| `proof.structure.monitors` | `PROVEN` | 構造の監視の到達不能を、証明書で確かめました |
| | `COVERED` | 監視が成り立つ状態に到達しました（`DECISION_VIOLATED`） |
| | `NOT_CHECKED`、`NOT_RUN`、`MISSING` など | 確かめられていません（`MAPPING_NOT_PROVEN`） |
| `proof.states_after_reset.state` | `X_AFTER_RESET` | リセットが効いた後も、X の残る状態があります（`UNINITIALIZED_STATE`） |
| `analysis.proof.required`、`hits` | `REACHABLE`、`UNREACHABLE`、`NOT_CONFIRMED` | 必須の cover と既達の cover に、仮定の下で到達するか |
| `analysis.targets.status` | `CHECKED`、`FAILED` | 対応表の検査をすべて通ったか |
| `analysis.findings[].kind` | `assert` | DUT の `assert` の違反。設計の不具合の手がかりです |
| | `required` | 仮定がなくても、必須の cover が到達不能です |
| | `disagreement` | 計画の外の点で、証明とシミュレーションが食い違います |
| `analysis.inspect.status`、`analysis.elaboration.status` | `CHECKED`、`UNAVAILABLE` | kirimasim への照会ができたか |
