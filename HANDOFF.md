# kirimasim-unr 開発引き継ぎ

2026年12月13日 · Claude Code 向け

**U0 の `scan` は完了しました（2026年12月13日）。** S01〜S15 は確認記録から作った固定入力で、例題の S01・S02 は kirimasim 0.6.1 の実出力でも通っています（[U0 の実装記録](#u0-の実装記録2026年12月13日)）。次は U1a です。実装は[仕様書](docs/spec.ja.md) の第3・4節、[受け入れ試験](docs/acceptance.ja.md) の S01〜S15、[FSM の再現手順](docs/example/README.md) に沿っています。検証器やシミュレータ本体には手を入れていません。

[開発の優先順位と背景](docs/development-priorities.ja.md) に沿って、独自版の機能拡張を待たずに進めます。段階は U0、U1a〜U1d、U2a〜U2c、U3〜U5 です。U0 の次は U1a で、`formal.backends` を `["informal"]` にした計画で到達例を再生してください。元の両方式の計画は U1b の比較試験に残します。U2 は調査の U2a から始めます。検証器側の機能と本体 P12 の計測機能は別リポジトリの作業で、求める内容は開発の優先順位の「他リポジトリへの要求」にあります。

## 現在地

- 収録物は仕様、受け入れ試験案、手動で動かせる RTL・テストベンチ・検証計画・Tcl と、U0 の `scan` を実装した Python パッケージ `kirimasim_unr` です。`analyze`（U1a 以降）、CI、実際の除外処理はまだありません。
- 2026年12月13日に計画をレビューし、仕様を 0.2 にしました。変更の理由と確認した範囲は[レビューの記録](docs/notes/plan-review-2026-12-13.ja.md)にあります。計画の例には `formal.inputs` が加わっています。
- [固定版の一覧](docs/spec.ja.md) は検証時の記録です。ローカルの各 HEAD や実行ファイルが自動で切り替わることはありません。版が異なるときは出力差を確認してから更新してください。
- 現行の kirimasim 0.6.1 には名前付き `cover property` の `directives` があります。文や分岐などは本体 P12 の計画段階です。既存の `points` は機能カバレッジの bin です。
- kirima-meta の管理対象です（[kirima-meta#6](https://github.com/kurochan001/kirima-meta/pull/6)）。スイートの基準構成 [`2026.12.1`](https://github.com/kurochan001/kirima-meta/blob/b0da79695d9199122cf5a9d8840fe8ccd28cb1c6/manifest.lock.json) には 45876d9 が記録されています。
- はじめての人向けに、[UNR とは何か](docs/what-is-unr.ja.md)、[用語集](docs/glossary.ja.md)、[FAQ](docs/faq.ja.md)、[Z3 の解説](docs/z3.ja.md) があります。説明の図は `docs/diagrams/` の SVG（`fsm-example`、`unr-flow`、`scan-order`、`bmc-unrolling`、`induction`）で、`fsm-example` は [FSM の再現手順](docs/example/README.md) でも使っています。仕様や `scan` の判定順を変えたときは、この4つの記述と図も合わせて直してください。
- 共通の2つの CLI は有界探索です。InFormal 上流のシェルで IC3 の結果も確認しましたが、共通 CLI で検査可能な非有界証明を出力する機能はまだありません。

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
- U3 でコードカバレッジを扱うときは、新しい本体（7576f3bf 以降）がカバレッジに加える `code` の欄（`definitions=code-1`）の契約を確認します。U0 は `--code-coverage` を含む結果を終了2で拒否します。

## U1 以降で注意すること

1. [共通テストの仕様](https://github.com/kurochan001/kirimasim-formal-tests/blob/606d314e9ff8b2c6c7efff9ff8da571b50715e07/docs/spec.ja.md) と [検算・再生処理](https://github.com/kurochan001/kirimasim-formal-tests/blob/606d314e9ff8b2c6c7efff9ff8da571b50715e07/run.py) を参照します。終了値と各 cover の判定を分け、2値の証拠を4値の元の DUT で再確認します。共通テストの検算は設計ごとに手書きしたモデルを使います。UNR は SystemVerilog の式を自分で評価せず、仕様書の BMC-02 の手順（構造検査、再生、状態の照合、到達時点の確認）で確かめます。
2. 仮定や初期状態を変えて目標を消さないでください。特に `+idle` の `en=0` はそのテストの刺激です。設計の制約として固定すると `cp_10` の到達例を見失います。
3. 2つの CLI の内部の時間予算は固定です。計画の `timeout_s` を延ばしても探索は延びません。予算切れを深さまでの探索の完了と区別して記録します。
4. U2 で証明を受け取る前に、モデル同一性、環境の合法性、独立した証明検査を設計します。最初の作業は U2a の調査で、実装は変えません。上流シェルの実験は [probe.tcl](docs/example/probe.tcl) で分けて維持します。
5. U3 以降は本体の測定定義と一致することを確認してから対象を拡大します。未対応、未計測、タイムアウト、片方の失敗を到達不能として扱いません。

生のカバレッジ、非公開の RTL、実行ログ、波形、認証情報をコミットしないでください。公開フォークに非公開の設計・テストや内部リンクを持ち出さず、外部実装を取り込む場合はライセンスと依存関係を確認します。
