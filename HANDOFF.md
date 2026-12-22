# kirimasim-unr 開発引き継ぎ

**開発を再開するときは [2026年12月17日の再開メモ](HANDOFF-2026-12-17.md) から読んでください。** 次の変更案、未対応の回路、確認コマンド、残課題をまとめています。以下は日付ごとの実装記録です。

## 12月23日の生成器の拡張

D6 の[試作ツール](tools/targets/README.md)が、[前日の `&`](#生成器のビット演算-) に続いて、1ビットの `|`、`^`、`~` も扱えるようになりました。対応表の形式と `kirimasim_unr/` は変えていません。

1. **受け付けるのは、符号なしの1ビットの値だけです。** 条件は元の演算子のまま出力します。`~^`、単項の `&`・`|`・`^`、2ビット以上の値は、これまでどおり終了値2で断り、対応表を出力しません。
2. **`~` の幅も、文脈で広げる前の値で比べます。** `~en == 2'd1` は2ビットを反転してから比べる式で、1ビットの `~en` とは意味が違います。`en == 2'd1` と同じく断ります。`Producer::width` から `~` か二項演算子の扱いを外した版と、`~` の幅の検査を外した版で、試験が落ちることを確かめました。
3. **元の DUT の実測と回数が一致しました。** 4つの演算子それぞれで、4値の真理値表から計算した回数とも比べています。条件が X になる場合の動作は `&&`・`||`・`!=`・`!` と同じで、回数の照合に差が現れます。手作業で800個の乱数回路も比べ、X のない入力ではすべて一致し、X を含む入力でも条件の成立が実測を超えることはありませんでした。
4. **探索、再生、証明まで通りました。** C11 の回路を4つの演算子で書き直しても、到達2点・候補2点です。元の C01 と C11 の結果も変わりません。

**試験**　0.7.1、フォーク `8cc1215`、独自版 `350488c` で526件すべてが合格しました（スキップ0件、Python 3.12.14、macOS）。件数は前日と同じで、`&` の試験を4つの演算子に広げています。0.6.2 のソースで作った生成器と 0.6.2、12月17日の検証器でも、[関係する11件](HANDOFF-2026-12-17.md#生成器と証明までの試験)が合格しました。外部ツールなしの Python 3.14.7 では428件が合格、98件がスキップです。Linux では試していません。生成器をどのリポジトリに置くかは未決定のままです。

### ベクターの1ビットの選択

続けて、条件と代入の右辺で `q[3]` のような選択を扱えるようにしました。

1. **添字は、宣言した範囲の中の0以上の整数定数だけです。** 範囲外、X、負の値、信号や式の添字、範囲の選択、多次元の配列は断ります。`q[0] <= en` のような選択への代入も断ります。
2. **添字は書かれたまま出力します。** 監視は同じモジュールの中で読むので、`[0:1]` や `[4:3]` でも元と同じビットになります。4通りの範囲で、2つのビットを取り違えると回数が変わる回路を使い、実測と計算値の両方に照らしました。添字をずらす、上下を入れ替える、範囲の検査を外す、要素の幅の検査を外す、の4種の改変を試験が検出します。
3. **証明まで通りました。** C11 の2つのレジスタを `logic [1:0] s` にまとめた回路は、到達2点・候補2点です。`[0:1]` でも判定は同じですが、UNR は昇順の範囲で不変条件を波形に照らさないので、候補は `FOUR_STATE_GAP` で保留になります（仕様 PR-02 の既存の規則）。
4. **手作業の照合**　幅1〜5、昇順・降順、0から始まらない範囲を混ぜた800個の乱数回路で、X のない入力ではすべて実測と一致しました。X を含む入力でも、条件の成立が実測を超えることはありませんでした。

**試験**　0.7.1、フォーク `8cc1215`、独自版 `350488c` で530件すべてが合格しました（4件追加、スキップ0件、Python 3.12.14、macOS）。0.6.2 のソースで作った生成器と 0.6.2、12月17日の検証器でも、[関係する15件](HANDOFF-2026-12-17.md#生成器と証明までの試験)が合格しました。外部ツールなしの Python 3.14.7 では428件が合格、102件がスキップです。Linux では試していません。

### 代入の右辺の加算と減算

さらに、`if (en) c <= c + 4'd1;` のようなカウンターを含むファイルを扱えるようにしました。それまでは、条件が対応範囲でも右辺のためにファイル全体を断っていました。

1. **広げたのは右辺だけです。** 右辺は対応表に出力されないので、条件とは別の検査（`Producer::value`）にし、副作用がなく本体の測定点を含まないことだけを確かめます。加減算の幅と符号は問わず、`c + 1` のような符号付きの定数も受け付けます。各項には条件と同じ制限が残ります。
2. **条件の中の加減算は、これまでどおり断ります。** 右辺の `?:` も断ります。本体は右辺の `?:` を分岐の点として数え、加減算では点を増やさないことを 0.7.1 の実出力で確かめました。`$random`、X、式の中の代入、`++` も断ります。左右の項の検査を外す、X の検査を外す、条件でも加減算を通す、`?:` を通す、の5種の改変を試験が検出します。
3. **証明まで通りました。** C11 の状態を、3を飛ばす2ビットのカウンターで書き直した回路は、加算でも減算でも到達2点・候補2点です。
4. **手作業の照合**　右辺に加減算を混ぜた800個の乱数回路で、X のない入力ではすべて実測と一致しました。X を含む入力でも、条件の成立が実測を超えることはありませんでした。

**試験**　0.7.1、フォーク `8cc1215`、独自版 `350488c` で534件すべてが合格しました（4件追加、スキップ0件、Python 3.12.14、macOS）。0.6.2 のソースで作った生成器と 0.6.2、12月17日の検証器でも、[関係する19件](HANDOFF-2026-12-17.md#生成器と証明までの試験)が合格しました。外部ツールなしの Python 3.14.7 では428件が合格、106件がスキップです。Linux では試していません。

### 代入の右辺の残りの式

続けて、`c <= '0`、`c <= {c[2:0], en}`、`c <= c << 1` のような右辺も扱えるようにしました。受け付ける式の一覧は[生成器の README](tools/targets/README.md#範囲と検査)にあります。条件で受け付ける式は変えていません。

1. **断る基準は3つです。** 本体の測定点を含む式（`?:`）、副作用のある式、既知の値から X を作りうる式（`/`、`%`、`**`、範囲外の選択、信号を添字にした選択）です。0.7.1 では、0での `/` と `%`、0の負のべき乗、範囲外の選択が、既知の値から X になりました。2値の証明にはこの X が現れません。
2. **回数が一致しました。** 右辺26種で、表は右辺を `c` だけにした回路と同じで、`c` の値を調べる分岐の回数は実測とも計算値とも一致しました。検査を1か所ずつ外した13種の改変は、すべて試験が検出します。右辺の演算を混ぜた800個の乱数回路（手作業）も、X のない入力ではすべて実測と一致し、X を含む入力でも条件の成立が実測を超えることはありませんでした。
3. **証明まで通りました。** C11 の状態を連結とシフトの2通りのシフトレジスターで書き直した回路は、どちらも到達2点・候補2点です。
4. **独自版は一部の式を断ります。** `350488c` は、乗算とシフトを終了値2で断ります。ずらす量の幅をそろえた `s << 2'd1` も同じです。UNR はその点を `BACKEND_REJECTED_INPUT` として残し、終了値4にします。フォークの判定と候補は変わりません。上のシフトの回路はフォークだけで探しています。

**試験**　0.7.1、フォーク `8cc1215`、独自版 `350488c` で535件すべてが合格しました（1件追加、スキップ0件、Python 3.12.14、macOS）。0.6.2 のソースで作った生成器と 0.6.2、12月17日の検証器でも、[関係する20件](HANDOFF-2026-12-17.md#生成器と証明までの試験)が合格しました。外部ツールなしの Python 3.14.7 では428件が合格、107件がスキップです。Linux では試していません。

### モジュール直下の `localparam` と `assign`

続けて、`localparam` と `assign` を含むファイルを扱えるようにしました。それまでは、どちらも1つあるだけでファイル全体を断っていました。受け付ける書き方の一覧は[生成器の README](tools/targets/README.md#範囲と検査)にあります。

1. **`localparam` は値に直します。** 対応表には `c == LAST` ではなく `c == 4'd3` を出力します。`case` の項目の重複を値で調べる既存の検査がそのまま働きます。`logic [1:0] s = S0;` と書けるように、変数の初期値でも `localparam` と `0`・`'0` を受け付けます。`parameter` は断ります。
2. **`assign` では `?:` も使えます。** 0.7.1 は、文の中の `?:` を分岐の点として数えますが、`assign` とその中の `?:` は数えません。対応表に足りない点は生じません。
3. **駆動元が1つの信号だけを受け付けます。** 0.7.1 では、1本の `wire` を2つの `assign` で駆動すると既知の値から X になり、`supply0` への代入は無視されました。どちらも断ります。組み合わせループは2つの検証器がどちらも断るので、生成器では調べません。
4. **立ち上がりと同じ時刻に入力が変わる場合の差は、前からある性質です。** テストベンチが `en = 1; clk = 1;` の順に書くと、`if (en)` は新しい値を読み、cover は古い値をサンプルします。`assign w = en;` の `if (w)` も同じでした。5通りの順序で、`w` だけに現れる差はありません。差がある実行では回数の照合が合いません。
5. **回数と証明**　`assign` 6種と `localparam` の回路で、回数が実測とも計算値とも一致しました。C11 の状態に名前を付け、条件を `?:` を含む `assign` に移した回路も、到達2点・候補2点です。乱数回路800個（手作業）も、X のない入力ではすべて実測と一致し、X を含む入力でも条件の成立が実測を超えることはありませんでした。検査を1か所ずつ壊した26種の改変は、25種を試験が検出します。残りの1種は、別の例外で同じく終了値2になるので動作が変わりません。

**試験**　0.7.1、フォーク `8cc1215`、独自版 `350488c` で541件すべてが合格しました（6件追加、スキップ0件、Python 3.12.14、macOS）。0.6.2 のソースで作った生成器と 0.6.2、12月17日の検証器でも、[関係する26件](HANDOFF-2026-12-17.md#生成器と証明までの試験)が合格しました。外部ツールなしの Python 3.14.7 では428件が合格、113件がスキップです。Linux では試していません。

## 12月22日の試験

`c29566a` を、同じ日に公開された kirimasim 0.7.1 で試験しました。0.7.1 は `sources`（K1）、式（`code-3`）、FSM（`code-4`）のカバレッジを出力する最初の版です。この試験では `kirimasim_unr/` のコードを変えていません。続けて、式・FSM の照合の自動化、フォークと独自版の新しい版との組み合わせ、仕様の固定版の更新をしました（[下の節](#式fsm-の自動試験と新しい検証器)）。

**結果**　最初は520件中517件が合格しました。失敗した3件は、どれも行・分岐の実出力を以前の版の固定入力と丸ごと比べる `test_outputs_match_the_fixtures`（`test_u3.RealKirimasim`、`test_u3a.RealCaseC01`、`test_u3a.RealMonitors`）です。違いは最上位の `sources` だけで、測定点と回数は同じでした。`sources` があればファイル名まで照合するように試験を直しました。直した後は、すべてのツールを指定した Python 3.12.14 で520件すべてが合格しました（スキップ0件）。0.7.1 の試験は `./check.sh` ではなく、同じ520件をクラスごとに分けて並列に流しています。0.6.2 でも、直した2つのファイルを含む70件が通りました。

**式・FSM の実出力**　[小回路](docs/example-u4/README.md#071-の実出力との照合)の `idle`・`drive`・`unknown` で、式の項、状態、遷移の回数が期待値と一致しました。`scan` は `--coverage-root` を付けた場合も含めて実出力を読めました。式・FSM の目標の生成、再生、証明（U4b・U4c）は未実装のままです。

| ツール | 版 |
|---|---|
| kirimasim | 0.7.1（`e7a1e0c8ec14`）。公式の `kirimasim-0.7.1-macos-arm64.tar.gz`（SHA-256 `c24d41842d17dd37e31e8648b81b1d945b7067ec92673bae42bf89ad82633c4f`） |
| 対応表の生成器 | v0.7.1 のソースでビルドし直した `tools/targets`。0.7.1 で slang の固定版が `79e5421f` に変わったため |
| kirimasim-formal、kirimasim-formal-native | [12月17日の検証記録](docs/notes/validation-2026-12-17.ja.md#試験環境)と同じ実行ファイル |
| kirimasim-formal-tests、kirimasim-regress | `43058a8`、`0ff3547` |
| 証明書の検査器 | [固定版](tools/build-proof-tools.sh) |

同じ日に、試験を直す前の `c29566a` を 0.6.2（`00e538d1f030`）と、生成器以外は同じツールで試験し、`./check.sh` の520件と例題2件が合格しました（Python 3.12.14）。外部ツールなしの Python 3.14.7 では427件が合格、93件がスキップです。

### 式・FSM の自動試験と新しい検証器

1. **式・FSM の照合を自動にしました。** `tests/test_example_u4.py` の `test_code_counters` が、`idle`・`drive`・`unknown` の22点（式11、FSM 11）の回数をすべて期待値と比べ、実出力から作った計画を `scan` に通します。回数を1つ増やす、2つの区分を入れ替える、点を1つ除く、0.7.1 で式・FSM の指定を断る、の4通りの改変で試験が落ちることを確かめました。0.6.2 では理由を付けてスキップします。
2. **0.7.1 をフォーク `8cc1215`、独自版 `350488c` と組み合わせました。** 上の1と次の3の試験を加えた522件すべてが合格しました（スキップ0件、Python 3.12.14、クラスごとの並列実行）。どちらも macOS でソースからビルドしました（フォークは Rust 1.100.0、独自版は Z3 5.3.3 と slang `1340a98f`）。22日時点の `main`（フォーク `5cca453`、独自版 `ed94c7e`）は、試した版から文書だけが変わっています。0.6.2 と12月17日の検証器では、変更に関わる6ファイルの101件を流し、式・FSM の1件のスキップを除いて合格しました。外部ツールなしの Python 3.14.7 では428件が合格、94件がスキップです。
3. **パラメーターの照合の漏れを直しました。** `kirimasim inspect` は、UTF-8 でない文字列のパラメーターに 0.7.0 から `valueHex` を付けます。`"\xff"` と `"\xc3\xbf"` は `value` がどちらも `ÿ` なので、UNR はテストベンチが値を変えた DUT を DUT 単独と同じモデルとみなしていました。`design.py` が `valueHex` も比べ、`PARAMETERS_OVERRIDDEN` にします。InFormal が `string` 型のパラメーターを断るので、実ツールで誤った `UNREACHABLE` には至りませんでした。`valueHex` のない 0.6.2 以前の出力では、この2つを区別できません。
4. **[仕様の固定版の一覧](docs/spec.ja.md#1-シリーズ内の責務と確認した版)の本体を 0.7.1 にしました。** 2772e55f・93613a0b との間で、カバレッジの JSON と P12 M1〜M3 の仕様、結果ファイルの形式、`inspect` の仕様、`coverage_file.cpp`・`result.cpp` の差分を読みました。UNR が読む出力で変わったのは、`sources`、`files.coverage_sha256`、`code-3`・`code-4`、`valueHex` の追加と、クラスで宣言した covergroup の `type` の名前（本体 #204）です。行・分岐・トグルの数え方は同じです。並行アサーションの中に `?:` がある設計で本体が内部エラーになる不具合は直っています（#320）。`array`、`mixed`、`partial`、`computed`、`no-self`、`one-value`、`constant`、`constant-folded`、`timing-control` の未計測の理由も、実出力で読めることを手作業で確かめました。

**残した点**　フォークと独自版の固定版（2e6dd92、550c7ce）は変えていません。0.7.1 と新しい検証器の組み合わせは macOS だけで試し、Linux では試していません。

### 生成器のビット演算 `&`

D6 の[試作ツール](tools/targets/README.md)が、1ビット同士の `if (en & x)` を扱えるようになりました。対応表の形式と `kirimasim_unr/` は変えていません。

1. **条件は元の演算子のまま出力します。** 両オペランドが符号なしの1ビットのときだけ受け付けます。`|`、`^`、`~`（[翌日に対応](#12月23日の生成器の拡張)）、単項の `&`、2ビット以上の `&` は、これまでどおり終了値2で断り、対応表を出力しません。
2. **幅は、文脈で広げる前の値で比べます。** slang は `(en & x) == 2'd1` の `&` 自体を2ビットに広げます。オペランドだけを調べると、`en == 2'd1` なら断る幅の違う比較が通ってしまいます。`==`・`!=` と `case` の項目の検査も、同じ `Producer::width` で比べるようにしました。この扱いを外した改変版で試験が落ちることを確かめました。
3. **元の DUT の実測と回数が一致しました。** 再開メモの回路は `en = 1, 1, 0, 1` で真側1回、偽側3回です。0 で隠れる X を含む入力でも一致します。条件が X になると `if` は偽側に進み、生成した条件は成立しません。これは `&&` と同じ既存の動作で、回数の照合に差が現れます。手作業で300個の乱数回路も比べ、既知の入力ではすべて一致し、X を含む入力でも条件の成立が実測を超えることはありませんでした。
4. **探索、再生、証明まで通りました。** 基準回路の `&&` を `&` に替えた C11 は、元と同じ到達2点・候補2点です。元の C01（到達3点・候補4点）と C11 の結果も変わりません。

**試験**　0.7.1、フォーク `8cc1215`、独自版 `350488c` で526件すべてが合格しました（4件追加、スキップ0件、Python 3.12.14、macOS）。0.6.2 のソースで作った生成器と 0.6.2、12月17日の検証器でも、[関係する11件](HANDOFF-2026-12-17.md#生成器と証明までの試験)が合格しました。外部ツールなしの Python 3.14.7 では428件が合格、98件がスキップです。生成器をどのリポジトリに置くかは未決定のままです。

## 12月18日のレビューと修正

`22aa3ca` の実装と文書を通しでレビューし、再現できた問題を直しました。次の作業（D6 の生成器の拡張）は変わりません。仕様の変更点は[改訂履歴](docs/spec.ja.md#9-改訂履歴)にあります。

**誤ったレビュー候補につながる問題**

| 問題 | 修正 |
|---|---|
| 2つ目のエッジを括弧や式で書くと、クロックの検査を通っていた。`@(posedge clk or negedge (en))` の DUT で、クロックの間の `en` のパルスで実際に成立する cover が `UNREACHABLE` になり、候補1件・終了0になることを実ツールで確かめた | `screen.check_clocks` がイベントの式を読み、計画のクロックの名前そのもの以外を `CLOCK_NOT_SUPPORTED` にする。エッジを指定しない `@(clk)` も断る |
| 対応表の目標で候補を止める4値の書き方の検査が、基数の後に空白のあるリテラル（`4'b 1x`）を見落としていた | `targets.FOUR_STATE` が空白を許す |
| トグルのレジスタの検査が、トップの名前からの階層名（`fsm.hi = en;`）による書き込みを、同じモジュールの中でも別のモジュールからでも見落としていた | `rtl.Module` が `<top>.` と `$root.` で始まる階層名をその信号とみなす。別のモジュールからの使用は断る |
| 条件が使うマクロや `let` の定義と、`#-#`・`#=#`・`[+]`・`[ *2]` を見ずに、1サンプルの cover とみなしていた | 定義をたどって調べ、ファイルに定義のないマクロは断る |
| 絶対パスの `` `include `` があると、UNR が読まず記録もしないファイルが DUT に入りえた | `SOURCE_NOT_SELF_CONTAINED` で検証器を起動しない |

**判定できるはずの点が止まる問題と、記録・実行の問題**

1. カバレッジの列は UTF-8 のバイト単位ですが（本体 #279）、DUT の文字列を文字数で数えていました。同じ行の前に日本語の注釈がある cover、分岐、レジスタの宣言が `UNSUPPORTED` や終了2になっていました。`rtl.offset` をバイト単位にしました。
2. generate の中のアサーションが再生で失敗すると、`[tb.dut.slot[0] @ ...]` の行を読めず `REPLAY_FAILED` になっていました。`slot[0].ap_write` の形で独自版の報告と照合します。
3. 監視の差し込み位置を、注釈や文字列の中の `endmodule` と取り違えることがありました。
4. cover の到達時点の確認は、`successes` の差が1なら、到達例より前に成立していても通していました。行・分岐と同じく、0回の後に1回であることを求めます。
5. `INCONSISTENT` の点で、もう一方の検証器の失敗が記録されず、終了値が2のままでした。`notices` に残して3にします。
6. 時間切れのとき、SIGTERM を無視する孫プロセスが残ることがありました。実行が終わったプロセスグループは必ず SIGKILL で片付けます。UNR が SIGTERM を受けたときも検証器を止めて終了130にします。
7. 出力先に名前付きパイプなどの特殊ファイルがあっても公開していました。対応表は検査したバイト列をそのまま証拠に写し、`manifest.json` の入力（`code-targets`）に加えました。

**試験**　21件を加えて単体試験は520件です。修正前のコードでは、新しい試験のうち不具合に対応するものが失敗することを確かめました。Linux x86-64 で次の版を各リポジトリの `main` からビルドし、`./check.sh` の513件と例題2件が合格、残りの生成器の7件は別に実行して合格しました。外部ツールなしの Python 3.12 では427件が合格、93件がスキップです。

| ツール | 版 |
|---|---|
| kirimasim | `caab657b`（0.6.2 の後の `main`。`sources` と `code-3`・`code-4` はまだ出力しない） |
| kirimasim-formal | `8cc1215`（固定の Rust 1.100.0 を取得できない環境だったので 1.97.0 でビルド） |
| kirimasim-formal-native | `350488c` |
| kirimasim-formal-tests、kirimasim-regress | `43058a8`、`1ecc11f` |
| 証明書の検査器、生成器 | [固定版](tools/build-proof-tools.sh)、上の kirimasim のソースでビルドした `tools/targets` |

**影響**　計画・結果の形式とキーの版は変えていません。修正前に `analyze --rerun-baseline` で得たレビュー候補は、DUT に `posedge clk` 以外のエッジや階層名での書き込みがないかを確かめるか、流し直してください。

**残した点**　テストベンチが階層名で DUT の中を書き換える場合は、これまでどおり検出できません（U5 で判断）。DUT のファイルの中の別のモジュールが、トップの名前ではなくインスタンス名から始まる階層名で書き込む場合も、文字列の検査では見つかりません。CI の設定はまだありません。

## 12月17日の変更

1. [Issue #1](https://github.com/kurochan001/kirimasim-unr/issues/1) の読み手を更新しました。`sources`、`--coverage-root`、計画側の任意の名前表 `simulation.source_names`、`code-3` の式、`code-4` の FSM を受理します。ファイル番号は名前表の添字です。入力ソースの引数順とは独立です。元の結果に `files.coverage_sha256` があるときは実際のファイルと照合します。監視・再生・基準再実行でも同様です。
2. [共通試験](https://github.com/kurochan001/kirimasim-formal-tests/tree/43058a8) の 0.3 案と独自版の開発版を参照し、多ビットの到達例を元の DUT で再生し、`formal.native_budget` で探索の内部予算と各点の検査済み範囲を記録できるようにしました。明示的な時間単位を持つ回路では再生用のテストベンチにも時間単位を宣言します。証明書の対象は cover に限定し、別の assert の証明書を混ぜません。
3. [経路 B の例](docs/example/plan-induction.json) は経路 A の証明書検査の後に独自版で1ビットの帰納的検査をします。手書きの式は `proof.invariants`、証明書からの候補の取り込みは `proof.import_invariants` です。U2c では候補を元の RTL で改めて検査します。どちらも基準再実行、仮定、4値との差の検査を維持します。複数ビットの信号を含む回路は、独自版では有界探索までです。
4. [共通回路の試験](tests/test_formal_machines.py) では、1ビット2本と2ビット1本の状態表現を比べます。`$past` に対し InFormal が作る内部状態は kirimasim の波形にありません。未達の証明が通っても `UNINITIALIZED_STATE` で候補を保留することを確認しています。実行方法は [tests/README.md](tests/README.md#独自版の開発版と共通試験の回路) にあります。
5. [例題 L2](tests/README.md#例題-l2) では共通試験の `oracle.reference` を使い、2ビットカウンター、1段・3段の同期 FIFO、符号拡張や65ビットの桁上がりなどを確かめています。故障を入れた場合の初回違反も比べます。
6. D6 のうち本体の付属ツール案を [tools/targets](tools/targets/README.md) で試作しました。指定した本体のビルド設定を利用します。基準回路と C01 では、手書きの対応表を置き換えて回数の照合、再生、証明を確認しました。生成は任意で、通常の UNR に C++ は不要です。対応範囲は `always_ff` 内の代入、`if`、通常の `case` の一部です。イベント待ちの `@` 自体の回数には時刻0を含むため、生成の対象外です。
7. `formal.native_antecedents` で前件の成立サンプルと後件まで観測したサンプルを記録できます。FIFO とバスの通常版・リセット保持版で、共通試験の `vacuity.py` と比較しました。前件の有界診断は cover の判定や除外候補には影響しません。
8. メモリーの各ワードを再生用テストベンチから読み、初期値が不明なときは従来と同じ判断基準を適用します。固定遅延・連続反復の途中で確定した違反も報告します。独自版の `--k-induct` はアサーションの照合試験だけで使用します。初期状態からの違反と任意状態からの帰納ステップの反例を区別しています。
9. 再生用テストベンチで入力ポート名 `dut` とインスタンス名が衝突しないようにしました。再生・監視・基準再実行でも元の測定と同じ形式・回数の検査を行います。終了値が異常な実行やアサーションが失敗した実行は、基準再実行や監視の根拠にしません。
10. フォークの開発版が出力する `legal_samples` と `sample0_check` を読み、仮定を満たす経路が最初からない場合と、サンプル0だけにある場合を区別します。旧版の `assumption_depth_raw=0` だけではこの区別はできません。

**確認した版**　UNR `bcd0e40` の書き出しから、kirimasim 0.6.1 と 0.6.2 で、それぞれ `./check.sh` の499件と2件の `scan` が合格しました。独自版は `83e1af6` 時点です。別途、共通試験の遷移表に1ビットの故障を入れると、4,096通りのうち3,228通りで初回違反を検出しました。144通りは6サンプル目で初めて違反します。[照合結果と検証範囲](docs/notes/validation-2026-12-17.ja.md)に試験ごとの版と再現方法をまとめました。

**次に確認すること**　本体の K1・P12 M4・M5 の出力を取得できる段階で、ファイル名の対応と[式・FSM の小回路](docs/example-u4/README.md)の期待値を照合します（[12月22日に 0.7.1 で照合済み](#12月22日の試験)）。現時点での式・FSM の実装は読み取りと分類までです。小回路のフォーマル検査は手書きの名前付き cover が対象です。生成器をどのリポジトリに組み込むかは未決定です。

## 12月14日の記録

**2026年12月14日のハンドオフ**　シリーズ全体の調査からこのリポジトリに残った作業を、[2026年12月14日のノート](docs/notes/claude-code-handoff-2026-12-14.ja.md)にまとめました。回帰側の M8 のマージ（kirimasim-regress `0ff3547`）に合わせる更新と、本体の式・FSM のカバレッジの提案を読むことです。前者は同じ日に済ませました（[U1d の実装記録](#u1d-の実装記録2026年12月14日)の残課題）。コミットの trailer は `Assisted-by: <ツール>:<モデル>` で、`Co-Authored-By` は付けません（同じ日に保守者が、シリーズのすべてのリポジトリでそろえると決定）。

**行・分岐（U3a〜U3c）とトグル（U4a）の UNR 解析は UNR 側を実装しました。次は式・条件（U4b）です。** [開発順](docs/development-priorities.ja.md#コードカバレッジの解析手順)と[試験](docs/acceptance.ja.md#コードカバレッジの解析試験)（行・分岐は C01、C06〜C12、トグルは C02、C07、C13、式・条件は C04、C07、C13）を参照してください。生成器はまだないので、計画に手書きの対応表（`code_targets`）がなければ、`analyze` は未達の行・分岐・トグルに `UNSUPPORTED`（`NO_FORMAL_TARGET`）を返します。

1. **U3a**（2026年12月14日に UNR 側を実装。[U3a の実装記録](#u3a-の実装記録2026年12月14日)）　手書き cover のない L0 の派生回路を別に用意し、`idle` と `drive` の実測と期待値を照合します。D6 の配置先が決まる前に、元の測定点と生成目標の対応表の例、方向や番号を取り違えた負例を作れます。既存の L0 と固定入力は維持します。
2. **U3b**（2026年12月14日に UNR 側を実装。[U3b の実装記録](#u3b-の実装記録2026年12月14日)）　生成目標を検証器に渡し、元の DUT の `count` で初回到達を確かめます。`10` の真側と代入文が深さ2では未決着、深さ3ではサンプル2で到達することを確認します。
3. **U3c**（2026年12月14日に UNR 側を実装。[U3c の実装記録](#u3c-の実装記録2026年12月14日)）　`11` の真側と代入文に U2b 経路 A を接続します。証明対象との対応、基準再実行、仮定、4値との差を検査し、候補に元の測定点を残します。
4. **U4a**（2026年12月14日に UNR 側を実装。[U4a の実装記録](#u4a-の実装記録2026年12月14日)）　クロックで更新するレジスタのトグルを、同じ対応表で探索・再生・証明します。次は式・条件（U4b）、FSM（U4c）です。

## 実装状況

**U4a（トグルの探索・再生・証明）を UNR 側に実装しました（2026年12月14日）。** 対応表に `toggle` の目標（`signal` と、立ち上がりでビットがその向きに変わる条件）を書けます。`always_ff @(posedge <clock>)` の nonblocking 代入だけで更新するレジスタに限り、到達例を元の DUT の `count` で確かめ、到達不能を証明します。目標ごとのトグルの監視（影のレジスタで、1つ前の立ち上がりの目標とビットの実際の変化を比べる）を、試験を流した写しで別に証明し、目標をビットの変化に結び付けます。基準回路の `seen10` の `rise@0` が `REACHABLE`、`seen10` の `fall@0` と `seen11` の2方向が `UNREACHABLE`（候補3件）になり、受け入れ試験 C02・C07・C13 は偽のツールと実際のツールで通りました（[U4a の実装記録](#u4a-の実装記録2026年12月14日)）。同じ日の独立レビューで見つかった、誤った `UNREACHABLE` に至る4件（ビットの数え方、generate の中の同じ名前の信号、文字列の検査の漏れ）を直しました（[U4a の独立レビュー](#u4a-の独立レビュー2026年12月14日)）。続けて、受け入れ試験 C01（`case` の項目と `default`、入れ子の `if`、同じ行の2文）にも対応しました（[C01 の実装記録](#c01-の実装記録2026年12月14日)）。

**U3c（行・分岐の到達不能の証明とレビュー候補）を UNR 側に実装しました（2026年12月14日）。** 計画に `proof` があると、監視を加えた DUT の写しを上流シェルで証明にかけ、目標の証明書を確かめます。点を `UNREACHABLE` にするのは、対応表の回数を2つ以上の実行で比べ、点の文から `always_ff` の直下の文までの構造の監視（網羅・排他と親の向きとの一致）がすべて証明されたときだけです。基準回路の `seen11` の2点が `UNREACHABLE` になり、元の測定点を持つ候補が2件出ました。`idle` だけでは見分けられない、文ごと入れ替えた対応表は、`drive` の回数で `MAPPING_ERROR` になり、`drive` がなくても `UNREACHABLE` にはなりません。受け入れ試験 C11・C12 は偽のツールと実際のツールで通りました（[U3c の実装記録](#u3c-の実装記録2026年12月14日)）。同じ日の独立レビューで見つかった、同じ回数の実行を2つ渡すと入れ替えた対応表が通る経路など5件を直しました（対応表の行と分岐のすべての目標の確認、[U3c の独立レビュー](#u3c-の独立レビュー2026年12月14日)）。

**U3a・U3b（行・分岐の対応表の検査、探索と再生）を UNR 側に実装しました（2026年12月14日）。** cover のない基準回路 [docs/example-u3](docs/example-u3/README.md) と手書きの対応表で、対応表を測定に照らし（U3a）、計画の `code_targets` が指す対応表の目標を、監視を加えた DUT の写しで検証器に探させ、到達例を元の DUT の `count` で確かめます（U3b）。受け入れ試験 C09・C10 は偽のツールと実際のツールで通りました。生成器（D6）はまだです（[U3a](#u3a-の実装記録2026年12月14日)、[U3b](#u3b-の実装記録2026年12月14日) の実装記録）。

**U1d（回帰向けの `formal.json`）を実装しました（2026年12月14日）。** 回帰側の M8 の実装が [PR #2](https://github.com/kurochan001/kirimasim-regress/pull/2)（d9702782）に入ったので、D8 の推奨案でその形式に合わせました。PR は同じ日に main にマージされ（0ff3547、ツリーは d9702782 と同じ）、回帰の `main` でも U1d の試験が通ったので、仕様の固定版の一覧を 0ff3547 にしました。`analyze --regress-out DIR` が、計画の対象ごとに `cover` のチェックを書きます。回帰の `run/formal.py` で読ませて、規則の判定が期待どおりになることを確かめました（[実装記録](#u1d-の実装記録2026年12月14日)）。

**計画と設計の照合を加え、独立レビューの指摘を直しました（2026年12月14日）。** `analyze` は検証器を起動する前に `kirimasim inspect`（本体 P8 M1）で、計画の `formal.top`・クロック・入力を DUT に照らし、DUT の中の階層とパラメーターの値がテストベンチの中と DUT 単独で同じことを確かめます（[実装記録](#計画と設計の照合の実装記録2026年12月14日)）。U3 の入口と照合を別のエージェントにレビューさせ、テストベンチの `defparam` が DUT の中に届く場合を含む5件を直しました（[独立レビュー](#独立レビュー2026年12月14日)）。環境の仮定が2つ以上なら、仮定を1つずつ外した証明の実行も加え、候補の `without_each` にどの仮定に頼るかを示します。

**U3 の入口を実装しました（2026年12月14日）。** 本体の main（93613a0b）に P8 M1 と P12 M1〜M3 が入ったので、`scan` が kirimasim の `--code-coverage` の行と分岐の点を読み、本体の測定点の識別（種類、インスタンス、位置、番号）で照合して分類するようにしました。目標の生成器（D6、推奨案で C++ 側に置くと決定）はまだないので、`analyze` は未達の行と分岐を `UNSUPPORTED`（`NO_FORMAL_TARGET`）にします（[U3 の入口の実装記録](#u3-の入口の実装記録2026年12月14日)）。

**U2b の経路 A（証明書）を実装しました（2026年12月14日）。** 計画に `proof` の節があれば、`analyze` は U1 の探索の後に上流シェルで DUT のすべての cover を証明にかけ、証明書を InFormal と独立の固定版の検査器（Certifaiger、AIGER ツール、Kissat）で確かめて、確かめた点だけを `UNREACHABLE` にし、レビュー候補を出します。例題 L0 の `cp_11`、L1 の `default` の2項目と `gu-guard`、機能モードの `gu-test` が `UNREACHABLE` になり、教材の強すぎる仮定の負例は `OVERCONSTRAINED` になりました（[U2b の実装記録](#u2b-の実装記録2026年12月14日)）。

**U1a〜U1c の `analyze` は完了しました（2026年12月14日）。** フォークの追加 CLI と独自版で未達の点の到達例を探し、元の DUT のまま kirimasim で再生して確かめ、2つの答えを点ごとにまとめます。受け入れ試験の B01〜B16 は偽の検証器と偽のシミュレータで通り、例題と4つの変種では実際のフォーク（2e6dd928）、独自版（78069b3 のソース）、kirimasim 0.6.1（7576f3bf）でも通っています。U1c の例題 L1（[docs/example-l1](docs/example-l1/README.md)、教材の2回路）では、教材が到達可能とした項目がすべてフォーク単独で再生に成功し、L01〜L03 が通りました（[U1 の実装記録](#u1-の実装記録2026年12月14日)）。U0 の `scan` は2026年12月13日に完了しています（[U0 の実装記録](#u0-の実装記録2026年12月13日)）。検証器やシミュレータ本体には手を入れていません。

[開発の優先順位と背景](docs/development-priorities.ja.md) に沿って、独自版の機能拡張を待たずに進めます。段階は U0、U1a〜U1d、U2a〜U2c、U3〜U5 です。U1d（回帰への出力）は、回帰側の M8 の形式で2026年12月14日に実装しました（M8 は同じ日にマージ）。**U2a（証明経路の調査）も2026年12月14日に終えました。** 上流シェルの `--certificate` は L0・L1 の到達不能の5件すべてに IC3 の不変条件の証明書を出し、固定版の Certifaiger・AIGER ツール・Kissat で確認されました（[調査記録](docs/notes/u2a-investigation-2026-12-14.ja.md)）。U2b は D5 の推奨案のとおり経路 A から実装しました。残りは、人が書く補助不変条件と独自版の帰納的検査（経路 B、独自版の N2 と多ビット対応を待つ）、U2c（証明エンジンの不変条件の取り込み）です。検証器側の機能と本体 P12 の計測機能は別リポジトリの作業で、求める内容は開発の優先順位の「他リポジトリへの要求」にあります。

## 現在地

- 収録物は仕様、受け入れ試験案、手動で動かせる RTL・テストベンチ・検証計画・Tcl、例題 L1 と、U0 の `scan`、U1a〜U1c の `analyze`、U2b の経路 A、U3・U4 の入口（行・分岐・トグルの読み取りと分類）、`kirimasim inspect` による計画と設計の照合、U1d の回帰向けの `formal.json`、U3a〜U3c（手書きの対応表による行・分岐の探索、再生、証明）、U4a（同じくレジスタのトグル）を実装した Python パッケージ `kirimasim_unr` です。経路 B、コードの点の目標の生成器、式・条件と FSM の探索と証明（U4b〜）、CI、実際の除外処理はまだありません。UNR は除外を自動で適用しません。
- 2026年12月13日に計画をレビューし、仕様を 0.2 にしました。変更の理由と確認した範囲は[レビューの記録](docs/notes/plan-review-2026-12-13.ja.md)にあります。計画の例には `formal.inputs` が加わっています。
- [固定版の一覧](docs/spec.ja.md) は検証時の記録です。ローカルの各 HEAD や実行ファイルが自動で切り替わることはありません。版が異なるときは出力差を確認してから更新してください。
- 現行の kirimasim 0.6.1 には名前付き `cover property` の `directives` があります。既存の `points` は機能カバレッジの bin です。2026年12月14日の main（93613a0b）には P12 M1〜M3 の `--code-coverage=line,branch,toggle` があり、カバレッジに `code` の欄が加わります（U3・U4 の入口で対応）。P8 M1 の `kirimasim inspect` は 7576f3bf 以降にあり、`analyze` が使います（ない本体では照合を飛ばします）。
- kirima-meta の管理対象です（[kirima-meta#6](https://github.com/kurochan001/kirima-meta/pull/6)）。スイートの基準構成 [`2026.12.1`](https://github.com/kurochan001/kirima-meta/blob/b0da79695d9199122cf5a9d8840fe8ccd28cb1c6/manifest.lock.json) には 45876d9 が記録されています。
- はじめての人向けに、[UNR とは何か](docs/what-is-unr.ja.md)、[用語集](docs/glossary.ja.md)、[FAQ](docs/faq.ja.md)、[Z3 の解説](docs/z3.ja.md) があります。説明の図は `docs/diagrams/` の SVG（`fsm-example`、`unr-flow`、`scan-order`、`bmc-unrolling`、`induction`、`certificate-check`、`coverage-states`）で、`fsm-example` は [FSM の再現手順](docs/example/README.md) でも使っています。仕様や `scan` の判定順を変えたときは、この4つの記述と図も合わせて直してください。
- 共通の2つの CLI は有界探索です。非有界の証明は、フォークに同梱の上流シェル（`informal shell --certificate`）を UNR が直接呼んで得ています（U2b）。

## 最初に再現すること

Bash と Python 3 を使用します。リポジトリを並べるときは `kirimasim`、`kirimasim-formal`、`kirimasim-formal-native`、`kirimasim-formal-tests`、`kirimasim-unr` を同じ親の下に置くと便利です。U0 の入力を取得するにはビルド済みの kirimasim だけで十分です。

1. [再現手順](docs/example/README.md) の `KIRIMASIM` を設定し、手順1を実行します。`runs/example` に2組の結果ができます。`idle` と `drive` で `design` が一致することを確認します。
2. [plan.json](docs/example/plan.json) は `idle` 用です。`drive` の試験では結果とカバレッジの参照を両方変更します。点の座標は [fsm.sv](docs/example/fsm.sv) の行・列に依存します。ソースを整形した場合は新しい出力で更新します。`source` の先頭のファイル番号はコマンドラインの順序ではなく設計全体の内容で決まり、テストベンチだけの変更でも変わります。`sources` の並びに対応させないでください。
3. 検証器もある場合は手順2・3を続けます。`FORK` が追加 CLI、`INFORMAL_SHELL` が上流のシェル、`NATIVE` が独自版です。フォーク側の2つのバイナリは同じディレクトリに置きます。独自版を既存の kirimasim のビルドから作るときは、kirimasim を Release 構成でビルドしてください。Debug 構成の slang とは定義が合わず、独自版が実行時に異常終了します。

| 初回に既存ツールで確認した現象 | 意味 |
|---|---|
| 4回の試行で `idle` は両点未達、`drive` は `cp_10` のみ1回成功 | テスト不足の実例です |
| 深さ2では両点未達、深さ3・20では両方式が `cp_10` のサンプル2に到達 | 深さはサンプル0を含みます。各実行の終了値4でも個別の到達例を拾います |
| `cp_11` は両方式の有界探索で未達。上流シェル単体の `informal-ic3` では `unreachable` | 独立に不変条件を確認できます。生のステータスだけでは承認できません |

## U0 の実装順と完了条件

初期案は Python 3.12 の標準ライブラリ、`argparse` と `unittest` です。コードと識別子は英語、利用者向け説明は日本語を基本にします。以下は実装後に実行するコマンド案です。

```bash
python3 -m unittest discover -s tests -v
python3 -m kirimasim_unr scan docs/example/plan.json --out runs/scan-01
```

- [x] `kirimasim_unr/__main__.py` から CLI を呼び出し、`pyproject.toml` の `kirimasim-unr` と同じ入口を使えるようにする。未実装の `analyze` は成功を返さない。
- [x] `plan.py` で JSON の重複キー、必須欄、整数、ID、パスと同一対象の重複、`formal.inputs` を検査する。計画ファイルの位置とシミュレーションを実行した場所を分ける。
- [x] `coverage.py` で結果・診断・引数とカバレッジの対応を確認し、種類・完全階層名・行・列で照合する。ファイル番号だけの違いは警告にする。終了値とは別に `reports` の `error`、`fatal`、`assertion_failures` を検査する。`vacuous` を `successes` から引かない。
- [x] `report.py` で仕様の4つの JSON と終了値を実装する。処理途中の出力が完成品に見えないようにし、既存の出力先を保護する。
- [x] 実出力を参考に、個人パス・実行時間・秘密情報を含まない最小の固定入力をテスト用に作る。検証器のビルドなしで S01〜S15 が走るようにする。値は[再現例の確認記録](docs/example/README.md#確認記録)と照合できる。
- [x] 単体試験と例題の `scan` をまとめて実行するローカルの入口（共通試験と同じ `check.sh`）を用意する。CI の設定は U0 の範囲外とする。
- [x] 例題の実出力でも S01・S02 を実行する。未達2点と、既達1点・未達1点を確認する。U0 のレビュー候補は常に0件とする。（kirimasim 0.6.1 の 1210d784、64047b27、7576f3bf で確認。固定版 2772e55f 自体は未実行です）
- [x] README に実際に動いた導入手順とコマンドを記載し、仕様との差分、試験結果、残課題をこのファイルに追記する。

## U0 の実装記録（2026年12月13日）

### 構成

| ファイル | 役割 |
|---|---|
| `kirimasim_unr/cli.py`、`__main__.py` | `scan` と `analyze` の入口。`analyze` は終了3で何も書かない |
| `kirimasim_unr/plan.py` | 計画（IN-01）の検査。パスは計画ファイルの場所が基準 |
| `kirimasim_unr/coverage.py` | 結果ファイルとカバレッジの検査（IN-02）、分類（IN-03）、照合（IN-04） |
| `kirimasim_unr/keys.py` | 点・モデル・実行のキー（IN-04）。`model_key` に depth、timeout_s、backends を入れない |
| `kirimasim_unr/report.py` | 4つの JSON、終了値（OUT-01、OUT-02）、出力先の保護と公開（CLI-01） |
| `kirimasim_unr/jsonutil.py` | 重複キー・NaN を拒否する JSON 読み込み、整数の範囲検査、正準形と SHA-256 |
| `tests/`、`check.sh` | S01〜S15 の試験、固定入力、例題の scan。説明は [tests/README.md](tests/README.md) |

### 仕様に書かれていない点で実装が決めたこと

仕様と実出力の形式（kirimasim `2772e55f` の `result.cpp`、`coverage_file.cpp`、`tools/merge_coverage.py`）、仕様と受け入れ試験の間に食い違いは見つかりませんでした。次の点は仕様の範囲内で実装が決めたもので、変えるときは試験も合わせて直します。

1. 結果ファイルの `args` は、IN-02.2 の基準形（`--state=4`（省略可）、`--top`、`--coverage`、`--result`、ソース、`+` で始まる刺激）と `--seed`、`--fail-on-error` を受理します。後の2つと、選択した bin を計画外の件数に残して警告する扱い（IN-03）は、利用者の判断を得て仕様 0.2 の追記に書きました。`--seed` は `=` 付きの10進だけ、`--fail-on-error` は値なしだけを受理します。それ以外のオプションがある結果は、扱えない入力として終了2にします。
2. `--result` が相対パスなら、その各要素と計画が指す結果ファイルのパスの末尾を照合して実行場所を復元します。`.` は無視し、`..` を含む場合は一意に決まらないので終了2です。`--result` が絶対パスなら、絶対パスで記録した他の引数だけを解決できます。
3. 計画や入力の形式の誤り（終了2）では出力先を作りません。点ごとの問題（MAPPING_ERROR、NO_ATTEMPT、UNSUPPORTED）は4つの JSON をすべて書き、その終了値を返します。
4. `report.json` の `unselected` は計画外の件数の合計（整数）で、内訳は `unselected_by_kind` に種類別に置きます。`scan_counts`（5分類）と `verdict_counts`（9判定）は0件の欄も出します。
5. 理由と警告の名前は `NOT_FOUND`、`KIND_MISMATCH`、`DUPLICATE_NAME`、`SOURCE_MISMATCH`、`UNSUPPORTED_KIND`、`VACUOUS_SUCCESSES_ONLY`、`SOURCE_FILE_NUMBER_CHANGED`、`SOURCE_CHANGE_NOT_DETECTABLE`、`UNSELECTED_MAY_INCLUDE_TARGET` です。`SOURCE_CHANGE_NOT_DETECTABLE`（IN-02.5）は毎回 `report.json` に出します。
6. 計画の `targets[].name` は `simulation.instance` と `label` をつないだ名前と一致しなければなりません。
7. `--out` の親ディレクトリがなければ作ります。出力先そのものが既にあれば、ディレクトリでもファイルでも終了2で何も書きません。各ファイルは一時ファイルに書いてから名前を変え、`manifest.json` を最後に書きます。割り込まれた出力先は消さずに残し、`manifest.json` がないことで未完成と分かるようにします。
8. `manifest.json` の `inputs[].path` は計画に書いたままのパスで、基準が計画ファイルの場所であることを `input_path_base` に記録します。

### 試験結果

`./check.sh` が Python 3.14.7 と 3.12.14 の両方で通りました。単体試験は49件で、`KIRIMASIM` を指定しないときは実出力の3件が skip になります。`pip install .` で入れた `kirimasim-unr` コマンドも動きました。

| ID | 結果 |
|---|---|
| S01〜S15 | 固定入力で合格（試験名と内容は [tests/README.md](tests/README.md)） |
| S01・S02（例題の実出力） | 合格。手元にあった kirimasim 0.6.1 のビルド（1210d784、64047b27、7576f3bf）で手順1を実行し、確認記録と `design` まで一致しました。1210d784 は 2772e55f の49コミット前、他の2つは後ですが、結果ファイルとカバレッジの書き出しは 2772e55f と同じか、`--code-coverage` のときだけ `code` の欄が加わる違いです。固定入力も実出力と `tool.commit`・`timing` 以外が同じでした。`../kirimasim` の 2772e55f はビルドしていません |
| S11（キーボードの Ctrl-C） | 自動試験は scan 自身が送る SIGINT で確かめています。キーボードからの手順は [tests/README.md](tests/README.md) にあり、外部から SIGINT を送って同じ結果を確かめました |

### 残課題

- 選択した bin の照合の規則を U5 で決めます。それまでは計画外の件数に残り、警告 `UNSELECTED_MAY_INCLUDE_TARGET` が出ます。
- U1 の基準再実行（IN-02.5）では、記録した `--seed` と `--fail-on-error` を引き継ぎます。それ以外のオプションをどこまで受理するかは、そのときに決めます。
- U3 でコードカバレッジを扱うときは、新しい本体（7576f3bf 以降）がカバレッジに加える `code` の欄（`definitions=code-1`）の契約を確認します。U0 は `--code-coverage` を含む結果を終了2で拒否します。（U3 の入口で対応済み。main 93613a0b のカバレッジ仕様に合わせて `code-1` と `code-2` を受理する）

## U1 の実装記録（2026年12月14日）

U1a（フォーク）、U1b（独自版を加えた両方式の比較）、U1c（例題 L1）の記録です。L1 の結果と、実行で見つかった課題（L06）は [docs/example-l1/README.md](docs/example-l1/README.md) にあります。

### 構成

| ファイル | 役割 |
|---|---|
| `kirimasim_unr/analyze.py` | `analyze` の全体。`scan` の入力段階を共有し、未達の点の振り分け、検証器の起動、到達例の検査、判定と終了値の組み立て、証拠の配置 |
| `kirimasim_unr/scan.py` | 入力段階 `prepare` と、点の行・シミュレーションの記録・manifest の共通部分を `analyze` と共有するように分けた |
| `kirimasim_unr/backends.py` | 2つの検証器の `TOP DEPTH SOURCE.sv NEW_DIR` の起動と、`kirimasim-formal/1` の報告の検査（BMC-01）。方言の違い（`assumption_depth_raw` と `first_illegal`、VCD と `trace`、`NOT_REACHED`）は `Backend` に書く。仮定と cover の一覧の照合 |
| `kirimasim_unr/replay.py` | 到達例の構造検査（フォークの VCD、独自版の `trace`）、再生用テストベンチの生成、2回の再生、状態の照合、到達時点の確認（BMC-02） |
| `kirimasim_unr/vcd.py` | フォークの到達例と kirimasim の波形を読む最小限の VCD 読み取り |
| `kirimasim_unr/screen.py` | DUT の文字列の保守的な検査（1サンプルの cover の形、単一クロック、失敗したアサーションのラベル）。疑わしければ断る |
| `kirimasim_unr/baseline.py` | 基準再実行（`--rerun-baseline`、IN-02.5） |
| `kirimasim_unr/procs.py` | 子プロセスの起動。新しいプロセスグループで動かし、時間切れや割り込みではグループごと止める |
| `tests/test_u1_acceptance.py`、`tests/fakes/` | B 試験と偽の検証器（フォーク、独自版）・シミュレータ。説明は [tests/README.md](tests/README.md) |
| `tests/test_example_formal.py`、`tests/fixtures/u1/` | 実際の検証器と kirimasim での試験（`FORK`、`NATIVE`、`KIRIMASIM` を指定したとき） |

### 判定と理由

| 判定 | 理由 | 終了値 | いつ |
|---|---|---:|---|
| `REACHABLE` | `WITNESS_REPLAYED` | 0 | 構造検査、再生、状態の照合、到達時点の確認がすべて通った |
| `NOT_RUN` | `ALREADY_HIT` | 0 | 既達の点。検証器を起動しない |
| `NOT_RUN` | `NO_ATTEMPT` | 4 | scan で試行0回 |
| `INCONCLUSIVE` | `NOT_REACHED_WITHIN_DEPTH` | 4 | 独自版が `NOT_REACHED`。深さまでのすべてのサンプルを調べて到達例がない |
| `INCONCLUSIVE` | `NO_WITNESS_WITHIN_BUDGET` | 4 | 検証器が `INCONCLUSIVE`。フォークは深さまでの探索の完了と内部予算の打ち切りを区別できない |
| `INCONCLUSIVE` | `TIMEOUT` | 4 | 計画の `timeout_s` で外から止めた |
| `INCONCLUSIVE` | `WITNESS_NEEDS_INITIAL_STATE` | 4 | 再生の時点0で、到達例が0か1と置いた値が X・Z で、その後の照合か到達時点の確認が通らない（通れば `REACHABLE`） |
| `UNSUPPORTED` | `FOUR_STATE_DIFFERENCE` | 4 | 時点1以降で、到達例が0か1と置いた値が X・Z |
| `UNSUPPORTED` | `COVER_NOT_SINGLE_SAMPLE`、`CLOCK_NOT_SUPPORTED` | 4 | cover の形や DUT のクロックが U1 の範囲外。起動前に判定 |
| `UNSUPPORTED` | `BACKEND_REJECTED_INPUT` | 4 | フォークが終了値2で報告を書かない（未解決モジュールなど） |
| `UNSUPPORTED`、`MAPPING_ERROR` | scan の理由 | 4、2 | scan と同じ |
| `MAPPING_ERROR` | `FORMAL_INPUTS_MISMATCH` | 2 | 計画の入力が到達例にない、幅が違う、再生で未接続ポートの警告、DUT にないポート |
| `INCONSISTENT` | `LEGAL_PATHS_END` | 2 | フォークが `INCONSISTENT`。早い到達例は検査と再生をして残す |
| `ERROR` | `BACKEND_FAILED`、`REPORT_MISSING`、`REPORT_INVALID`、`ASSUMPTIONS_MISMATCH`、`PROPERTY_INVENTORY_MISMATCH`、`INPUT_CHANGED`、`EVIDENCE_UNSAFE` | 3 | 検証器の実行と報告の問題。その実行のすべての未達の点に付く |
| `ERROR` | `WITNESS_MISSING`、`WITNESS_OUTSIDE`、`WITNESS_INVALID` | 3 | 構造検査の失敗 |
| `ERROR` | `REPLAY_FAILED`、`REPLAY_WARNINGS`、`REPLAY_SIGNAL_MISSING`、`REPLAY_MISMATCH`、`WITNESS_VIOLATES_ASSUMPTION`、`REACH_TIME_MISMATCH` | 3 | 再生、状態の照合、到達時点の確認の失敗 |
| `DISAGREEMENT` | `WITNESS_AGAINST_BOUNDED_MISS` | 3 | 一方の到達例は再生できたが、他方が同じ深さの探索を終えて `NOT_REACHED` と報告した |

2つの検証器を選んだときは、上の表で検証器ごとに決めた答えを、点ごとに次の順でまとめます（`analyze._decide`）。

1. どちらかが `INCONSISTENT` なら `INCONSISTENT`。
2. どちらかの到達例を再生できたら `REACHABLE`。ただし、他方が `NOT_REACHED_WITHIN_DEPTH` なら `DISAGREEMENT`。他方の `INCONCLUSIVE`（時間切れ以外）は何も変えない。他方の時間切れ、`ERROR`、`MAPPING_ERROR`、`UNSUPPORTED` は判定を変えずに `notices` に残し、その点の終了値をその分だけ上げる。
3. 到達例を再生できなければ、終了値の優先順位（3、2、4）で最も重い答え。終了値4どうしでは `UNSUPPORTED` を `INCONCLUSIVE` より先にし、理由は `NOT_REACHED_WITHIN_DEPTH`、`WITNESS_NEEDS_INITIAL_STATE`、`FOUR_STATE_DIFFERENCE`、`BACKEND_REJECTED_INPUT`、`NO_WITNESS_WITHIN_BUDGET`、`TIMEOUT` の順に選ぶ。

各点の `backends` には検証器ごとの状態、サンプル、到達例の検査結果、証拠の場所（`search`、`check`）を残します。

### 仕様に書かれていない点で実装が決めたこと

1. 検証器は計画の `formal.backends` の順に1つずつ動かす。どれかの実行ファイルがなければ、何も起動せずに終了2で止まる（選んだ検証器が欠けたことを明示する）。既達だけの計画では実行ファイルを求めない。
2. 実行ファイルは `--informal`、`--native`、`--kirimasim`、なければ環境変数 `FORK`、`NATIVE`、`KIRIMASIM`。`kirimasim-formal` と同じディレクトリに `informal` がなければ終了2。キーには実行ファイルの SHA-256 だけを入れ、パスは入れない。パスは `manifest.json` の `conditions` に記録する。
3. 同じ DUT の未達の点は、検証器ごとに1回の実行でまとめて探す。その実行を `search_key`（対象を除いたモデル、深さ、`timeout_s`、検証器、実行ファイルのハッシュ）で表し、証拠を `evidence/<search_key>/` に置く。点ごとの検査は `evidence/<run_key>/<検証器>/`。
4. 実行全体の問題（時間切れ、終了値3、報告の欠落・破損、仮定・cover の一覧の不一致、実行中の DUT の書き換え、検証器の出力先のリンクや特殊ファイル）は、その実行のすべての未達の点の判定にする。`INCONSISTENT` では早い到達例も検査・再生し、検査が `ERROR` ならそちらを残す。
5. cover の一覧は、カバレッジの中で DUT のインスタンス直下にある cover（計画外も含む）と、検証器の報告の cover を比べる。仮定は計画の `formal.assumptions` と報告の `assumptions` を順序によらず比べる。ラベルは種類をまたいでも重複を認めない。`INCONSISTENT` の報告で、合法な経路のある範囲（フォークは `assumption_depth_raw` まで、独自版は `first_illegal` の手前まで）より後の到達例は、報告の不整合（`REPORT_INVALID`）とする。
5a. 独自版の `trace` は、サンプル0〜`sample` の `sample+1` 個のオブジェクトで、どれも同じ信号名を同じ順に持ち、値は整数の0か1（真偽値は不可）でなければならない。入力と状態の区別はないので、計画の `formal.inputs` で入力を選び、全信号を状態の照合に使う。最後のサンプルの入力は到達に関係しないが、そのまま駆動する。
6. 再生用のテストベンチのトップは `kirimasim_unr_replay`（`formal.top` と同じ名前なら `kirimasim_unr_replay_tb`）、インスタンスは `dut`。timescale は書かず、入力を時刻 10k で駆動し、立ち上がりを 10k+5 に置く。再生の時間制限は120秒で固定し、`timeout_s` は検証器だけに使う。
7. 状態の照合は、到達例のトップのスコープにあるクロック以外のすべての信号を、再生の波形の立ち上がり直前の値とビットごとに比べる。どこかのビットで0と1が違えば `REPLAY_MISMATCH`、そうでなく X・Z があれば X・Z の食い違い。時点0の X・Z は脇に置き、時点1以降の照合と到達時点の確認がすべて通れば `REACHABLE` にして `check.json` の `initial_unknown` に記録する（リセットで上書きされた初期値）。時点0に X・Z があって後の検査が通らなければ `WITNESS_NEEDS_INITIAL_STATE`、時点0が一致していれば時点1以降の X・Z は `FOUR_STATE_DIFFERENCE`、0と1の違いは `REPLAY_MISMATCH`（U1c で仕様 BMC-02 に追記）。
7a. 再生は `-Wno-unconnected-output-port` を付けて動かす。生成したテストベンチは DUT の出力をつながないので、その警告だけを止める。入力の書き漏らし（`-Wunconnected-input-port`）を含む他の警告は、これまでどおり再生の失敗。
7b. VCD の `$var` の5つ目の語が幅全体の範囲（`[7:0]`、`[0:3]`）なら、変数名から外して読む。1ビットの選択（`[2]`）や幅と合わない範囲は名前の一部のまま。
7c. 計画の `formal.inputs` の幅は 1〜65536（U1c から多ビット）。独自版は多ビットやパラメーターのある DUT を終了値2で断るので、その実行は `BACKEND_REJECTED_INPUT` になる。
8. 再生でのアサーションの失敗は、kirimasim の標準エラーの `dut.sv:<行>: error: Assertion failed [<インスタンス> @ ...]` の行と件数を照合し、その行のラベルが検証器の報告にある `assert` なら所見として許す。`assume`、計画の仮定、ラベルの分からない失敗は `ERROR`。
9. cover の形と DUT のクロックは、起動前に文字列で保守的に検査する（`screen.py`）。`label: cover property (@(posedge <clock>) 条件);` の形で、条件に時系列の演算子・関数・キーワードがなく、名前付きの sequence や property を使わないものだけを探す。DUT に `posedge <clock>` 以外の edge イベントがあれば、すべての未達の点を `CLOCK_NOT_SUPPORTED` にする。明示的な X・Z は文字列では断らず、再生の4値の比較で見つける。
10. 基準再実行は、元の引数の `--coverage` と `--result` だけを一時ディレクトリに向け、元の実行場所で動かす。`design`、`instances`、`points`、`unmeasured`、`directives` が元のカバレッジと同じで、正常に完走し、種が同じことを求める。違えば終了2で何も書かない。一致した記録は `evidence/baseline/` に移す。
11. `report.json` に `analysis` を加え、`backends`（検証器ごとの状態、終了値、時間切れ、内部予算、証拠の場所）、`findings`（assert の違反）、`baseline` を置く。各点の `results[]` には `backends`、`evidence`（証拠のディレクトリ）、`message` を入れる。
12. `manifest.json` の `outputs` は、出力先のすべてのファイル（証拠を含む）のハッシュを持つ。リンクや特殊ファイルがあれば公開しない。

### 試験結果

`./check.sh` が Python 3.14.7 と 3.12.14 の両方で通りました。単体試験は155件で、`KIRIMASIM`、`FORK`、`NATIVE` を指定しないときは実ツールの19件（U0 の3件、フォーク単独の6件、両方式の6件、L1 の4件）が skip になります。Python 3.12.14 では、`FORK`（フォーク 2e6dd928 のリリースビルド）、`NATIVE`（独自版の macOS のリリースビルド。ソースは 78069b3）、`KIRIMASIM`（kirimasim 0.6.1 の 7576f3bf）を指定して、155件すべてが通りました。

| ID | 結果 |
|---|---|
| B01〜B16 | 偽の検証器と偽のシミュレータで合格（試験名と内容は [tests/README.md](tests/README.md)）。B05・B07 と、B01〜B04・B06・B08〜B16 の両方式版を含む |
| B01・B02・B15（例題）、B08・B10〜B12（変種） | 実際の検証器と kirimasim で、フォーク単独と両方式の両方で合格。例題の深さ2は2点とも `INCONCLUSIVE`（両方式では独自版が深さまで探して未達）、深さ3は `state_10` が両方の到達例でサンプル2に `REACHABLE`、`state_11` が `INCONCLUSIVE`、終了4 |
| B05、B07（実ツール） | 実際の2つの検証器は例題で食い違わず、時間切れも起きないので、偽の検証器だけで確かめた |
| L01 | 実際のフォークと kirimasim で合格。`command_unit` の8項目と `gu-deny`・`gu-stall` が `REACHABLE`。到達サンプルはすべて教材のステップ数より2小さい |
| L02 | 合格。`gu-stall` は深さ24でサンプル13に `REACHABLE`、深さ8で `INCONCLUSIVE` |
| L03 | 合格。`default` の2項目、`gu-guard`、機能モードの仮定を足した変種の `gu-test` が `INCONCLUSIVE`、候補0 |
| L06 | [docs/example-l1/README.md](docs/example-l1/README.md#実行で見つかった課題l06-の記録) に記録。UNR 側の3つの修正（VCD のビット範囲、出力ポートの警告、時点0の X）と入力の幅の制限の解除。フォークの未対応構文と予算切れはなし |
| 時点0の X の規則 | 偽のシミュレータで、時点0だけの X（`REACHABLE`）、後の0と1の違い・X・到達時点の不一致（`WITNESS_NEEDS_INITIAL_STATE`）、時点0の X がない0と1の違い（`ERROR`）を確かめた（`tests/test_u1c.py`） |

実際の独自版の報告で確かめたこと（2026年12月14日）: 例題の深さ3で `cp_10` はサンプル2の `trace`（`en` は 1、1、0）、`cp_11` は `NOT_REACHED`。`contra.sv` は `INCONSISTENT`、`first_illegal=2` で、`cp_01` はサンプル1の到達例を持つ。`failing.sv` は assert と cover の両方にサンプル2の `trace`。`free.sv` は両 cover ともサンプル0。`xval.sv` は `X/Z or non-scalar literal` で終了2、出力先を作らない。

### 残課題

- L1 の到達不能の3項目と条件付きの `gu-test` は U2b で証明にかける（L04）。強すぎる仮定の負例（L05）も U2b。
- 時点0の X・Z の規則は、再生が到達例の経路を4値でたどれたことだけを根拠にしている。X の楽観的な扱い（`if` の X を偽とみなすなど）で後の値がたまたま一致する場合も `REACHABLE` になるが、その判定は kirimasim の再生そのものが到達した事実に基づくので、到達可能の根拠としては変わらない。
- フォークの未達は深さまでの探索の完了と区別できないので、`DISAGREEMENT` の根拠にしない（B16）。検証器側の F2（未達の理由の個別報告）が入ったら、フォークの完了した未達も使う。
- 2つの検証器の深さは計画の1つの `formal.depth` で共通なので、「到達例の時点を含む探索」は常に満たされる。検証器ごとに深さを変える計画を入れるなら、`DISAGREEMENT` の条件を到達例のサンプルと深さで比べ直す（`_decide` は比べている）。
- 失敗したアサーションのラベルは標準エラーの行番号から引いている。本体が結果ファイルに失敗の一覧を出すようになれば、そちらに切り替える。
- `screen.py` の文字列の検査は保守的で、正しい cover を断ることがある（例: 条件に `if` を含む関数呼び出し）。断った点は `UNSUPPORTED` で、到達可能とも到達不能とも言わない。
- U1d の `formal.json` は2026年12月14日に実装した（[U1d の実装記録](#u1d-の実装記録2026年12月14日)）。

## U2a の調査の要点（2026年12月14日）

調査の全体は [docs/notes/u2a-investigation-2026-12-14.ja.md](docs/notes/u2a-investigation-2026-12-14.ja.md) にあります。U2b を始めるときに必要なことだけを書きます。

- 検査器は、フォークの [third-party.md](https://github.com/kurochan001/kirimasim-formal/blob/2e6dd928f2a91f3792948bd2de36adc9cdc6eb3f/docs/third-party.md) の固定版（AIGER 039ec1a、Certifaiger b540f0c、Kissat 8af8e56）。macOS で Certifaiger を作るときは、`aiger.c` を `cc` で別にコンパイルし、`aiger.h` だけを置いたディレクトリを `-I` にする（AIGER の `version` が C++ の `<version>` を隠すため）。どのリポジトリにも加えていない。U2b の後、この手順を [tools/build-proof-tools.sh](tools/build-proof-tools.sh) にした（固定版の取得とビルドだけで、ソースもバイナリもリポジトリに入れない）。
- 上流シェルの Tcl は、L0 の [probe.tcl](docs/example/probe.tcl) と同じ形で、`reset -none` にして初回リセットは DUT の `as_initial_reset` で与えた。`--certificate DIR` で、到達不能の cover には `prop_N.btor2.cert.aig`（不変条件）と `prop_N.btor2.model.aig`、到達した cover には `prop_N.btor2.trace` が出る。要約は `prop_N.btor2.cert.json`。
- 証明書の制約には DUT の仮定が入る（`as_initial_reset` は `!(at_start & rst_n)`）。計画の仮定の数と照らせる。
- 不変条件は、証明書の記号表 → モデルのラッチの順 → Btor2 の `state` の順（各状態は下位ビットから）で RTL の名前に戻せた。モデルに記号表がないので、ビット展開の順序を信頼している（要求 F7）。
- 独自版は1ビットだけで、L1 を `unsupported module member: WIDTH` で断る。経路 B は L0 の `cp_11` からになる。
- 教材の強すぎる仮定 `as_always_permitted` を足すと、`gu_deny` と必須の `g_deny` がともに `unreachable` になる。計画の `formal.required`（提案）で `OVERCONSTRAINED` にできる。

## U2b の実装記録（2026年12月14日）

経路 A（証明書）の実装です。設計は [U2a の調査記録](docs/notes/u2a-investigation-2026-12-14.ja.md#u2b-の設計の提案)の提案で、仕様は [PR-01 の「U2b の実装（経路 A）」](docs/spec.ja.md#u2b-の実装経路-a) にあります。開発の優先順位の D5 は推奨案（経路 A を先に、範囲を表示して候補に含める）で進めました。保守者が別案を選んだら、`unreachable.withhold` に経路 A だけの結果を断る理由を足し、受け入れ試験 P11 を元の期待に戻します。

### 構成

| ファイル | 役割 |
|---|---|
| `kirimasim_unr/proof.py` | 上流シェルの Tcl を作って動かし、性質と仮定の一覧、`informal.shell/1` の報告、証明書の要約、Btor2 のモデルを計画とカバレッジに照らす。実行ごとの問題（`PROOF_TIMEOUT`、`PROOF_FAILED`、`PROOF_REPORT_INVALID`、`ASSUMPTIONS_MISMATCH`、`PROPERTY_INVENTORY_MISMATCH`、`CERTIFICATE_MODEL_MISMATCH`、`CERTIFICATE_INVALID`、`INPUT_CHANGED`、`EVIDENCE_UNSAFE`） |
| `kirimasim_unr/certificates.py` | 検査器の場所（`PROOF_TOOLS` の配置）、Certifaiger・`aigsplit`・`aigtocnf`・Kissat による不変条件の検査、`aigsim` によるトレースの検査、Btor2 と AIGER の見出しの読み取りと数の照合 |
| `kirimasim_unr/invariant.py` | 確かめた不変条件の証明書（AIGER）を読み、bad と制約を RTL の名前の式にする（候補の `invariant`。レビュー用で判定には使わない） |
| `kirimasim_unr/simcheck.py` | 確かめた不変条件を、基準再実行と再生の波形のクロックごとの状態に3値で照らす（P15。候補の `simulation_check`） |
| `kirimasim_unr/unreachable.py` | U1 の答えと証明の組み合わせ、必須の動作と既達の点の検査、適用範囲、候補にしない理由、`review-candidates.json` の候補 |
| `kirimasim_unr/plan.py` | `formal.assumption_roles`、`formal.required`、`formal.parameter_overrides`、`proof` |
| `kirimasim_unr/keys.py` | `proof_key`（証明の実行の証拠 `evidence/<proof_key>/`） |
| `tests/fakes/fake_shell.py`、`tests/fakes/fake_checker.py` | 偽の上流シェルと偽の検査器。証明書に `label=<cover>` を書き、検査器が cover ごとに答えを変えられる。偽のシェルのモデルは実際の L0 と同じ入力・状態・初期値を持つ |
| `tests/fixtures/u2b/` | 2値の証明が4値の動作を取りこぼす3つの DUT（X のリテラル、未接続の信号、初期値のない状態）と、そのテストベンチ（P14） |
| `tests/test_u2b.py`、`tests/test_example_proof.py` | P 試験（偽のツール）と、L0・L1 の実ツール試験（`FORK`、`KIRIMASIM`、`PROOF_TOOLS` を指定したとき） |
| `tools/build-proof-tools.sh` | 検査器の固定版（AIGER、Certifaiger、Kissat）を GitHub から取得し、コミットを確かめてビルドする。macOS の回避策を含む |
| `docs/example/plan-proof.json`、`docs/example-l1/plan-*-proof.json`、`plan-guarded-unit-overconstrained.json`、`guarded_unit_overconstrained.sv` | 例題の証明用の計画と、教材の強すぎる仮定の負例 |

### 判定と理由（U2b で加えたもの）

| 判定 | 理由 | 終了値 | いつ |
|---|---|---:|---|
| `UNREACHABLE` | `CERTIFICATE_CHECKED` | 0 | U1 が未決着（終了値4）にした点を、上流シェルが到達不能と答え、証明書を独立の検査器で確かめた |
| `INCONCLUSIVE` | `NO_CERTIFICATE` | 4 | シェルは到達不能と答えたが、検査できる証明書がない（P01） |
| `INCONCLUSIVE` | `CERTIFICATE_CHECK_TIMEOUT` | 4 | 検査器が `proof.timeout_s` の間に終わらない |
| `INCONCLUSIVE` | `SHELL_COVERED`、`NOT_PROVEN` | 4 | シェルが到達と答えた（再生はしない）、または決着しなかった。U1 の答えは `search` に残す |
| `INCONCLUSIVE` | `PROOF_TIMEOUT` | 4 | シェルが `proof.timeout_s` の2倍と5秒で終わらない |
| `INCONCLUSIVE` | `REQUIRED_NOT_CONFIRMED` | 4 | 仮定の下で必須の動作に到達することを確かめられない |
| `INCONSISTENT` | `OVERCONSTRAINED` | 2 | 仮定の下で必須の動作の cover が到達不能（P08、L05） |
| `DISAGREEMENT` | `INVARIANT_AGAINST_SIMULATION` | 3 | 検査器が認めた不変条件を、基準再実行か再生の波形の状態が破った（P15） |
| `DISAGREEMENT` | `PROOF_AGAINST_WITNESS`、`PROOF_AGAINST_SIMULATION` | 3 | 検証器の到達例、またはシミュレーションの既達と、シェルの到達不能が食い違う（P06、P09） |
| `ERROR` | `CERTIFICATE_INVALID` ほか上の実行ごとの問題 | 3 | 検査器が証明書を認めない、モデルが対象と合わないなど（P05、P10） |

`UNREACHABLE` の点は、候補になるかを `candidate` に、ならない理由を `withheld` に記録します（`RUN_HAS_PROBLEMS`、`BASELINE_NOT_RERUN`、`PARAMETERS_UNCONFIRMED`、`REQUIRED_BEHAVIOUR`、`FOUR_STATE_GAP`、`UNINITIALIZED_STATE`）。

### 仕様に書かれていない点で実装が決めたこと

1. 証明は、計画の `proof` の節があり、U1 の探索にかける未達の点があるときだけ動かす。既達だけの計画では起動しない。証明の実行は U1 の結果によらず、DUT のすべての cover を1回でかける（P09 の食い違いを見つけるため）。
2. エンジンは `informal-bmc informal-ic3`。2以上の k-induction は証明書を出さないので使わない。U2a では到達不能の5件すべてが IC3 だった。
3. シェルの時間制限は `prove -all -time_limit T -total_time_limit T`（T は `proof.timeout_s`）で、UNR は 2T+5 秒で外から止める。検査器の1回の呼び出しの制限も T。
4. DUT は証拠のディレクトリに `dut.sv` として写し、シェルはそこで動かす。実行の後にハッシュを比べる。Tcl に計画の文字列を入れるのは、識別子として検査した `formal.top`、`formal.clock`、仮定のラベルだけ。
5. Tcl の `puts` で `UNR-PROPERTIES`、`UNR-ASSUMPTIONS`、`UNR-ENABLED` を標準出力に出させ、仮定の一覧と有効な仮定を計画と比べる。`informal.shell/1` の報告は仮定を含まないため。
6. 証明書の要約は `model` がこの実行の `work/prop_N.btor2` を指し、要約の名前がそれと対応し、`file` と `bit_level_model` がそのモデルの名前から決まるファイル（`prop_N.btor2.cert.aig` か `.trace`、`prop_N.btor2.model.aig`）でなければならない（独立レビューの指摘1。別の cover の証明書を借りられた）。要約のない cover、`certs/` がない実行、決着していない cover の要約も異常終了せずに扱う。Btor2 の `bad` は1つで `<top>.<ラベル>`、`constraint` の名前は有効な仮定と一致。AIGER の見出しの入力・ラッチ・bad・制約の数を Btor2 の入力のビット数・状態のビット数・bad の数・制約の数と比べ、出力は0。
7. 1つでも検査器が認めない証明書があれば、その実行のすべての点を `ERROR`（`CERTIFICATE_INVALID`）にする。到達の証明書（トレース）も対象。
8. U1 が `ERROR`、`MAPPING_ERROR`、`INCONSISTENT`、`DISAGREEMENT` にした点は、証明があっても判定を変えない。U1 が `REACHABLE` で証明の実行が失敗したら、判定はそのままで `notices` に残し、終了値を上げる。どちらも未決着なら証明の答えを出し、U1 の答えを `search` に残す（検証器の到達例がある点は U1 の答えのまま）。
9. 必須の動作の検査は、仮定が1つでもあるときに行う（`reset` だけでも）。仮定があれば `formal.required` は役割によらず1つ以上が必要（独立レビューの指摘2。`reset` と書いた `!en` の仮定で、すべての未達が候補になった）。シミュレーションで既達の cover も、対象外を含めて、仮定の下で到達を確かめる（`analysis.proof.hits`）。仮定がないときに必須の cover が到達不能なら所見（`findings` の `kind=required`）に残し、その cover が対象なら候補にしない（P07）。
9a. 既達の cover をシェルが到達不能と答えたら、対象なら `DISAGREEMENT`、対象外なら所見（`kind=disagreement`）と、同じ実行の全点への通知（終了値3）にする（指摘3）。候補を止めるのは、判定だけでなく、終了値2・3の通知があるときも（指摘4）。
10. `environment` の仮定を外した2回目の実行は、証明書を検査せず、点ごとの状態だけを `without_environment` に残す。`environment` の仮定が2つ以上なら、1つずつ外した実行も仮定の数だけ加え、`without_each`（仮定ごとの状態と、外すと到達する仮定 `leans_on`）に残す（2026年12月14日に追加。1つだけなら2回目の実行をそのまま使う）。シェルの実行は仮定の数＋2回になり、それぞれ `proof.timeout_s` の2倍と5秒で止まる。
11. `formal.parameter_overrides` は `{}` だけを受理する。DUT の文字列に `parameter` の語か `#(` があり（`localparam` は含まない、コメントでも当たる）、申告がなければ候補にしない（`#(` は指摘5。`module m #(int W = 1)` はキーワードがない）。
12. 候補は、証明の実行の Tcl、標準出力、報告、要約、証明書、ビットレベルのモデル、Btor2、検査の記録の相対パスと SHA-256 を持つ。`manifest.json` のハッシュは候補に書けない（`manifest.json` が候補のハッシュを持つため）ので、人が写す。
13. 証拠の配置は `evidence/<proof_key>/` に `dut.sv`、`prove.tcl`、`stdout.txt`、`stderr.txt`、`probe.json`、`work/`、`certs/`、`check/prop_N/`（各手順の出力と `check.json`）、`proof.json`。
14. 4値と2値の差（PR-02）は点のモデルで見る。DUT のポートでない自由な入力（`informal_x_N` の X・Z リテラル、`<名前>_undriven` の未接続の信号）があるか、他の点の再生が `FOUR_STATE_DIFFERENCE`・`WITNESS_NEEDS_INITIAL_STATE` なら `FOUR_STATE_GAP`。`init` のない状態があって `reset` の役割の仮定がなければ `UNINITIALIZED_STATE`。`init` のない状態は候補の `uninitialized_states` にも並べる（L1 はリセットで与えるので全状態が並ぶ）。`reset` の仮定があれば、それらを基準再実行の波形のクロックごとに読み、リセットが効いた後（どれかの状態が初めて X でなくなった立ち上がりから）に X・Z があれば、また波形にない・InFormal が作った・確かめられないときも `UNINITIALIZED_STATE`（`states_after_reset`、2026年12月14日に追加）。どれも判定は変えず、候補を止めるだけ。
15. 候補の `invariant` は、Certifaiger と Kissat が認めた不変条件の証明書だけから作る。ビットレベルのモデルの入力・ラッチを、Btor2 の input・state の順（各ビットは下位から）の名前に当て、証明書の記号表（`i0 = 4` など）でその名前を引く。AND の木は平らにし、否定どうしの AND は OR で書く。600字か200節点で切って `…` を付ける。読めない証明書（偽のシェルの証明書を含む）は `null` で、判定や候補には影響しない。
16. 基準再実行は、計画に `proof` があり未達の点があるとき、元の引数の前に `--wave=<基準再実行>/wave.vcd` と `--wave-scope=<simulation.instance>` を足す（波形を足してもカバレッジは同じことを L0 で確かめた）。証明の後、検査器が認めた不変条件ごとに、その波形と、到達例を再生できた点の `replay/replay-*/wave.vcd` に照らす。各立ち上がり（0→1・X・Z、X・Z→1）の直前の値で、モデルの制約（ビットレベルのモデルの AND で評価）と証明書の bad を3値で評価する。制約が0になったらその波形はそこで打ち切り（`left_scope`）、X の制約の後は破れを `undetermined` に数える。どのクロックも照らせなかった波形は `NOT_RUN`。全体は `VIOLATED`、`UNDETERMINED`、`CONSISTENT`、`NOT_RUN` の順で最も重いもの。`VIOLATED` は `UNREACHABLE` の点だけを `DISAGREEMENT` にし、同じ実行の候補はすべて止まる（`RUN_HAS_PROBLEMS`）。`UNDETERMINED` は `FOUR_STATE_GAP`（自由な入力などと1つの理由にまとめる）。

### 試験結果

`./check.sh` が Python 3.14.7（ツールなし）と 3.12.14（`FORK`、`NATIVE`、`KIRIMASIM`、`PROOF_TOOLS` を指定）の両方で通りました。単体試験は229件で、ツールを指定しないときは実ツールの26件（U1 までの19件と U2b の7件）が skip になります。`PROOF_TOOLS` は U2a で作業用のディレクトリに作った固定版の検査器です（リポジトリには入れていません）。その後、[tools/build-proof-tools.sh](tools/build-proof-tools.sh) で新しく作った検査器でも `test_example_proof.py` の6件が通りました。

| ID | 結果 |
|---|---|
| P01、P05、P09、P10、P13 | 偽のツールで合格。証明書のない到達不能、充足可能な条件・Certifaiger の拒否・トレースの不一致・検査の時間切れ、到達例との食い違い、別のモデルの証明書（別の cover、DUT にない bad、別の制約、数の合わないモデル、別の実行のモデル、実行中の DUT の書き換え、仮定の一覧の違い）、基準再実行なし、パラメーターの申告なし |
| 独立レビュー | 2026年12月14日、実装を見ていないエージェントに、誤った `UNREACHABLE` と候補に至る経路を探させた。誤った候補に至る5つの経路と、読んで見つけた1つ、異常終了3つの指摘をすべて直し、`test_u2b.py` の `Soundness`・`SoundnessBothCheckers`・`FourStateGap` の13件にした。13件とも修正前のコードで落ちることを確かめた |
| P15 | 偽のツールで合格（`InvariantAgainstSimulation` の5件、`test_invariant.py` の `Simulation` の6件）。実ツールでは、L0・L1 の到達不能の点の不変条件が、基準再実行と再生のすべての波形のすべてのクロックで破れなかった（名前の欠けなし）。ビットの順序をわざと逆にすると、L1 の `gu_guard` は5つのクロックで破れた（L0 の `cp_11` と `default` の2項目は、入れ替えても同じ意味の式なので変わらない）。P14 の3つの DUT の不変条件は `!flag` で、`idle` の波形では破れない（X の経路を通らないため。この差は自由な入力・初期値のない状態・`+drive` の既達で見つける） |
| P14 | 実ツールで合格。`tests/fixtures/u2b` の3つの DUT（後にリセットの仮定のある4つ目 `xgap_reset.sv` を追加）で、シェルは `c_flag` を到達不能と証明し（`+drive` の kirimasim は到達する）、UNR は `UNREACHABLE` で候補0、`FOUR_STATE_GAP` か `UNINITIALIZED_STATE` |
| P02、P03 | 実ツールで合格。L0 の `state_11` が `UNREACHABLE`、候補1、`PENDING`、入力は不変。宣言初期値を外すと、シェルが `cp_11` を到達と答え、`model_key` が変わり、候補0 |
| P06、P07、P08、P11 | 偽のツールで合格。既達の点の到達不能は `DISAGREEMENT`、仮定なしで必須の cover が到達不能なら所見と `REQUIRED_BEHAVIOUR`、`en=0` の仮定で必須の `cp_10` が到達不能なら `OVERCONSTRAINED`（2回目の実行で `cp_10` は到達）、経路 A だけの候補に `checked_scope` |
| L04 | 実ツールで合格。`command_unit` の `default` の2項目（`reset` の範囲）、`guarded_unit` の `gu-guard`、機能モードの `gu-guard` と `gu-test`（`environment` の範囲。`gu-test` は契約を外すと到達）が `UNREACHABLE`。教材が人手で与えた補助不変条件 `held<LIMIT` は要らなかった（IC3 が見つけた） |
| L05 | 実ツールで合格。`as_always_permitted` の下で `g_deny` が到達不能になり、`gu-deny` と `gu-guard` が `INCONSISTENT`（`OVERCONSTRAINED`）、終了2、候補0 |

### 残課題

- 経路 B（独自版の帰納的検査、要求 N2）と、人が RTL の名前で書く補助不変条件（P12）。独自版は1ビットだけなので、L1 には多ビット対応も要る。
- 不変条件を RTL の名前に戻した表示（U2a の3節）は、候補の `invariant` にレビュー用として入れた（`kirimasim_unr/invariant.py`）。モデルに記号表がないので、ビット展開の順序を信頼している。判定には使わない。フォークの要求 F7 が入れば、記号表で名前を付け、順序の信頼をやめる。
- 4値の再生と2値の証明の差（PR-02）は、モデルの自由な入力、初期値のない状態、他の点の再生と、不変条件を試験の波形に照らす検査（P15）でだけ機械的に見ている。照らし合わせは試験が通った状態しか見ない。`reset` の仮定があるときのリセットされないレジスタは、基準再実行でリセットが効いた後に X なら候補を止める（`states_after_reset`）。リセットが効いた時点は「どれかの状態が初めて X でなくなった立ち上がり」で近似しているので、複数サイクルのリセットや段階的な初期化では、正しく初期化される状態でも止めることがある（安全側）。試験がリセットと同時に値を入れた状態は止まらないので、リセットで必ず決まるかは、候補の `uninitialized_states` を見てレビューで判断する。
- `without_environment` と `without_each` は証明書を検査していない参考の結果。`without_each` は1つずつ外すだけなので、2つの仮定のどちらか一方があれば到達不能になる場合（どちらを外しても到達しない）は `leans_on` に出ない。その組み合わせは `without_environment` との差で見る。
- パラメーターは上書きなし（`{}`）の申告だけ。本体の K2（`kirimasim inspect`）が入れば照合に切り替える。（2026年12月14日に照合を実装。下の「計画と設計の照合」）
- 候補の `exclude_draft` の書式と、回帰の除外の行から UNR の証拠を指す方法は、回帰側の G1・G2 と合わせて U5 で決める。
- 不変条件を試験の波形に照らす検査（P15）は、照らせないとき（読めない証明書、照らせる波形がない）に候補を止めない。到達不能の根拠ではなく食い違いを見つけるための検査として入れたため。リセットされない状態の検査（`states_after_reset`）は、照らせなければ候補を止める。P15 も止める側にするかは、読めない証明書の扱い（フォークの F7）と合わせて決める。
- 検査器の導入は、推奨案（固定版を利用者の手元でビルドし、`PROOF_TOOLS` で渡す）で [tools/build-proof-tools.sh](tools/build-proof-tools.sh) にした。スクリプトは固定版のコミットを確かめてからビルドする。フォークの third-party.md の固定版が変わったら、スクリプトの3つのコミットも合わせて更新し、`test_example_proof.py` を流し直す。保守者が別の導入方法（パッケージ、コンテナなど）を選んだら差し替える。

## U3 の入口の実装記録（2026年12月14日）

本体の main（93613a0b）で P8 M1（`kirimasim inspect`）と P12 M1〜M3（CLI 2.10 の `--code-coverage=line,branch,toggle` と `--coverage-scope`、カバレッジ仕様の `code` の欄）が入ったので、U3 のうち本体の測定定義だけで作れる入口を実装しました。目標の生成は D6 の生成器を待ちます。仕様は IN-01〜IN-04、OUT-01 と[第7節の「U3 の入口」](docs/spec.ja.md#u3-の入口2026年12月14日)にあります。

### 構成

| ファイル | 変更 |
|---|---|
| `kirimasim_unr/plan.py` | `CODE_KINDS`（`line`、`branch`、`toggle`）。コードの点は `label` の代わりに `ordinal` と `arm` を持ち、`name` は `simulation.instance` かその下のインスタンス。`Target.label` は `None` になりうる |
| `kirimasim_unr/coverage.py` | 結果の `args` の `--code-coverage`（種類の検査）と `--coverage-scope`（複数可）。`code` の欄の検査（`CodePoint`、`_check_code`）、実行との対応（`check_code_selection`）、コードの点の照合と分類（`_classify_code`）、計画外の件数 `code`・`code_unmeasured` |
| `kirimasim_unr/keys.py` | コードの点の `point_key` に `ordinal` と `arm`、`model_key` の対象に名前・行・列・番号・方向。cover の点のキーは変えない（版は `keys/1` のまま） |
| `kirimasim_unr/scan.py`、`report.py` | 点の行の `ordinal`、`arm`、カウンター `{"count": n}`。計画外の件数の2つの配列 |
| `kirimasim_unr/analyze.py`、`unreachable.py` | 未達のコードの点は `UNSUPPORTED`（`NO_FORMAL_TARGET`、終了値4）で検証器を起動しない。証明の通知はラベルのある点だけに付ける |
| `kirimasim_unr/baseline.py` | 基準再実行で `code` も比べる |
| `docs/example/plan-code.json`、`tests/fixtures/u3/`、`tests/test_u3.py` | 例題の計画（cover 2点、`if (en)` の2方向、2行）、7576f3bf の実出力の固定入力、受け入れ試験 E01〜E05 |

### 仕様に書かれていない点で実装が決めたこと

1. 照合は種類、インスタンス、行、列、`ordinal` の一致で行い、ファイル番号は cover と同じく警告だけにする。同じ4項目でファイル番号だけが違う行が複数あれば `DUPLICATE_NAME`（ファイル番号は安定しないので選ばない。インクルードしたファイルで起こる）。`arm` は識別には使わず、違えば `ARM_MISMATCH`（番号がずれて別の方向を指すことを見つけるため）。
2. `code` のない実行や、計測していない種類の点は `NOT_FOUND`。`--code-coverage` と `code` の有無・種類が合わない入力、`--coverage-scope` と `scopes` が合わない入力は、点ごとの問題ではなく入力不備（終了2）。`--coverage-scope` を省くと本体は設計のすべてのルートを `scopes` に書くが、`args` からはルートが分からないので照合しない。
3. `definitions` は `toggle` を選べば `code-2`、選ばなければ `code-1` だけを受理する。`kinds` の並びは本体が決める（`--code-coverage=branch,line` でも `["line","branch"]`）ので集合で比べる。
4. 未計測の点は `UNSUPPORTED`（`UNMEASURED`）で、理由を `message` に入れる。`toggle` の点は、当初 U4 まで `UNSUPPORTED`（`UNSUPPORTED_KIND`）にしていたが、同じ日に U4 の入口として行と同じく回数で分類するようにした（本体 P12 M3 の測定定義で、識別は宣言の位置と番号、`arm` は `rise@<ビット>`・`fall@<ビット>`。計画とカバレッジの両方でこの形を検査し、未計測の宣言の行は `arm` が空）。
5. `--code-coverage` を付けた実行の `design` は付けない実行と違う（例題では `5fc59297…` と `2ccfb185…`）。cover の点の `point_key` も変わるので、2つの実行の結果を混ぜない。
6. 計画のコードの点の二重選択は、種類・名前・行・列・番号の組で判定する（ファイル番号は照合に使わないので含めない）。
7. 混ぜた計画（cover とコードの点）では、cover だけを U1・U2b と同じく探し、証明する。既達の cover の検査や通知の対象もラベルのある点だけ。

### 試験結果

`./check.sh` が Python 3.14.7（ツールなし）で通りました。単体試験は249件で、ツールを指定しないときは実ツールの29件（U2b までの26件と U3 の3件）が skip になります（この後の計画と設計の照合で257件）。Python 3.12.14 で、`FORK`（2e6dd928）、`NATIVE`（78069b3）、`PROOF_TOOLS` と、`KIRIMASIM` に作業用ディレクトリでビルドした kirimasim main の 93613a0b（Release、Z3 と DPI なし）を指定して、249件すべてが通りました。U1・U2b の実ツール試験も新しい本体で変わりませんでした。`test_u3.py` の実ツールの3件は 7576f3bf でも通り（`toggle` の1件は skip）、どちらの本体の行と分岐の出力も固定入力と `tool`・`timing` 以外が同じでした。

| ID | 結果 |
|---|---|
| E01〜E05 | 固定入力と偽の検証器で合格（`test_u3.py`。内容は [tests/README.md](tests/README.md#u3-の入口の試験)） |
| 実ツール | 7576f3bf と 93613a0b で、例題をコードカバレッジ付きで実行して固定入力と一致、`scan` と基準再実行（`code` の比較を含む）が合格。93613a0b では `code-2` の `toggle` の点を読み、U3 実装時点では `UNSUPPORTED`。その後、U4 の入口で回数による分類に変更（E06） |

### 残課題

- 目標の生成器（D6）。推奨案で本体と同じ固定版の slang を使う C++ 側に置くと決めたが、置く先（独自版の N3 か本体の付属ツール）はそれぞれの保守者の判断を待つ。仕様第7節の網羅と排他（C06）、カウントの一致（C07）、対応の検査（C08）を通した範囲から探索と証明に進む。
- 行と分岐の到達例を再生で確かめるには、再生のカバレッジにも `--code-coverage` を付けて、点の `count` で到達時点を確かめる必要がある。U1 の到達時点の確認（立ち上がりを1回減らした再生との差）は cover の成功数に依存しているので、そのときに拡張する。
- FSM、式（U4）。トグルは分類だけ（U4 の入口）で、目標の生成は行・分岐と同じく生成器を待つ。
- generate のくり返しは、どれも同じモジュールのインスタンスの下に、番号を続けて並ぶ（`gen[0].q` と `gen[1].q` の `rise@0` が番号0と2）。計画の番号がくり返し1つ分ずれても `arm` は同じなので `ARM_MISMATCH` では見つからない。番号だけがくり返しを表すのは本体の識別の性質で、計画を作るときは本体の出力から番号を写す。
- フォークの F3（下位階層のプロパティ）と F5・F6（対象の選択、目標の外付け）は、生成した目標を検証器に渡すときに必要になる。

## U3a の実装記録（2026年12月14日）

ユーザーが同日に決めた優先順位（行・分岐の UNR 解析、U3a〜U3c）の最初の作業です。生成器の置き場所（D6）が決まる前に UNR 側でできることとして、次を作りました。

| ファイル | 内容 |
|---|---|
| [docs/example-u3](docs/example-u3/README.md) | 受け入れ試験の「U3 の基準回路」。L0 と同じ FSM に `if (hi && !lo) seen10 <= 1'b1;` と `if (hi && lo) seen11 <= 1'b1;` を足し、cover を外した `fsm_seen.sv`、テストベンチ、計画（4点）、手書きの対応表 `targets.json`（13点） |
| `kirimasim_unr/targets.py` | 対応表 `kirimasim-unr.targets/1` の読み取り、DUT との結び付け、測定との対応（`ARM_MISMATCH` など）、監視を加えた DUT の写しと再実行、回数の比較。仕様は[第7節の U3a](docs/spec.ja.md#u3a目標と測定点の対応) |
| `tests/test_u3a.py`、`tests/fixtures/u3a/` | 手で写したモデルによる期待値、`idle`・`drive` の実出力、負例3つ（向きの入れ替え、番号のずれ、狭い目標） |

### 仕様に書かれていない点で実装が決めたこと

1. 対応表の点は DUT からの相対の位置（`line`、`column`）、`ordinal`、`arm` で表し、ファイル番号を持たない（DUT 単独で展開した生成器と、テストベンチとの実行ではファイル番号が違うため）。
2. 分岐文の目標には、その文の `line` の目標を必ず置く。kirimasim は `if` の文の行と分岐を同じ位置に数え、文の行の目標が「文を実行する条件」になる。網羅と排他はこれに対して検査する。
3. 網羅と排他の監視は、分岐文ごとに1つの cover `unr_x_<文の目標>` にまとめた。「文を実行する」と「どれかの向きが成り立つ」が食い違うか、2つの向きが同時に成り立てば成り立つ。試験では一度も成り立ってはならず、U3b・U3c ではこの cover を到達不能と示す（検証器で）ことを、目標を使う条件にする予定。
4. 監視は `endmodule` の直前の同じ行に入れる。改行を足すと、同じファイルの後のモジュールの点の行がずれるため。監視の cover 自身も kirimasim の行の点になるので、その行の新しい点は比較から外す。
5. 回数が1点でも合わなければ、その種類（行か分岐）の目標をすべて使わない（仕様の「その種類の生成器は不合格」）。番号のずれも、回数の比較では分岐の種類全体の不合格になる。
6. 条件は、そのまま cover に入れるので、`;`、注釈、マクロ、改行、ASCII 以外の文字、対応しない括弧を断る。生成器は信頼できるローカルの入力という前提で、式の意味は検査しない。

### 試験結果

単体試験は296件で、`./check.sh` が Python 3.14.7（ツールなし、35件が skip）で通りました。Python 3.12.14 の実ツール（`FORK`、`NATIVE`、`PROOF_TOOLS`、`REGRESS`、`KIRIMASIM` に main b88a32a6 の作業用ビルド）でも296件すべてが通りました。実際の kirimasim で監視を加えると、例の対応表は `idle`・`drive` とも13点の回数が一致し、`unr_x_` は成り立たず、向きの入れ替えと番号のずれは不合格、狭い目標は通りました（シミュレーションでは見つからない例）。

U3b は同じ日に実装しました（[U3b の実装記録](#u3b-の実装記録2026年12月14日)）。

## U3b の実装記録（2026年12月14日）

計画の `code_targets` が対応表を指すと、`analyze` は未達の行と分岐を、U3a の検査を通った目標で探し、到達例を元の DUT の `count` で確かめます。仕様は[第7節の U3b の「実装」](docs/spec.ja.md#u3b元の測定点での再生)、試験は受け入れ試験の C09・C10（`tests/test_u3b.py`）です。

| ファイル | 変更 |
|---|---|
| `kirimasim_unr/plan.py` | 計画の `code_targets`（省略可能。他の入力と別のファイル） |
| `kirimasim_unr/analyze.py` | `Generated`（対応表、点ごとの目標、監視の実行、監視を加えた DUT）。点と目標の結び付け（`_generated`）、U3a の検査の適用（`_apply_table_check`）、証拠の配置（`_place_generated`）、`unr_x_` の到達（`_decision_violations`）。`_search` は写しを探し、点の cover を目標のラベルで引く |
| `kirimasim_unr/replay.py` | `CodeGoal` と `check_code_reach_time`。再生に `--code-coverage=<種類>` を付け、点を DUT の中の位置で探す |
| `tests/fakes/` | 偽の kirimasim は基準回路と L0 のコードの点を数え、監視の条件を FSM のサンプルで評価する。偽のフォーク・独自版は監視の cover をすべて報告する |
| `tests/test_u3b.py`、`tests/fixtures/u3b/targets-fsm.json` | C09、C10、誤った対応表、cover との混在、実ツール |

### 仕様に書かれていない点で実装が決めたこと

1. 検証器は、監視を加えた DUT の写しを、元の cover の点と合わせて1回で探す（cover の点の探索も写しで行う。監視は cover だけで、DUT の動作を変えないことを U3a の再実行で確かめている）。写しは `evidence/targets/dut.sv` で、検証器の `design.sv` はこのハッシュと比べる。
2. `search_key` には写しのハッシュ、`tools`（したがって run_key）には対応表のハッシュと生成器を入れる。対応表が変われば証拠の場所も変わる。
3. 検証器が `unr_x_` に到達したら、その文の目標を使う点を、到達例を再生できた点も含めて `MAPPING_ERROR`（`DECISION_VIOLATED`）にする（仕様の「反例があればその文の全目標」）。`unr_x_` の到達例は再生しない（対応表を使わないという安全側の判断なので）。片方の検証器だけの到達でも同じ。
4. 再生には目標の種類だけを `--code-coverage` に付ける。再生のカバレッジで点を探す鍵は、種類、`<テストベンチ>.dut` からの相対インスタンス、行、列、`ordinal`（ファイル番号は使わない）。対応の問題は `MAPPING_ERROR`（終了2）、時点の食い違いは `ERROR`（終了3）。
5. 対応表にない点、トグルの点は `NO_FORMAL_TARGET` のまま。対応表の形の誤りと別の DUT の対応表は、出力先を作る前に終了2。
6. U3a の監視の再実行は出力先を作る前に一時ディレクトリで動かし、出力先を作った後に `evidence/targets/monitors/` に移す（基準再実行と同じ）。
7. コードの点は証明にかけない。`proof` の節があるときも、証明は cover の点だけで、cover の点がなければ上流シェルと検査器を求めない。
8. 回帰向けの `formal.json` は cover の点と同じ規則で、`REACHABLE` のコードの点は `reached`（トレースは再生の波形）。

### 試験結果

単体試験は316件で、`./check.sh` が Python 3.14.7（ツールなし、38件が skip）で通りました。Python 3.12.14 の実ツール（`FORK` 2e6dd928、`NATIVE` 78069b3、`PROOF_TOOLS`、`REGRESS` d9702782、`KIRIMASIM` b88a32a6 の作業用ビルド）でも316件すべてが通りました。実ツールでは、基準回路の深さ2で4点とも `INCONCLUSIVE`、深さ3で `seen10` の2点が両方の検証器のサンプル2で `REACHABLE`（`count` は2回で0、3回で1）、`seen11` の2点が `INCONCLUSIVE` でした。狭い目標の対応表では、両方の検証器が `unr_x_if_10` にサンプル2で到達し、`seen10_branch` が `MAPPING_ERROR`（`DECISION_VIOLATED`）になりました（U3c で親の向きとの一致の監視を加えた後は、`unr_x_seen10_set` にも到達し、`seen10_line` も `MAPPING_ERROR`）。L0 の cover と行・分岐の混在でも、cover の判定は U1 と同じでした。

U3b の決めごと7（コードの点は証明にかけない）は U3c で変わりました。

## U3c の実装記録（2026年12月14日）

計画に `proof` があると、`analyze` は U3b の探索の後に、監視を加えた DUT の写しを上流シェルで証明にかけ、行と分岐の点の目標の証明書を U2b と同じ検査器で確かめます。点を `UNREACHABLE` にするのは、目標と元の測定点の対応の「錨」がそろったときだけです。仕様は[第7節の U3c の「実装」](docs/spec.ja.md#u3c証明の対象とレビュー候補)、試験は受け入れ試験の C11・C12（`tests/test_u3c.py`）です。

| ファイル | 変更 |
|---|---|
| `kirimasim_unr/targets.py` | 目標の `parent`（文を囲む分岐の向き）。`checks`（構造を確かめる文と向きと親）、`chain`（文から根の文まで）、`affected`（構造の監視が成り立ったときに使わない目標）、`structure_condition`（分岐文の網羅と排他に、親の向きとの一致を加えた監視）、`check_definitions`。`check` は `more`（`code_target_runs`）の実行でも監視を再実行して回数を比べる |
| `kirimasim_unr/plan.py` | 計画の `code_target_runs`（同じ設計の別の実行の結果とカバレッジ） |
| `kirimasim_unr/analyze.py` | `_prove` は写しを証明にかけ、目標のラベルで答えを引く。`_anchor`（錨の確認と `MAPPING_NOT_PROVEN`、シェルが構造の監視に到達したときの `DECISION_VIOLATED`）、`_code_candidates`（候補に加える欄と証拠）、`_structure_violated`。既達のコードの点の目標も、既達の cover と同じく到達不能と食い違えば所見にする |
| `kirimasim_unr/unreachable.py` | `CODE_SCOPE`、`proof_record`、`evidence_paths`。`apply_hits` はコードの点を目標のラベルで受け取り、`candidates` はコードの点の欄を加え、`exclude_draft` に位置・`ordinal`・`arm` を書く |
| `docs/example-u3/plan-proof.json`、`tests/fixtures/u3c/targets-proof-swapped.json` | U3c の計画（`drive` を2つ目の実行に）、文ごと入れ替えた対応表 |
| `tests/fakes/fake_shell.py`、`tests/test_u3c.py` | 偽のシェルは `endmodule` の行の監視も cover として答え、構造の監視と状態 `11` の目標を到達不能にする。C11、C12、錨、計画の検査、P08、実ツール |

### 仕様に書かれていない点で実装が決めたこと

1. 錨は、(a) 対応表の回数を2つ以上の実行で比べた、(b) 行か分岐の目標の到達例の再生で点の回数が合わなかったことがない（`REACH_TIME_MISMATCH`、`REPLAY_POINT_NOT_FOUND`、`REPLAY_POINT_AMBIGUOUS`、`REPLAY_ARM_MISMATCH`）、(b2) 行と分岐のすべての目標が、実行での到達・到達例の再生・検査した証明書のどれかで確かめられている（独立レビューの指摘1・2で追加）、(c) 点の文から根の文までの文・向き・親の向きの目標が U3a の検査を通った、(d) その途中の構造の監視がすべて検査器の認めた証明書で到達不能、(e) 根の文の条件が文字どおり `1'b1`。どれかが欠ければ、目標の証明書が確かめられても `INCONCLUSIVE`（`MAPPING_NOT_PROVEN`）。
2. (a) を入れたのは、`if_10` と `if_11` の向きと代入文の条件を文ごと入れ替えた対応表（`targets-proof-swapped.json`）が、`idle` の回数と構造の監視をすべて通るため。`idle` だけで証明に進むと、到達できる `seen10` の2点の目標（`hi && lo`）が到達不能と証明される。仕様の U3a も複数の実行での比較を求めている。
3. (b) は仕様の「1点でも違えばその種類の生成器は不合格」を、到達例の再生にも当てはめたもの。目標が成り立った到達例で点が数えられないのは、回数の不一致と同じ。点そのものの判定は C10 のとおり `ERROR` のまま。行の目標は `parent` の監視で分岐の向きに結び付くので、行と分岐をまとめて不合格にする。
4. 構造の監視 `unr_x_<文>` は、分岐文では網羅と排他、`parent` のある文では文の条件と親の向きの条件の一致。成り立ったときに使わない目標は、文に親があれば親の向きの文の下すべて（親の側の誤りかもしれないため）、なければその文の下すべて。U3b の狭い目標の例では、`seen10_line` も `MAPPING_ERROR` になった（以前は `REACHABLE`）。
5. シェルの答えの扱いは U2b と同じ。構造の監視の証明書を検査器が認めなければ実行全体が `ERROR`（`CERTIFICATE_INVALID`）。シェルが構造の監視に到達し、トレースを検査器が認めれば、検証器の到達と同じく `DECISION_VIOLATED`（`decision` の `backend` は `proof`）。
6. 証明は cover の点とコードの点を1回でかける。`proof_key` には写しのハッシュに加えて、対応表のハッシュ・生成器・2つ目以降の実行のハッシュ（`tools.code_targets`）を入れ、対応表や生成器の版が変われば証拠の場所も変わる（C12）。
7. シミュレーション（計画の実行と `code_target_runs` のどれか）で回数が1以上の目標（計画外を含む）をシェルが到達不能と答えたら、既達の cover と同じく所見と全点への通知（終了値3）。計画のコードの点なら、計画の実行で未達でも `DISAGREEMENT`（独立レビューの指摘3）。
8. 対応表の `definitions` はシミュレーションの測定定義と同じでなければ終了2（`code-2` の実行に `code-1` の対応表は可。`code-2` は `code-1` にトグルを足しただけなので）。`code_target_runs` の実行も、計画の実行と同じ規則で結果とカバレッジを検査し、`design` が同じでなければ終了2。2つ目以降の実行の監視は `evidence/targets/monitors-2/` などに置き、入力として `manifest.json` に記録する。
9. 候補の `exclude_draft` に `source`・`ordinal`・`arm` を加えた（`point` はインスタンス名だけで、コードの点を指せないため）。候補の `table.count_runs` は回数を比べた実行。`checked_scope` は U2b の範囲に、生成器を信頼した部分（向きの条件そのもの、根の文が立ち上がりごとに実行されること）を足したもの。

### 試験結果

単体試験は345件で、`./check.sh` が Python 3.14.7（ツールなし、42件が skip）で通りました。Python 3.12.14 の実ツール（`FORK` 2e6dd928、`NATIVE` 78069b3、`PROOF_TOOLS`、`REGRESS` d9702782、`KIRIMASIM` b88a32a6 の作業用ビルド）でも345件すべてが通りました。
実ツールでは、`plan-proof.json` で `seen10` の2点が `REACHABLE`、`seen11` の2点が `UNREACHABLE`（不変条件の bad は `lo & hi`、波形との照合は `CONSISTENT`）、候補2件、終了0でした。構造の監視7つはすべて証明され、`seen11_line` の錨は `unr_x_seen11_set` と `unr_x_if_11` です。`code_target_runs` を外すと `seen11` の2点は `MAPPING_NOT_PROVEN`、基準再実行を外すと `BASELINE_NOT_RERUN` で候補0件。文ごと入れ替えた対応表は、`drive` の回数ですべて `MAPPING_ERROR`（終了2）。`drive` なしでは、`seen11` の2点が入れ替えた目標の到達例の再生で `ERROR`（`REACH_TIME_MISMATCH`）、`seen10` の2点が `MAPPING_NOT_PROVEN`（終了3）。深さ2で `drive` なしでも、`seen10` の2点は `MAPPING_NOT_PROVEN` で、誤った `UNREACHABLE` は出ませんでした。

### U3c の独立レビュー（2026年12月14日）

U3c のコミット（b12c0b7）を、実装を見ていないエージェントにレビューさせ、確かめた5件をすべて直しました。

| 指摘 | 修正 |
|---|---|
| 1. 文ごと入れ替えた対応表で、`seen10` の2点だけを選び、`code_target_runs` に `idle` をもう一度流した実行（同じ回数）を渡すと、実ツールで `seen10` の2点が誤って `UNREACHABLE` になり、候補2件が出た。錨 (a) は実行の数しか見ず、(b) は選んだ点の再生しか見ていなかった | 錨 (b2) を加えた。対応表の行と分岐のすべての目標が、どれかの実行でその点の回数が1以上、その点の到達例を再生できた、検査器が認めた証明書で到達不能のどれかでなければ、どの点も錨を得ない。形式検証では到達するのに何も確かめていない目標は、別の点の条件を持っているかもしれないため。実ツールで同じ例が `MAPPING_NOT_PROVEN` になることを確かめた |
| 2. 分岐の目標の再生が `REACH_TIME_MISMATCH` でも、行の目標の点は錨を得ていた（(b) を種類ごとに見ていた） | 行の目標は `parent` の監視で分岐の向きに結び付くので、(b) と (b2) は行と分岐をまとめて見る |
| 3. `code_target_runs` の実行の既達を、既達点の検査（U2b の規則1）に入れていなかった。証明やモデルが誤っていれば、`drive` で到達した点の候補が出た | どの実行の既達も既達点に入れる。計画の点なら、計画の実行で未達でも `DISAGREEMENT`（`PROOF_AGAINST_SIMULATION`） |
| 4. `case` の X の項目を生成器が2値の条件（`1'b0`）で書くと、目標のモデルに X の自由な入力が現れず、`FOUR_STATE_GAP` を見逃して候補が出た | 分岐の目標は `if` 文の向き（`true`、`false`）だけを受け付け、`case` の項目は形の誤り（終了2）。DUT に4値の書き方（X・Z のリテラル、`===`、`casez` など）があれば、コードの点は候補にしない（`FOUR_STATE_GAP`） |
| 5. 後の行の未知の `parent` を、前の行の祖先をたどる途中で引くと異常終了した | すべての `parent` を確かめてから循環を調べる |

単体試験は352件で、`./check.sh` が Python 3.14.7（ツールなし、43件が skip）と Python 3.12.14 の実ツール（U3c の試験結果と同じ版）で通りました。試験は `test_u3c.py` の `Anchoring`（`test_target_reached_by_the_shell_alone`、`test_unconfirmed_witness_replays_against_the_point`）、`FourState`、`Contradictions`（`test_hit_in_another_run`、`test_c12_swapped_on_a_repeated_run`）、`Real.test_c12_swapped_on_a_repeated_run`、`test_u3a.py` の形の誤りの2件と `test_four_state_constructs` です。レビューの軽微な指摘（候補の証拠のハッシュに回数の根拠の実行のカバレッジが入らない、`count_runs` にハッシュがない）は、どちらも `manifest.json` に記録があるので変えていません。

### 残課題

- 錨 (b2) は、形式検証では到達するが、計画の深さの探索では見つからず、どの実行でも到達しない目標があると、その対応表の行と分岐のどの点にも錨を与えない（安全側）。その点を計画に入れて深さを上げるか、到達する試験を `code_target_runs` に加える。上流シェルのトレースを元の DUT で再生できれば緩められるが、AIGER の入力を RTL の名前に戻す順序の信頼（フォークの F7）が要る。
- 向きの条件そのものが RTL の `if` の条件を正しく書き換えたことは、生成器を信頼し、回数と到達例の再生でだけ確かめている。2つの実行がどの誤りを見分けられるかは試験に依存する。RTL の条件を写した監視で確かめる案は、`always_ff` の中の blocking 代入など、モジュールの末尾で評価した値と文の場所での値が違う場合を断る必要があり、生成器（D6）の検査と合わせて決める。
- 根の文は「立ち上がりごとに実行する文」と信頼している（条件 `1'b1`）。`always_comb` などの文は回数で落ちる想定。
- DUT の下の階層は、対応表がまだ受け付けない。`case` の項目と `default`、同じ行の複数の文、入れ子の `if` は、同じ日に C01 として受け付けた（[C01 の実装記録](#c01-の実装記録2026年12月14日)）。
- 生成器（D6）。置き場所はそれぞれの保守者の判断を待つ。

## C01 の実装記録（2026年12月14日）

U3c の独立レビューの指摘4で断っていた `case` の項目を、受け入れ試験 C01（外側の条件が偽の入れ子分岐、同じ行の2文、`case` の `default`）として受け付けました。指摘4の X の項目は、DUT の4値の書き方による `FOUR_STATE_GAP` で止まるので、項目そのものを断る必要はなくなりました。

| ファイル | 変更 |
|---|---|
| `kirimasim_unr/targets.py` | 分岐の `arm` は本体の名前（`true`、`false`、項目の0からの番号、`default`）。`branch_problem`（DUT のその位置が `if` 文か `case` 文か。`unique`・`priority` を含む） |
| `kirimasim_unr/analyze.py` | `if` 文でも `case` 文でもない分岐の目標（`?:`）の点は `UNSUPPORTED`（`CONDITIONAL_NOT_SUPPORTED`） |
| `kirimasim_unr/unreachable.py` | `CODE_SCOPE` に、X・Z の入力でだけ通る向き（すべての値を書いた `case` の `default` など）が2値の証明の対象外であること（PR-02） |
| `tests/fixtures/u3a/c01/` | C01 の回路、テストベンチ、b88a32a6 の `idle`・`drive` の出力（`timing` を0に）、手書きの対応表（18目標）、`idle` で未達の7点の計画 |
| `tests/test_u3a.py`、`tests/test_u3c.py` | `CaseC01`（モデルとの照合、scan、対応、構造、分岐の位置）、`RealCaseC01`、`Real.test_c01`・`test_c01_swapped_items` |

### 仕様に書かれていない点で実装が決めたこと

1. 本体は `case` の項目を0からの番号（`default` を除く）で、書いていない `default` も数える。対応表の項目の条件は、上から順に比べる意味のとおり、前の項目に当たらないことを含めて書く（生成器の責任。網羅と排他の監視が重なりを見つける）。
2. 本体は `if` と `case`（`unique`・`priority` を含む）の分岐の点を文の位置に、`?:` の点を条件の位置に置く（b88a32a6 で確かめた）。`?:` の位置には行の点がないので、もともと錨（文の `line` の目標）を得られなかった。仕様の「X・Z によって両側を数えうる `?:` は `UNSUPPORTED`」に合わせ、DUT の文字列でその位置が `if` か `case` で始まらない分岐の目標を探さないことにした。
3. X・Z の入力でだけ通る向き（`case (en) 1'b0: … 1'b1: … default: …` の `default`）は、2値の証明では到達不能になる。PR-02 の「2値の証明は、故障や X の伝搬でだけ通る経路を対象にしません」のとおり候補にし、`checked_scope` に書いて、レビューで防御用の経路として分類する。試験が X を入れていれば、回数の比較で見つかる（`default` の監視は X で成り立たない）。

### 試験結果

実ツールでは、C01 の回路で `en` が偽のときの入れ子の `if` の行と偽側、外側の真側が `REACHABLE`（サンプル0）、入れ子の真側とその代入、`default` とその代入が `UNREACHABLE`（構造の監視8つがすべて証明され、`default` の錨は `unr_x_case_st`）、候補4件、終了0でした。`default` と項目2の条件を入れ替えると、分岐の回数が合わず（終了2）、項目2の代入が親の向きと食い違って `case` の下の目標も使わず、到達不能は出ませんでした。単体試験の件数は、[U4a の独立レビュー](#u4a-の独立レビュー2026年12月14日)の修正と合わせてそちらに書きました。

## U4a の実装記録（2026年12月14日）

計画の対応表にトグルの目標があると、`analyze` はレジスタのトグルを U3b・U3c と同じ流れで探し、再生し、証明します。仕様は[第7節の U4a の実装](docs/spec.ja.md#u4au4c測定種別ごとの拡張)、試験は受け入れ試験の C02、C07、C13（`tests/test_u4a.py`）です。

| ファイル | 変更 |
|---|---|
| `kirimasim_unr/targets.py` | `toggle` の目標（`arm` は `rise@N`・`fall@N`、`signal`、`code-2` だけ）。`toggle_monitor`（影のレジスタとトグルの監視）、`register_problem`（立ち上がりの時刻スロットでだけ変わるレジスタかの文字列の検査）、`check_table` での宣言との照合、`monitor_labels`（構造の監視のラベルと、成り立ったときに使わない目標） |
| `kirimasim_unr/analyze.py` | トグルの点を対応表に回す。レジスタでなければ `TOGGLE_NOT_EDGE_SAMPLED`。検証器が探す写しはトグルの監視を除いたもの（`Generated.source`）、トグルの監視は試験を流した写し（`structure_source`）で上流シェルの別の実行（`analysis.proof.toggles`）。`_anchor` はトグルを文の列なしで扱い、トグルの監視の状態を別の実行から引く。`_toggle_run_failed` |
| `kirimasim_unr/unreachable.py` | `TOGGLE_SCOPE`、`worst_exit`、`worse` |
| `docs/example-u3/targets-toggle.json`、`plan-toggle.json` | 基準回路の4つのレジスタの8つの目標と、`seen10`・`seen11`・`en` のトグルを選んだ計画 |
| `tests/fixtures/u4a/` | 基準回路を `--code-coverage=toggle` で実行した出力と、C02 の回路 `c02/` |
| `tests/fakes/` | 偽の kirimasim はレジスタのトグルを数え、トグルの監視を連続するサンプルで評価する。偽のシェルは `end ` の後の cover も読み、`seen10` の `fall@0` と `seen11` の目標を到達不能と答える |

### 仕様に書かれていない点で実装が決めたこと

1. トグルの目標は「立ち上がり k でサンプルした値で、立ち上がり k がビットをその向きに変える」条件。本体はトグルを時刻スロットの終わりで数えるが、立ち上がりの時刻スロットでだけ変わるレジスタなら、その立ち上がりの目標と1対1で対応するので、U3b の到達時点の確認（`k` 回で0、`k+1` 回で1）をそのまま使う。仕様の「クロック間でも成立する目標に立ち上がり回数の比較をそのまま使わない」は、レジスタに限ることで満たす。
2. `$past` で目標をビットの変化に結び付ける案は、b88a32a6 の kirimasim では単純な `$past(hi)` は通ったが、別の形で「effectful sampled operand」と断られたことがあり、上流シェルでは `informal_past_N` の状態が増えて到達例の照合に差が出るので使わない。代わりに影のレジスタ（`unr_v_`：2回目以降の立ち上がり、`unr_p_`：1つ前のビット、`unr_s_`：1つ前の目標）を写しに加える。監視は観測だけで DUT の動作を変えない（試験の回数の比較で確かめる）。
3. 影のレジスタは状態なので、検証器が探す写しに入れると到達例の状態が元の DUT とずれ（再生で `REPLAY_SIGNAL_MISSING`）、不変条件の波形との照合も X になる。そこで写しを2つに分けた。検証器と目標の証明は、目標の cover と文の構造の監視だけの写し（`evidence/targets/dut.sv`）。トグルの監視の証明は、試験を流した写し（`evidence/targets/monitors/dut.sv`）で、上流シェルの2回目の実行。
4. トグルの点の錨は、(a)（2つ以上の実行で回数を比べた）、(b)（トグルの目標の到達例の再生で回数が合わなかったことがない）、その目標のトグルの監視の証明。文の列（(c)〜(e)）と、行・分岐の (b2) は使わない。トグルの監視が、目標を点の宣言のビットの変化に結び付けるため（宣言の名前と位置、ビットの添字、向きは対応表と DUT の照合で確かめる）。
5. レジスタの検査（`register_problem`）は、DUT の文字列を `kirimasim_unr/rtl.py` で項目と名前の使われ方に分けて読む（独立レビューの後に書き直した。下の表）。点の位置の宣言がモジュールの直下の項目で `signal` の名前、ポートでない、DUT に `force`・`release`・`deassign`・`.*` がない、関数・タスク・generate の中で使わない、書くおそれのある使い方がすべて、ちょうど `@(posedge <clock>)` の `always_ff`・`always` の中の nonblocking 代入の左辺（遅延やイベント制御のないブロック）で、少なくとも1つある。手続きで書く変数はポートの接続で同時に駆動できないので、これで立ち上がりの時刻スロットでだけ変わる。
6. `signal` は宣言の名前（添字なし）で、ビットは `arm` の番号を本体と同じく最下位ビットからの位置として読む（監視は `((signal) >> N) & 1'b1`）。最初の版は添字で読み、幅のある宣言にビット0の添字を求めていたが、`[0:1]` の範囲や `byte` で別のビットを見た（独立レビューの指摘1・2）。
7. トグルの監視の証明の実行が失敗したら、トグルの点はその失敗の判定を受ける（到達例を再生できた点は `notices`）。
8. 入力やネットのトグルには目標を書かない（`NO_FORMAL_TARGET`）。書いても `TOGGLE_NOT_EDGE_SAMPLED` で、検証器を起動しない。

### 試験結果

単体試験は370件で、`./check.sh` が Python 3.14.7（ツールなし、47件が skip）で通りました。Python 3.12.14 の実ツール（U3c と同じ版）でも370件すべてが通りました。実ツールでは、基準回路の `plan-toggle.json` で `seen10_rise` が両方の検証器のサンプル2で `REACHABLE`、`seen10_fall`・`seen11_rise`・`seen11_fall` が `UNREACHABLE`（目標とトグルの監視8つの証明書を検査、波形との照合は `CONSISTENT`）、候補3件、`en_rise` が `NO_FORMAL_TARGET`、終了4でした。証明なしでは3点が `INCONCLUSIVE`。C02 の回路では、本体が同じ時刻で戻るパルスを数えず（0回）、2ビットの `q` のビットごとの逆向きの変化を2回ずつ、初期値のない `r` の X からの変化を0回と数え、対応表の回数はどちらの実行でも一致しました。`q` の2点は `REACHABLE`、`r_rise` は `WITNESS_NEEDS_INITIAL_STATE`、パルスと `assign` のネットは `TOGGLE_NOT_EDGE_SAMPLED` です。

### 残課題

- 入力、`assign` のネット、組み合わせ回路の信号、時刻スロットの途中で変わる信号のトグル。クロックの立ち上がりの観測では本体の測定を再現できないので未対応のまま。ネットを扱うなら、時刻スロットの終わりの値を表すモデル（入力の変化の時刻まで含む）が要る。
- レジスタの検査と文の範囲の検査は文字列で、保守的に断る（ユーザーの関数に渡す読み出し、generate の構文を含むモジュールの名前、`x = q <= y` の比較など）。生成器（D6）が slang の展開情報で判定すれば置き換える。
- 一部のビットだけを書くベクタ（`c[3] <= 1'b1`）は、フォークの到達例に InFormal が分けた状態（`c[0:0]`）が現れ、再生の照合で `REPLAY_SIGNAL_MISSING`（`ERROR`）になる。U1 からの再生の制限で、安全側。
- テストベンチが DUT の中の信号を階層名で書き換える、`force` する場合は、どの種類の点でも DUT の文字列からは見えない（DUT の入力から到達する範囲だけを証明している）。仕様 PR-02 のレビューの範囲として残し、テストベンチの文字列の検査を加えるかは U5 で決める。
- 初期値のないレジスタの X からの変化は、到達例が初期値に依存すれば `WITNESS_NEEDS_INITIAL_STATE`。リセットの仮定を計画に加えれば決着する（U1 の規則のまま）。
- 下の階層のレジスタ、generate のくり返し（番号がくり返しで続く）は、対応表がまだ受け付けない（C01）。

### U4a の独立レビュー（2026年12月14日）

U4a のコミット（749e2ab）を、実装を見ていないエージェントにレビューさせ、実ツールで再現した4件をすべて直しました。どれも、計画の実行と2つ目の実行が点に触れないとき（回数が0と0で一致するとき）に、誤った `UNREACHABLE` と候補が出ました。

| 指摘 | 修正 |
|---|---|
| 1. `signal` の添字をビットの番号としていたが、本体は最下位ビットからの位置で数える。`logic [0:1] q` の `rise@0` は `q[1]` なのに、監視は `q[0]` を読んだ | `signal` は添字なしの名前にし、監視は `((signal) >> N) & 1'b1` で読む |
| 2. 宣言の行に `[` がなければ1ビットとみなした。`byte`・`int`・typedef・enum・パックした struct で、ベクタ全体を1ビットとして読んだ（下がる向きで見逃す） | 1と同じ（ビットは常に位置で読む） |
| 3. generate のブロックの中の `q` の宣言を指す目標で、監視はモジュールの直下の別の `q` を読んだ（本体は generate の中の信号もモジュールのインスタンスの下に数える） | 宣言がモジュールの直下の項目であることを求める。同じ理由で、行と分岐の文も、モジュールの直下の手続きのブロック（自分の名前を宣言しない）の中にあることを求める（`SCOPE_NOT_SUPPORTED`） |
| 4. レジスタの文字列の検査が、構造体のメンバー（`s.a = en`）、入れ子の括弧、ストリーミングの連結、タスクの出力引数、文字列の中の `endmodule` や `//` を見逃した | `kirimasim_unr/rtl.py` を加え、注釈と文字列の中身を除いて、項目と名前の使われ方で読み直す。書くおそれのある使い方は、迷えば書くとみなす |

レビューの9つの再現例（`caseA`〜`caseE3`）は、修正後すべて `MAPPING_ERROR` か `UNSUPPORTED` で、候補0件になりました。試験は `test_rtl.py`（読み取りの8件）、`test_u4a.py` の `Table`（レビューの例を含む書き方の32種と範囲）、`Real.test_offsets`・`test_offset_against_an_index`（[offsets の回路](tests/fixtures/u4a/offsets)。`logic [4:3]` と `byte` のトグルが到達し、`[0:1]` にして添字で書いた条件は `MAPPING_ERROR`）、`test_u3a.py` の `CaseC01.test_scope` です。

単体試験は397件で、`./check.sh` が Python 3.14.7（ツールなし、59件が skip）で通りました。Python 3.12.14 の実ツール（U3c と同じコミットから、作業用ディレクトリにビルドし直したもの）でも397件すべてが通りました。

## U1d の実装記録（2026年12月14日）

回帰側の M8（ランナーが書く `formal.json` を回帰が規則で判定する）は、提案が2026年12月13日に承認され、実装が [PR #2](https://github.com/kurochan001/kirimasim-regress/pull/2)（d9702782、`mergeable_state` は clean、レビューなし）にあります。D8 の「M8 の実装後に着手」は、マージを待たずに推奨案（結果の出力だけを先行する）で進めました。形式は PR の `src/kirimasim_regress/run/formal.py` と `plan/formal_rules.py` から読みました。仕様は [OUT-01 の `formal.json`](docs/spec.ja.md#out-01出力契約) と CLI-01、試験は受け入れ試験の R01・R02（`tests/test_u1d.py`）です。

| ファイル | 役割 |
|---|---|
| `kirimasim_unr/regress.py` | `--regress-out` の検査、ID の検査、点ごとのチェックと道具の一覧 |
| `kirimasim_unr/analyze.py`、`cli.py` | `--regress-out DIR`。指定すれば `formal.json` を `manifest.json` の前に書く |
| `tests/test_u1d.py` | R01・R02。`REGRESS` を指定すると回帰の読み取りで判定する |

### 仕様に書かれていない点で実装が決めたこと

1. 回帰はトレースを試行の `out/` からの相対パスで読み、マニフェストの場所からではない。UNR の出力先は新しいディレクトリでなければならないので、`out/` そのものにはできない。そこで `--regress-out` に `out/` を渡し、出力先をその下に置く（`--out "$OUT/unr" --regress-out "$OUT"`、回帰の計画では `manifest = "unr/formal.json"`）。`out/` がない、出力先がその下にない場合は、何も読まずに終了2。
2. チェックの名前は対象の ID。回帰の名前の規則（英数字と `_`・`.`・`-`、100文字まで、先頭は英数字か `_`）に合わない ID があれば、計画を読んだ直後に終了2（UNR の ID は長さの上限がない）。
3. 種類とモードは `cover`。`depth` は `reached` と `unreached` にだけ付け、計画の `formal.depth`（サンプル0を含む数）をそのまま書く。`engine` は検証器の名前（`informal`、`native`）、`seconds` はその検証器の1回の実行の時間。
4. `reached` のトレースは、検証器の到達例ではなく、到達例を元の DUT で再生した kirimasim の波形（`replay-<サンプル+1>/wave.vcd`）。独自版の到達例は VCD でなく、再生の波形は4値で DUT の階層をすべて持つため。両方式で再生できたら、計画の `formal.backends` の順で最初の検証器。`replay`（再生のコマンド）は、実行ファイルの絶対パスを含むので書かない。
5. 判定が `ERROR`、`MAPPING_ERROR`、`INCONSISTENT`、`DISAGREEMENT` の点は `error`。もう一方の検証器の失敗で終了値が上がった `REACHABLE` は、到達例を確かめたので `reached` のまま。
6. 証明が判定を決めた点（`UNREACHABLE`、`NO_CERTIFICATE` など）は、`search` に残した U1 の答えで書く（R02）。証明の時間切れ（`PROOF_TIMEOUT`）も `timeout` にしない。既達の点、試行0回、コードの点、`UNSUPPORTED` は `unknown`。
7. 道具は、UNR の版、元の実行の kirimasim の版とコミット、検証器と再生用の kirimasim の実行ファイルの `sha256:<ハッシュ>`（検証器の報告に版がないため）。名前は実行ファイルの名前でなく、プロジェクトの名前（`kirimasim-formal`、`informal`、`kirimasim-formal-native`、`kirimasim (replay)`）。
8. 回帰が読む形式は欄の集合が固定（余分な欄で拒否）なので、`message` や理由は書かない。理由は `report.json` を見る。

### 試験結果

単体試験は279件で、`./check.sh` が Python 3.14.7（ツールなし、33件が skip）で通りました。Python 3.12.14 で、`FORK`（2e6dd928）、`NATIVE`（78069b3）、`PROOF_TOOLS`、`KIRIMASIM`（作業用ビルドの b88a32a6）と `REGRESS`（PR #2 の d9702782 を作業用ディレクトリにクローンしたもの）を指定して、279件すべてが通りました。実ツールの例題（深さ3、両方式）では `state_10` が `reached`（トレースは `unr/evidence/<run_key>/informal/replay/replay-3/wave.vcd`）、`state_11` が深さ3の `unreached` で、回帰の `formal.collect` は2つの規則をどちらも合格にしました。

### 残課題

- PR #2 は2026年12月14日に main にマージされた（0ff3547）。マージコミットのツリーは d9702782 と同じで、その後の `main`（1ecc11f）でも `src/` は変わっていない。`REGRESS` に `main` を指定して `test_u1d.py` の10件が通ったので、仕様の固定版の一覧の kirimasim-regress を d0baa33 から 0ff3547 にした（済み）。
- 回帰のランナーのテスト全体（計画の `formal` の列、JUnit、報告書のシート `Formal`）では動かしていない。回帰の計画で UNR をランナーとして動かす例は、回帰側に置くか UNR に置くかを含めて U5 で決める。
- フォークの未達は `unknown` のまま。フォークの F2（深さまで探索を終えた未達の報告）が入れば `unreached` にできる。
- 証明した到達不能の表し方（要求 G1）が回帰側で決まれば、`UNREACHABLE` の点も書く。それまでは除外の根拠に使える形で出さない。

## 計画と設計の照合の実装記録（2026年12月14日）

本体の P8 M1（`kirimasim inspect`）が 7576f3bf 以降にあるので、D1 と K2 の照合を `analyze` に入れました。仕様は [BMC-01 の「計画と設計の照合」](docs/spec.ja.md#計画と設計の照合p8-m12026年12月14日)、試験は受け入れ試験の I01〜I06（`tests/test_inspect.py`）です。

- `kirimasim_unr/design.py` が、検証器にかける未達の点があるときに、再生用の kirimasim で2回照会する。元の実行の `--top` とソース列で `simulation.instance` を（元の実行場所で）、`formal.source` だけで `formal.top` を。出力は `evidence/inspect/`、結果は `analysis.inspect`。
- 定義・定義のファイル・クロック・`formal.inputs` の不一致は終了2で何も書かない。inout などのポートは `PORT_NOT_SUPPORTED`、DUT 単独と値の違うパラメーターは `PARAMETERS_OVERRIDDEN`（申告 `{}` があれば終了2）。比べるのはパラメーターの種類・型・値で、上書きの印（`override`）は比べない（`#(.W(4))` のように既定値と同じ値を与えた場合は同じモデル）。
- 値が一致すれば、申告がなくても `PARAMETERS_UNCONFIRMED` で候補を止めない。候補の `parameters.source` は `inspect` で、照会の出力2つを根拠のハッシュに加える。
- 照会できない本体では `UNAVAILABLE` で従来どおり。そのため B13 の再生での検出と、申告による P13 は、偽の kirimasim の `inspect_exit` で照会を止めて引き続き試験している。
- 偽の kirimasim は、ソースの ANSI のポート宣言から `kirimasim.introspect/1` を書く。照会の呼び出しは `FAKE_KIRIMASIM_LOG` に `-inspect` を付けた別のファイルに記録し、シミュレーションの回数の試験を変えない。
- 照会は `--depth=all` で、2つの階層を相対パスで比べる（独立レビューの指摘1。テストベンチの `defparam tb.dut.u.INV` は DUT の中のインスタンスに届き、深さ0の照会では見えなかった）。余分・欠けたインスタンス、別の定義・別のファイルは `HIERARCHY_DIFFERS`。テストベンチの `bind` で入ったインスタンス（`bind` の欄がある）は、ポートがすべて入力なら観測だけとみなして `hierarchy.bound` に記録し、その下を比べない。パラメーターの違いは `u.INV` のように相対パスで示す。
- 入力ポートは、`size` が1以上の整数で、型に `fourState` があり（整数型だけが持つ）、unpacked の次元がないものだけを駆動できるとする（指摘2。名前のないポートや `string` の入力で異常終了していた）。それ以外の入力が計画の `formal.inputs` にあっても、入力の不一致ではなく `PORT_NOT_SUPPORTED` にする。

試験結果: `./check.sh` が Python 3.14.7（ツールなし、257件のうち実ツールの30件が skip）と、Python 3.12.14（`FORK`、`NATIVE`、`PROOF_TOOLS` と、`KIRIMASIM` に 7576f3bf か 93613a0b）で通りました。7576f3bf では `toggle` の1件だけが skip です。実ツールでは、L0・L1 のすべての計画で照会が `CHECKED` になり、判定は照合を入れる前と同じでした。L1 の `guarded_unit` は `WIDTH` を持ち、申告 `{}` に加えて照会で値の一致を確かめたので、候補の `parameters.source` は `inspect` です。テストベンチで `#(.WIDTH(4))` と与えても同じモデルとして候補になり、`#(.WIDTH(5))` では入力 `a`・`b` の幅の違いで終了2になります（I05）。

### 独立レビュー（2026年12月14日）

U3 の入口と照合の2つのコミット（a50325f、a8df088）を、実装を見ていないエージェントにレビューさせ、実際の本体 93613a0b で確かめた5件をすべて直しました。

| 指摘 | 修正 |
|---|---|
| 1. DUT の中のインスタンスのパラメーターを比べていない。テストベンチの `defparam` で `PARAMETERS_UNCONFIRMED` の保留が外れ、別のモデルの証明が候補になりえた | 上の `--depth=all` と階層の比較。実ツールで `defparam tb.dut.u.INV = 1` の例が `UNSUPPORTED`（`PARAMETERS_OVERRIDDEN`、`u.INV`）になることを確かめた |
| 2. 名前のない入力や `string` の入力で異常終了 | 上の入力ポートの条件（I04） |
| 3. 入れ子の `--coverage-scope`（`tb.dut` と `tb`）を本体は `["tb"]` にまとめるのに、UNR は終了2で断っていた。同じ範囲の2回も断っていた | 他の範囲の下にない範囲だけを `scopes` と比べる。同じ範囲の2回も受理する（本体が受理するので） |
| 4. ファイル番号だけで区別できる2つの行を、計画のファイル番号で選んでいた（仕様 IN-04 は `DUPLICATE_NAME`）。ファイル番号は安定しないので、別のファイルの行の件数を読むおそれがあった | 仕様どおり `MAPPING_ERROR`（`DUPLICATE_NAME`）。U3 の実装記録の決めごと1も直した |
| 5. ファイル番号だけが違う2つのコードの点を、二重の選択として断らなかった（同じ行を2回数える） | 二重の選択の判定からファイル番号を外した |

修正後、`./check.sh` が Python 3.14.7（ツールなし、262件のうち30件が skip）と、Python 3.12.14（`FORK`、`NATIVE`、`PROOF_TOOLS`、`KIRIMASIM` に 93613a0b）で通りました。L0・L1 の実ツールの判定は変わりません。

その後、U2b の残課題だった仮定を1つずつ外す実行（`without_each`、U2b の決めごと10）を加え、単体試験は265件（ツールなしでは31件が skip）になりました。Python 3.14.7 と、Python 3.12.14 の実ツール（同上）で通りました。同じ日の各 main の最新（本体 b88a32a6、フォーク c283ada7）に替えても265件すべてが通りました（どちらも作業用ディレクトリでビルド。固定版の一覧は変えていません）。

続けて U4 の入口（トグルの分類。U3 の実装記録の決めごと4）を加え、単体試験は266件になりました。Python 3.14.7（31件が skip）と Python 3.12.14 の実ツール（`KIRIMASIM` に 93613a0b の後の作業用ビルド b88a32a6）で通りました。実ツールでは、例題の `idle` で DUT の `hi` の `rise@0` が `MISS`、`clk` の `fall@0` が `HIT` です。

さらに PR-02 の残課題だった、リセットの仮定があるときのリセットされないレジスタを、基準再実行でリセットが効いた後に X なら候補にしない規則（`states_after_reset`、U2b の決めごと14）を加えました。実ツールの例 `tests/fixtures/u2b/xgap_reset.sv` は、この規則がなければ候補になっていました。

この3つ（e3f8469、02b8aea、a36df35）も別のエージェントにレビューさせ、次を直しました。最初の版は最後のクロックだけを読んでいたので、試験が後で値を入れるレジスタを見逃していました（指摘1。実ツールで、その例が候補になることを確かめた。`xgap_reset.sv` をその形にした）。検査できないとき（波形が読めない、クロックがない）に候補を通していたのも直しました（指摘2）。`leans_on` が到達可能な点にも付いていたのを、本体の実行が到達不能とした点だけにし、決着しなかった実行を `undecided` に分けました（指摘3）。`$past` の仮定で InFormal が作る `informal_past_N` は DUT にないので、候補を止めたまま理由を明示しました（指摘4。2値のモデルではその初期値が任意で、4値のシミュレーションの `$past` と同じとは言えない）。generate のくり返しで `arm` が同じになり、番号が丸ごとずれると `ARM_MISMATCH` で見つけられない点は、本体の識別そのものの性質で、U3 の入口から変わりません。単体試験は269件（ツールなしでは32件が skip）で、Python 3.14.7 と Python 3.12.14 の実ツールで通りました。

## U1 以降で注意すること

1. [共通テストの仕様](https://github.com/kurochan001/kirimasim-formal-tests/blob/606d314e9ff8b2c6c7efff9ff8da571b50715e07/docs/spec.ja.md) と [検算・再生処理](https://github.com/kurochan001/kirimasim-formal-tests/blob/606d314e9ff8b2c6c7efff9ff8da571b50715e07/run.py) を参照します。終了値と各 cover の判定を分け、2値の証拠を4値の元の DUT で再確認します。共通テストの検算は設計ごとに手書きしたモデルを使います。UNR は SystemVerilog の式を自分で評価せず、仕様書の BMC-02 の手順（構造検査、再生、状態の照合、到達時点の確認）で確かめます。
2. 仮定や初期状態を変えて目標を消さないでください。特に `+idle` の `en=0` はそのテストの刺激です。設計の制約として固定すると `cp_10` の到達例を見失います。
3. 2つの CLI の内部の時間予算は固定です。計画の `timeout_s` を延ばしても探索は延びません。予算切れを深さまでの探索の完了と区別して記録します。
4. U2 では、独立の検査器で確かめた証明書だけを判定に使います。上流シェルの生の `unreachable` や、仮定を外した2回目の実行の結果を判定に使わないでください。モデル同一性の検査（Btor2 の `bad` と制約、AIGER の数、DUT のハッシュ）と必須の動作の検査を緩めないでください。上流シェルの手作業の実験は [probe.tcl](docs/example/probe.tcl) で分けて維持します。
5. U3 以降は本体の測定定義と一致することを確認してから対象を拡大します。未対応、未計測、タイムアウト、片方の失敗を到達不能として扱いません。

生のカバレッジ、非公開の RTL、実行ログ、波形、認証情報をコミットしないでください。公開フォークに非公開の設計・テストや内部リンクを持ち出さず、外部実装を取り込む場合はライセンスと依存関係を確認します。
