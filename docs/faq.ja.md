# kirimasim-unr の FAQ

2026年12月23日 · [UNR とは何か](what-is-unr.ja.md) · [使い方の手引き](user-guide.ja.md) · [理由コード一覧](reasons.ja.md) · [用語集](glossary.ja.md) · [Z3 の解説](z3.ja.md) · [要求・動作仕様](spec.ja.md)

よく出る疑問への答えです。答えの根拠は[要求・動作仕様](spec.ja.md)で、この FAQ と食い違うときは仕様が正です。言葉の意味は[用語集](glossary.ja.md)にあります。

[全体について](#全体について) · [判定について](#判定について) · [scan の使い方](#scan-の使い方) · [analyze の使い方](#analyze-の使い方) · [運用について](#運用について)

## 全体について

### UNR は何の略ですか？

unreachability（到達不能性）の略です。検証の分野でも、カバレッジの未達点が到達不能かどうかを調べる解析を UNR と呼ぶことがあります。ただし kirimasim-unr は到達不能を示すだけのツールではありません。到達できる点には到達例を示し、どちらとも言えない点は未決着として理由と一緒に残します。

### UNR を使うと何がうれしいのですか？

未達の点ごとに、次にやることがはっきりします。到達例が見つかればテストを足し、仕様では起きるはずの点が到達不能なら設計者に確認し、仕様上も不要な到達不能の点なら除外をレビューします。判断の根拠（到達例、証明、検査の記録）がファイルとして残るので、後から誰でも確かめられます。

### UNR はシミュレータや検証器の代わりになりますか？

なりません。UNR は、シミュレーションを kirimasim に、到達例の探索や証明を検証器に任せます。UNR がするのは、それらの結果を照合・検査して、点ごとの判定と根拠をまとめることです。SystemVerilog の式を UNR 自身が評価することもありません。到達例が正しいかは、元の設計を kirimasim で動かして確かめます。

### いま使えるのは何ですか？

2026年12月23日の時点では、次のことができます。自分の設計で動かす手順は[使い方の手引き](user-guide.ja.md)にあります。

| すること | 対象 |
|---|---|
| 既達と未達に分ける（`scan`） | 名前付き `cover property`、行、分岐、トグル、式、FSM、名前と番号を指定した機能 bin・cross |
| 到達例を探し、元の DUT で再生する（`analyze`） | 名前付き `cover property`。対応表があれば、行、分岐、レジスタのトグル、2項の短絡式、明示初期値のある FSM の一部 |
| 到達不能を証明し、証明書を独立の検査器で確かめる（`analyze` と計画の `proof`） | 同じ |
| 独自版の帰納的検査を加える（`proof.routes` の `induction`） | 1ビットの信号だけの設計 |
| コードの対応表を作る（`unr-targets`） | トップの `always_ff` の中の文。開発版 0.3 で式・FSM も選べます |
| 回帰に渡す `formal.json` を書く（`--regress-out`） | `analyze` の結果 |

`scan` は検証器を起動しません。`analyze` は、確かめた点を `REACHABLE` か `UNREACHABLE` に、決まらない点を `INCONCLUSIVE` にします。[式と FSM の例](example-u4/README.md)で対象範囲と再現方法を確認できます。[機能 bin・cross](example-u5/README.md) は分類までです。

### 何を用意すれば動きますか？

試験を動かすだけなら、Python 3.12 以降で足ります。標準ライブラリ以外の依存はありません。`./check.sh` は、リポジトリの固定入力と、`tests/fakes` の偽の検証器・シミュレータ・検査器を使います。

自分の結果を調べるときは、することに応じて次のものを足します。

| すること | 要るもの |
|---|---|
| `scan` | kirimasim を `--result` と `--coverage` を付けて実行した出力。いまの確認に使っている版は 0.7.1 です |
| `analyze` の探索と再生 | kirimasim の実行ファイルと、計画の `formal.backends` で選んだ検証器（フォークの `kirimasim-formal` と `informal`、独自版の `kirimasim-formal-native`） |
| 行と分岐の探索 | 上に加えて、対応表。`unr-targets` で作れます |
| 到達不能の証明 | 上に加えて、フォークと証明書の検査器（下の「証明に何が要りますか？」） |

指定の仕方は[使い方の手引き](user-guide.ja.md#用意するもの)にあります。

### どんなカバレッジに対応していますか？

U0 は、DUT に書いた名前付きの `cover property` だけを対象にします。`cover sequence`、covergroup の bin と cross、未計測の点は `UNSUPPORTED` として件数だけを残します。U1 で検証器に渡せるのは、さらに範囲の狭い回路です。トップが1つで、`posedge clk` のクロックが1つの同期回路で、1サンプルで条件が決まる cover です。多ビットの信号と初回リセットの仮定はフォークと多ビット対応の独自版で扱えます（[例題 L1](example-l1/README.md)）。

コードカバレッジは、kirimasim の `--code-coverage` が出す行、分岐、トグル、式、FSM を `scan` で読めます。計画には、点の種類、インスタンスの完全階層名、位置、番号（`ordinal`）、方向（`arm`）を書きます（[plan-code.json](example/plan-code.json)）。`arm` は、`if` なら `true` か `false`、トグルなら `rise@3`（ビット3の0から1）のように書きます。

`analyze` で到達例の探索と到達不能の証明ができるのは、行、分岐、トグルです。どれも、点を通る条件を書いた対応表（計画の `code_targets`）が要ります。対応表がなければ `UNSUPPORTED`（`NO_FORMAL_TARGET`）です。

| 種類 | 対応表の作り方 | 対象 |
|---|---|---|
| 行、分岐 | [`unr-targets`](../tools/targets/README.md) か手書き | トップの `always_ff` の中 |
| トグル | [`unr-targets --toggle`](../tools/targets/README.md#本体の開発版-02)（開発版 0.2）か手書き | クロックで更新するレジスタ |

仕組みと対応範囲の詳細は[行・分岐・トグルの調べ方](code-coverage.ja.md)にあります。

式の各項の結果（短絡による未評価も含む）、FSM の状態と遷移、ソース表（`sources`）を出力するのは本体 0.7.1 以降で、[小回路](example-u4/README.md#071-の実出力との照合)の実出力が期待した回数と一致することを確かめました（2026年12月22日）。式・FSM の探索・証明は今後の作業です。

## 判定について

### 検証器が「見つからない」と言ったら、到達不能ではないのですか？

違います。いまの検証器が行うのは、決めた深さまでの探索（BMC）です。深さの中で見つからなくても、もっと先で届くかもしれません。例題の `cp_10` は深さ2では見つかりませんが、深さ3では見つかります。また、いまの2つの検証器には内部の時間予算があり、時間切れで探索を打ち切ることもあります。そのため UNR は、こうした点を `INCONCLUSIVE`（未決着）にします。

### 検証器が `unreachable` と答えたら、それを信じてよいですか？

そのままでは使いません。例題では、上流の InFormal の IC3 が `cp_11` に `unreachable` と答えています。この答えは正しいのですが、UNR は検証器の生の答えを調査用の情報として残すだけです。U2 では、証明を出した検証器とは独立に、その証明が正しいかを検査できた点だけを `UNREACHABLE` にします。2026年12月14日の [U2a の調査](notes/u2a-investigation-2026-12-14.ja.md)では、この `cp_11` の証明書（不変条件は `!(hi && lo)`）を、InFormal とコードを共有しない検査器 Certifaiger と SAT ソルバー Kissat で確かめられました。同じ日に実装した U2b では、計画に `proof` の節を書くと、`analyze` がこの手順を自動で行い、確かめた `cp_11` を `UNREACHABLE` にしてレビュー候補を出します。シェルが `unreachable` と答えても、証明書がなかったり検査が通らなかったりすれば `INCONCLUSIVE` か `ERROR` のままです。U1 の探索だけでは `UNREACHABLE` を出しません。

### 到達例が見つかったのに、なぜ kirimasim で再生するのですか？

検証器の答えが、元の設計で本当に成り立つかを確かめるためです。検証器は2値（0と1）のモデルで考えますが、実際のシミュレーションは4値（0、1、X、Z）です。たとえば初期値のない信号を、検証器は都合のよい0か1と置けますが、シミュレーションでは X のままです。再生では、元の DUT を書き換えずに到達例の入力を与え、各サンプルの状態が到達例と一致すること、仮定（`assume`）が破れないこと、到達例が示すサンプルで初めて点が成り立つことを確かめます。

### 到達不能と判定されたら、すぐに除外してよいですか？

いいえ。到達不能だという証明が正しくても、仕様では届くはずの点なら、それは RTL の不具合です。UNR はこうした点をレビュー候補として出すだけです。人が理由（設計仕様、構成の固定、環境の制約、防御用の経路、RTL の不具合など）を確かめ、除外するなら kirimasim-regress の計画に理由・根拠・承認者と一緒に書きます。RTL、入力条件、測定の定義、ツールの版が変わったら、確認し直します。

### Covered / Uncovered / UNR / undetermined の分け方と、UNR の判定はどう対応しますか？

おおむね、Covered が `HIT`（既達）、Uncovered が `REACHABLE`（到達例を再生できた未達）、UNR（Unreachable）が `UNREACHABLE`（独立に検査した証明がある）、undetermined が `INCONCLUSIVE` などの未決着に当たります。表と違いの詳細は [UNR とは何か](what-is-unr.ja.md#covered--uncovered--unr--undetermined-との対応) にあります。気を付ける点は2つです。1つ目に、シミュレーションのレポートの Uncovered は、到達できるかがまだ分かっていない未達（`MISS`）です。UNR は、到達例を再生できるまで到達可能とは言いません。2つ目に、`UNREACHABLE` でも UNR は除外しません。集計から外す Excluded にするかは、人がレビューして決めます。分け方そのものは、[ロジック検証でのカバレッジ駆動開発(CDD)](https://qiita.com/sukimaengineer/items/eb84a78683a8d1605ed5) などで紹介されています。

### テストの刺激を仮定にしてはいけないのはなぜですか？

本来起きる動作まで消えてしまうからです。例題の `+idle` は `en=0` を与えるテストの刺激です。これを形式検証の仮定にして `en` を0に固定すると、状態が `00` から動かなくなり、テスト不足なだけの `cp_10` まで到達不能に見えます。形式検証では、刺激で使った値ではなく、設計の仕様として許される入力をすべて調べます。

### 強すぎる仮定（過剰な仮定）はどうやって見つけるのですか？

U2 で2つの確認をします（U2b で実装済み）。1つは、仮定を外したモデルでの結果を並べることです。外すと届く点は、その仮定に頼った到達不能だと分かります。もう1つは、シミュレーションで既に起きている点と、計画で必須とした cover が、その仮定の下でも届くことを確かめることです。届かなくなる点が1つでもあれば、判定は `INCONSISTENT`、理由は `OVERCONSTRAINED` になり、その仮定に頼る候補は出しません。

### 時間切れになった点はどうなりますか？

`INCONCLUSIVE` のまま残り、終了値4で知らせます。時間切れを到達不能として扱うことはありません。なお、いまの2つの検証器の内部の時間予算は固定です。計画の `timeout_s` は外側から打ち切るための上限で、延ばしても検証器の探索は延びません。

### 2つの検証器の結果が食い違ったらどうなりますか？

一方が有効な到達例を出し、もう一方が時間切れになっただけなら、到達例を採ります。時間切れは反証にならないからです。時間切れがあったことは、終了値4で別に知らせます。一方の到達例が示すサンプルまで、もう一方が探索をやり切って「届かない」と報告した場合は `DISAGREEMENT` とし、証拠を隔離して調べます。

## scan の使い方

### scan は何を確かめますか？

次の順に確かめます。

1. 計画が正しい形か（必須の欄、重複、整数、パスなど）
2. シミュレーションが根拠に使える実行か（正常に完走したか、エラーやアサーションの失敗がないか、計画と同じトップとソースか）
3. カバレッジの形と件数に矛盾がないか
4. 計画の点がカバレッジのどの行に当たるか（種類・完全階層名・行・列がすべて一致するか）

U5 で `bin` を明示した計画はインスタンスとビンの定義も照合し、必要回数に達した点を既達とします。下の図は `bin` を指定しない場合の流れです。

そのうえで点を `HIT`、`MISS`、`NO_ATTEMPT`、`UNSUPPORTED`、`MAPPING_ERROR` に分け、出力先に `points.json`、`report.json`、`review-candidates.json`、`manifest.json` を書きます。

![scan が調べる順序。まず計画の形、シミュレーションの成立、カバレッジの形と件数を確かめ、どれかに不備があれば終了値2で出力先を作りません。次に計画の点を1つずつ上から順に調べます。bin や cross の点は UNSUPPORTED。同じ名前・種類の行がちょうど1つで、行・列も同じでなければ MAPPING_ERROR（ファイル番号だけの違いは警告にして先へ進みます）。cover sequence は UNSUPPORTED。cover property で successes が1以上なら HIT、attempts が1以上なら MISS で、どちらも判定は NOT_RUN（SCAN_ONLY）。attempts が0なら NO_ATTEMPT で、判定は NOT_RUN（NO_ATTEMPT）。コードの点（line、branch、toggle、expression、fsm）は、この流れの代わりに種類・インスタンス・行・列・番号で照合し、見つからないか方向（arm）が違えば MAPPING_ERROR、未計測の点は UNSUPPORTED、count が1以上なら HIT、0なら MISS。終了値は、MAPPING_ERROR があれば2、なければ NO_ATTEMPT か UNSUPPORTED があれば4、それ以外は0です。点ごとの問題があっても4つの JSON は書きます。](diagrams/scan-order.ja.svg)

### 終了値が4になりました。失敗ですか？

失敗ではありません。試行0回の点（`NO_ATTEMPT`）か、U0 の対象外の点（`UNSUPPORTED`）が残っているという知らせです。どの点かは `points.json` の `scan` 欄で分かります。

### 終了値が2になりました。何を見ればよいですか？

標準エラーに、原因のファイルと欄が出ています。計画や入力の形が誤っているときは、出力先を作らずに止まります。点ごとの照合の問題（`MAPPING_ERROR`）のときは、4つの JSON をすべて書いたうえで終了値2を返すので、`points.json` の理由を見てください。出力先が既にあるときも終了値2です。

### NO_ATTEMPT の点はなぜ未達に数えないのですか？

一度も調べられていないので、届かなかったのか、そもそも調べる機会がなかったのかが分からないからです。クロックが動いていない、cover が無効になっている、実行時間が短すぎる、計測の設定が違う、などを確かめてください。`NO_ATTEMPT` の点は除外の対象にもなりません。

### 「出力先が既にある」と言われて止まりました

UNR は、前の結果を上書きしたり混ぜたりしないように、まだ存在しないディレクトリにだけ書きます。新しい出力先を指定してください。途中で止まった出力先は消さずに残しますが、最後に書く `manifest.json` がないので、未完成だと分かります。

### シミュレーションの後で RTL を直してから scan すると、どうなりますか？

U0 はその変更に気付けません。kirimasim の結果ファイルには、入力ファイルの内容のハッシュがないからです。`scan` は読んだ時点のソースのハッシュを `manifest.json` に記録し、この限界を `report.json` の警告 `SOURCE_CHANGE_NOT_DETECTABLE` に毎回残します。`analyze` に `--rerun-baseline` を付けると、元のシミュレーションを記録した引数と種でやり直し、`design` とカバレッジが一致するかを確かめます（基準再実行）。一致しなければ終了値2で止まり、何も書きません。U2 で除外候補を出すときには、基準再実行を必須にします。

### 警告 `SOURCE_FILE_NUMBER_CHANGED` が出ました

カバレッジの `source` の先頭にあるファイル番号が、計画と違うという警告です。この番号は kirimasim 内部の番号で、テストベンチを変えただけでも変わることがあります。種類・完全階層名・行・列が一致していれば、UNR は照合を続け、カバレッジ側の番号を `points.json` に記録します。気になる場合は、新しい出力の値で計画の `source` を直してください。

### 警告 `VACUOUS_SUCCESSES_ONLY` が出ました

その点には、空虚な成功しかありません。含意 `a |-> b` の前件 `a` が一度も成り立たず、後件を確かめる場面がなかったということです。テストがその状況を作れていない可能性があります。UNR はこの点を `MISS` に分けます。

### 警告 `UNSELECTED_MAY_INCLUDE_TARGET` が出ました

従来の `label` だけで covergroup の bin や cross を選んだときに出ます。カバレッジの bin の行には、計画の完全階層名と照合できる欄がないので、U0 は対象がどの行に当たるかを決められません。その点は `UNSUPPORTED` にし、該当しそうな行は計画外の件数に残します。[U5 の計画](example-u5/plan.json)では、`bin` にインスタンス ID、番号、名前と必要回数を指定できます。

### どんな kirimasim の実行を受け付けますか？

0.6.1 以降の kirimasim が出力した結果ファイルとカバレッジを読みます。いまの確認に使っている版は 0.7.1 です。受け付ける引数は次のとおりです。

| 引数 | 備考 |
|---|---|
| `--top`、`--coverage`、`--result`、ソースファイル | 必須 |
| `--state=4` | 省略可 |
| `+` で始まる引数 | テストの刺激 |
| `--seed=<10進の数>`、`--fail-on-error` | |
| `--code-coverage`、`--coverage-scope`、`--coverage-root` | コードカバレッジを調べるとき |

それ以外のオプション（`-D`、`-I` など）を含む実行は、設計やファイルの集合を変えている可能性があるので、終了値2で断ります。

## analyze の使い方

### analyze は何をしますか？

`scan` と同じ照合をしたあと、未達（`MISS`）の点だけを計画の `formal.backends` で選んだ検証器に渡し、計画の `formal.depth` まで到達例を探させます。同じ DUT の cover は、検証器ごとに1回の実行でまとめて探します。到達例が見つかった点は、検証器ごとに次の順に確かめます。

1. **構造検査**　到達例（フォークは VCD、独自版は `report.json` の `trace`）に計画の `formal.inputs` がすべてあり、値が0か1で、長さがサンプル数と合っているか
2. **再生**　UNR が作ったテストベンチで、元の DUT を書き換えずに到達例の入力を与え、kirimasim を `--state=4 --fail-on-error` で動かす。警告もエラーも0か
3. **状態の照合**　各クロックの立ち上がり直前の値が、到達例のすべての信号で一致するか
4. **到達時点の確認**　立ち上がりを1回少なくした再生と比べ、cover の成功数がちょうど1増えるか

どちらかの検証器の到達例が全部通った点だけが `REACHABLE` です。既達の点では検証器を起動しません。対象がすべて既達なら、検証器は一度も動きません。

### 2つの検証器の答えが違ったらどうなりますか？

どちらかの到達例を再生で確かめられれば、その点は `REACHABLE` です。もう一方が同じ深さまで探し終えて「届かない」（独自版の `NOT_REACHED`）と報告していたら、どちらかの検証器が誤っているので `DISAGREEMENT`（終了値3）にします。もう一方が時間切れや内部予算切れで答えを出せなかっただけなら、食い違いではありません。時間切れや壊れた出力は、判定を変えずに `report.json` の点の `notices` に残し、終了値を上げます。フォークの `INCONCLUSIVE` は、深さまで探し終えたのか予算で打ち切ったのかを区別できないので、`DISAGREEMENT` の根拠にしません。

### REACHABLE になった点はどうすればよいですか？

テストが足りないという知らせです。到達例の入力列は、その点の証拠のディレクトリ（`report.json` の点の `backends.<検証器>.check`）の `check.json` にサンプルごとに入っています。同じ場所の `replay/replay-N/tb.sv` は、その入力列を与える再生用のテストベンチです。これを参考に、元のテストに刺激を足してください。

### WITNESS_NEEDS_INITIAL_STATE と出ました

到達例が、初期値のない状態を都合のよい0か1と置いていたという意味です。再生では、その状態は時点0で X のままです。判定は `INCONCLUSIVE` で、`ERROR` でも `REACHABLE` でもありません。リセットの手順や初期値をモデルの仮定に加えて、もう一度探してください。

### FOUR_STATE_DIFFERENCE と出ました

時点1以降で、到達例が0か1と置いた信号が、再生では X か Z になりました。たとえば `1'bx` を代入する設計です。検証器の2値のモデルが4値の動作を表せていないので、判定は `UNSUPPORTED` です。0と1の食い違い（`REPLAY_MISMATCH`）なら、検証器の答えか再生のどちらかが壊れているので `ERROR` になります。

### リセットのある回路で、時点0の値が X と記録されました

到達例は、リセット前のレジスターの値も0か1と置きます。kirimasim の4値の再生では、その値はリセットがかかるまで X です。時点1以降の値がすべて到達例と合い、到達例が示すサンプルで初めて cover が成り立てば、到達例はその初期値に依存していないので `REACHABLE` にします。X だった信号は、証拠の `check.json` の `initial_unknown` に残します。時点1以降で食い違ったり、到達時点が合わなかったりしたら、初期値に依存していると考えて `WITNESS_NEEDS_INITIAL_STATE` にします。

### FORMAL_INPUTS_MISMATCH と出ました

計画の `formal.inputs` が DUT の入力ポートと合っていません。書き漏らした入力は、再生で kirimasim の未接続ポートの警告（`-Wunconnected-input-port`）として見つかります。DUT にない入力を書いた場合や、幅が違う場合は、構造検査で見つかります。どれも計画の不備なので、判定は `MAPPING_ERROR`、終了値は2です。

`kirimasim inspect`（P8 M1）のある kirimasim では、この食い違いは検証器を起動する前に見つかり、`analyze` は「formal.inputs: DUT の入力ポートと合いません（en がない。kirimasim inspect）」のように、足りない入力・余分な入力・幅の違いを示して終了値2で止まります（何も書きません）。同じ照会で、`simulation.instance` の定義が `formal.top` であること、クロックが1ビットの入力であること、テストベンチがパラメーターを DUT の既定と違う値にしていないことも確かめます。パラメーターの値が違うと、検証器と再生は DUT を既定の値で展開するので、別のモデルを調べることになります。その場合、未達の点は `UNSUPPORTED`（`PARAMETERS_OVERRIDDEN`）になります。

### INCONSISTENT（LEGAL_PATHS_END）と出ました

仮定（`assume`）を満たす経路が、決めた深さの途中で途切れています。仮定どうしが矛盾しているか、ある時点から先の動作を消しています。仮定を見直してください。途切れる前に見つかった到達例は、検査と再生をして証拠に残します。2つの検証器のどちらか一方でも `INCONSISTENT` なら、この判定を優先します。

### UNSUPPORTED（COVER_NOT_SINGLE_SAMPLE、CLOCK_NOT_SUPPORTED）と出ました

U1 が扱えるのは、`label: cover property (@(posedge clk) 条件);` の形で、条件が1サンプルで決まる cover だけです。`##`、`|->`、`$past` などを使う cover は、到達時点を確かめられないので `COVER_NOT_SINGLE_SAMPLE` です。条件が使うマクロと `let` も定義までたどります。DUT のファイルに定義のないマクロを使う cover も、確かめられないので同じ理由になります。DUT に計画のクロック以外の `posedge` や `negedge`（非同期リセットを含みます）があれば `CLOCK_NOT_SUPPORTED` で、検証器を起動しません。クロックは `posedge clk` のように名前で書いてください。`` posedge `CLK `` や `posedge clk[0]` は、計画のクロックと同じか確かめられないので断ります。

generate ブロックの中の cover も調べられます。計画の `label` には `counts[2].cp` のように、ブロックの名前を付けて書きます（[書き方](user-guide.ja.md#cover-property-を調べる)）。

### BACKEND_FAILED（終了値3）で、stderr.txt に unexpected hierarchy とあります

いまのフォーク（`informal`）は、generate ブロックや下の階層にプロパティがある DUT を断ります。同じ DUT のほかの cover の答えも出ません。`backends` を `["native"]` にすれば調べられます。フォーク側の対応は [kirimasim-formal#8](https://github.com/kurochan001/kirimasim-formal/issues/8) で扱っています。

`` `include `` で別のファイルを読む DUT は `SOURCE_NOT_SELF_CONTAINED` です。`formal.source` には、その1ファイルだけで展開できる DUT を指定します。

### UNREACHABLE になった点はどうすればよいですか？

まず `review-candidates.json` を開きます。候補には、点のキー、適用範囲（`scope` が `reset` なら初期化の仮定だけ、`environment` なら環境の仮定の下での到達不能）、確かめた範囲（`checked_scope`）、根拠にした証拠のパスとハッシュ、仮定を外した実行の結果（まとめて外した `without_environment` と、1つずつ外した `without_each`。`without_each` の `leans_on` は、外すと到達する環境の仮定、つまりその到達不能が頼っている仮定です）、証明の不変条件を RTL の名前で書いたもの（`invariant`）が入っています。`invariant` の `bad` は「起きてはいけない状態」で、例題 L0 の `cp_11` なら `lo & hi` です。なぜ到達できないのかを、この式から読み取れます。`simulation_check` は、その式を試験が実際に通った状態に照らした結果です（`CONSISTENT` なら、どのクロックでも破れていません）。そのうえで、仕様ではその点が本当に起きないはずかを確かめます。起きるはずなら RTL の不具合です。起きないはずで除外するなら、理由・根拠・承認者と一緒に kirimasim-regress の計画に書きます。`UNREACHABLE` でも候補にならなかった点は、`report.json` の点の `withheld` に理由があります（`BASELINE_NOT_RERUN` なら `--rerun-baseline` を付けて実行し直します）。`FOUR_STATE_GAP` と `UNINITIALIZED_STATE` は、2値の証明が4値のシミュレーションの動作を取りこぼすおそれがあるという意味です。X・Z のリテラル、未接続の信号、初期値もリセットもないレジスタを通った X は、4値のシミュレーションでは `case` の `default` などに入れますが、2値のモデルでは入れません（[実例](../tests/fixtures/u2b/README.md)）。組み合わせループ、感度リストの漏れ、ブロッキング代入で受け渡すクロックのプロセス、0になりうる除数なども `FOUR_STATE_GAP` になります。理由の文に信号名や行番号が出るので、RTL を直して流し直せるかを確かめてください。すべての項目は `report.json` の `analysis.elaboration.gaps` にあります。リセットの仮定があっても、基準再実行でリセットが効いた後のクロックに X の状態があれば `UNINITIALIZED_STATE` で候補にしません（`states_after_reset`）。リセットと同時に試験が値を入れた状態はこの検査を通るので、候補の `uninitialized_states` に並ぶ状態が、リセットで必ず値が決まるかもレビューで確かめてください。

### 証明に何が要りますか？

計画の `proof` の節（`{"routes": ["certificate"], "timeout_s": 60}`）、仮定ごとの役割（`formal.assumption_roles`）、フォークに同梱の上流シェル（`informal`。`kirimasim-formal` と同じディレクトリ）、証明書の検査器です。検査器は Certifaiger、AIGER ツール、Kissat の固定版で、`tools/build-proof-tools.sh DIR` が GitHub から取得して DIR にビルドします。その DIR を `PROOF_TOOLS` か `--proof-tools` で指定します（[README](../README.ja.md#u2b-の証明を動かす)）。検査器がなければ、`analyze` は何も起動せずに終了値2で止まります。証明書を検査できない答えは使わないからです。

### OVERCONSTRAINED と出ました

計画の `formal.required` に並べた必須の動作の cover が、仮定の下で到達不能になったという知らせです。仮定が本来起きる動作まで消しているので、その仮定の下で証明した到達不能はどれも信用できません。証明した点はすべて `INCONSISTENT`（終了値2）になり、候補は出ません。仮定を見直してください。[例題 L1](example-l1/README.md) では、教材の強すぎる仮定 `as_always_permitted` で `g_deny` が到達不能になり、この判定になります。

### PROOF_AGAINST_WITNESS、PROOF_AGAINST_SIMULATION、INVARIANT_AGAINST_SIMULATION と出ました

上流シェルが到達不能と答えた点に、検証器の到達例があった、またはシミュレーションで既に成功していたという食い違いです（`DISAGREEMENT`、終了値3）。どちらかが誤っているので、同じ実行の他の点も候補にしません。証拠の `proof.json` と、到達例の `check.json` やシミュレーションの結果を比べてください。

`INVARIANT_AGAINST_SIMULATION` は、cover そのものではなく、証明の不変条件が破れた知らせです。UNR は、検査器が認めた不変条件を、基準再実行の波形と到達例の再生の波形のクロックごとの状態に照らします。証明が「どの到達できる状態でも成り立つ」と言う式が、シミュレーションの通った状態で偽になったので、InFormal のモデルと kirimasim の DUT の読み方が違うか、名前をビットに当てる順序が違います。点の `proof.simulation` に、破れた波形とクロックの番号があります。

### assert の所見（findings）とは何ですか？

検証器が DUT の `assert` の違反を見つけたときに、`report.json` の `analysis.findings` に残す記録です。設計の不具合の手がかりですが、cover の判定には使いません。cover は自分の到達例で判定します。再生で失敗したアサーションが、検証器の報告にある `assert` なら許し、`assume` なら到達例が合法な経路ではないので `ERROR` にします。assert を仮定に加えることもしません。

### 検証器の時間をもっと長くしたい

計画の `timeout_s` は、検証器を外から止めるための上限です。2つの検証器には内部の時間予算（フォークはプロパティ1つに3秒、全体で25秒。独自版は Z3 への問い合わせ1回に3秒）があり、`timeout_s` を延ばしても探索は延びません。UNR は内部予算の値を `report.json` と証拠の `invocation.json` に記録し、`timeout_s` の長さまで探したとは表示しません。`timeout_s` で止めた点は `INCONCLUSIVE`（理由 `TIMEOUT`）です。

## 運用について

### 非公開の RTL を使っても大丈夫ですか？

UNR は手元だけで動き、外部のサービスにデータを送りません。ただし、シミュレーションや検証器の出力（ログ、波形、カバレッジ）には RTL の情報が含まれます。作業用のディレクトリにとどめ、リポジトリにコミットしないでください。このリポジトリの `.gitignore` は `runs/` と波形やログのファイルを除外しています。

### 除外はどこに、誰が記録しますか？

人が kirimasim-regress の計画の `[[coverage.exclude]]` に、理由・根拠・承認者と一緒に書きます。UNR はレビュー候補に、写すための項目（点、適用範囲、根拠にした証拠の場所とハッシュなど）を添えますが、承認者の欄は書きません。開発版の [`audit`](example-u5/README.md) は、回帰のコードの測定、除外の1行、根拠とした解析、現在の解析を照合します。UNR は元のカバレッジのデータを書き換えず、除外を適用するのは kirimasim-regress です。

### 教材 `local-coverage-unreachable` とは何が違いますか？

[lsi-verification-handbook の `local-coverage-unreachable`](https://github.com/kurochan001/lsi-verification-handbook/tree/7293e382044ef74973b57f02519b1575e7a05e9e/examples/local-coverage-unreachable) は、同じ分類を SBY と Verilator で行う教材です。UNR は、その手順を kirimasim の出力とこのシリーズの検証器で自動化するもので、分類の言葉を教材に合わせています。違いの1つは時間切れの扱いで、教材はエラーにしますが、UNR は `INCONCLUSIVE` にします。対応表は[仕様の第6節](spec.ja.md#6-到達不能の証明とレビュー)にあります。

### UNR は Z3 を使いますか？

UNR 自身は使いません。Z3 を使うのは、UNR が U1b から呼び出している kirimasim-formal-native です。回路の動きと cover の条件を Z3 に渡して、到達例を探します。独自版の帰納的検査（要求 N2）を使うと、1ビットの信号だけの回路では、目標の否定や補助不変条件を同じ RTL から別に検査できます（経路 B）。U2b で実装した経路 A の検査は、Z3 ではなく SAT ソルバー Kissat を使います。kirimasim 本体も制約付きランダム化に Z3 を使いますが、UNR とは直接関係しません。詳しくは [Z3 の解説](z3.ja.md)にあります。

### kirimasim-formal と kirimasim-formal-native は何が違いますか？

kirimasim-formal は、形式検証ツール InFormal のフォークです。Rust 製の追加 CLI が svlang と CaDiCaL で有界の探索をし、到達例を VCD で出します。kirimasim-formal-native は、C++ の slang と Z3 による独自の検証器で、1ビットと多ビットの同期回路を探索し、到達例を JSON で出します。帰納的検査は1ビットの信号だけの回路に限ります。UNR は U1a で kirimasim-formal から使い始め、U1b で kirimasim-formal-native を加えて2つを比べるようになりました。どちらも、いまの共通の CLI は有界の探索だけです。U2b の証明には、kirimasim-formal に同梱の上流シェル（`informal shell`）を使います。
