# kirimasim-unr 要求・動作仕様 0.2

2026年12月13日 · 初期設計案 · [再現例](example/README.md) · [受け入れ試験](acceptance.ja.md) · [開発引き継ぎ](../HANDOFF.md) · [計画レビューの記録](notes/plan-review-2026-12-13.ja.md)

**目的**　シミュレーションで未達の点ごとに、到達する入力列、到達不能の証明、または判断できない理由を提示します。証明とレビューを分け、根拠が不足する点をカバレッジの分母から落とさないことを最優先とします。

この仕様で定める UNR のコマンド、ファイル形式、段階 U0〜U5 のうち、U0 の `scan`（[実装記録](../HANDOFF.md#u0-の実装記録2026年12月13日)）、U1a〜U1c の `analyze`（[実装記録](../HANDOFF.md#u1-の実装記録2026年12月14日)）、U2b の経路 A（証明書、[実装記録](../HANDOFF.md#u2b-の実装記録2026年12月14日)）、U3・U4 の入口（`scan` が行・分岐・トグルを読んで分類する。[実装記録](../HANDOFF.md#u3-の入口の実装記録2026年12月14日)）、対応表による行・分岐の U3a〜U3c とトグルの U4a は実装済みです。開発版は[式・FSM の一部](example-u4/README.md)と [U5 の分類・除外の照合](example-u5/README.md)にも対応します。既存のシミュレータと検証器で実測した範囲は第1節と再現例に記載します。0.1 からの変更点は[第9節](#9-改訂履歴)にまとめています。

## 1. シリーズ内の責務と確認した版

| 構成 | 現状と境界 |
|---|---|
| [kirimasim 0.7.1（e7a1e0c8）](https://github.com/kurochan001/kirimasim/tree/e7a1e0c8ec14e071816d09c5d89eeeda22cd0157) | `--coverage` は `kirimasim.coverage/1`、`definitions=functional-1`、`--result` は `kirimasim.result/1` を出力します。ソース名の表 `sources`（P12 K1）と、CLI 2.10 の `--code-coverage` による行・分岐（`code-1`）、トグル（`code-2`）、式（`code-3`）、FSM（`code-4`）をすべて出力する最初の版です。2026年12月22日に公式の macOS 配布物で全試験を実行しました（[記録](../HANDOFF.md#12月22日の試験)）。以前の版では、7576f3bf（0.6.1）の行・分岐の固定入力と、0.6.2（00e538d1）の実出力も読めることを確かめています。以前の固定版は 2772e55f（0.6.1）です。 |
| [kirimasim-formal 2e6dd92](https://github.com/kurochan001/kirimasim-formal/tree/2e6dd928f2a91f3792948bd2de36adc9cdc6eb3f) | Rust 製の追加 CLI が InFormal の svlang と CaDiCaL で BMC を実行します。到達例は VCD です。上流の `informal shell` は別コマンドです。2026年12月14日に、上流 v0.2.1 を取り込んだ [c283ada7](https://github.com/kurochan001/kirimasim-formal/tree/c283ada7bd403628603b2e51f2a1d8774496856e) でも U1・U2b の実ツール試験26件が通り、例題の7つの計画で判定、到達のサンプル、証明のエンジンと不変条件、候補が同じでした（到達した cover のトレースを出すエンジンは、BMC と IC3 の競争で実行ごとに変わります。2e6dd928 でも同じです）。検査器の固定版も同じです。固定版は 2e6dd92 のままにします。スイートの基準構成 [`2026.12.1`](https://github.com/kurochan001/kirima-meta/blob/b0da79695d9199122cf5a9d8840fe8ccd28cb1c6/manifest.lock.json) は、フォークの版を定めていません。 |
| [kirimasim-formal-native 550c7ce](https://github.com/kurochan001/kirimasim-formal-native/tree/550c7ce6ee02d6ef308b1ed1d1f9120aa4948566) | C++ 版 slang と Z3 で1ビット同期制御回路の BMC を実行します。到達例は JSON の `trace` です。 |
| [kirimasim-formal-tests 606d314](https://github.com/kurochan001/kirimasim-formal-tests/tree/606d314e9ff8b2c6c7efff9ff8da571b50715e07) | [共通仕様 0.2](https://github.com/kurochan001/kirimasim-formal-tests/blob/606d314e9ff8b2c6c7efff9ff8da571b50715e07/docs/spec.ja.md) と両方式の期待値を管理します。UNR 固有の入力・集計・レビュー試験は本リポジトリに置きます。 |
| kirimasim-unr | 未達点の抽出、検証目標との対応付け、検証器の呼び出し、証拠の検算、結果とレビュー候補の生成を担当します。 |
| [kirimasim-regress 0ff3547](https://github.com/kurochan001/kirimasim-regress/tree/0ff354774975dcc8eca5f83002a53935042ac9ff) | 回帰連携先です。複数実行の管理や承認済み除外の適用は別の責務です。除外は計画の `[[coverage.exclude]]`（理由・根拠・承認者）に人が書き、フォーマルの結果はランナーが書く `kirimasim-regress.formal/1` で受け取ります（M8、2026年12月13日承認）。UNR から元の DB を更新しません。M8 の実装は [PR #2](https://github.com/kurochan001/kirimasim-regress/pull/2)（[d9702782](https://github.com/kurochan001/kirimasim-regress/tree/d9702782551b652db0959f7e8e5dda61b5cfcb13)）で、2026年12月14日に main にマージされました（0ff3547。ツリーは d9702782 と同じ）。U1d はその `run/formal.py` の形式に合わせています。 |
| [lsi-verification-handbook 7293e38](https://github.com/kurochan001/lsi-verification-handbook/tree/7293e382044ef74973b57f02519b1575e7a05e9e/examples/local-coverage-unreachable) | 同じ分類を SBY と Verilator で行う教材 `local-coverage-unreachable` です。分類の規則、除外の台帳の検査、負例をこの仕様の参照元にし、例題 L1 の独立した期待値に使います。教材の RTL を複製するときは元のライセンス表示（Apache-2.0 WITH LLVM-exception）を残し、変更点を注記します。 |

設計根拠は本体の [カバレッジ仕様](https://github.com/kurochan001/kirimasim/blob/e7a1e0c8ec14e071816d09c5d89eeeda22cd0157/docs/spec/ASSERTION_COVERAGE_SPEC.md)（行・分岐・トグル・式・FSM の定義 P12 M1〜M5 を含む）、[出力処理](https://github.com/kurochan001/kirimasim/blob/e7a1e0c8ec14e071816d09c5d89eeeda22cd0157/src/driver/coverage_file.cpp)、[マージ処理](https://github.com/kurochan001/kirimasim/blob/e7a1e0c8ec14e071816d09c5d89eeeda22cd0157/tools/merge_coverage.py) です。

## 2. 開発段階

[開発の優先順位と背景](development-priorities.ja.md) に実装順、開始条件の根拠、他リポジトリへの要求を示します。U1〜U4 は小さな段階に分け、段階ごとに試験結果を記録します。例題 L0 は[小さな FSM](example/README.md)、L1 は教材 `local-coverage-unreachable` の回路を名前付き cover にした例題です。

| 段階 | 実装する機能 | 開始条件 | 完了の目安 |
|---|---|---|---|
| U0 | 既存の単一実行の結果とカバレッジを読み、計画に登録した名前付き `cover property` を分類 | kirimasim 0.6.1 の出力だけ | L0 の未達2点と、刺激変更後の既達1点・未達1点を再現。入力不備を拒否 |
| U1a | 既存の cover を InFormal フォークで探索。到達例の構造検査とシミュレータ再生 | U0 | `cp_10` をサンプル2で再現。深さ20でも `cp_11` を除外しない |
| U1b | 独自版を加えた両方式の比較。時間切れと不一致の扱い | U1a | 元の計画で両方式の試験に合格。単独の結果で両方式の試験を合格にしない |
| U1c | 例題 L1（リセット、多ビット、深い到達）を InFormal 単独で実行し、未対応・予算・再生の課題を記録 | U1a | 到達可能な項目が教材の記録と対応し、再生に成功。有界で未達の項目は `INCONCLUSIVE` のまま |
| U1d | 回帰への薄い接続。点ごとの結果を `kirimasim-regress.formal/1` でも出力 | U1a、kirimasim-regress の M8 の実装 | 回帰の報告書に点ごとの到達・未到達が出る。除外の根拠には使わない |
| U2a | 証明経路の調査。上流の証明書出力と独立検査器を L0・L1 で試し、採用案を提案 | U1a | 調査記録と U2b の設計提案。UNR の実装は変えない |
| U2b | 目標の否定と人が書いた補助不変条件の帰納的検査、独立検査、仮定の健全性、レビュー候補 | U2a の採用決定 | `cp_11` の不変条件を検査。初期値を変更すると旧判定を失効 |
| U2c | 証明エンジンが見つけた不変条件の取り込み | U2b | 補助不変条件を人が書かなくても、同じ独立検査を通った点だけを候補にする |
| U3・U4 の入口 | `scan` で行・分岐・トグルを照合し、既達・未達・未計測を区別 | 本体 P8 M1、P12 M1〜M3 | 実装済み。計画に選んだ測定点の回数と方向を本体の出力で確認 |
| U3a | 行・分岐の測定点から目標を生成 | P12 M1・M2。生成器は本体と同じ slang を使用（D6） | 測定点と目標を一意に対応付け、分岐の網羅・排他と実測回数を検査 |
| U3b | 生成目標の探索と到達例の再生 | U3a、検証器への目標の受け渡し | 元の DUT の対象点で `count` が初めて増えた時点を照合 |
| U3c | 行・分岐の到達不能の証明とレビュー | U3b、U2b 経路 A | 手書き cover のない回路で到達不能を証明。証明の対象と元の測定点を追跡でき、誤対応は候補にならない |
| U4a | ビットごとのトグル | U3 の解析手順、P12 M3 | 時刻スロット末の観測と方向を再現し、再生と証明を確認 |
| U4b | 式・条件 | U3 の解析手順、P12 M4 の測定定義と実出力 | 評価の有無と値を区別し、再生と証明を確認 |
| U4c | FSM の状態・遷移 | U3 の解析手順、P12 M5 の測定定義と実出力 | 個々の状態と遷移を別々に扱い、再生と証明を確認 |
| U5 | 対応可能な機能カバレッジ、cross、回帰レポートと承認済み除外の受け渡し | U2b、kirimasim-regress 側の除外参照の提案 | 分母・分子、適用範囲、版、理由を追跡。過去の承認の誤用を防止 |

U0〜U2 は P12 の完了を待たずに進められます。2026年12月13日に本体の P8 の計画と M1、P12 の計画が承認され、2026年12月14日の main（93613a0b）には P8 M1（`kirimasim inspect`）と P12 M1〜M3（行、分岐、トグル）が入っています。次に[行・分岐の解析](development-priorities.ja.md#コードカバレッジの解析手順)を優先します。初期実装は Python 3.12 の標準ライブラリとローカルの外部プロセスを提案します。SystemVerilog の意味解析は将来 slang の展開情報を利用します。正規表現による RTL の書き換えは証明用モデルに使いません。商用 DB の直接読み書き、複数クロック、アナログ回路、UVM クラス動作の自動モデル化は初期範囲外です。

## 3. 入力契約

### IN-01　検証計画

[plan.json](example/plan.json) を有効な最小例とします。文字コードは UTF-8、形式は JSON です。パスは計画ファイルの親から解決し、出力先だけは呼び出し時のカレントディレクトリ基準です。

| フィールド | 必須の意味と制約 |
|---|---|
| `schema` | `kirimasim-unr.plan/1` だけを受理 |
| `simulation` | `result`、`coverage`、`top`、DUT の完全階層名 `instance`、コンパイル順の `sources`。重複ファイルや存在しない入力を拒否 |
| `formal` | `top`、`source`、`clock=clk`、`edge=posedge`、`initial=declared_or_free`。初期版はテストベンチを含まない単一 DUT ファイルで、simulation 側と同じ RTL を指定 |
| `formal.inputs` | クロックを除く DUT の入力ポートの全リスト。各要素は `name` と `width`。空の場合も明示。重複、クロックと同じ名前、幅1未満を拒否。到達例の再生に使う。U1a・U1b の幅は1だけ。多ビットはフォークと、信号表を出す独自版で扱う |
| `formal.assumptions` | 有効な仮定ラベルの全リスト。空の場合も明示。初期版は DUT に書いた仮定だけを許可。仮定を追加・削除した場合は別条件として扱う。generate ブロックの中の仮定は、ブロックの名前を前に付けて `counts[2].as_hold` のように書く |
| `formal.native_budget` | 任意。探索に native を含めた場合に `--details` を有効化。オブジェクトに1問の上限 `query_timeout_ms`（ミリ秒、既定3000）と全体の上限 `total_timeout_s`（秒、既定なし）をそれぞれ任意で指定。どちらも1〜2147483647の整数 |
| `formal.native_antecedents` | 任意。真偽値、既定は偽。真のとき探索に native が必要。独自版の `--antecedents` で前件の到達性を追加で調べ、詳細報告も有効にします。予算は `formal.native_budget` と同じ既定値を使います。 |
| `formal.depth` ・ `timeout_s` | 深さは2〜256の整数。時間制限は検証器ごとの正の整数秒。起動と解析も含む |
| `formal.backends` | `informal`、`native` の重複のない非空リスト。選択した方式の未実行や欠落を成功扱いしない |
| `formal.assumption_roles` | U2b。仮定ごとの役割 `reset`（初期化）か `environment`（契約などの環境）。キーは `formal.assumptions` と過不足なく一致。`proof` があるときは必須（仮定がなければ `{}`） |
| `formal.required` | U2b。必須の動作として、DUT の cover のラベルを重複なく並べる（generate ブロックや下の階層のものは、`simulation.instance` からの相対名）。省略時は空。仮定を使う証明では、役割によらず1つ以上が必要（PR-01。`reset` と書いた仮定が強すぎる場合も見つけるため） |
| `formal.parameter_overrides` | U2b。シミュレーションのインスタンスのパラメーター上書きの申告。U2b は `{}`（上書きなし）だけを受理する。到達例の探索と再生が DUT の既定値で展開するため。省略は「申告なし」で、DUT に `parameter` があり、`kirimasim inspect` でも値の一致を確かめられなければ候補を出さない（PR-02、BMC-01 の照合）。`{}` と申告して `inspect` で値が違えば終了2 |
| `code_targets` | U3b。省略可能。行・分岐・トグルの対応表（`kirimasim-unr.targets/1`）のパス、または式・FSM の `kind` と対応表の `path` を持つオブジェクト（第7節）。計画の他の入力と別のファイルでなければならない。省略すると未達のコードの点は `NO_FORMAL_TARGET` |
| `code_target_runs` | U3c。省略可能（`code_targets` があるときだけ）。対応表の回数を比べる、同じ設計の別の実行の `{"result", "coverage"}` の並び。計画の他の入力と別のファイルで、`design` が計画のカバレッジと同じでなければならない。コードの点を `UNREACHABLE` にするには、計画の実行と合わせて2つ以上の実行で回数を比べる必要がある（第7節の U3c） |
| `proof` | U2b。省略可能な節。`routes`（`["certificate"]` または `["certificate", "induction"]`。後者だけ任意で対象 ID から不変条件の式への対応 `invariants`、証明書からの取り込み `import_invariants` を指定可能）と、上流シェルの時間制限 `timeout_s`（1以上の整数秒。外からは2倍と5秒で止める。証明書の検査器の1回の呼び出しにも同じ値を使う） |
| `targets[]` | 空を拒否。各点の一意な `id`、`kind`、完全階層の `name`、元の `source` 3整数、フォーマル用 `label` を指定。`label` は、generate ブロックの中の cover ではブロックの名前を前に付けて `counts[2].cp` のように書く（添字は整数、要素ごとに1つまで）。`name` は `simulation.instance` と `label` をつないだ名前と一致しなければならない。U3 のコードの点（`kind` が `line`、`branch`、`toggle`、`expression`、`fsm`）は `label` の代わりに `ordinal`（同じ種類・インスタンス・位置の中の番号）と `arm`（`line` は空文字列、`branch` は `true`・`false`・case の項目の番号・`default`、`toggle` は `rise@<ビット>`・`fall@<ビット>`、未計測の宣言なら空文字列）を持ち、`name` はインスタンスの完全階層名（`simulation.instance` かその下）とする |
| `bin_search` | U5 開発版。未達の機能 bin を調べる任意の探索条件と再生の入力幅（第7節） |
| `targets[].bin` | U5。名前付き bin と cross を指定するときは対象の `label` に代えて `instance`（5整数の生成 ID）、`point`、`index`（`points[].bin`）、`label`、`name`、`at_least` を持つオブジェクトを指定。対象の `name` は `instances[].type`。`simulation.source_names` に対象ファイルの名前が必要 |

JSON の重複キー、未知の版・計画項目、必須項目の欠落、整数欄の真偽値、重複 ID、同一測定点の二重選択を拒否します。対象列挙は明示式です。計画外の項目数も記録し、選択した点の結果を設計全体の結果として提示しません。

`formal.inputs` を計画に書く理由は2つあります。旧版の検証器の到達例からは入力と状態を区別できません。旧独自版の `trace` は信号名と値の対応だけで、フォークの VCD は共通試験でも設計ごとに手書きした信号表で読んでいます。本体の設計照会（P8 の `kirimasim inspect`）は計画を書いた時点では提案中でした。P8 M1 が入った本体（2026年12月13日に承認。7576f3bf 以降）では、`analyze` が計画の値を照会結果と照合します（BMC-01 の「計画と設計の照合」）。DUT インスタンスのパラメーター上書きも、照会で値を比べて確かめます。照会できない本体では、計画での申告（`formal.parameter_overrides`）だけを根拠にし、申告がなければ除外候補を出しません（PR-02）。

### IN-02　シミュレーションの成立確認

1. `result` の schema、`stage=simulation`、`exit_code=0`、正常な終了理由と診断を検査します。U0 では `end.reason=finish` の完走例を受理し、エラー、致命的診断、アサーション失敗、中断、空ファイルを通常の根拠から外します。`--fail-on-error` のない実行は、アサーションが失敗しても `exit_code=0`、`end.reason=finish` で終わります。`reports` の `error`、`fatal`、`assertion_failures` がすべて0であることを終了値とは別に検査します。`assertion_failures` が `null` の結果は受理しません。DUT に書いた `assume` も本体はアサーションとして検査するので、テスト刺激が仮定に反した実行はここで外れます。
2. `files.coverage` が計画のファイルと一致することを確認します。`files.coverage_sha256`（[本体 #280](https://github.com/kurochan001/kirimasim/issues/280)）があれば、1件だけの配列に小文字16進数64桁で書かれた値と、末尾の改行を含む実ファイルの SHA-256 を照合します。欠落は旧版として受理します。照合できたかを `report.json` の `simulation.coverage_sha256_verified` に書きます。追加の測定、基準再実行、監視付き実行、到達例の再生でも、出力を使う前に同じ検査をします。相対パスはシミュレータの実行ディレクトリを基準にします。U0 は `--result` の引数と実ファイルの対応から基準を一意に復元できる入力、または絶対パスで記録した入力を扱います。ファイル名末尾だけでは照合しません。U0 の基準形は例題の `--state=4`、`--top=tb`、`--coverage=…`、`--result=…` と明示したソース列です。`args` のトップとソース列は計画と照合します。`+idle` などの実行固有の刺激は記録に留めます。U0 は基準形に加えて、設計もファイルの集合も変えない `--seed=<n>`（10進）と `--fail-on-error` を受理し、`report.json` の `simulation` に記録します。`--seed` の値は結果ファイルの `seed`（指定がなければ0）と照合し、合わなければ終了2です。U3 からは `--code-coverage=<種類>`（`line`、`branch`、`toggle`、`expression`、`fsm` を重複なくカンマで区切る）と、それを伴う `--coverage-scope=<インスタンス>`（複数可、同じ値の重複は不可）も受理して記録します。P12 K1 の `--coverage-root=<ディレクトリ>` も1回だけ受理します。`--single-unit` はソース列の先頭が DUT の場合に1回だけ受理し、測定時のインスタンスを照会する `inspect` にも渡します。それ以外のオプション（`-D`、`-I` など）を含む結果は扱わず、終了2とします。
3. カバレッジの schema、definitions、`design`、`instances`、`points`、`unmeasured`、`directives` を検査します。対象は `directives` 内の `cover-property` です。`kind`・`name`・`source` の組の重複、型の相違、負の件数、符号なし64ビット範囲外を拒否します。U3 からは `code` の欄も検査します。`code` は `--code-coverage` のある実行にだけあり、`kinds` は選んだ種類と集合で一致し、`definitions` は `fsm` を含めば `code-4`、次に `expression` なら `code-3`、次に `toggle` なら `code-2`、残りは `code-1` です。`--coverage-scope` があれば、その中で他の範囲の下にない範囲（入れ子や重複は本体が外側の1つにまとめる）が `scopes` と集合で一致し（省略時は設計のすべてのルートなので照合しない）、各行のインスタンスは `scopes` のどれかかその下です。行は `kind`、`instance`、`source`、`ordinal`、`arm` と、計測した行は `count`、未計測の行は `reason` を持ち、先頭4項目の組の重複、`count` と `reason` の併記、空のインスタンス（理由 `no-instance` の未計測の行を除く）を拒否します。`--code-coverage` を付けると `design` は計測情報を含むので、付けない実行と値が変わります。
4. カバレッジ内の追加の欄は読み飛ばします。JSON のキーの重複、未知の版、未知の測定の種類は拒否します。現行の `design` はシミュレーション設計の識別値です。テストベンチを外したフォーマルモデルと直接比較しません。テストベンチだけを変えても値は変わります。署名済みの入力来歴が得られることも仮定しません。実行時 RTL との対応が確認できない履歴は調査用に留めます。
5. カバレッジのハッシュで確認するのは結果と集計値の対応です。結果ファイルは入力 RTL の内容のハッシュを持ちません（本体 P10 M3 の指紋は提案中です）。そのため U0 は、シミュレーションの後で RTL が書き換えられたことを検出できません。`scan` は読んだ時点のソースの SHA-256 を `manifest.json` に記録し、この限界を `report.json` の警告に残します。U1 以降は、結果ファイルの `args` と `seed` で元の実行を新しい出力先に再実行し、`design` とカウンターが一致することを確認する基準再実行を選べるようにします。除外候補を出す実行では基準再実行を必須にします。

### IN-03　測定点の分類

| データ | 分類 | 処理 |
|---|---|---|
| `successes > 0` | `HIT` | 到達済み。探索を省略し、同じ条件での到達不能証明と矛盾したら調査 |
| `attempts > 0` かつ `successes = 0` | `MISS` | 未達候補。`vacuous` は別集計。空虚な成功だけなら警告 |
| `attempts = 0` | `NO_ATTEMPT` | クロック、無効化、実行時間、計測設定を調査。除外不可 |
| U5 で明示した通常の bin・cross | `HIT` または `MISS` | `hits` が `at_least` 以上なら既達 |
| `cover-sequence`、従来の bin・cross、`unmeasured` | `UNSUPPORTED` または計画外 | 種類別に件数と理由を残す。未計測・対象外を未達に数えない。選択した bin の扱いは表の下 |
| 名前不明、同じラベルの別階層、行・列や種類の不一致 | `MAPPING_ERROR` | 当該点の解析とレビューを停止。ファイル番号だけの違いは IN-04 の警告 |

U3 のコードの点は `count > 0` なら `HIT`、`count = 0` なら `MISS` です。`unmeasured` にある点（理由 `loop`、`constant-folded`、`initializer`、`continuous` など）を選んだ場合は `UNSUPPORTED`（理由 `UNMEASURED`）とし、未達に数えません。`toggle`（宣言の1ビットの1方向）も同じ規則で分類します（U4 の入口、2026年12月14日。本体が数えた回数をそのまま使います）。計画に使える対応表がない `MISS` は `analyze` で `UNSUPPORTED`（理由 `NO_FORMAL_TARGET`）とし、その点の検証器を起動しません。

[本体 P12 の仕様](https://github.com/kurochan001/kirimasim/blob/8ebbc67a0/docs/spec/ASSERTION_COVERAGE_SPEC.md#expression-points-p12-m4)に合わせ、次の点は読み取りと分類までとします。計画には `ordinal` と `arm` の両方を書きます。

- `expression` は項の番号 i ごとに `true@i`、`false@i`、`true-masked@i`、`false-masked@i`、`unknown@i`、`skipped@i` の回数を別々に扱います。短絡で未評価なら `skipped` で、評価して偽だった `false` とは区別します。未計測の `constant` は項の番号だけ、`constant-folded`、`timing-control`、`no-instance` は空の arm です。
- `fsm` は `state@0`、`state@other`、`state@unknown` のような状態と、`arc@0-1`、`arc@other` のような遷移を区別します。状態の値や項の番号は先頭のゼロのない符号なし10進数です。遷移の始点と終点は異なります。未計測は空の arm と `array`、`mixed`、`partial`、`computed`、`no-self`、`one-value`、`no-storage`、`no-instance` のいずれかの理由を持ちます。

`bin` を持たず `label` で選んだ bin・cross は `UNSUPPORTED` とします。カバレッジの bin の行には計画の完全階層名と照合できる欄がありません（covergroup のインスタンスは不透明な ID です）。そのため U0 は、対象がどの行に当たるかを特定せず、その行を計画外の件数に残します。対象と `report.json` には警告 `UNSELECTED_MAY_INCLUDE_TARGET` を出します。

U5 の `bin` はインスタンス ID、点番号、ビン番号の組で1件を特定し、型、種類、ファイル名、行、列、点のラベル、ビン名、必要回数を照合します。インスタンス内の項目や通常ビンが欠ける場合、定義や番号に矛盾がある場合も `MAPPING_ERROR` です。cross は自身のカウンターを使い、他インスタンスと合算しません。default bin は `UNSUPPORTED`（`DEFAULT_BIN`）です。測定した回数と必要回数を残し、`point_key` と `model_key` に `bin` の全欄を含めます。探索条件がない未達の bin に対する `analyze` は `NO_FORMAL_TARGET` です。項目の定義と一致する `no-bins` は `UNSUPPORTED`（`UNMEASURED`）で、存在しない bin の回数や測定点キーは作りません。

`attempts=0` で他の件数が正の場合や、`cover-property` で `successes` と `vacuous` の和が `attempts` を超える場合など、矛盾したカウンターは分類前に入力不備とします。`successes` と `vacuous` は別々のカウンターです。差し引きません。`cover-sequence` は `matches` を持ちます。`points[].hits` と `at_least` を使う bin では、一度の到達可能性と必要回数の達成は別の判定です。

### IN-04　対応付けと識別

例題の `tb.dut.cp_10` は、計画の `instance=tb.dut` と `source=[0,12,3]` を照合してから `top=fsm` の `cp_10` に対応付けます。`source` はファイル番号・行・列の組として元の整数を保持します。列は本体と同じく UTF-8 のバイト単位で1から数えます（[本体 #279](https://github.com/kurochan001/kirimasim/issues/279)）。UNR が DUT の文字列を調べるときも同じ数え方で位置を求めます。単純な末尾一致、行番号だけの同一視、複数インスタンスの合算を禁止します。

ファイル番号は本体の内部のソース表の番号です。コマンドラインの順序ではなく設計全体の内容で決まり、DUT を変えなくてもテストベンチの変更で変わります。2026年12月13日の実測では、テストベンチの変数に宣言初期値を1つ足すと、例題の DUT の番号が0から1になりました。ファイル番号で `simulation.sources` を引くことはできません。

P12 K1 のカバレッジに `sources` がある場合、すべての行の `source[0]` をその表の添字として検査します。各要素は `--coverage-root`（既定は実行ディレクトリ）からの相対名です。区切りは `/` で、空の成分、`.`、`..` は使えません。ルート外の名前は空文字列で、異なる番号が同じファイルを指すこともあります。名前はキーや設計識別値に加えません。

計画作成時の表を任意の `simulation.source_names` に保存できます。このときは対象の `source[0]` で計画側の表を引きます。省略時は DUT 直下の点について、実行場所とルートから復元できる場合に `formal.source` の相対名を使います。子インスタンスのファイルは推測しません。両側に空でない名前がある場合だけ一致を要求し、異なる候補を除きます。全候補の名前が異なれば `SOURCE_MISMATCH`、名前が空の行などが残り一意でなければ `DUPLICATE_NAME` です。`points.json` に照合した `source_name` を出し、表を使った基準再実行では表の再現も確認します。単一ファイルの対応表で他ファイルの点や区別できない同位置の点を証明しません。

- 照合の条件は、種類、完全階層名、行、列の全ての一致です。ファイル名で絞っても同じ種類と完全階層名の行が複数ある入力は、その名前の点を `MAPPING_ERROR` とします。
- カバレッジに表がなくファイル番号だけが計画と違う場合は、警告 `SOURCE_FILE_NUMBER_CHANGED` を付けて続行し、カバレッジ側の値を `points.json` に記録します。
- 再生のカバレッジは再生用のテストベンチで番号が変わり得ます。元の実行と同じファイル番号を要求しません。
- U3 のコードの点は、種類、インスタンスの完全階層名、行、列、`ordinal` の全ての一致で照合し（本体の測定点の識別と同じ4項目。ファイル番号は上と同じく警告）、`arm` が計画と違えば `MAPPING_ERROR`（`ARM_MISMATCH`）とします。見つからない点、計測していない種類、`code` のない実行は `MAPPING_ERROR`（`NOT_FOUND`）、ファイル番号でしか区別できない複数の行は `MAPPING_ERROR`（`DUPLICATE_NAME`）です。

U0 で確認できるのは入力ファイルと計画の整合性です。U1 は名前付きの単純な1クロック cover を対象とし、既存のラベルと展開後の対象一覧を照合します。DUT 内の既存 assert は仮定に変換しません。抽出した DUT の外部入力を自由にした場合、到達例はシステムの外側でも許されるかを別途確認します。

記録を次の3種類に分けます。ハッシュは SHA-256、小文字16進です。構造化データは UTF-8、キーを辞書順、空白なし、配列順維持、整数を10進で表してからハッシュ化します。

- `point_key` はシミュレーション設計識別値、種別、完全階層、ソース位置、測定方向やビット等の識別子です。
- `model_key` は RTL の順序と内容、展開条件、トップ、初期値、仮定、リセット、クロック、観測点、値の意味、目標の意味から作ります。未対応のマクロ、パラメーター上書き、外部依存を暗黙に省きません。
- `run_key` は上記2つ、実行入力のハッシュ、計画、ツールと実行ファイルの識別、探索条件を含めます。日時や出力先の一時パスは除きます。U0 はキャッシュを使用しません。

U0 は意味解析をしません。U0 の `model_key` は、DUT ソースの内容のハッシュと順序、計画の `formal` のうち `top`、`clock`、`edge`、`initial`、`inputs`、`assumptions`、対象の `kind` と `label` から作ります。U3 のコードの点は、`point_key` に `ordinal` と `arm` を加え、`model_key` の対象を `kind`、`name`、行・列、`ordinal`、`arm` にします（cover の点のキーは変えないので、キーの構成の版は上げません）。`depth`、`timeout_s`、`backends` は探索条件なので `run_key` にだけ入れます。ハッシュする構造にはキーの構成の版を含め、構成要素を変えるときに版を上げます。古い版のキーで得た判定は流用しません。

## 4. 実行方法と成果物

### CLI-01　予定するコマンド

```bash
kirimasim-unr scan docs/example/plan.json --out runs/scan-01
kirimasim-unr analyze docs/example/plan.json --out runs/analyze-01
```

`analyze` に `--regress-out DIR` を付けると、出力先に回帰向けの `formal.json` も書きます（U1d）。`DIR` は kirimasim-regress の試行の `out/` で、存在するディレクトリでなければならず、出力先はその下に置きます。トレースのパスは `DIR` からの相対です。どちらかを満たさない場合と、対象の ID が回帰のチェックの名前（英数字と `_`・`.`・`-` で100文字まで、先頭は英数字か `_`）にならない場合は、何も起動せずに終了2です。

`scan` は U0 から利用できる抽出専用処理です。結果の読み取りと照合だけを行います。`analyze` は U1 以降に同じ検査を行い、`MISS` の点に対して解析を追加します。証明は計画の `proof` の節で明示的に有効にします（U2b）。そのときは `--proof-tools DIR`（省略時は環境変数 `PROOF_TOOLS`）に、証明書の検査器（`certifaiger/bin/certifaiger`、`aiger/aigsim`・`aigsplit`・`aigtocnf`、`kissat/build/kissat`）を置いたディレクトリを指定します。上流シェルはフォークの `kirimasim-formal` と同じディレクトリの `informal` を使います。共通 CLI に非有界モードがあると仮定して呼び出してはいけません。

出力先は新規ディレクトリです。出力先が既に存在する場合は書き込み前に停止します。入力として渡されたファイルを上書きしません。処理中は一時ファイルに書き、全成果物の確定後に `manifest.json` を最後に公開します。途中終了で完成印のない出力は再利用できません。

### OUT-01　出力契約

| 相対パス | 必須内容 |
|---|---|
| `manifest.json` | `schema=kirimasim-unr.manifest/1`、`complete=true`、コマンド、版、計画・入力・生成物の SHA-256 一覧、実行条件、終了値。対応表を読んだときは、入力に `code-targets` として含める。自己ハッシュは含めない |
| `points.json` | `schema=kirimasim-unr.points/1`、計画順の `points` 配列。ID、点識別、カウンター、`scan`、警告、各キー。照合不能なら理由と未確定値を明示 |
| `report.json` | `schema=kirimasim-unr.report/1`、`mode`、`exit_code`、`selected`、`unselected`、`scan_counts`、`verdict_counts`、`results` 配列。各 ID に判定、理由、証拠の相対パス、検証器別の生ステータスを記録 |
| `review-candidates.json` | `schema=kirimasim-unr.review/1` と `candidates` 配列。U0、U1 と `proof` のない計画は常に空。U2b 以降は第6節を満たす候補だけ。各候補は ID、種類、完全階層名、3つのキー、`verdict=UNREACHABLE`、経路、確かめた範囲（`checked_scope`）、適用範囲（`scope`、仮定と役割）、補助不変条件、パラメーターの申告、証明エンジンと証拠の種類、環境の仮定を外した結果（まとめて外した `without_environment` と、1つずつ外した `without_each`）、根拠ファイルの相対パスと SHA-256、回帰の除外の行の下書き（`exclude_draft`、理由の分類は空）、`review=PENDING` を持つ |
| `evidence/<run_key>/` | U1 以降。検証器ごとの実行引数、版、標準出力・エラー、終了値、生 JSON、トレース、検算・再生結果。U2 ではモデルと証明の検査記録も保持 |
| `formal.json` | U1d。`--regress-out` を指定したときだけ。`schema=kirimasim-regress.formal/1` で、欄は `schema`、`tools`、`checks` だけ。`tools` は名前と版（UNR の版、元の実行の kirimasim の版とコミット、検証器と再生用の kirimasim は実行ファイルの `sha256:<ハッシュ>`）。計画の対象ごとに、計画順で、名前が対象の ID、種類とモードが `cover` のチェックを1件。判定が `ERROR`、`MAPPING_ERROR`、`INCONSISTENT`、`DISAGREEMENT` なら `error`。それ以外は探索の答え（証明が判定を決めた点は `search` に残した U1 の答え）で、`REACHABLE` は `reached`、深さ、エンジン（再生できた最初の検証器）、秒数と、その到達例の再生の波形 `evidence/<run_key>/<検証器>/replay/replay-<サンプル+1>/wave.vcd` のパス、手書きの bin 条件の未達は `unknown`、それ以外で探索を完了した有界の未達（`NOT_REACHED_WITHIN_DEPTH`）は深さ・エンジン・秒数付きの `unreached`、時間切れは `timeout`、その他は `unknown`（既達の点、試行0回、コードの点を含む）。`UNREACHABLE` の表し方は回帰側の形式に無いので、決まるまで出力しない（証明、候補、除外に関する情報を書かない）。`manifest.json` のハッシュの一覧に入る |

`selected` は計画の対象数、`unselected` は計画外の測定項目数です。後者の内訳は `directives`、`points`、`unmeasured` の各配列と、U3 の `code`（計測したコードの点）、`code_unmeasured`（未計測のコードの点）で種類別に記録します。コードの点の `points.json` の行は `label` が `null` で、`ordinal`、`arm` と、カウンター `{"count": n}`（未計測なら `null`）を持ちます。`instances` は二重集計しません。各対象は一度だけ数え、`scan_counts` と `verdict_counts` はそれぞれ合計が `selected` になります。対象の文字列をファイル名として実行・展開しません。

`results` の1行の例です。これは U1 で両方式が深さ3まで到達例を得られなかった場合です。検証器の生の値は残します。

```json
{
  "id": "state_11",
  "scan": "MISS",
  "verdict": "INCONCLUSIVE",
  "reason": "NO_WITNESS_WITHIN_BUDGET",
  "backends": {
    "informal": {"depth": 3, "status": "INCONCLUSIVE"},
    "native": {"depth": 3, "status": "NOT_REACHED"}
  },
  "evidence": ["evidence/0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef/"]
}
```

上のハッシュは説明用です。`scan` では `verdict=NOT_RUN`、`reason=SCAN_ONLY`、`backends={}`、`evidence=[]` とし、照合や測定の異常は個別理由を優先します。`analyze` でも `HIT` は `NOT_RUN/ALREADY_HIT` とします。未試行は `NOT_RUN/NO_ATTEMPT`、未対応は `UNSUPPORTED`、照合不能は `MAPPING_ERROR` として区別します。

### OUT-02　UNR の終了値

| 値 | 意味 |
|---:|---|
| 0 | 入力の有効な `scan` を完了。`MISS` も正常な抽出結果。`analyze` では全対象が既達または決着済み |
| 2 | 計画・入力・照合の不備、仮定の矛盾、出力先の衝突。実行前に発覚した場合は理由を標準エラーへ |
| 3 | 実行失敗、壊れた証拠、再生不一致、矛盾する結論、内部エラー |
| 4 | 未試行、未対応、時間切れ、未決着の点が残る |
| 130 | 利用者による割り込み。SIGTERM による終了も同じ |

複数の問題がある場合は 130、3、2、4、0 の順に優先します。判定済みの点は原因とともに残します。正常な全点既達は終了値0で、検証器を起動しません。空の対象一覧は入力不備です。終了値0は除外承認を意味しません。

## 5. 到達性解析

### BMC-01　既存の検証器との接続

U1a と U1b は単一トップ、単一 `posedge clk`、1ビットの入出力と状態、同期更新、1サンプルで条件が決まる名前付き `cover property` を共通範囲とします。対象外の構文や未解決モジュールは `UNSUPPORTED` とします。計画のクロックの `posedge` 以外のエッジ（括弧で囲んだもの、ビット選択や式、マクロで書いたものを含む）と、エッジを指定せずにクロックを待つイベントは `CLOCK_NOT_SUPPORTED`、条件が使うマクロや `let` の定義をたどっても1サンプルで決まると確かめられない cover は `COVER_NOT_SINGLE_SAMPLE`、`` `include `` で別のファイルを読む DUT は `SOURCE_NOT_SELF_CONTAINED` で、どれもその点を検証器で探しません。`label` に階層のある cover は、`formal.top` のモジュールの generate ブロックの中にあると DUT の文字列で確かめられたものだけを探します。下の階層のインスタンスの cover（インスタンスのクロックは別の信号かもしれないため）と、位置を特定できない書き方は `SCOPE_NOT_SUPPORTED`、generate ブロックの中にクロックと同じ名前の宣言があるか、ないと確かめられない cover は `CLOCK_NOT_SUPPORTED` です。ブラックボックスへの暗黙の置換は禁止です。U1c は InFormal と、多ビット対応の独自版で多ビットの信号と初回リセットの仮定を扱います。共通範囲の外で得た結果は、両方式の試験の合格に数えません。

1. 実行前にトップ、DUT ソースと展開条件、ラベル、仮定、初期値を照合します。テスト刺激、乱数の値、未達時の固定入力を仮定に取り込みません。
2. `kirimasim-formal` と `kirimasim-formal-native` の各実行ファイルへ `TOP DEPTH SOURCE.sv NEW_DIR` を引数配列で渡します。同一モデルの cover はまとめて探索できます。コマンド文字列の評価は行いません。各出力先を分離し、時間超過時は子プロセスも停止してログを残します。
3. `DEPTH=N` はサンプル 0 から N−1 までを含みます。初期値がない状態は任意です。リセット条件は DUT と明示した仮定に従います。宣言初期値や同期代入の更新前のサンプルを保存します。
4. `kirimasim-formal/1` の `backend`、`top`、`depth`、`assumptions`、全体の状態と終了値の対応を[共通仕様](https://github.com/kurochan001/kirimasim-formal-tests/blob/606d314e9ff8b2c6c7efff9ff8da571b50715e07/docs/spec.ja.md)に従って検査します。`properties` は順序に依存せず、種類と ID で1対1に照合します。選択対象外も含めた DUT のプロパティ一覧と突き合わせて欠落・重複を検出します。ID は、generate ブロックや下の階層のものも含めて `formal.top` からの相対名（`counts[2].cp`、`u.cs`）とし、カバレッジの `simulation.instance` からの相対名と比べます。テストベンチの `bind` で入ったインスタンス（`analysis.inspect.hierarchy.bound`）の cover は、DUT 単独にはないので除きます。
5. 全体が `INCONCLUSIVE` でも、個別の `COVERED` を捨てません。assert の `FAILED` は独立した設計上の所見として記録します。一致する cover の証拠を別に検査し、assert による失敗を到達不能の根拠に使いません。

#### 計画と設計の照合（P8 M1、2026年12月14日）

`analyze` は、検証器にかける未達の点があるとき、起動の前に再生用の kirimasim の `inspect`（P8 M1、`kirimasim.introspect/1`）で2つの照会をします。1つは元の実行の `--top` とソース列で `simulation.instance` を、もう1つは `formal.source` だけを `formal.top` をトップにして展開した DUT（検証器と再生が見るもの）です。どちらも `--depth=all` で、その下のすべてのインスタンスを含めます（テストベンチの `defparam` は DUT の中のインスタンスにも届くため）。照会の出力は `evidence/inspect/` に、結果は `report.json` の `analysis.inspect` に残します。

| 照らすこと | 合わないとき |
|---|---|
| インスタンスが `module` で、定義が `formal.top`、定義のファイルが `formal.source` | 計画の不備、終了2で何も書かない |
| `formal.clock` が1ビットの入力ポート。他の入力ポートの名前と幅が `formal.inputs` と同じ（D1） | 同上 |
| UNR が駆動できないポート（inout、ref、interface、名前のないポートと、1つの packed な整数型でない入力。`real`、`string`、unpacked 配列など）がない | 未達の点をすべて `UNSUPPORTED`（`PORT_NOT_SUPPORTED`）にし、検証器を起動しない。計画の `formal.inputs` にあるそのような入力も、入力の不一致ではなくこの理由にする |
| 2つの階層が、同じ相対パスに同じ定義・同じファイルのインスタンスを持つ。テストベンチの `bind` で入ったインスタンスは、ポートがすべて入力なら観測だけとみなし（`analysis.inspect.hierarchy.bound`）、その下も比べない | 未達の点をすべて `UNSUPPORTED`（`HIERARCHY_DIFFERS`）にし、検証器を起動しない |
| すべてのインスタンスのすべてのパラメーターの種類・型・値が、シミュレーションと DUT 単独で同じ（K2。代入で同じ値を与えた場合も同じとみなす。UTF-8 でない文字列は、0.7.0 以降の `valueHex` のバイト列でも比べる。下位のインスタンスは `u.INV` のように相対パスで示す） | `formal.parameter_overrides: {}` と申告していれば終了2。申告がなければ未達の点をすべて `UNSUPPORTED`（`PARAMETERS_OVERRIDDEN`）。一致すれば申告がなくても `PARAMETERS_UNCONFIRMED` で候補を止めず、候補の `parameters.source` を `inspect` にして照会の出力を根拠に加える |

`inspect` のない本体（P8 M1 より前）や、照会が失敗・時間切れ（120秒）・読めない出力のときは、状態を `UNAVAILABLE` にして照合せずに続けます。そのときは到達例の再生が入力の食い違いを `MAPPING_ERROR`（`FORMAL_INPUTS_MISMATCH`）で見つけ、パラメーターは計画の申告だけを根拠にします。照会できないことで判定が緩むことはありません。照会は根拠を足すか、合わない計画を止めるだけです。

現行の2つの CLI には、UNR の計画からは変えられない制約があります。固定版のソースで確認した内容です。解消は検証器側への要求として[開発の優先順位](development-priorities.ja.md#他リポジトリへの要求)に載せます。

| 制約 | フォーク（追加 CLI） | 独自版 | UNR の扱い |
|---|---|---|---|
| 内部の時間予算 | プロパティ単位3秒、`prove` 全体25秒で固定 | Z3 の1問あたり既定3秒。N1 では `formal.native_budget` で指定可能 | `timeout_s` は外側の打ち切りだけに使う。内部予算の値を証拠に記録し、延ばせたように表示しない |
| 未達の理由 | 深さまで探索した未達と予算切れを区別せず `INCONCLUSIVE` | 探索を完了した未達は `NOT_REACHED`、未決着は `INCONCLUSIVE` | フォークの未達を `DISAGREEMENT` の根拠に使わない。`formal.json` ではフォーク単独の未達を `unknown` にする |
| 対象の選択 | ファイル内の全プロパティを実行 | 同じ | 計画外のプロパティも台帳で照合し、結果は選択した点だけに反映 |
| ラベルの位置 | トップ直下の単純なラベルだけ。generate ブロックや下位階層にプロパティがあると実行エラー（終了値3。[kirimasim-formal#8](https://github.com/kurochan001/kirimasim-formal/issues/8)） | generate ブロックと下位階層のプロパティも、相対名の ID で報告する | 独自版の報告は相対名で照合する。フォークを選ぶと、そのような DUT では `BACKEND_FAILED` になる。検証器の拒否を未達や成功に読み替えない |
| 入力の形 | 自己完結した1ファイル | 同じ | 複数ファイルの DUT は `UNSUPPORTED`。ファイルの連結や書き換えで合わせない |

`formal.native_budget` があれば、独自版の探索ごとに実効予算、版、信号表、検査を終えた先頭からのサンプル数と理由を照合します。照合できない報告は `REPORT_INVALID` です。検査済みの数は証拠があれば `sample + 1`、完全な未達なら指定深さと一致しなければなりません。`query_timeout`・`total_timeout`・`unknown` で止まった点は未決着です。検査済みの範囲内で別の検証器の到達例が再生できたら `DISAGREEMENT` です。探索が打ち切られても報告済みの到達例は個別に再生します。外側の `timeout_s` でプロセスを止めたときは途中の報告を使いません。この節の予算は帰納的検査に適用しません。

前件の追加検査を要求した場合、`analysis.backends.native.antecedents` に検証器が前件を報告した assert のラベルごとに `status`、`reason` と `checked_samples` を記録します。検査済みの長さは後件の時点までです。`REACHED` では前件が成立した `sample` と後件の最後の条件を観測した `completion_sample`（`0 <= sample <= completion_sample < depth`） も記録し、元の報告の `trace` が後件まであることと信号表への一致を検査します。後件が複数の条件からなるとき、その最初の条件が破れても、前件の診断には最後の観測まで合法な経路が必要です。したがってアサーションの違反と、診断で指定深さまでにそのような経路がないこと（`NOT_REACHED`）は両立します。`INCONCLUSIVE` は残り時間の不足などを示します。追加検査だけの時間切れは通常の探索を取り消しません。診断のトレースは再生済みの到達例には数えず、必須の動作の照合やレビューを代替しません。

### BMC-02　個別の判定と検算

| 根拠 | UNR の判定 |
|---|---|
| `COVERED` かつ到達例の構造検査と元の DUT での再生（状態の照合、到達時点の確認）に成功 | `REACHABLE`。刺激、最初に確認したサンプル、再生結果を添付 |
| `NOT_REACHED`、`INCONCLUSIVE`、探索打ち切り、証明が未検査 | `INCONCLUSIVE`。深さと未決着理由を記録 |
| 再生の時点0で初期値のない状態が X・Z で、以後の照合や到達時点の確認が通らない。または時点0だけの到達例で、その状態のために仮定が X になることを確認した | `INCONCLUSIVE`、理由 `WITNESS_NEEDS_INITIAL_STATE`。リセットや初期値、目標の有効条件を見直す |
| 独自版が到達例に `unknown_reads` を報告した。または再生の時点1以降で到達例の0か1が X・Z になり、上記の初期値依存にも下記の書き込み専用配列の例外にも当たらない | `UNSUPPORTED`、理由 `FOUR_STATE_DIFFERENCE`。該当する到達例を根拠に使わない |
| 合法な経路の消失、矛盾した仮定 | `INCONSISTENT`。消失した範囲を記録し、仮定を再点検 |
| 検証器の適用範囲外、2値化が妥当と確認できない | `UNSUPPORTED`。必要な意味論を明記 |
| その条件で成立する到達例と、その点を否定する有効な証明が併存 | `DISAGREEMENT`。証拠を隔離して要調査 |
| 出力欠落、結果形式の不整合、構造検査の失敗、再生での0と1の食い違い、到達時点の不一致 | `ERROR`。未取得、未対応、値の矛盾を理由で区別 |
| 第6節を満たす全時点の証明 | `UNREACHABLE`。証明した範囲を明記 |

到達例の検査は、UNR 自身の構造検査と kirimasim での再生に分けます。UNR は SystemVerilog の式や遷移を自分で評価しません。共通試験の検算は設計ごとに手書きしたモデルを使いますが、UNR は任意の DUT を扱います。遷移、仮定、目標の正しさは、元の DUT を4値で動かして確かめます。

独自版の有界検査では、状態に `u.q` や `slot[0].u.q` のような DUT からの相対名を使えます。波形の階層を一段ずつ照合し、名前と幅が一致する信号を一意に特定します。添字は符号付き32ビットの範囲です。入力はトップのポートに限ります。対象の cover はトップ直下か、トップのクロックで動くことを確認できるトップ内の generate ブロックに置けます。子インスタンスの状態は照合できますが、その中の cover は対象外です。

独自版の `signals` で `kind: state` と宣言された1次元メモリーの要素は、同じ配列で幅、添字方向、符号の一致を要求します。フォークの波形にある要素は、DUT 直下の `logic` または `reg` の配列宣言から幅と添字範囲を確認できたものを扱います。再生用のテストベンチから各要素を読み取り専用の wire に接続します。初期値は設定しません。

名前付き cover の再生で、配列の使用がすべて `always_ff` 内の要素全体へのノンブロッキング代入の左辺だと確認できた場合に限り、各要素が時点0から連続して全ビット X である期間を許します。最後の該当サンプルを `check.json` の `write_only_x_through` に要素別に残します。既知の値が異なる場合、一部のビットだけが X の場合、Z の場合、既知の値が再び X になる場合は通常の照合に従います。

1. **構造検査**　フォークの `vcd` と独自版の `trace` をサンプル列に正規化します。`formal.inputs` の全信号があること、信号名とビット幅、値が0か1であること、サンプル数が `sample+1` であること、`0 <= sample < depth` を検査します。出力先外を指す証拠のパスを拒否します。独自版の `signals` がある場合は、[共通仕様 0.3 案](https://github.com/kurochan001/kirimasim-formal-tests/blob/43058a8/docs/spec-0.3.ja.md)に沿って、各信号の幅が左右の整数の添字の差の絶対値に1を足した値で、`signed` が真偽値であることを検査します。全サンプルで信号集合が表と一致し、幅1は整数の0か1、多ビットは左端を最上位とする幅どおりの2進文字列でなければなりません。符号の変換やゼロの補完はしません。`kind` がある場合は入力の集合と幅も計画に照らします。表を持たない旧独自版の形式では幅1の整数だけを受け取ります。
2. **再生**　`formal.inputs` から再生用のテストベンチを生成し、計画と同じ DUT ファイルを変更せずに実体化します。DUT のモジュールより前に宣言された `typedef enum` の入力は、測定時と DUT 単独の `inspect` で幅と型名が一致する場合、生成した接続で `$unit::型名'(入力)` とキャストし、DUT を先に置いて `--single-unit` で再生します。各サンプルの入力をクロックの立ち上がり前に駆動し、`--state=4`、`--fail-on-error`、波形出力を付けて実行します。再生の結果ファイルの `diagnostics` は警告0・エラー0を要求します。生成したテストベンチは DUT の出力ポートをつながないので、その警告（`unconnected-output-port`）だけを `-Wno-unconnected-output-port` で止めます。計画に書き漏らした入力は、本体の未接続ポートの警告でここで検出し、計画の不備として扱います。内部状態の強制代入、`--init-values` の変更、DUT の書き換えで証拠を成立させてはいけません。
3. **状態の照合**　再生の波形から各立ち上がり直前の値を読み、到達例の全信号を全サンプルで、ビットごとに比べます。どこかのビットで0と1が食い違えば0と1の食い違い、そうでなく到達例が0か1としたビットが X・Z なら X・Z の食い違いです。時点0の X・Z は、リセットなどで上書きされて時点1以降の照合と到達時点の確認がすべて通れば、到達例はその値に依存していないので `REACHABLE` を妨げません。X・Z だった信号は証拠に記録します。失敗の件数と診断を照合します。kirimasim 0.7.5 以降では診断の階層名の末尾をソースのラベルと照合し、それ以前では階層名にラベルを加えます。検証器の一覧にある assert の失敗は `assert_failures` に記録し、ラベルを特定できなければ `REPLAY_FAILED` とします。仮定の違反は原則 `WITNESS_VIOLATES_ASSUMPTION` です。
4. **到達時点の確認**　カバレッジは成功数の合計だけを持ちます。立ち上がりを `sample` 回で打ち切った再生と `sample+1` 回の再生を比べ、対象の `attempts` が各回数に等しく、`successes` が前者で0、後者で1であることを確認します。差が1でも前者が0でなければ、到達例が示すサンプルより前に成り立っています。状態が一致しているのに条件の読み方が検証器と違うので、`ERROR` とします。`sample=0` では1回の再生で `successes=1` を確認します。再生ごとのカバレッジ、結果、波形を証拠に保存します。

時点0だけの到達例で、計画にある DUT 直下の assume だけが1件失敗し、入力と既知のビットが一致した場合は、初期値への依存を調べます。対象は1行で書いた符号なしの単純な式と `|->` です。信号を再生値と到達例の値にそれぞれ置き換え、別のモジュール（`replay-1/assumption/check.sv`）で本体に評価させます。どちらでも前件が真で、初期値が不明な信号を含む式が再生で X、到達例で真のときだけ `WITNESS_NEEDS_INITIAL_STATE` とします。診断できなければ仮定違反のままです。

再生用のテストベンチのトップ名と DUT のインスタンス名は UNR が決めます。再生のカバレッジでは、そのインスタンスの階層名とラベル、種類、行、列で対象を照合します。状態の食い違いは、最初に現れたサンプルと値の種類（X・Z か、0と1の違いか）で上の表の行に分類します。

この手順が扱えるのは、1サンプルで条件が決まる cover だけです。複数サンプルにまたがる cover の到達時点の確認は、U1 では `UNSUPPORTED` とします。

有効な到達例が1つあれば、別方式の時間切れは反証になりません。選択した検証器の時間切れは別途終了値4で通知します。同じモデル・対象で、到達例の時点を含む探索を完了して未達と報告した場合は `DISAGREEMENT` です。単なる未決着や短い探索と区別します。破損した出力は終了値3です。

仮定の矛盾を優先して報告し、矛盾が現れる前の有効な短い到達列も保存します。もう一方の検証器が失敗していれば、判定は `INCONSISTENT` のまま `notices` に残し、終了値は OUT-02 の優先順位どおり3にします。独自版の `first_illegal` は最初に経路が消えたサンプルです。深さを延ばしても過去に得た証拠を消しません。

`analysis.backends.informal.legal_samples` は仮定を満たす経路がある先頭からのサンプル数です。フォークの `assumption_depth_raw` が正なら、その値に1を足した数です。0のときは、追加の `sample0_check` が `IMPOSSIBLE` なら0、`LEGAL` なら1、`INCONCLUSIVE` または追加検査のない旧版なら `null` とします。追加検査の結果は同じ場所に残します。`LEGAL` では検査用の VCD の存在を確かめます。この VCD は目標の到達例には使いません。経路がないと分かった時点の到達例や、報告した長さと追加検査が矛盾する結果は `REPORT_INVALID` とします。

## 6. 到達不能の証明とレビュー

### PR-01　証明の採用条件

有限深さでの探索で2方式とも未達を報告しても、`UNREACHABLE` にはしません。生の `informal.shell/1` の `unreachable` は調査用です。既存の共通 CLI のみを使う U1 では `UNREACHABLE` は出力しません。

U2 では、対象と仮定を含む同一モデルで、検査可能な帰納的不変条件、または到達状態集合を閉包まで完全列挙した記録を要求します。IC3/PDR や k 帰納法を利用する場合も、証明方式、補助条件、初期化、検査結果を保存します。Z3 は独自版で条件の充足可能性を調べるソルバーであり、証明対象の RTL の意味や仮定は呼び出し側が定めます。

状態を `s`、入力を `i`、次状態を `s'`、初期条件を `I`、環境条件を `A`、遷移関係を `T`、到達目標を `G`、候補不変条件を `P` とします。時系列条件は履歴を持つ監視回路を状態に含めます。独立した検査器で次の3式が全て充足不能であることを確認します。

| 検査 | 反例を探す式 |
|---|---|
| 初期状態の包含 | `I(s) ∧ ¬P(s)` |
| 許された遷移に対する閉包 | `P(s) ∧ A(s,i) ∧ T(s,i,s') ∧ ¬P(s')` |
| 目標との排他性 | `P(s) ∧ A(s,i) ∧ G(s,i)` |

例題の `cp_11` では `P = !(hi && lo)` です。初期値 `00` は条件を満たし、保持時も更新時も条件が保存されます。`cp_10` には同じ排他性が成り立ちません。`unknown`、時間切れ、検査情報の欠落は `INCONCLUSIVE` です。

上の3式を誰が作ったモデルで検査するかで、確かめられる範囲が変わります。検査の経路は次の2つです。2026年12月14日の [U2a の調査](notes/u2a-investigation-2026-12-14.ja.md)で、経路 A を L0 と L1 で実行し、到達不能の5件すべての証明書が固定版の検査器で確認されました。2026年12月17日に独自版の開発版で経路 B の1ビットの検査も実施しました。

| 経路 | 内容 | 独立に確かめられる範囲 | 残る前提 |
|---|---|---|---|
| A　証明書 | 上流の `informal shell --certificate` は、決着したプロパティごとに証明書を書き出す。到達不能な cover には AIGER の証明回路が付き、Certifaiger、AIGER ツール、Kissat で検査する（[上流の説明](https://github.com/kurochan001/kirimasim-formal/blob/2e6dd928f2a91f3792948bd2de36adc9cdc6eb3f/docs/certificates.md)） | InFormal の証明エンジンとその SAT ソルバー | 検査の対象は InFormal が SV から作ったビットレベルのモデル。svlang の展開とビット展開の誤りは検出できない。不変条件は AIGER の番号で表される |
| B　RTL 名の不変条件 | 目標の否定、または人が RTL の信号名で書いた補助不変条件を、独自版の帰納的検査（slang と Z3）にかける | SV の展開とソルバーの両方 | 独自版に帰納的検査が必要（共通仕様の P4 の一部）。不変条件を人が書くか、経路 A の結果を RTL の名前に戻す |

[U2a の調査](notes/u2a-investigation-2026-12-14.ja.md#u2b-の設計の提案)を受け、経路 A の独立検査を通った点は、検査の範囲（`checked_scope`）を明示して PR-02 の候補判定に進めます（D5）。経路 B は追加の検査です。補助不変条件は証明の対象です。仮定として追加してはいけません。

#### 独自版の帰納的検査（経路 B、N2）

- [計画例](example/plan-induction.json)のように `proof.routes` に `induction` を加えると、証明書を検査し、仮定と実ヒットの整合を確認した `UNREACHABLE` の各点に、同じ RTL と仮定で `--induct` を実行します。コードの点では経路 A と同じモニター付きの RTL を使います。モニターの構造の証明は経路 A で確認します。探索の `formal.backends` に独自版がなくても `NATIVE` か `--native` が必要です。
- `proof.invariants` は対象 ID ごとに、その点の目標を排除する不変条件全体を書きます。単純な状態名、`1'b0`、`1'b1`、括弧、否定・論理積・論理和・排他的論理和・等値・不等値の演算子を使えます。全信号は1ビットです。指定のない点は独自版が状態だけからなる目標の否定を作ります。入力を参照する目標には不変条件を指定します。式を RTL や仮定に書き込みません。
- 各点を外側から `proof.timeout_s` で止めます。`induction.json` の対象、仮定、信号表、指定した不変条件、予算、3項目と終了値を照合します。初期成立・保存・排除がすべて `UNSAT` のときだけ判定を維持し、経路 A の候補条件を適用します。`induction` に結果を記録し、候補には検査した RTL、実行記録、標準出力・標準エラー、報告のハッシュを追加します。
- `SAT` は `INCONCLUSIVE / INVARIANT_REJECTED` です。到達を示す入力列には数えません。未決着と打ち切りは `INCONCLUSIVE`、独自版の入力拒否は `UNSUPPORTED`、報告の破損や終了値の不整合は `ERROR` です。いずれもその点の候補は出しません。経路 A の証明書と検査記録は残します。

別途、合法な初期状態と入力の存在、リセットの解除、対象クロックの進行、到達可能な状態からの合法な継続を確認します。矛盾や想定外の行き止まりがあれば証明を採用しません。仮定ごとに根拠、緩和時の変化、入力を固定していないかを記録します。入力制約がある場合は「指定した環境の下で到達不能」と表示します。刺激不足による固定と設計仕様の制約を区別します。

矛盾がないことだけでは、必要な動作を消す仮定を検出できません。例題の `en=0` は矛盾しませんが `cp_10` を消します。仮定を使った証明には次の2つを追加します。

1. 仮定を外したモデルでの結果を併記します。外すと到達する点は、その仮定に依存した到達不能です。
2. 計画の対象のうちシミュレーションで既達の点と、計画が必須の動作として指定した cover が、その仮定の下でも到達可能であることを同じ検証器で確認します。到達できなくなる点が1つでもあれば、判定は `INCONSISTENT`、理由は `OVERCONSTRAINED` とし、その仮定に頼る候補を出しません。

必須の動作の一覧に漏れがあると過剰な仮定を見逃します。一覧もレビューの対象です。計画に一覧を書く形式は U2a で提案しました（[調査記録の5節](notes/u2a-investigation-2026-12-14.ja.md#5-計画の形式の提案)の `formal.required`）。U2b で `formal.required` に確定しました（IN-01）。

#### U2c の実装（1ビットの信号を使う回路）

`proof.import_invariants` は真偽値で、`induction` を含む計画に書けます。既定は偽です。真なら、`proof.invariants` に式を指定していない対象に、同じ実行で独立に検査した証明書から不変条件の候補を作ります。`induction.origin` はそれぞれ `plan`（手書き）、`certificate`（取り込み）、`negated_cover`（目標の否定）です。

1. 証明書の bad 出力から記号表を通してモデルのビットをたどり、モデルの制約と合わせて、必要な入力と状態を求めます。状態名を復元する際は経路 A の表示と同じく InFormal のビット展開順を使います。省略があり得る表示用の文字列は使いません。
2. 状態の各値 s について、制約を満たすどの入力 u でも bad が0なら真となる式を作ります。式は状態だけを参照します。これは証明の候補を選ぶ処理です。初期状態からの到達性や遷移はこの列挙から結論しません。
3. 取り込みは単純な1ビットの信号名、関係する入力と状態が計10ビットまで、モデルと証明書の AND が計4096個までで、独自版が受け取れる長さの式に限ります。対応が欠けた場合や上限を超えた場合は `INCONCLUSIVE / INVARIANT_UNAVAILABLE` として保留します。
4. この式を独自版に渡し、経路 B の3項目すべてと PR-02 の条件を適用します。式は仮定に加えません。計画で式を手書きした場合と同様に、証明の失敗は到達例に数えません。

#### U2b の実装（経路 A）

2026年12月14日の U2b は、開発の優先順位の D5 の推奨案（経路 A を先に実装し、確かめた範囲を表示して候補に含める）で実装しました。保守者が別案を選んだら直します。

1. `analyze` は U1 の探索の後、DUT を証拠のディレクトリに写し、上流シェルに `analyze -sv12`、`elaborate -top`、`clock`、`reset -none`、`set_engines informal-bmc informal-ic3`、 `prove -property [join [get_property_list -include {type cover}]]` の Tcl と `--certificate` を渡して、DUT のすべての cover を1回で証明にかけます。2以上の k-induction は証明書を出さないので使いません。`join` は、`[2]` を含む名前に Tcl のリストが付ける波括弧を外すためです。
2. シェルの性質と仮定の一覧、`informal.shell/1` の報告、証明書の要約を計画とカバレッジに照らします。要約が指す Btor2 のモデルは、この実行の `work/` にあり、唯一の `bad` が `<formal.top>.<ラベル>`、制約が有効な仮定とちょうど一致しなければなりません。要約の `file` と `bit_level_model` は、そのモデルの名前から決まるファイル（`prop_N.btor2.cert.aig` か `prop_N.btor2.trace`、`prop_N.btor2.model.aig`）だけを認めます。別の cover の証明書を借りられないようにするためです。ビットレベルのモデルの入力・ラッチ・bad・制約の数も Btor2 と合わせます。違えば `ERROR`（`CERTIFICATE_MODEL_MISMATCH`、`ASSUMPTIONS_MISMATCH`、`PROOF_REPORT_INVALID`）です。
3. 到達不能の証明書は Certifaiger、`aigsplit`、`aigtocnf`、Kissat ですべての条件が充足不能（終了値20）、到達の証明書は `aigsim` で bad に届くことを確かめます。1つでも認められなければ、その実行の結論をすべて使わず `ERROR`（`CERTIFICATE_INVALID`）、時間切れは `INCONCLUSIVE`（`CERTIFICATE_CHECK_TIMEOUT`）、証明書がなければ `INCONCLUSIVE`（`NO_CERTIFICATE`）です。
4. 確かめた証明は、U1 が未決着（終了値4）にした点を `UNREACHABLE`（`CERTIFICATE_CHECKED`、終了値0）にします。検証器の到達例（再生できたもの、または検証器が `COVERED` と報告したもの）があれば `DISAGREEMENT`（`PROOF_AGAINST_WITNESS`）、シミュレーションで既達の点をシェルが到達不能と答えれば `DISAGREEMENT`（`PROOF_AGAINST_SIMULATION`）です。どちらも終了値3です。既達の cover は、計画の対象かどうかによらず、generate ブロックと下の階層のものも含めて DUT のすべてを調べます。対象外の cover なら、所見（`findings` の `kind=disagreement`）に残し、同じ実行の点すべてに通知を付けて終了値3にします。
5. 仮定があるときは、`formal.required` のすべての cover と、シミュレーションで既達のすべての cover が、同じ実行で到達し、その到達の証明書を `aigsim` で確かめられなければなりません。必須の cover が1つでも到達不能なら、その実行で到達不能にした点はすべて `INCONSISTENT`（`OVERCONSTRAINED`、終了値2）、確かめられなければ `INCONCLUSIVE`（`REQUIRED_NOT_CONFIRMED`）です（既達の cover の到達不能は4の `DISAGREEMENT`）。仮定がないときに必須の cover が到達不能なら、RTL の不具合の候補として所見に残します。
6. `environment` の仮定があるときは、それらを `assume -disable` で外した2回目の実行の結果を、点ごとに `without_environment` に記録します（証明書は検査しない参考情報）。`environment` の仮定が2つ以上あれば、1つずつ外した実行も仮定の数だけ加え、点ごとの `without_each` に、仮定ごとの状態と、外すと到達する仮定の一覧 `leans_on`（その仮定に頼った到達不能。本体の実行で到達不能になった点だけ）と、決着しなかった実行の仮定 `undecided` を記録します。1つだけなら2回目の実行がそのまま `without_each` になります。どちらも判定と候補の可否には使いません（2026年12月14日に追加）。

経路 A だけの結果の候補には、`checked_scope` に「InFormal の証明エンジンと SAT ソルバーを独立に確認。SV の展開、Btor2 への変換、ビット展開は InFormal を信頼」と書きます。

### PR-02　除外の判断

- シミュレーション時の設計、インスタンス、パラメーター、リセット、仮定、目標、観測時点の対応を確認します。フォーマルの2値モデルが対象の4値動作を取りこぼす場合、除外候補を出しません。過去のファイルと RTL の同一性が不明なら、記録付きで再実行します。
- 証明が正しくても仕様上は到達すべき分岐なら RTL の不具合候補です。到達不能の理由を設計仕様、構成固定、環境制約、防御用の経路、RTL 不具合、検証条件不備、要調査に分類してレビューします。2値の証明は、故障や X の伝搬でだけ通る経路を対象にしません。防御用の経路は、除外の前に故障注入で確かめる必要がないかを判断します。
- `review-candidates.json` は確認済みの証明を持ち矛盾のない点について、`point_key`、`model_key`、`run_key`、根拠ファイルのハッシュ、適用範囲、仮定、補助不変条件、確かめた範囲（PR-01 の経路）、判定、`review=PENDING` を保持します。不一致やエラーのある実行、基準再実行をしていない実行、パラメーターの一致を確認できない点から候補を出しません。U2b は候補にしない理由を点ごとの `withheld` に記録し（同じ実行のどこかに `ERROR`・`DISAGREEMENT`・`INCONSISTENT`・`MAPPING_ERROR` の判定か、終了値を上げた通知がある `RUN_HAS_PROBLEMS`、`BASELINE_NOT_RERUN`、DUT に `parameter` の語か `#(` があって、上書きなしの申告も `kirimasim inspect` による値の一致もない `PARAMETERS_UNCONFIRMED`、計画が必須とした cover の `REQUIRED_BEHAVIOUR`、下の `FOUR_STATE_GAP` と `UNINITIALIZED_STATE`）、判定は `UNREACHABLE` のまま残します。
- U2b は、2値の証明が4値の動作を取りこぼすおそれを、まず証明のモデルと再生で機械的に見ます。点のモデル（Btor2）に DUT のポート（`formal.clock` と `formal.inputs`）でない自由な入力があるとき（InFormal は X・Z のリテラルを `informal_x_N`、未接続の信号を `<名前>_undriven` という自由な入力に置き換えます）と、同じ実行の他の点の再生が `FOUR_STATE_DIFFERENCE` か `WITNESS_NEEDS_INITIAL_STATE` を見つけたときは `FOUR_STATE_GAP`。モデルに初期値（`init`）のない状態があり、`reset` の役割の仮定がないときは `UNINITIALIZED_STATE`。初期値のない状態の一覧は、候補の `uninitialized_states` にも書き、レビューで確かめます。どれも、`idle` では未達で `+drive` では4値のシミュレーションが到達する cover を、シェルが到達不能と証明する例（`tests/fixtures/u2b`）で確かめました。`reset` の役割の仮定があるときは、初期値のない状態を基準再実行の波形で、クロックの各立ち上がりの直前に読みます。どれかの状態が初めて X でなくなった立ち上がり（リセットが効いた時点）から試験の終わりまでに、X・Z の状態があれば、リセットがその状態を決めていないので `UNINITIALIZED_STATE` とします。試験が後でその状態に値を入れても同じです（その前に X が伝わりうるため）。波形にない状態、InFormal が作った状態（`$past` の `informal_past_N` など）、どの状態も決まらない試験、波形が読めないかクロックの立ち上がりがない場合も、確かめられないので `UNINITIALIZED_STATE` です。結果は点の `proof.states_after_reset` と候補の `states_after_reset` に記録します（2026年12月14日に追加。`tests/fixtures/u2b/xgap_reset.sv`）。
- 証明のモデルを目標・仮定に関係する範囲まで縮小する版では、入力や初期値のない状態がモデルから消えることがあります。計画のポートが欠けるか、どのポートも目標・仮定から参照されている場合、同じ `informal` の `lower` で設計全体の入力・状態を別に調べ、両方で見つけた注意点を残します。設計全体のモデルには cover がないため、履歴の依存は仮定からだけ追加します。同じ実行の `--emit-svmeta` が記録した設計名とモデル全体の SHA-256 も照合します。結果と証拠を `inventory`、`inventory.btor2`、`inventory.svmeta.json` に記録し、調べられなければ `FOUR_STATE_GAP` で候補を保留します。証明書と照合するモデルは当該目標の元のファイルのままです。
- ただし、証明が依存しない `informal_past_N` は、上の2つの `UNINITIALIZED_STATE` の対象から外します（2026年12月24日に追加）。InFormal は DUT のすべてのアサーションの `$past`、`|=>`、`##` のためにこのレジスタを作り、どの点のモデルにも入れます。点のモデルで、目標（`bad`）と仮定（`constraint`）から、式の引数と、状態の初期値・次の値を最後までたどり、行き着かないものだけを外します。仮定が読むものは外しません。DUT のレジスタは、行き着かなくても外しません。定義のない節点があってたどれないモデルでは、何も外しません。InFormal は式を簡約せずにモデルに書くので、`$past(x) ^ $past(x)` のように値に影響しない読み方も依存として残ります（`test_history_of_a_property` で確かめます）。外した状態は、点の `proof.unrelated_states` と候補の `unrelated_states` に記録します。`uninitialized_states` にも、これまでどおり残します。
- 2値のモデルは、RTL をクロックごとの等式として読みます。シミュレーションはプロセスを順に実行するので、X のリテラルも未接続の信号もない RTL でも値が違うことがあります。`UNREACHABLE` の点が1つでもあれば、`analyze` は再生用の kirimasim に DUT だけを `--dump-sir=1` で展開させ、その出力を次の表に照らします。1つでも見つかれば、その実行の `UNREACHABLE` の点をすべて `FOUR_STATE_GAP` で候補にしません。判定は変えません。見つけたものがどの点に影響するかは調べません（2026年12月23日に追加）。

  | 種類（`kind`） | 見つけるもの | 例 |
  |---|---|---|
  | `LOOP` | 組み合わせループ。論理式では消えるものも含む | `assign a = b ^ b ^ en; assign b = a;` |
  | `STALE` | 読んでいる信号が変わっても再評価されないプロセス | `always @(en) q = s;`、代入より先に読む `always_comb` |
  | `NEVER_RUN` | 待っている信号が変わらず、一度も実行されないことがある `always @(…)`。互いの出力を待つ場合も含む | `always @(*) q = 1'b0;` |
  | `ORDER` | クロックで動くプロセスがブロッキング代入で書き、別のクロックのプロセスが読む信号 | `always @(posedge clk) a = en;` と `always @(posedge clk) q <= a;` |
  | `INITIAL` | ほかの信号の値で決まる初期値 | `logic b = a;` |
  | `ACTION` | アサーションの動作文が書く信号。InFormal のモデルに入らない | `cover property (…) q = 1'b1;` |
  | `MAKES_X` | 既知の値から X を作りうる `/`、`%`、`**` | 除数が0になりうる除算 |
  | `UNREADABLE` | この検査が読めない書き方を含むプロセス | 複数の駆動元、遅延、`$random` |
  | `UNAVAILABLE` | 展開の出力が得られない、または読めない | `--dump-sir` のない本体 |

  読めないものを「問題なし」とは扱いません。結果は `report.json` の `analysis.elaboration`（`status`、`query`、`gaps`、`evidence`）に、展開した DUT とその出力は `evidence/elaboration/` に残し、候補の根拠に加えます。`LOOP`、`STALE`、`NEVER_RUN`、`ORDER`、`ACTION`、`MAKES_X` は、`idle` では未達で `+drive` では到達する cover を、シェルが到達不能と証明する例で確かめました（`test_example_proof.py` の `test_model_gap`）。
- U2b は、検査器が認めた不変条件を、シミュレーションがたどった状態に照らします。基準再実行（`--rerun-baseline`）に `--wave` と `--wave-scope=<simulation.instance>` を足して DUT の波形を取り、その波形と、到達例の再生の波形の、クロックの各立ち上がりの直前の値で、モデルの制約と証明書の bad を3値（0、1、X）で評価します。名前は Btor2 の名前と InFormal のビット展開の順序で当て、波形にない名前・幅の違う名前・昇順の範囲は X にします。制約がすべて1のまま bad が1になれば、4値のシミュレーションが証明の到達不能な状態を通ったので、InFormal のモデルと kirimasim の DUT の読み方か、ビットへの名前の当て方が違います。その点は `DISAGREEMENT`（`INVARIANT_AGAINST_SIMULATION`、終了値3）です。bad か制約が X なら `FOUR_STATE_GAP` で候補を出しません。制約が0になったクロックから後は、仮定の外なので照らしません。結果は点の `proof.simulation` と候補の `simulation_check` に残します。照らせるのは試験が実際に通った状態だけで、到達不能を示す根拠にはなりません（`idle` だけの試験は、X でだけ通る経路を通りません）。2026年12月14日に、L0・L1 の到達不能の点はすべての波形で破れず、ビットの順序をわざと逆にすると L1 の `gu_guard` は5つのクロックで破れました。
- U2b の候補の `invariant` は、確かめた不変条件の証明書の bad（不変条件の否定）と制約を、RTL の名前で書いたレビュー用の表示です（例題 L0 の `cp_11` は `lo & hi`、L1 の `gu_guard` は IC3 が見つけた補助不変条件）。ビットレベルのモデルに記号表がないので、Btor2 の input・state の順で各ビットは下位から、という InFormal のビット展開の順序を信頼して名前を付けます。判定には使わず、読めない証明書では `null` です。フォークが記号表を書けば（要求 F7）、順序を信頼しなくて済みます。
- 候補には、kirimasim-regress の計画の `[[coverage.exclude]]` に人が写せる項目（ビルド、種類、点、理由の分類、根拠にする証拠の相対パスと `manifest.json` のハッシュ）を添えます。承認者の欄は UNR が書きません。点の名前の書式と、根拠から UNR の証拠を指す方法は回帰側と決めます。
- 承認時は人が理由、対象版、承認者、日時、有効範囲を別記録に残します。記録先は kirimasim-regress の計画の除外の行です。RTL、入力条件、測定定義、検証器や検査器の版が変われば再確認します。対象の実ヒットが見つかった場合は適用を停止します。
- UNR は自動除外しません。将来の回帰連携でも生の既達数・測定点数と、承認済み除外数・調整後の分母を併記します。調整後の分母が0なら率は未定義です。失敗、未試行、未決着、未計測の区分を保持します。

教材 `local-coverage-unreachable` の分類とは次のように対応させます。同じシリーズの中で語彙が2つにならないようにするためです。

| 教材の分類 | UNR の判定 | 条件 |
|---|---|---|
| 到達可能 | `REACHABLE` | 到達例を元の DUT で再生できた |
| 到達不能 | `UNREACHABLE` | 仮定が初期化（リセット）だけの証明 |
| 条件付きの除外 | `UNREACHABLE` と適用範囲 | 環境の仮定を使い、過剰な仮定の検査に合格した証明。仮定と適用範囲を候補に記録 |
| 未分類 | `INCONCLUSIVE` | 有界の未達、帰納法の不成立、証明の未実行 |
| 無効 | `INCONSISTENT`、理由 `OVERCONSTRAINED` | 仮定が必要な動作を消している |
| エラー | `ERROR` | ツールの失敗、証拠の欠落、仮定の過不足。教材は時間切れもエラーにするが、UNR では `INCONCLUSIVE` |

## 7. コードカバレッジへの拡張

P12 の出力が実装された時点で、測定定義の版、観測イベント、インスタンスと展開後のソース対応、非計測理由を固定します。コードから抽出した目標が本体の測定と一致することを、到達例を両方に通して検査します。

| 対象 | 必要な到達条件 | 誤判定を防ぐ確認 |
|---|---|---|
| 行（手続き文） | そのプロセスが起動し、外側の分岐やループ条件を満たし該当文を実行 | 同じ行にある別の文、先行する制御移動、最終的な出力値と実行有無を区別 |
| 分岐 | 実行経路と該当する if の真偽、case の選択肢または default | 優先順位、ワイルドカード、X/Z、暗黙の else の扱いを本体と照合 |
| トグル | ビットごとに 0→1 と 1→0 を別の目標として観測 | P12 M3 の時刻スロット末の比較を再現。クロック立ち上がりだけの観測で代用できない場合は未対応 |
| FSM | リセット、イネーブル、前状態と次状態を含む遷移 | 状態が既達でも個別の遷移が可能とは限らない。符号化、自己遷移を照合 |
| 式・条件 | 対象の項が実際に評価され、指定した値や組合せを取る | 短絡評価、符号拡張、ビット幅、未知値を考慮 |
| 機能 bin・cross | サンプルイベントと `iff`、bin 所属、同時成立条件 | 既定・除外・違反 bin、遷移履歴、`at_least`、クラス依存を区別 |

U3 以降は、既存 cover がない測定点から監視条件を生成します。生成器の版と元の測定点への対応表を保存し、監視回路の追加によって DUT の動作や制約が変わらないことを確認します。現行形式で失われる情報があれば発行元の仕様拡張を先に提案します。

### U3 の入口（2026年12月14日）

`scan` は `code-1`（行と分岐）と `code-2`（トグルを含む）を IN-02〜IN-04 に従って照合します。行と分岐は kirimasim 7576f3bf、トグルは P12 M3 対応版、式（`code-3`）と FSM（`code-4`）は 0.7.1 の実出力で分類を確認しました。計画に対応表（`code_targets`）がなければ、`analyze` は未達のコードの点を `UNSUPPORTED`（`NO_FORMAL_TARGET`）とし、その点の検証器を起動しません。対応表がある場合の探索と再生は下の U3b です（2026年12月14日）。トグルの目標は下の U4a です。

### U3a　目標と測定点の対応

2026年12月17日に、本体の依存関係でビルドする[生成器の試作と実行手順](../tools/targets/README.md)を追加しました。`always_ff` 内の文、`if` と通常の `case` の一部を扱います。イベント待ちの開始は時刻0にも数えられるため、クロックごとの文の目標に含めません。計画には引き続き `code_targets` で表を明示します。

生成器は、本体と同じ固定版の slang を使う本体の付属ツールにします（D6）。元の `point_key`、測定定義の版、展開後のインスタンス、種類、位置、`ordinal`、`arm` と生成目標の識別子を対応付けます。生成器の版、生成目標の内容、対応表のハッシュを証拠に残し、これらが変わった場合は古い証明を流用しません。目標のない未達点には引き続き `NO_FORMAL_TARGET` を記録します。

実際の実行条件より狭い目標を生成すると、通るはずの箇所を到達不能と誤判定します。次の検査を行います。

- **網羅と排他**　`if` の真偽、`case` の各項目と `default` は暗黙の分岐先も含めます。各分岐先の条件の論理和が、その分岐文を実行する条件と等価で、同時に2つ以上を選ばないことを検証器で確かめます。反例があればその文の全目標を `MAPPING_ERROR` とします。X・Z によって両側を数えうる `?:` にはこの排他条件を適用せず、測定を再現できるまで `UNSUPPORTED` とします。
- **回数の一致**　乱数刺激を含む複数の実行で、各監視条件の成立回数と本体の `count` を測定点ごとに比較します。1点でも違えばその種類の生成器は不合格とし、その種類から候補を出しません。
- **目標の取り違えの検出**　真側と偽側を入れ替えても網羅・排他は成立します。対応表とは独立に、分岐の向きごとの実行回数が異なる入力を使い、各点の `arm` と実測回数を照合します。

**既定パラメーターの確認**　本体の生成器 0.2 は、`localparam` 以外の値パラメーターがあれば `default_parameters` に全件を記録します。例は `{"MASK":"0011"}` です。名前をキーとし、値は最上位ビットから全幅を並べた1〜64桁の2進文字列です。空のオブジェクトや形式の誤りは終了2です。生成した条件に定数を埋め込むため、`analyze` は DUT 単独と測定時の `inspect` の両方で、上書きがなく、名前・幅・値が対応表と一致することを確認します。同じ値の上書きでも型が変わり得ます。確認できない場合、対応表を使う未達点は `UNSUPPORTED`（`TARGET_PARAMETERS_UNCONFIRMED`、終了4）とします。測定時と DUT 単独で値が違う場合には従来どおり `PARAMETERS_OVERRIDDEN` を適用します。

**対応表の形式と検査（2026年12月14日、`kirimasim_unr/targets.py`）**　対応表は `schema=kirimasim-unr.targets/1` で、欄は `generator`（`name`、`version`）、`definitions`（`code-1` か `code-2`）、`top`、`clock`、DUT のソースの `source_sha256`、`targets` と任意の `default_parameters` です。目標は `id`（識別子）、`kind`（`line`、`branch`、U4a の `toggle`）、`instance`（DUT からの相対。当面は DUT 直下の空文字列だけ）、`line`、`column`、`ordinal`、`arm`（`branch` は本体と同じく、`if` の `true`・`false`、`case` の項目の0からの番号、`default`）、`condition`（クロックの立ち上がりでサンプルした値の式）を持ちます。`line` の目標は、その文を囲む分岐の向きの目標を `parent` に書けます（省略可能、U3c。同じインスタンスの `branch` の目標で、たどって元に戻ってはならない）。分岐文には、すべての向き（暗黙の else と、書いていない `default` を含む）と、文そのものの `line` の目標（文を実行する条件）を置きます。`case` の項目の条件は、項目を上から順に比べる意味のとおり、前の項目に当たらないことを含めて書きます（`default` は、どの項目にも当たらないこと）。形の誤りと、`top`・`clock`・`source_sha256` が計画と違う対応表は入力不備（終了2）です。点ごとの検査は次のとおりで、通らない目標の点は `MAPPING_ERROR` にします。

| 検査 | 理由 | 範囲 |
|---|---|---|
| 目標が指す点が、DUT のインスタンスの計測された点にない | `TARGET_NOT_FOUND` | その目標 |
| 点はあるが `arm` が違う（番号のずれ、向きの取り違え） | `ARM_MISMATCH` | その分岐文の全目標 |
| 分岐文の向きが測定とそろわない、文の `line` の目標がない | `DECISION_INCOMPLETE` | その分岐文の全目標 |
| 監視を加えた再実行で、目標の cover の成功数が点の `count` と違う | `TARGET_COUNT_MISMATCH` | その種類の全目標 |
| 再実行で、文の構造の監視 `unr_x_<文の目標>` が成り立った（分岐文の「実行するときちょうど1つの向き」か、`parent` があれば「文の条件と親の向きの条件が等しい」が崩れた） | `DECISION_VIOLATED` | その文（`parent` があれば親の向きの文）の下の全目標 |
| 再実行で、DUT の元の点の回数が変わった、または再実行できない | `MONITOR_CHANGED_DESIGN`、`TARGET_COUNT_MISMATCH` | 全目標 |

`code_target_runs` があれば、その各実行も監視を加えて再実行し、同じ検査をします。どれか1つの実行で通らない目標は使いません。監視は、DUT の写しの `formal.top` の `endmodule` の直前に、同じ行に並べて書きます（ラベルは `unr_t_<目標>` と、分岐文か `parent` のある文ごとの `unr_x_<文の目標>`。DUT にこの名前があれば入力不備）。他の行は動かないので、元の点の位置は変わりません。再実行は元の実行の引数で、DUT のソースだけを写しに替えます。シミュレーションで通った状態しか見ないので、試験が訪れない状態でだけ狭い目標（[基準回路](example-u3/README.md)の `targets-narrow.json`）は見つかりません。そのため U3b・U3c では、`unr_x_` の監視も検証器で探し、証明にかけます。

### U3b　元の測定点での再生

第5節の構造検査と状態の照合を行い、生成した監視条件を含まない元の DUT に `--code-coverage` を付けて再生します。テストベンチが変わるため、基準実行と再生で DUT の階層名を対応付け、DUT 内の相対階層、位置、種類、`ordinal`、`arm` を照合します。対応が一意に決まらなければ `MAPPING_ERROR` です。

最初の対象は、立ち上がりごとに高々1回実行する同期回路の文と分岐です。到達例のサンプルを `s` とし、立ち上がり `s` 回までの `count` が0、`s+1` 回までが1であることを確認します。`s=0` では最初の1回で確認します。全検査を通った点だけを `REACHABLE` とします。時点が食い違えば `ERROR`、測定時点を再現できない構文は `UNSUPPORTED`、有界探索だけで未達なら `INCONCLUSIVE` です。

**実装（2026年12月14日）**　計画の `code_targets` が対応表を指すと、`analyze` は次の順に進めます。

1. 対応表を読み、`top`・`clock`・`source_sha256` を計画と DUT に照らします（違えば終了2）。未達の `line`・`branch` の点ごとに、測定点の種類、DUT からの相対インスタンス、行、列、`ordinal` が同じ目標を探します。ない点は `UNSUPPORTED`（`NO_FORMAL_TARGET`）です。
2. U3a の検査（測定との対応、監視を加えた再実行での回数）を行い、通らない目標の点を `MAPPING_ERROR`（U3a の理由）にします。証拠は `evidence/targets/`（対応表の写し `table.json`、監視の実行 `monitors/`、検証器が読む DUT の写し `dut.sv`）で、`report.json` の `analysis.targets` に記録します。
3. 検証器は、監視を加えた DUT の写しを、元の cover の点と合わせて1回で探します。報告の cover の一覧は、シミュレーションの cover と監視の cover（`unr_t_`、`unr_x_`）を合わせたものと照らします。点の探索の対象は目標の cover `unr_t_<目標>` です。`search_key` には写しのハッシュが入り、run_key には対応表のハッシュと生成器が入ります。
4. どれかの検証器が文の構造の監視 `unr_x_<文の目標>` に到達したら、その文（`parent` があれば親の向きの文）の下の目標を使う点はすべて `MAPPING_ERROR`（`DECISION_VIOLATED`）にします。到達例を再生できた点も同じです（網羅か排他、または親との一致が崩れた対応表の目標は使わない）。到達例の場所は点の `decision` と `analysis.targets.decisions` にあります。
5. 到達例は、監視のない元の DUT を、目標の種類だけを付けた `--code-coverage=<種類>` で再生します（立ち上がり `s` 回と `s+1` 回）。再生のカバレッジで、種類、`<テストベンチ>.dut` からの相対インスタンス、行、列、`ordinal` が同じ点をファイル番号によらず探し、ない、2つ以上ある、`arm` が違う場合は `MAPPING_ERROR`（`REPLAY_POINT_NOT_FOUND`、`REPLAY_POINT_AMBIGUOUS`、`REPLAY_ARM_MISMATCH`）です。`count` が上の条件を満たさなければ `ERROR`（`REACH_TIME_MISMATCH`）。状態の照合と時点0の X・Z の扱いは BMC-02 と同じです。
6. 点の `generated_target` に、目標の識別子、ラベル、条件を残します。回帰向けの `formal.json` には cover の点と同じ規則で書きます。証明は下の U3c です。

### U3c　証明の対象とレビュー候補

第6節の独立検査に先立ち、元の測定点から生成目標、証明モデルの `bad` までを対応表で照合します。生成目標と元の測定点の対応が未確認なら `UNREACHABLE` にしません。証明書の検査だけでは、生成器が RTL の実行条件を正しく表したことは分かりません。対応を検査した範囲と信頼した変換を `checked_scope` に明記します。

最初は宣言初期値を持ち、追加の仮定を使わない回路で確認します。仮定を使う場合は PR-01 の必須動作と既達点の検査を維持し、必要な動作を確認できなければ候補を出しません。独立検査に通った証明にも PR-02 の基準再実行、パラメーター、4値との差の検査を適用します。候補は元の測定点に結び付け、自動除外しません。

**実装（2026年12月14日）**　計画に `proof` があると、U3b の探索の後に次の順で進めます。

1. 上流シェルで、監視を加えた DUT の写し（`evidence/targets/dut.sv`、検証器が探したものと同じ）のすべての cover（元の cover、目標 `unr_t_`、構造の監視 `unr_x_`）を1回で証明にかけます。証明書の検査、仮定と必須動作、既達点、4値との差、波形との照合は U2b と同じです。既達点には、計画の実行と `code_target_runs` のどれかで回数が1以上の点の目標も含みます（計画の点なら、計画の実行で未達でも、到達不能の証明は `DISAGREEMENT`）。`proof_key` には写しのハッシュと対応表のハッシュ・生成器が入ります。
2. 点の目標が到達不能と確かめられても、次の「錨（いかり）」がすべてそろわなければ `INCONCLUSIVE`（`MAPPING_NOT_PROVEN`、終了値4）にします。(a) 対応表の回数を2つ以上の実行で比べた（`code_target_runs`）。(b) 行か分岐の目標の到達例を元の DUT で再生して、点の回数が合わなかったことがない（`REACH_TIME_MISMATCH` など。生成器は不合格。行の目標は `parent` の監視で分岐の向きに結び付くので、2つの種類をまとめて扱う）。(b2) 対応表の行と分岐のすべての目標が、どれかの実行でその点の回数が1以上か、その点の到達例を再生できたか、検査器が認めた証明書で到達不能のどれか（形式検証では到達するのに何も確かめていない目標は、別の点の条件を持っているかもしれない。同じ回数の実行を2つ渡しても、選ばなかった点の目標を入れ替えた対応表を見分けるため）。(c) 点の文から `parent` をたどった根の文までの、各文とその向きと親の向きの目標が U3a の検査を通った。(d) その途中の構造の監視 `unr_x_` がすべて、検査器が認めた証明書で到達不能。(e) 根の文の条件が `1'b1`（立ち上がりごとに実行する文）。
3. 上流シェルが構造の監視に到達し、検査器がトレースを認めたら、検証器の到達と同じく、その文の下の目標を使う点を `MAPPING_ERROR`（`DECISION_VIOLATED`）にします。
4. 錨の記録は、点の `proof.structure`（`chain`、`monitors`、`root`、`root_condition`、`anchored`、`problem`）と `analysis.proof.structure` にあります。
5. 候補の `exclude_draft` に元の測定点（`point` のインスタンスに加えて `source`、`ordinal`、`arm`）を書き、`target`（目標）、`table`（対応表の写しのパス、ハッシュ、生成器、測定定義、回数を比べた実行 `count_runs`）、`structure` を加えます。証拠のハッシュには、目標と錨の監視の証明書、対応表の写し、監視を加えた DUT が入ります。`checked_scope` には、向きの条件そのもの（RTL の `if` の条件の書き換え）と根の文が立ち上がりごとに実行されることは生成器を信頼し、試験の実行の回数でだけ確かめたことを書きます。
6. 対応表の `definitions` は、シミュレーションの測定定義と同じでなければなりません（`code-2` の実行に `code-1` の対応表は可。違えば終了2）。
7. 分岐の目標は、`if` 文の向き（`true`、`false`）と、`case`（`casez`・`casex`・`case inside`、`unique`・`priority` を含む）の項目（`0`、`1`、…、`default`）を受け付けます。DUT のその位置が `if` 文でも `case` 文でもない分岐の目標（`?:`。本体は条件の位置に数え、条件が X・Z なら両方を数えうる）の点は `UNSUPPORTED`（`CONDITIONAL_NOT_SUPPORTED`）で、探しません。生成した目標の条件は2値で書かれているので、DUT に4値の書き方（X・Z のリテラル（基数の後に空白があるものを含む）、`?`、`===`、`!==`、`==?`、`!=?`、`casex`、`casez`、`$isunknown`。注釈は除く）があれば、コードの点は候補にしません（`FOUR_STATE_GAP`。目標のモデルには X の自由な入力が現れないため）。X・Z の入力でだけ通る向き（すべての値を項目に書いた `case` の `default` など）は、PR-02 のとおり2値の証明の対象外で、候補の `checked_scope` にそう書きます。

### U4a〜U4c　測定種別ごとの拡張

各種別で、測定点の対応、実測回数、再生時の初回到達、証明と候補の検査を繰り返します。観測時点と成立条件は第7節冒頭の表に従います。トグルのようにクロック間でも成立する目標に U3b の立ち上がり回数の比較をそのまま使いません。

**U4a の目標生成**　`unr-targets --toggle TOP CLOCK DUT.sv` は内部レジスタの `code-2` の対応表を生成します。立ち上がり前の値から、同一手続き内で最後に有効になるレジスタ全体へのノンブロッキング代入を選びます。有効な代入がなければ値を保持します。最下位から N 番目のビットについて、`rise@N` の `ordinal` は 2N、`fall@N` は 2N+1 です。手書きの表と同じ回数・再生・証明の検査を適用します。

**リセット後のトグルの再探索**　計画の `formal.assumption_roles` に `reset` があり、サンプル0のトグルが `WITNESS_NEEDS_INITIAL_STATE` となった点を、検証器ごとにまとめて1回だけ再探索します。深さと仮定は同じで、探索用の写しで該当する目標だけを2回目の立ち上がりから有効にします。補助レジスタが最初だけ0、その後は1であることを確認してから取り除き、元の DUT で状態と初回の変化を確かめます。再探索の記録は `analysis.backends.<検証器>.after_first` に残します。再探索で到達例が見つからなくても元の保留を維持し、証明には元の目標を使います。

**U4a の実装（2026年12月14日）**　トグルの目標は、クロックの立ち上がりでサンプルした値で、その立ち上がりがビットをその向きに変えるときに成り立つ条件です（レジスタの次の値と今の値の比較。例: `hi <= !hi && lo` の `rise@0` は `!hi && en && lo`）。立ち上がりの時刻スロットでだけ変わるレジスタなら、本体が時刻スロットの終わりで数える変化は、その立ち上がりの目標と1対1で対応し、U3b の立ち上がり回数による到達時点の確認（`k` 回で0、`k+1` 回で1）をそのまま使えます。

1. 対応表の `kind` に `toggle` を加えます。`arm` は `rise@<ビット>` か `fall@<ビット>`、`signal` に宣言の名前（添字なし）を書きます。ビットは本体と同じく、パックした値の最下位ビットからの位置（`arm` の番号）で、監視は `((signal) >> N) & 1'b1` で読みます（`logic [0:1] q` の `rise@0` は `q[1]`。`byte`、`int`、enum、パックした struct も同じ）。`parent` は書けません。トグルの目標は `definitions` が `code-2` の対応表にだけ書けます。`signal` が点の位置の宣言の名前でない、添字を付けた対応表は終了2です。
2. 点の信号が立ち上がりの間に変わりうるなら、その点は `UNSUPPORTED`（`TOGGLE_NOT_EDGE_SAMPLED`）で、検証器を起動しません。DUT の文字列を、注釈と文字列の中身を除いて、モジュールの項目（手続きのブロックとその文全体、関数・タスク・generate の構文、`assign`、宣言やインスタンス）と、名前の使われ方（条件や assert の中は読むだけ、代入の左辺は書く、呼び出しの引数・ポートの接続・`for` の見出し・`++` は書くおそれ。迷えば書く）に分けて読み、受け付けるのは次のすべてを満たす信号だけです（`kirimasim_unr/rtl.py`。読めない文字列は断ります）。点の位置の宣言が `formal.top` のモジュールの直下の項目である（generate のブロック、手続きのブロック、関数の中の宣言は、監視が読むモジュールの直下の名前と別の信号）。ポートでない。DUT に `force`・`release`・`deassign`・`.*` の接続がなく、別のモジュールがその信号をトップの名前からの階層名で使わない。関数・タスク・generate の構文の中で使わない。書くおそれのある使い方はすべて、`always_ff` か `always` の、ちょうど `@(posedge <clock>)` のブロックの中の nonblocking 代入の左辺で（遅延や他のイベント制御のないブロック）、少なくとも1つある。入力、クロック、`assign` のネット、ブロッキング代入で時刻スロットの途中に戻るパルスは未対応です。
3. 対応表の回数の検査（U3a）は行・分岐と同じです。加えて、トグルの目標ごとの構造の監視 `unr_x_<目標>` を、影のレジスタ（`unr_v_`、`unr_p_`、`unr_s_`）と一緒に写しに加えます。2回目以降の立ち上がりで、1つ前の立ち上がりの目標と、その間のビットの実際の変化（`rise` なら0から1）が食い違うと成り立ちます。試験の実行で成り立てば、その目標を使いません（`DECISION_VIOLATED`）。
4. 検証器が探す写しには、目標の cover だけを加え、影のレジスタを入れません（到達例の状態が元の DUT の状態と同じになり、再生で照合できるように）。トグルの監視は、試験を流した写し（`evidence/targets/monitors/dut.sv`）で上流シェルの別の実行にかけ（`analysis.proof.toggles`）、証明書を検査します。その実行が失敗すれば、トグルの点は失敗の判定を受け、到達例を再生できた点は `notices` に残します。
5. トグルの点を `UNREACHABLE` にするのは、目標の証明書を確かめ、錨の (a)（2つ以上の実行で回数を比べた）、(b)（トグルの目標の到達例の再生で回数が合わなかったことがない）、その目標のトグルの監視が検査器の認めた証明書で到達不能、がそろったときだけです。文の列がないので (c)〜(e) と、行・分岐の (b2) は使いません（監視が目標をビットの変化に結び付けるため）。
6. 候補の `checked_scope` には、目標の条件（次の値の式）と、信号が立ち上がりの時刻スロットでだけ変わることを生成器と文字列の検査に頼ったことを書きます。証拠には試験を流した写しと、トグルの監視の証明書が入ります。
7. 監視はモジュールの末尾に書くので、条件の名前はモジュールの直下の名前として読まれます。そのため行と分岐の目標も、点の文と、`parent` をたどった文が、`formal.top` のモジュールの直下の手続きのブロック（`always` の類、`initial`、`final`）の中にあり、そのブロックが自分の名前を宣言していなければ使います。それ以外（generate の構文、関数、タスクの中の文、名前を宣言するブロックの中の文）の点は `UNSUPPORTED`（`SCOPE_NOT_SUPPORTED`）で、探しません（U4a の独立レビュー）。

**U4b・U4c の実装（2026年12月31日、生成器の開発版 0.3）**

[式と FSM の例](example-u4/README.md)のように、計画の `code_targets` に `{"kind":"expression","path":"…"}` または `{"kind":"fsm","path":"…"}` を指定します。1計画で生成する目標は1種類です。測定時は式と FSM を同時に選べます。表の `definitions` は式が `code-3`、FSM が `code-4` です。従来のパスだけの指定は行・分岐・トグルに使います。

- **式**　`--expression` はトップの `always_ff` で毎回評価される `if` の条件かノンブロッキング代入の右辺の、2項の論理積・論理和を扱います。位置ごとに全11点を要求し、同じ `left`、`right`、`operator` を照合します。両項の真偽が既知なら探索条件を数え、その他は4値の真理値表で数えます。短絡で未評価の右項と、評価して偽の右項は別の測定点です。X・Z でだけ発生する3点には `condition` がなく、未達なら `FOUR_STATE_ONLY` です。残り8点では、探索条件と独立に作った真理値表の不一致を監視し、その証明書も検査します。片方の項が未知でも起こり得るマスクと右項の決定は、2値の証明だけでは候補を出しません。
- **FSM**　`--fsm` は同じクロックの `always_ff` で、明示した通常の `case` の各項の中で全体に既知の定数を代入する内部レジスタを扱います。初期値と各代入先が項目の値に含まれること、初期値・幅・宣言名が全点で一致することを確かめます。表の `signal` は宣言名、`initial` は幅付き10進定数です。保持は0回で、初期状態は最初に1回加算します。立ち上がりごとに最後に有効となる代入で次状態を求め、前後の値が異なるときだけ進入先と遷移を数えます。実際に観測した前後の状態と目標の一致は、U4a と同じく別の写しで証明します。クロック間でも変わり得る信号は `FSM_NOT_EDGE_SAMPLED` です。`unknown`、`other` の区分は実測0回を要求し、探索対象外の `FSM_UNCLASSIFIED` とします。
- **共通**　表の対象となる全点を本体の実測回数と比較します。1点でも異なるとその種類を不合格にします。U3・U4 を通じて、同じ種類の有効な点のうち少なくとも1点で異なる回数を観測することも証明の採用条件です。行・分岐は構造の監視を共有するため一緒に扱います。式と FSM は、環境変数 `UNR_TARGETS` の実行ファイルで元の DUT から表を再生成し、版・各点・条件まで確認します。再生成に失敗した場合は `MAPPING_NOT_PROVEN` で保留します。到達例の再生には元のカウンターを使います。

### U5 の到達例探索と再生（開発版）

[探索用の計画](example-u5/plan-search.json) は `bin` を明記した対象だけを持ちます。任意の `bin_search` は `sample`（`before_posedge`）、`stimulus_width`（入力幅の合計の整数倍で、指定した深さを収容できる65,536ビット以下の幅）、`conditions`（coverpoint の対象 ID ごとに DUT の信号と値の等値条件を列挙した論理積）、任意の `crosses`（cross の対象 ID ごとに同じインスタンスの異なる coverpoint の対象 ID を並べた配列）を持ちます。条件には入力ポートのビット列に対応する符号なし整数（最大64ビット）と、ほかの1ビット信号の0か1を指定できます。各サンプルの入力は `formal.inputs` に書いた順で、各ポートの左端のビットから連結します。`model_key` にはその bin の条件を展開して含めます。

検証器に渡す DUT の写しに、サンプル直前までの成立回数が `at_least - 1` に達し、かつ今の条件が成立するかを調べる cover を加えます。回数は0から始め、必要な直前回数で止めます。cross は各成分が同一サンプルで成立することを求めます。元の測定や別の入力列の回数は足しません。`--rerun-baseline` では測定時の波形でも各条件の回数を照合します。

基準再実行時の `analysis.baseline.bin_search.catalog` は、単純な自動 cross の対応を追加で確認した記録です。本体の `--dump-sir=1` と測定の `design` を functional-1 の規則で照合し、生成位置の `$coverage.new` が持つ項目番号の並び、ソース位置、ラベル、ビン数と直積の番号を検査します。直積は先頭の項目が最上位です。矛盾は入力エラー、設計を確認できない場合や未対応の構築命令は `UNAVAILABLE` とし、後者では入力列の探索と実測による再生を続けます。

到達例は元のテストベンチで `+stim`（左から順に、末尾を0で埋める）と `+edges`（立ち上がり回数）を使って再生します。サンプル t に対して t 回と t+1 回の2実行で同じ入力列を使い、設計、インスタンス、波形、全指定条件と実カウンターを照合します。対象の回数が必要回数の1つ手前から必要回数に変わったときだけ到達を認めます。手書きの条件による探索は証明に使わず、`proof`、`code_targets` との併用を拒否します。

### U5 の回帰結果との照合（開発版）

ソース名のあるコードの候補には、回帰の測定点の種類・識別子・集計対象かを `regress` に残します。識別子は種類、インスタンス、ソース名、行、列、`ordinal`、`arm` の配列から M3c と同じ方法で算出します。位置が変わらなくても証明条件が変われば再確認が必要です。

[`audit`](example-u5/README.md) は外部の除外1行、レビュー時と現在の `analyze`、回帰の `coverage/code.json` を読みます。除外の `evidence` からレビュー時の出力一覧をハッシュで特定し、両方で証拠と測定点の一致、独立検査済みの候補、3つのキー、ツールと測定条件を確認します。回帰の全体実行で同じビルド、設計、版、点の集計と加算対象の各実測が0回なら `MATCHED`（終了0）、確認できなければ `RECHECK`（終了4）を標準出力に JSON で返します。この処理は承認や除外の適用を行いません。`evidence` の書式は提案です。

## 8. 運用と受け入れ

初期版は信頼できるローカル入力で動作させます。外部サービスやクラウドへの送信は行いません。実行ログや波形には非公開 RTL の情報が含まれるので、作業ディレクトリに限定します。再現に必要な版、サンプル数、時間制限、実行時間、対象数、結果別の件数は記録します。性能目標値は実測後に設定します。

実装段階ごとに[受け入れ試験](acceptance.ja.md)を実施します。誤って `UNREACHABLE` とする事例、異なる設計への証明の流用、証拠のない除外、対象点の無言の欠落は1件でもリリースを止めます。

## 9. 改訂履歴

| 版 | 日付 | 変更 |
|---|---|---|
| 0.2 追記 | 2026年12月31日 | 第7節に U4b・U4c の対象と照合方法、PR-02 に証明用モデルを縮小する版の入力・状態の検査、IN-01・IN-03 と第7節に U5 の分類・照合を追記 |
| 0.2 追記 | 2026年12月30日 | `--single-unit` と enum 入力の再生、対応表の `default_parameters` の照合、U4a の目標生成を追記 |
| 0.2 追記 | 2026年12月30日 | BMC-02 に階層名とメモリー要素の照合、アサーションの診断、初期値に依存する仮定と `unknown_reads` の扱いを追記。U4a にリセットを仮定したトグルの再探索を追記 |
| 0.2 追記 | 2026年12月24日 | generate ブロックの中のプロパティを、`counts[2].cp` のような相対名で扱う（[#2](https://github.com/kurochan001/kirimasim-unr/issues/2)）。IN-01 の `label`、`formal.assumptions`、`formal.required`、BMC-01 の報告の照合、PR-01 の Tcl と既達の cover の検査が対象。対象にできるのは `formal.top` の generate ブロックの cover だけで、下の階層のものは `SCOPE_NOT_SUPPORTED`。終了値、キー、計画の形式の版は変えていない |
| 0.2 追記 | 2026年12月24日 | PR-02 の `UNINITIALIZED_STATE` で、目標にも仮定にも影響しない `informal_past_N`（無関係なアサーションのために InFormal が作るレジスタ）を対象から外し、`unrelated_states` に記録する（[#6](https://github.com/kurochan001/kirimasim-unr/issues/6)）。判定、終了値、キーは変えていない |
| 0.2 追記 | 2026年12月23日 | PR-02 に、展開した DUT（`kirimasim --dump-sir=1`）を調べる検査を追加。組み合わせループ、再評価されないプロセス、実行順で決まる値、アサーションの動作文による書き込みなどがあれば、`UNREACHABLE` の点を `FOUR_STATE_GAP` で候補にしない。判定、終了値、キーは変えていない |
| 0.2 追記 | 2026年12月23日 | 第1節で、フォークの固定版を 2e6dd92 にしている理由の誤りを訂正。スイートの基準構成 `2026.12.1` にフォークは載っていない。固定版と規則は変えていない |
| 0.2 追記 | 2026年12月22日 | 固定版の一覧の kirimasim を 2772e55f（0.6.1）から公開版の 0.7.1（e7a1e0c8）に更新。UNR が読む出力の違いは、`sources`、`files.coverage_sha256`、`code-3`・`code-4` の追加と、クラスで宣言した covergroup の `type` の名前。0.7.1 で全試験が通ることを確かめた。BMC-01 の計画と設計の照合で、文字列パラメーターの `valueHex`（0.7.0 以降）も比べる。分類と判定の規則は変えていない |
| 0.2 追記 | 2026年12月18日 | レビューの修正。BMC-01 で断るイベント・cover・DUT の書き方（`SOURCE_NOT_SELF_CONTAINED` を含む）を明記。BMC-02 の到達時点の確認を、行・分岐と同じ「0回の後に1回」にし、仮定の矛盾と同時に起きたもう一方の失敗で終了値を3にする。IN-04 の列はバイト単位。OUT-01 の入力に対応表を加え、OUT-02 で SIGTERM を割り込みと同じ扱いにする。第7節の4値の書き方の検査は、基数と数字の間の空白（`4'b 1x`）も読む |
| 0.1 | 2026年12月13日 | 初版 |
| 0.2 追記 | 2026年12月14日 | 固定版の一覧の kirimasim-regress を d0baa33 から、M8 をマージした 0ff3547 に更新。U1d が合わせた PR #2 の d9702782 と同じツリーで、`main`（1ecc11f）でも `src/` は同じ。回帰の読み取りで U1d の試験が通ることを確かめた。仕様の規則は変えていない |
| 0.2 追記 | 2026年12月14日 | U4a の独立レビューを反映。トグルのビットを最下位ビットからの位置で読み（`signal` は添字なし）、レジスタの検査を DUT の文字列の項目と名前の使われ方で読み直し、宣言がモジュールの直下にあることを求め、行と分岐の文にも同じ範囲を求める（`SCOPE_NOT_SUPPORTED`） |
| 0.2 追記 | 2026年12月14日 | C01 を実装。対応表の分岐の目標に `case` の項目と `default` を受け付け、`?:` の向きを `UNSUPPORTED`（`CONDITIONAL_NOT_SUPPORTED`）にする（第7節の U3a、U3c の手順7） |
| 0.2 追記 | 2026年12月14日 | U4a を実装。対応表の `toggle` と `signal`、レジスタの検査（`TOGGLE_NOT_EDGE_SAMPLED`）、トグルの監視（影のレジスタ）と別の証明の実行、トグルの錨を第7節に追記 |
| 0.2 追記 | 2026年12月14日 | U3c の独立レビューを反映。錨に (b2)（行と分岐のすべての目標の確認）を加え、(b) を行と分岐でまとめ、`code_target_runs` の既達を既達点に含め、`case` の項目を断り、DUT の4値の書き方で候補を止める |
| 0.2 追記 | 2026年12月14日 | U3c を実装。IN-01 に `code_target_runs`、対応表の目標に `parent`、第7節の U3a に親の向きとの一致の監視と複数の実行での回数の比較、U3c に証明と錨の手順（`MAPPING_NOT_PROVEN`）と候補の欄を追記 |
| 0.2 追記 | 2026年12月14日 | U3b を実装。IN-01 に `code_targets`、第7節の U3b に探索と再生の手順（監視を加えた DUT の写しの探索、`DECISION_VIOLATED`、`--code-coverage` の再生、`REPLAY_POINT_NOT_FOUND`・`REPLAY_POINT_AMBIGUOUS`・`REPLAY_ARM_MISMATCH`）を追記。U3 の入口の段落を、対応表がない場合の扱いに改めた |
| 0.2 追記 | 2026年12月14日 | 第7節の U3a に、対応表の形式（`kirimasim-unr.targets/1`）と検査（`TARGET_NOT_FOUND`、`ARM_MISMATCH`、`DECISION_INCOMPLETE`、`TARGET_COUNT_MISMATCH`、`DECISION_VIOLATED`、`MONITOR_CHANGED_DESIGN`）を追記。`analyze` の判定はまだ変えない |
| 0.2 追記 | 2026年12月14日 | U1d を実装。CLI-01 に `--regress-out`、OUT-01 の `formal.json` に状態の対応、トレースの場所、道具の版を追記。回帰側の形式は M8 の PR #2（d9702782、未マージ）で確かめた |
| 0.2 追記 | 2026年12月14日 | 第2節と第7節で U3a〜U3c、U4a〜U4c の計画と完了条件を具体化。現行の CLI・入出力・判定は変更なし |
| 0.2 追記 | 2026年12月14日 | PR-02 に、`reset` の仮定があるときも、初期値のない状態が基準再実行でリセットが効いた後のクロックに X・Z なら（確かめられない場合も）`UNINITIALIZED_STATE` とする規則（`states_after_reset`）を追記。PR-01 の6の `leans_on` は、本体の実行が到達不能とした点だけに付け、決着しなかった実行を `undecided` に分ける |
| 0.2 追記 | 2026年12月14日 | U4 の入口。IN-03 で `toggle` の点も回数で分類し、IN-01 に `toggle` の `arm`（`rise@<ビット>`・`fall@<ビット>`、未計測の宣言は空）を追記。PR-01 の6に、環境の仮定を1つずつ外した実行（`without_each`）を追記。BMC-01 の計画と設計の照合を DUT の下の階層全体（`--depth=all`、`HIERARCHY_DIFFERS`）に広げ、駆動できない入力の型を追記。IN-02.3 で入れ子の `--coverage-scope` を受理 |
| 0.2 追記 | 2026年12月14日 | BMC-01 に「計画と設計の照合」を追加。`analyze` が `kirimasim inspect`（P8 M1）でインスタンスの定義、クロック、`formal.inputs` の名前と幅、パラメーターの値を照らす（D1、K2）。IN-01 と PR-02 のパラメーターの確認に照会の結果を加える |
| 0.2 追記 | 2026年12月14日 | U3 の入口を実装。IN-01 のコードの点（`line`、`branch`、`toggle`、`ordinal`、`arm`）、IN-02 の `--code-coverage`・`--coverage-scope` と `code` の欄の検査、IN-03 の分類（`UNMEASURED`、`analyze` の `NO_FORMAL_TARGET`）、IN-04 の照合（`ARM_MISMATCH`）とキー、OUT-01 の計画外の件数 `code`・`code_unmeasured`。基準再実行は `code` も比べる。第7節に D6 の決定を記録 |
| 0.2 追記 | 2026年12月14日 | U2b で、確かめた不変条件を基準再実行と再生の波形に照らす検査を追加（PR-02。破れたら `DISAGREEMENT`（`INVARIANT_AGAINST_SIMULATION`）、X なら `FOUR_STATE_GAP`） |
| 0.2 追記 | 2026年12月14日 | U2b の候補に、確かめた不変条件を RTL の名前で書いた `invariant` を追加（PR-02。判定には使わない） |
| 0.2 追記 | 2026年12月14日 | U2b の独立レビューを反映。証明書のファイルをモデルの名前に結び付け、既達の cover を対象外も含めて調べ、仮定があれば役割によらず `formal.required` を求め、通知のある実行と `#(` のパラメーターと4値・2値の差（`FOUR_STATE_GAP`、`UNINITIALIZED_STATE`）で候補を出さない（PR-01、PR-02、IN-01） |
| 0.2 追記 | 2026年12月14日 | U2b の経路 A を実装。IN-01 に `formal.assumption_roles`、`formal.required`、`formal.parameter_overrides`、`proof` を追加。CLI-01 に証明の有効化と `--proof-tools`、OUT-01 に候補の欄、PR-01 に経路 A の手順と判定を追記。D5 の推奨案で、経路 A だけの結果も範囲を表示して候補に含める |
| 0.2 追記 | 2026年12月14日 | U2a の調査結果を PR-01 に追記。経路 A を L0 と L1 で実行した結果、経路 A だけの結果の扱いと必須の動作の一覧の形式の提案へのリンク。仕様の規則は変えていない |
| 0.2 追記 | 2026年12月14日 | U1c の例題 L1 で決めた点を追記。IN-01 の `formal.inputs` で U1c から多ビットを受理。BMC-02 の状態の照合をビットごとにし、時点0の X・Z は時点1以降の照合と到達時点の確認が通れば `REACHABLE` を妨げない。再生では出力ポートを開放した警告だけを止める |
| 0.2 追記 | 2026年12月13日 | U0 の実装で決めた点を追記。IN-02 で `--seed` と `--fail-on-error` を受理。IN-03 で選択した bin を計画外の件数に残し、警告を出す |
| 0.2 | 2026年12月13日 | [計画レビュー](notes/plan-review-2026-12-13.ja.md)を反映。段階を U1a〜U1d、U2a〜U2c に分け、開始条件を追加。計画に `formal.inputs` を追加。アサーション失敗の検査、カウンターの検査、`source` のファイル番号の扱い、RTL 変更を検出できない限界と基準再実行、U0 のキーの構成を明記。現行 CLI の制約を表にした。到達例の検査を構造検査と再生に分け、到達時点の確認方法、初期値に依存する到達例の判定を定義。証明の2つの経路、過剰な仮定の検査、教材の分類との対応、回帰の除外の行への受け渡し、生成目標の網羅と排他の検査を追加。`formal.json` の出力を追加 |
