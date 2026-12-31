# 行・分岐の目標を作る試作ツール

`unr-targets TOP CLOCK DUT.sv` は、[kirimasim](https://github.com/kurochan001/kirimasim/tree/e7a1e0c8ec14e071816d09c5d89eeeda22cd0157) と同じ slang で DUT を展開し、実行条件を [`kirimasim-unr.targets/1`](../../docs/spec.ja.md#u3a目標と測定点の対応) として標準出力に書きます。計画の `code_targets` にこのファイルを指定すると、手書きの対応表と同じ検査を受けます。測定の対象を選ぶのは計画の `targets` です。

**このツールは、2026年12月23日に本体へ移しました**（[D6](../../docs/development-priorities.ja.md)、本体の [`f612ba6`](https://github.com/kurochan001/kirimasim/commit/f612ba6e)）。それ以降の本体では、本体をビルドすると `build/<preset>/src/driver/unr-targets` ができます。そちらを使ってください。機能の追加も本体で行います。このディレクトリは、本体 0.7.1 以前と組み合わせるために、`unr-targets` を含む本体のリリースが出るまで残します。CMake は指定された本体のソースツリーから slang と SHA-256 の実装をビルドします。UNR の通常のインストールに C++ は不要です。

## 本体の開発版 0.4

[本体の要望 #472](https://github.com/kurochan001/kirimasim/issues/472) に対応する開発中の版です。本体の作業ツリーで `unr-targets` をビルドして使います。引数なしで起動し、以下のオプションが表示されるか確認してください。配布済みの 0.7.5 には含まれません。

| オプション | 効果 | 制限 |
|---|---|---|
| `--with-properties` | 回路内の `assert`、`assume`、`cover property` を残したまま、各種類の対応表を作ります。 | 明示した同じクロックの立ち上がりで、アクションなしの単一サンプル、または単一サンプル同士の含意。繰り返しや別のクロックは対象外です。 |
| `--skip-conditional` | 文中の `?:` の両側を表から外し、文そのものや周囲の `if` の目標を生成します。 | 行・分岐のみ。省いた両側も副作用などを検査します。X・Z のときは両側を数える場合があります。 |
| `--top-only` | 子の接続と駆動元も調べ、トップの行と分岐だけに目標を作ります。 | 同じファイル内のモジュールで、幅の合う単純な接続が必要です。子の未接続端子、未駆動の出力、親子をまたぐ組み合わせループは拒否します。 |

プロパティでは `disable iff` と、引数を制限した `$past`、`$rose`、`$fell`、`$stable`、`$changed`、`$sampled` も使えます。生成後も UNR は元の DUT で仮定と必須の cover を確認します。検証器の対応構文は別に確認してください。

3つの指定は組み合わせられます。[U3 の手順](../../docs/example-u3/README.md#プロパティと子モジュールがある例)で一緒に試せます。`generator.version` に指定したオプションが記録され、`source_sha256` は元のファイル全体に対応します。採用する表の形式は従来と同じです。未対応の文や子の中で止まった場合、位置が分かればエラーに行と列が付きます。

## 本体の開発版 0.3

式・FSM の再現例には kirimasim の [生成器の変更 e7898f629](https://github.com/kurochan001/kirimasim/commit/e7898f6292d1ab3faaee7bd23c8e3d1c9c9d3600) を含む版が必要です。生成器を引数なしで起動すると使い方に `--expression` と `--fsm` が表示されます。

下の本体側のビルド手順を使います。`--expression` は毎回の立ち上がりで評価する2項の論理積・論理和、`--fsm` は初期値が明らかで通常の `case` の各項で定数を代入する内部レジスタが対象です。いずれも `always_ff @(posedge clk)` に限ります。副作用のない同じクロックの1サンプルの `cover property` は残せます。[例と実行手順](../../docs/example-u4/README.md)で実装範囲を確認できます。

## 本体の開発版 0.2

本体の `release` プリセットを構成済みなら、UNR のルートから次のように実行できます。`generator.version` の先頭が `0.2/` の版です。通常の呼び出しで行・分岐（`code-1`）、`--toggle` でトグルだけ（`code-2`）を出力します。

```bash
cmake --build ../kirimasim/build/release --target unr-targets -j 2
export UNR_TARGETS="$PWD/../kirimasim/build/release/src/driver/unr-targets"
mkdir -p runs/example-counter
"$UNR_TARGETS" counter clk docs/example-counter/counter.sv > runs/example-counter/targets.json
"$UNR_TARGETS" --toggle counter clk docs/example-counter/counter.sv > runs/example-counter/targets-toggle.json
```

- `wire w = …` の宣言時の接続を `assign` と同様に扱います。複数の駆動元、循環、遅延、駆動強度は対象外です。条件に幅のそろった符号なし多ビットの `~`、`&`、`|`、`^` が使えます。
- 整数の値パラメーターを既定値で使えます。`default_parameters` に名前と全幅のビット列を記録するため、[照合に対応した UNR](../../docs/spec.ja.md#u3a目標と測定点の対応) と `kirimasim inspect` が必要です。同じ値の上書きも外して測定してください。
- DUT のモジュールより前に `typedef enum logic [1:0] {IDLE, GO} mode_t;` などと書いた、コンパイル単位の符号なし4値の型を入力に使えます。テストベンチで同じ型を参照するには、シミュレーションに `--single-unit` を付け、DUT を先頭に置きます。匿名の enum 入力、パッケージ内の型、enum のクロックは対象外です。
- `--toggle` は `always_ff @(posedge clk)` の内部レジスタ全体へのノンブロッキング代入を扱います。`if`、`case`、保持、同じ手続き内での上書き、幅の合う加減算を含みます。ビット番号は宣言の向きにかかわらず最下位からの距離です。ポートと組み合わせ信号は出力しません。部分書き込みなど未対応の処理を含む場合は表全体の生成を断ります。

以下のビルドと対応範囲は、このディレクトリに保存した旧版 0.1 のものです。

## ビルド

CMake 3.28 以降と C++23 コンパイラを使います。リポジトリのルートで実行します。`KIRIMASIM_SOURCE_DIR` には測定に使う本体と同じ版のチェックアウトを指定します。`unr-targets` を含む本体を指定すると、構成の段階で止まります。初回の構成時には本体の依存ソースを取得します。Ubuntu 24.04 では、`zlib1g-dev` と `libbz2-dev` も必要です。

```bash
cmake -S tools/targets -B runs/build-targets -DCMAKE_BUILD_TYPE=Release \
  -DKIRIMASIM_SOURCE_DIR="$PWD/../kirimasim"
cmake --build runs/build-targets --target unr-targets -j 2
export UNR_TARGETS="$PWD/runs/build-targets/unr-targets"
```

## 手書きの対応表を使わずに基準回路を検査する

[経路 A](../../README.ja.md#u2b-の証明を動かす)の `KIRIMASIM`、`FORK`、`NATIVE`、`PROOF_TOOLS` を絶対パスで設定します。新しい作業ディレクトリに DUT と計画を複製します。元の例題は変更しません。

```bash
set -e
mkdir -p runs
work=$(mktemp -d "$PWD/runs/target-example.XXXXXX")
mkdir -p "$work/docs/example-u3" "$work/runs/example-u3"
cp docs/example-u3/fsm_seen.sv docs/example-u3/tb.sv docs/example-u3/plan-proof.json "$work/docs/example-u3/"
export PYTHONPATH="$PWD${PYTHONPATH:+:$PYTHONPATH}"
(
  cd "$work"
  "$UNR_TARGETS" fsm_seen clk docs/example-u3/fsm_seen.sv > docs/example-u3/targets.json
  for mode in idle drive; do
    "$KIRIMASIM" --state=4 --top=tb --code-coverage=line,branch \
      --coverage="runs/example-u3/$mode.json" --result="runs/example-u3/$mode-result.json" \
      docs/example-u3/fsm_seen.sv docs/example-u3/tb.sv "+$mode"
  done
  python3 -m kirimasim_unr analyze docs/example-u3/plan-proof.json --rerun-baseline --out analysis
)
```

対応表は13点です。計画の4点のうち、状態 `10` の分岐と代入は元の DUT のサンプル2で到達します。状態 `11` の2点は、実測回数の一致と構造の監視を含む証明書の検査を経てレビュー候補になります。結果は `$work/analysis/report.json` に残ります。除外は自動適用しません。

## 範囲と検査

- 単一のトップ、指定した入力の立ち上がりで動く `always_ff`、無名の逐次ブロック、遅延のないノンブロッキング代入、通常の `if` と `case`、モジュール直下の `localparam`、`typedef`、`assign`、`always_comb` を扱います。`always_ff` では、代入前の値を読むため、ブロッキング代入や副作用のある式は受理しません。
- 信号は、符号なしの4値のスカラー、64ビットまでのパックド配列、それらを基底型とする enum です。条件に使えるのは、単純な名前、定数の添字による選択（`q[3]`、`q[3:2]`）、既知の整数定数、`!`、`&&`、`||`、リダクション（`&q`、`~|q` など）、1ビットの `~`、1ビット同士の `&`・`|`・`^`、同じ幅の比較（`==`、`!=`、`<`、`<=`、`>`、`>=`）です。
- 比較の幅は、式の文脈で広げる前の値で比べます。`c < 5'd9` のような幅の違う比較は受理しません。例外は `'0`・`'1` と、`0` や `N`（`localparam N = 3`）のような32ビットの定数です。値が相手の幅に収まれば、`c != 0` を `c != 4'd0` のように相手の幅に直して出力します。相手が `~en` や `en & x` のときは直さずに断ります。`~en == 0` は32ビットに広げてから反転するので、`~en == 1'd0` とは結果が違います。選択の添字は、宣言した範囲の中の0以上の整数定数だけです。添字は書かれたまま出力するので、`[0:3]` のような昇順の範囲でも元と同じビットを読みます。選択への代入（`q[0] <= en`）は受理しません。`case` は、各項目に異なる整数定数を1個ずつ使います。幅の扱いは比較と同じです。暗黙の偽側と `default` も生成します。X・Z を含む動作の一致は、元の測定との照合で検査します。
- 代入の右辺は対応表に出力しないので、幅と符号を問わず、条件より多くの式を受理します。名前、既知の整数定数（`'0` と `'1` を含む）、定数の添字による選択（`c[3:2]`）、連結と繰り返し、整数への型変換（`4'(en)`）、`+`・`-`・`*`、ビット演算、リダクション、比較、論理演算、シフトです。次の式は右辺でも受理しません。
  - `?:`。本体が分岐の点として数えます。
  - 式の中の代入、`++`、`--`、関数とシステム関数の呼び出し。副作用がありえます。
  - `/`、`%`、`**`、範囲外の選択、信号を添字にした選択。既知の値から X を作ることがあり、その X は2値の証明に現れません。X・Z を含む定数と、X・Z を見分ける `===`・`==?` も受理しません。
- `localparam` は、書いた場所の整数定数と同じに扱い、対応表には値を出力します。条件と `case` の項目での幅の扱いも、定数と同じです。`parameter` は上書きできるので受理しません。変数の初期値は既知の定数（`0`、`'0`、`localparam` を含む）に限ります。
- enum の値の名前も `localparam` と同じく値に直します。`s == DONE` は `s == 2'd2` になります。`typedef enum {IDLE, RUN} t;` のように基底型を書かない enum は2値の `int` なので、変数には使えません。`enum logic [1:0]` のように書いてください。X を含む値の名前を使う式と、`s.next()` などのメソッドは受理しません。この試作版と本体 0.7.4 まででは、`s[0]` のような選択を基底型の範囲が `[N:0]` のときだけ受理します。本体 0.7.5 以降に同梱の `unr-targets` と同じ版のシミュレータでは、宣言どおりの添字を使います。例えば `[0:1]` の `s[0]` は最上位ビットで、`[2:1]` の `s[0]` は範囲外です。enum 型の入力ポートも受理しません。再生用のテストベンチは入力を `logic` の変数で駆動するので、enum にはつなげないためです。
- `typedef` で名前を付けた型は、元の型と同じ条件で検査します。構造体の変数は未対応です。
- `assign` は、遅延と強度の指定がなく、1つの変数か `wire` の全体を駆動するものを受理します。右辺は代入と同じ式に加えて `?:` も使えます。本体は `assign` を測定点に数えず、その中の `?:` も数えないためです。同じ信号を2回駆動するもの、`supply0` や `wand` などのネット、入力への代入、クロックを読む式は受理しません。宣言と同時の駆動（`wire w = en;`）は未対応です。
- `always_comb` は、次の状態や条件を計算するブロックとして受理し、結果を `always_ff` の条件で読めます。中の文に目標は作りません。本体は値が変わるたびに実行回数を数え、クロックごとの回数にならないためです。計画で中の点を選ぶと `UNSUPPORTED`（`NO_FORMAL_TARGET`）になります。
  - 使えるのは、信号全体への遅延のないブロッキング代入、通常の `if` と `case`、無名の `begin`・`end` です。式は `assign` の右辺と同じで、`?:` も使えます。
  - すべての経路で値を代入しない信号（ラッチ）は受理しません。`default` のない `case` は、項目がすべての値を並べていても、X のときに前の値を保つので、先に既定値を代入してください。
  - 同じブロックで後から代入する信号を先に読むもの、駆動元が2つある信号、初期値のある信号も受理しません。`always @(*)` は時刻0に実行されないので未対応です。
- `assign` と `always_comb` を通る組み合わせループは受理しません。`if` と `case` の条件による依存も数え、信号ごとに調べます。`a = b ^ b ^ en` と `b = a` のように論理式では消えるループをフォークは受け付けますが、本体では最初の X が残り、2値の証明と結果が違うためです。
- 生成器が受理しても、検証器が断る式があります。独自版（`350488c`）は、乗算とシフト、enum 以外の `typedef`、モジュールの外（パッケージなど）で宣言した enum を終了値2で断ります。UNR はその点を独自版について `UNSUPPORTED`（`BACKEND_REJECTED_INPUT`）と記録し、フォークの結果で判定します。
- イベント待ちの `@` の行は時刻0にも数えられるため、クロックごとに実行する文の目標には含めません。宣言の初期化やトグルの目標も生成しません。測定定義は行・分岐の `code-1` です。
- 階層、ループ、ワイルドカードの分岐、複数クロック等は非対応です。バッククォート、バックスラッシュ、NUL を含むファイルはコメント中でも拒否します。入力エラーは終了値2で、対応表を出力しません。シェルのリダイレクト先には新しいファイルを使います。
- `source_sha256` は読んだ DUT のバイト列から計算します。`generator.version` には生成器のソースの SHA-256、本体が指定する slang のコミット、ライブラリのバージョンを含めます。依存ソースのパスを上書きする場合は、そのチェックアウトの版も確認してください。

[試験手順](../../tests/README.md#対応表の生成器)では、入れ子・同じ行の複数文・日本語コメントの後の列番号・暗黙の分岐先を検査し、基準回路と C01 の既存の期待値を使って証明まで確認します。
