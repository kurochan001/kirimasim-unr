# kirimasim-unr

本プロジェクトの開発に AI を利用しています。人が仕様と変更の採否を判断します。[AI 開発方針](AI_POLICY.ja.md)

### 商用シミュレータおよびその他の商用EDAツールの取り扱い

商用製品のライセンス契約では、リバースエンジニアリング、競合製品の開発を目的とした利用、比較・評価結果の公開などが制限されている場合があります。

本プロジェクトでは、ライセンス契約への抵触を防ぎ、開発の独立性と検証の再現性を確保するため、個々の製品のライセンス条件にかかわらず、以下の行為を禁止します。

- 本プロジェクトの開発・調査・比較・検証を目的として、商用シミュレータやその他の商用EDAツールを実行すること
- これらの製品との動作・性能・実行結果の比較
- リバースエンジニアリングや内部動作の調査
- 上記の行為を第三者に依頼すること
- これらの製品の出力や診断情報を利用・投稿すること

第三者が取得した結果や、匿名化した抜粋・要約も禁止の対象です。ファイルの添付や外部リンクによる共有も禁止します。

実装や検証の根拠には、公開された規格・仕様、自作の最小再現例、解析解、独立した参照モデル、プロジェクトが認めたオープンソースツールを使用してください。

[English](README.md)

[開発の状況](#開発の状況) · [カバレッジ別の対応状況](#カバレッジ別の対応状況) · [U0 の scan を動かす](#u0-の-scan-を動かす) · [U1 の analyze を動かす](#u1-の-analyze-を動かす) · [U2b の証明を動かす](#u2b-の証明を動かす) · [何を判断するか](#何を判断するか) · [資料](#資料) · [kirimasim シリーズ](#kirimasim-シリーズ) · [要求・動作仕様](docs/spec.ja.md) · [受け入れ試験](docs/acceptance.ja.md) · [FSM の再現手順](docs/example/README.md) · [例題 L1](docs/example-l1/README.md) · [UNR とは何か](docs/what-is-unr.ja.md) · [使い方の手引き](docs/user-guide.ja.md) · [理由コード一覧](docs/reasons.ja.md) · [用語集](docs/glossary.ja.md) · [FAQ](docs/faq.ja.md)

[![仕様は 0.2 の案](https://img.shields.io/badge/spec-0.2%20draft-875400)](docs/spec.ja.md)
[![U0 の scan は完了](https://img.shields.io/badge/U0%20scan-done-40556B)](#u0-の-scan-を動かす)
[![U1c の analyze は完了](https://img.shields.io/badge/U1c%20analyze-done-40556B)](#u1-の-analyze-を動かす)
[![U2b の証明は経路 A を実装](https://img.shields.io/badge/U2b%20proof-certificates-40556B)](#u2b-の証明を動かす)
[![Python 3.12 以降](https://img.shields.io/badge/Python-3.12%2B-326487?logo=python&logoColor=white)](pyproject.toml)
[![ライセンス：Apache-2.0 WITH LLVM-exception](https://img.shields.io/badge/license-Apache--2.0%20WITH%20LLVM--exception-blue)](LICENSE)

kirimasim-unr は、シミュレーションで未達だったカバレッジ点を、到達例を作れるもの、到達不能を証明できたもの、まだ判断できないものに分けるための、提案中のツールです。RTL の不具合、テスト不足、過剰な仮定を見分けることを目的とします。

未達の点ごとに、到達する入力列、到達不能の証明、または判断できない理由を示します。証明とレビューを分け、根拠が足りない点をカバレッジの分母から落としません。到達不能と判定した点もレビュー候補として出すだけで、除外を自動では適用しません。[シミュレータ本体の kirimasim](https://github.com/kurochan001/kirimasim) · [要求・動作仕様](docs/spec.ja.md)

カバレッジや形式検証にまだ詳しくない人は、[UNR とは何か](docs/what-is-unr.ja.md)から読んでください。自分の設計を調べるときは[使い方の手引き](docs/user-guide.ja.md)に沿って進めます。結果の理由の意味は[理由コード一覧](docs/reasons.ja.md)、言葉の意味は[用語集](docs/glossary.ja.md)に、よくある疑問への答えは [FAQ](docs/faq.ja.md) にあります。

## 開発の状況

**行・分岐・トグルと、本体 0.7.1 が出力する式・条件と FSM を分類できます。** 現在、到達例を探して再生し、到達不能の証明を検査できるのは、対応範囲内の名前付き `cover property` と、対応表を指定した行・分岐・トグル（クロックで更新するレジスタ）です。

### カバレッジ別の対応状況

| 対象 | 既達・未達の分類 | 到達例の探索・再生 | 到達不能の証明・検査 | 段階 |
|---|---|---|---|---|
| 名前付き `cover property` | 対応 | 対応 | 経路 A と、任意の1ビット帰納的検査（経路 B） | U0〜U2c |
| 行（手続き文）・分岐 | 対応 | 対応表で対応（U3b） | 対応表で対応（U3c、経路 A） | U3a〜U3c |
| トグル（ビット別・方向別） | 対応 | 対応表で対応（U4a、レジスタ） | 対応表で対応（U4a、経路 A） | U4a |
| 式・条件 | 対応（`code-3`） | 2項の論理積・論理和 | 2値で判定できる区分のみ | U4b |
| FSM の状態・遷移 | 対応（`code-4`） | 初期値と通常の `case` を持つ内部レジスタ | 個別の状態と遷移 | U4c |
| 機能カバレッジの bin・cross | インスタンス ID、名前と必要回数を指定した点 | [立ち上がり直前の条件と元のテストベンチでの再生](docs/example-u5/plan-search.json) | 計画中 | U5 |

`scan` は計画に書いた点を照合します。`MISS` は機能カバレッジの bin・cross では必要回数 `at_least` に届かなかったこと、ほかの点では一度もヒットしなかったことを示します。未達の行・分岐・トグルを `analyze` に渡すと、対応表がなければ `UNSUPPORTED`（`NO_FORMAL_TARGET`）になります。行と分岐は、計画に[生成器](tools/targets/README.md)か手書きで作った対応表（`code_targets`）を指定すれば、探索して到達例を元の DUT で再生でき（U3b）、計画に `proof` もあれば到達不能を証明して検査できます（U3c、[U3 の基準回路](docs/example-u3/README.md)）。証明した点を `UNREACHABLE` にするには、対応表の回数を2つ以上の実行で比べ（`code_target_runs`）、目標の構造の監視もすべて証明されている必要があります。トグルは、`always_ff @(posedge <clock>)` の nonblocking 代入だけで更新するレジスタを、同じ対応表で扱えます（U4a、`plan-toggle.json`）。入力、`assign` のネット、時刻スロットの途中で戻るパルスは `UNSUPPORTED` です。探索したものの結論が出ない場合は `INCONCLUSIVE`（undetermined、未決着）です。いずれも除外候補にはなりません。

[式](docs/example-u4/plan-expression.json)と [FSM](docs/example-u4/plan-fsm.json) の計画は `code_targets` に `kind` と `path` を指定します。証明の採用には環境変数 `UNR_TARGETS` で指定した生成器による再生成と照合が必要です。どの種類も、対象の測定回数が異なる実行を2つ以上用意します。従来のパスだけの指定は行・分岐・トグル用です。

### 開発計画と進捗

[例題 L2](tests/README.md#例題-l2) では、共通試験のカウンターと FIFO を使い、両検証器の検査と到達例の再生を独立の列挙結果と照合します。

P12 K1 の `sources` と `--coverage-root` に対応しました。[ファイル名の照合](docs/spec.ja.md#in-04対応付けと識別)と式・FSM の読み取りは、本体 0.7.1 の実出力でも確かめました（2026年12月22日）。[コードカバレッジの解析手順](docs/development-priorities.ja.md#コードカバレッジの解析手順)と[受け入れ試験](docs/acceptance.ja.md#コードカバレッジの解析試験)に目標と完了条件をまとめています。

| 段階 | 内容 | 状態 |
| --- | --- | --- |
| U0 | 既存のシミュレーション結果を読み、計画に登録した名前付き `cover property` を照合・分類する `scan` | 完了。確認記録から作った固定入力と、kirimasim 0.6.1 の実出力で試験済み |
| U1a〜U1d | 有界モデル検査で到達例を探し、元の DUT で再生する。独自版との比較、2つ目の例題、回帰への接続 | U1a（フォーク）、U1b（両方式の比較）、U1c（例題 L1）は完了。偽の検証器による試験と、実際の2つの検証器・kirimasim 0.6.1 の実行で試験済み。U1d（回帰向けの `formal.json`）は、回帰側の M8（2026年12月14日にマージ、0ff3547）の形式で実装 |
| U2a〜U2c | 到達不能の証明を独立に検査し、レビュー候補を出す | U2a（[調査](docs/notes/u2a-investigation-2026-12-14.ja.md)）は完了。U2b は経路 A（上流シェルの証明書を固定版の検査器で確認）を実装し、L0・L1 で試験済み。経路 B は1ビットの信号に対応し、目標の否定か人が書いた不変条件を独自版で追加検査。U2c は小規模な1ビット回路の証明書を取り込み、同じ検査を実施 |
| U3a〜U3c | 行・分岐の目標生成、元の DUT での再生、証明の独立検査 | [行と分岐の分類](docs/example/plan-code.json)まで実装済み。U3a は、cover のない[基準回路](docs/example-u3/README.md)、対応表の例と負例、対応表の検査（測定との対応、監視を加えた再実行での回数）まで。U3b は、計画の対応表（`code_targets`）による探索と、元の DUT の `count` による再生まで。U3c は、監視を加えた DUT の証明と、目標と測定点の対応の検査（複数の実行での回数、構造の監視の証明）まで。本体と同じ slang を使う[生成器の試作](tools/targets/README.md)で基準回路と C01 を確認 |
| U4a〜U4c | トグル、式・条件、FSM の順で解析を拡張 | レジスタのトグルに加え、本体の生成器の開発版 0.3 で `--expression` と `--fsm` を追加。[基準回路と再現手順](docs/example-u4/README.md)で各11点の測定から再生・証明まで確認できます |
| U5 | 機能カバレッジと承認済み除外の受け渡し | [名前付き bin・cross の分類、探索、再生と、除外1件を照合する `audit`](docs/example-u5/README.md) を実装。除外を適用するのは kirimasim-regress |

段階ごとの開始条件と順序は[開発の優先順位](docs/development-priorities.ja.md)にあります。

## U0 の scan を動かす

Python 3.12 以降が必要です。標準ライブラリ以外の依存はありません。

```bash
git clone https://github.com/kurochan001/kirimasim-unr.git
cd kirimasim-unr
./check.sh                       # 単体試験（S01〜S15）と例題の scan
```

`scan` は kirimasim が出力した結果ファイルとカバレッジファイルを読みます。例題を scan するには、先に [FSM の再現手順](docs/example/README.md)の手順1を kirimasim で実行して `runs/example` を作り、次を実行します。

```bash
python3 -m kirimasim_unr scan docs/example/plan.json --out runs/scan-01
```

`kirimasim-unr` コマンドとして入れる場合は仮想環境を使います。

```bash
python3 -m venv .venv
.venv/bin/pip install .
.venv/bin/kirimasim-unr scan docs/example/plan.json --out runs/scan-02
```

`--out` にはまだ存在しないディレクトリを指定します。`points.json`、`report.json`、`review-candidates.json` を書き、最後に `manifest.json` を書きます。`manifest.json` のない出力先は未完成です。計画の中のパスは計画ファイルの場所からの相対パスです。

| 終了値 | 意味 |
| --- | --- |
| 0 | 選んだ点がすべて HIT か MISS |
| 2 | 入力・計画・対応付けの誤り、または出力先が既にある |
| 3 | 内部の失敗 |
| 4 | 試行が0回の点（NO_ATTEMPT）か、U0 の対象外の点（UNSUPPORTED）がある |
| 130 | 割り込み |

結果ファイルに `files.coverage_sha256` があれば、カバレッジのファイル全体の SHA-256 と照合し、不一致なら停止します。照合できたかは `report.json` の `simulation.coverage_sha256_verified` で確認できます。ハッシュがない旧版の結果も読み込めます。実行後の RTL の変更を確かめるには `analyze --rerun-baseline` を使います。

コードカバレッジを調べるには、kirimasim で `--code-coverage=line,branch`、トグルも測る場合は `--code-coverage=line,branch,toggle`（P12 M3 対応版）を指定します。[行と分岐の実行例](docs/example/README.md#6-行と分岐を分類するu3-の入口)と [plan-code.json](docs/example/plan-code.json) を参照してください。計画には `kind`、インスタンスの完全階層名、位置、`ordinal`、`arm` を書きます。トグルの `arm` は最下位ビットの立ち上がりなら `rise@0`、立ち下がりなら `fall@0` です。

`count` が1以上なら `HIT`、0なら `MISS`、未計測なら `UNSUPPORTED`（`UNMEASURED`）です。`--code-coverage` を付けると `design` が変わるため、計測なしの実行とは計画を分けます。

`runs/example` がないとき、`scan` はないファイルを示して終了2で止まります。`check.sh` はその場合 [tests/fixtures](tests/fixtures/README.md) の固定入力を使います。環境変数 `KIRIMASIM` に kirimasim の実行ファイル（いまの確認に使っている版は 0.7.1）を指定すると、手順1の実行と確認記録との照合も行います。詳しくは [tests/README.md](tests/README.md) にあります。

[式と FSM の小回路](docs/example-u4/README.md) では、短絡とマスク、状態への到達と直接遷移を区別します。式と FSM の専用カウンターの期待値は波形から確認し、名前付き cover で到達例の再生と到達不能の証明を試します。

## U1 の analyze を動かす

`analyze` は `scan` と同じ照合をしてから、未達（`MISS`）の名前付き `cover property` の到達例を検証器で探します。見つかった到達例は、元の DUT のまま kirimasim で再生し、全サンプルの値が一致して、到達例が示すサンプルで初めて cover が成り立つことを確かめてから `REACHABLE` にします。見つからない点は `INCONCLUSIVE` です。既達の点では検証器を起動しません。

検証器は計画の `formal.backends` で選びます。`informal` は [kirimasim-formal](https://github.com/kurochan001/kirimasim-formal) のフォークの追加 CLI（U1a）、`native` は [kirimasim-formal-native](https://github.com/kurochan001/kirimasim-formal-native) の独自版（U1b）です。例題の [plan.json](docs/example/plan.json) は両方、[plan-informal.json](docs/example/plan-informal.json) はフォークだけを使います。

| 用意するもの | 使う場面 | 指定のしかた |
| --- | --- | --- |
| kirimasim（0.6.1 以降。いまの確認に使っている版は 0.7.1） | 到達例の再生と基準再実行 | `--kirimasim` か環境変数 `KIRIMASIM` |
| フォークの `kirimasim-formal` と `informal`（同じディレクトリ） | `informal` を選んだとき | `--informal` か環境変数 `FORK` |
| 独自版の `kirimasim-formal-native` | `native` を選んだとき | `--native` か環境変数 `NATIVE` |

手元では、フォークの固定版 2e6dd928 を、ビルド済みの CaDiCaL を `INFORMAL_CADICAL_DIR` で指定して `cargo build --locked --release -p informal-cli` でビルドしました。独自版は、その README の macOS の手順でビルドしたもの（ソースは 78069b3。71b5a55 まで `src` の変更はありません）を使いました。

```bash
export KIRIMASIM=/path/to/kirimasim
export FORK=/path/to/kirimasim-formal/target/release/kirimasim-formal
export NATIVE=/path/to/kirimasim-formal-native/build/kirimasim-formal-native
python3 -m kirimasim_unr analyze docs/example/plan.json --out runs/analyze-01
```

`--details` 対応の独自版では、計画の `formal` に `"native_budget": {"query_timeout_ms": 500, "total_timeout_s": 10}` を追加できます。`{}` を指定すると既定の1問3000ミリ秒、全体の制限なしで探索の内訳を記録します。項目を省くと従来の4引数で起動します。各点に理由 `reason` と検査済みのサンプル数 `checked_samples` を残し、打ち切り前に得た到達例も再生します。`formal.timeout_s` はプロセス全体の制限です。

メモリーに対応する独自版では、DUT 直下の `mem[0]` などの値を再生用テストベンチから読み取り、状態の一致を検査します。検証器が選んだ初期値をメモリーには書き込みません。再生がその初期値に依存する場合は `INCONCLUSIVE` とします。

`--antecedents` 対応の独自版では、`formal` に `"native_antecedents": true` を加えるとアサーションの前件が成立するか調べられます。`report.json` の `analysis.backends.native.antecedents` で、前件が成立した `sample` と後件の最後の条件を観測した `completion_sample` を確認できます。診断では後件の最後まで合法な経路が必要です。途中で条件が破れた場合は、診断が未達でもアサーション違反が記録されることがあります。診断は探索の残り時間を使います。指定した深さで前件に届かなかったことは、到達不能の証明や除外の根拠には使いません。

検証器を起動する前に、再生用の kirimasim の `inspect`（P8 M1、7576f3bf 以降）で、`simulation.instance` の定義が `formal.top` であること、`formal.clock` と `formal.inputs` が DUT の入力ポートと名前・幅まで合うことを確かめ、合わなければ終了2で何も書きません。DUT の中のすべてのインスタンスとパラメーターの値が DUT 単独で展開したときと同じことも確かめ、違えば（テストベンチの `defparam` など）未達の点を `UNSUPPORTED` にします。照会の出力は `evidence/inspect/` に残ります。`inspect` のない kirimasim では照合を飛ばして続けます。

`--rerun-baseline` を付けると、元のシミュレーションを記録した引数と種で再実行し、`design` とカバレッジが一致することを確かめてから解析します。一致しなければ終了2で何も書きません。例題の深さ3では、`state_10` が両方の到達例でサンプル2に `REACHABLE`、`state_11` が `INCONCLUSIVE`（独自版は深さ3まで探して未達、フォークは未決着）で、終了値は4です。

多ビットの入力と状態、初回リセットの仮定を持つ回路は、フォークと多ビット対応の独自版で扱えます（U1c）。独自版は `signals` の宣言と `trace` の各サンプルを照合し、入力と状態をビットごとに再生確認します。リセットのある回路では、再生の時点0のレジスターは X ですが、時点1以降の値と到達時点がすべて到達例と合えば `REACHABLE` にし、X だった信号を証拠に記録します。教材の2回路を使った手順と結果は[例題 L1](docs/example-l1/README.md) にあります。

2つの検証器の答えは点ごとにまとめます。どちらかの到達例を再生できれば `REACHABLE` です。もう一方が同じ深さの探索を終えて「届かない」と報告していれば `DISAGREEMENT`（終了3）にします。もう一方の時間切れや壊れた出力は判定を変えず、`notices` に残して終了値を上げます。仮定の矛盾（`INCONSISTENT`）はどちらか一方でも優先し、もう一方が失敗していれば `notices` に残して終了値を3にします。

出力先には `scan` と同じ4つの JSON に加えて、`evidence/` に証拠を残します。検証器の1回の実行は `evidence/<search_key>/`（検証器の出力一式、標準出力・標準エラー、`invocation.json`）、点ごとの検査は `evidence/<run_key>/<検証器>/`（`check.json` と、再生ごとの DUT・テストベンチ・結果・カバレッジ・波形）、基準再実行は `evidence/baseline/`、`kirimasim inspect` の照会は `evidence/inspect/` です。`manifest.json` はすべてのファイルのハッシュを持ちます。証拠には波形とログが含まれるので、コミットしないでください。

| 終了値 | `analyze` での意味 |
| --- | --- |
| 0 | 選んだ点がすべて既達か `REACHABLE` か `UNREACHABLE` で、どの検証器にも問題がない |
| 2 | 計画・入力・対応付けの誤り（`formal.inputs` の書き漏らしを含む）、検証器の実行ファイルがない、仮定の矛盾（`INCONSISTENT`）、基準再実行の不一致、出力先が既にある |
| 3 | 検証器の失敗や壊れた報告、到達例の構造検査・再生・到達時点の確認の失敗（`ERROR`）、2つの検証器の不一致（`DISAGREEMENT`） |
| 4 | `INCONCLUSIVE`、`UNSUPPORTED`、試行0回、時間切れの点や検証器が残る |
| 130 | 割り込み |

`--regress-out DIR` を付けると、[kirimasim-regress](https://github.com/kurochan001/kirimasim-regress) のランナーのテスト（M8）が読む `formal.json`（`kirimasim-regress.formal/1`）も出力先に書きます（U1d）。`DIR` は回帰の試行の `out/` で、出力先はその下に置きます。計画の対象ごとに `cover` のチェックが1件あり、`REACHABLE` は `reached` と再生の波形、独自版が深さまで探した未達は深さ付きの `unreached`、時間切れは `timeout`、エラーや食い違いは `error`、それ以外は `unknown` です。証明の結果とレビュー候補は書きません（回帰の形式に到達不能の証明を表す状態がないため）。回帰の計画では、たとえば `formal = { manifest = "unr/formal.json", rules = [{ check = "state_11", expect = ["unreached"], min_depth = 3 }] }` と書きます。

```bash
python3 -m kirimasim_unr analyze docs/example/plan.json --out "$ATTEMPT_OUT/unr" --regress-out "$ATTEMPT_OUT"
```

判定と理由の一覧は[理由コード一覧](docs/reasons.ja.md)、仕様の範囲内で実装が決めたことは [HANDOFF.md](HANDOFF.md#u1-の実装記録2026年12月14日) にあります。検証器なしで動く試験の説明は [tests/README.md](tests/README.md) にあります。

## U2b の証明を動かす

計画に `proof` の節を書くと、`analyze` は U1 の探索の後で、フォークに同梱の上流シェル（`informal shell --certificate`）に DUT のすべての cover を証明させます。シェルが到達不能と答えた点は、その証明書を InFormal とコードを共有しない検査器（[Certifaiger](https://github.com/Froleyks/certifaiger)、[AIGER ツール](https://github.com/arminbiere/aiger)、SAT ソルバー [Kissat](https://github.com/arminbiere/kissat)）で確かめられたときだけ `UNREACHABLE` にします。シェルの生の答えだけでは判定しません。確かめた範囲は InFormal が SystemVerilog から作ったビットレベルのモデルで、SystemVerilog の展開とビット展開は InFormal を信頼しています。この範囲は候補ごとに `checked_scope` に書きます。

```bash
tools/build-proof-tools.sh ../proof-tools   # 検査器を固定版で取得してビルドする（初回だけ）
export PROOF_TOOLS=$PWD/../proof-tools
python3 -m kirimasim_unr analyze docs/example/plan-proof.json --out runs/proof-01 --rerun-baseline
```

`--induct` に対応した独自版を `NATIVE` に指定すると、[plan-induction.json](docs/example/plan-induction.json) で経路 A と B を併用できます。独自版が同じ RTL を展開し、初期状態での成立、遷移での保存、目標の排除を調べます。信号は1ビットに限ります。`proof.invariants` に計画の対象 ID ごとの不変条件を書けます。省略した点では cover の否定を使います。検査の失敗や未決着で候補は出ません。帰納ステップの反例は、初期状態からは到達できない状態で始まることがあります。

```bash
python3 -m kirimasim_unr analyze docs/example/plan-induction.json --out runs/induction-01 --rerun-baseline
```

計画の `proof` に `"import_invariants": true` を加えると、`invariants` に式のない点は検査済みの証明書から不変条件の候補を作ります。1ビットの信号だけで、式に関係する入力と状態が合計10ビット以内の小規模な回路向けです。取り込めなかった点は保留します。候補の由来と3つの検査結果は `report.json` の各点の `induction` で確認できます。

[tools/build-proof-tools.sh](tools/build-proof-tools.sh) は、フォークの [third-party.md](https://github.com/kurochan001/kirimasim-formal/blob/2e6dd928f2a91f3792948bd2de36adc9cdc6eb3f/docs/third-party.md) の固定版（AIGER 039ec1a、Certifaiger b540f0c、Kissat 8af8e56、いずれも MIT ライセンス）を GitHub から取得し、指定したまだないディレクトリでビルドします。git、make、C コンパイラと C++23 のコンパイラが要ります。フォークの1行の手順が macOS で通らない2つの問題（[U2a の調査記録](docs/notes/u2a-investigation-2026-12-14.ja.md#環境と版)）を回避しています。このリポジトリには何も加えません。`analyze` は検査器のハッシュを `manifest.json` とキーに記録します。

計画の `formal` には、仮定ごとの役割（`assumption_roles` の `reset` か `environment`）と、必須の動作の cover（`required`）を書きます。仮定があるときは、役割によらず `required` が1つ以上要ります。必須の cover とシミュレーションで既達の cover が同じ仮定の下で到達することも確かめ、必須の cover が1つでも到達不能なら仮定が強すぎるとして `INCONSISTENT`（`OVERCONSTRAINED`）にします。`environment` の仮定は、外した実行の結果も点ごとに並べます。DUT にパラメーター（`parameter` か `#(`）があるときは、シミュレーションのインスタンスが上書きしていないことを `parameter_overrides: {}` で申告します。

例題 L0 では `state_11`（`cp_11`）が `UNREACHABLE` になり、レビュー候補が1件出ます（終了値0）。[例題 L1](docs/example-l1/README.md) では、教材が到達不能とした `default` の2項目と `gu-guard`、機能モードの契約の下の `gu-test` が `UNREACHABLE` になり、教材の強すぎる仮定の負例は `OVERCONSTRAINED` になります。

レビュー候補（`review-candidates.json`）は、基準再実行（`--rerun-baseline`）をした、エラーや食い違いのない実行からだけ出します。2値の証明が4値のシミュレーションの動作を取りこぼすおそれがある点（モデルに X・Z のリテラルや未接続の信号がある、リセットの仮定なしに初期値のない状態がある、DUT に組み合わせループや再評価されないプロセスがある、など）も候補にしません。証明の不変条件は RTL の名前で候補に表示し（`invariant`）、基準再実行と到達例の再生の波形の、クロックごとの状態にも照らします（`simulation_check`）。破れたら InFormal のモデルと kirimasim の読み方が違うので `DISAGREEMENT`（`INVARIANT_AGAINST_SIMULATION`）にします。候補には根拠のファイルのハッシュ、仮定と適用範囲、回帰の除外の行の下書きが付きますが、除外するかどうかは人がレビューで決めます。UNR は除外を適用しません。候補にしない理由は[理由コード一覧](docs/reasons.ja.md#候補にしない理由)にあります。

## 何を判断するか

例題では状態機械が `00 → 01 → 10 → 00` の順に進みます。入力を止めると `10` と `11` はどちらも未達です。入力を動かすと `10` に到達します。`11` が到達不能だと結論するには、どの入力列でも到達しないことを示す別の根拠が必要です。

| 未達点 | 既存ツールで確認したこと | UNR が案内する次の作業 |
| --- | --- | --- |
| `cp_10` | 深さ2では未達です。深さ3では両方式がサンプル2で到達し、シミュレーションでも `+drive` で1回成功しました。 | 到達例を元の DUT で再生し、テストに追加します。 |
| `cp_11` | 深さ20でも両方式は未達です。上流の InFormal シェルでは IC3 が `unreachable` を返し、その証明書（不変条件 `!(hi && lo)`）を独立の検査器で確かめられました。 | U1 では未決着です。U2b で `UNREACHABLE` にしてレビュー候補を出します。仕様上も到達しない設計かは人がレビューします。 |

この例で証明したのは、状態 `11` を指定した `cp_11` です。状態と遷移のカウンターを直接調べる手順は [FSM の例](docs/example-u4/README.md)にあります。

同じ分類を SBY と Verilator で行う教材が [lsi-verification-handbook の `local-coverage-unreachable`](https://github.com/kurochan001/lsi-verification-handbook/tree/7293e382044ef74973b57f02519b1575e7a05e9e/examples/local-coverage-unreachable) にあります。UNR は分類の語彙をこの教材に合わせ、教材の回路を2つ目の例題（[例題 L1](docs/example-l1/README.md)）に使います。承認済みの除外を適用するのは [kirimasim-regress](https://github.com/kurochan001/kirimasim-regress) です。

### Covered / Uncovered / UNR / undetermined との対応

カバレッジのツールや解説では、点を **Covered**、**Uncovered**、**UNR（Unreachable）**、**undetermined** の4つに分けることがよくあります。人が集計から外した点（**Excluded**・**Ignored**）と、最初から測っていない点（**Disabled**）は別に扱います（たとえば[ロジック検証でのカバレッジ駆動開発(CDD)](https://qiita.com/sukimaengineer/items/eb84a78683a8d1605ed5)）。呼び名や細かい扱いはツールによって違います。UNR の判定に当てはめると、次のようになります。

![Covered / Uncovered / UNR / undetermined と UNR の判定。kirimasim のシミュレーションで1回以上通った点は既達（HIT）で Covered です。未達（MISS）の点は analyze が分け、到達例を元の設計で再生できた点は REACHABLE（Uncovered）、独立に検査した証明書のある点は UNREACHABLE（UNR、Unreachable）、どちらでもない点は INCONCLUSIVE など（undetermined）です。この4つはどれもカバレッジの分母に残ります。UNREACHABLE の点は人がレビューし、仕様でも起きないはずなら理由・根拠・承認者と一緒に kirimasim-regress の計画に書いて除外し（Excluded。分母から外れるのはこれだけ）、起きるはずなら RTL の不具合として直します。測っていない点（Disabled）は MAPPING_ERROR（NOT_FOUND）か UNSUPPORTED（UNMEASURED）です。](docs/diagrams/coverage-states.ja.svg)

| 一般的な分け方 | 意味 | UNR での扱い |
| --- | --- | --- |
| Covered | テストで実際に通った | `scan` の `HIT` です。`analyze` は探しません（`NOT_RUN`、`ALREADY_HIT`）。 |
| Uncovered | 到達できるが、テストでは通っていない | 未達（`MISS`）のうち、到達例を元の DUT で再生できた `REACHABLE` の点です。到達例がテストを足す材料になります。 |
| UNR（Unreachable） | どの入力列でも通らない | `UNREACHABLE` です。独立の検査器で確かめた証明書があるときだけ出します（行・分岐・トグルの点は、証明した目標と測定点の対応も確かめます）。レビュー候補として人に渡すだけで、集計からは外しません。 |
| undetermined | 上のどれとも決められない | `INCONCLUSIVE` です（深さまでに見つからない、時間切れ、証明書を検査できない、目標と測定点の対応を確かめられない、など）。`NOT_RUN`（`NO_ATTEMPT`）、`UNSUPPORTED`、`MAPPING_ERROR`、`ERROR`、`DISAGREEMENT`、`INCONSISTENT` も、到達できるかを決めていないのでここに入ります。どれも理由が付くので、理由から次の手（深い探索、長い時間制限、仮定の見直し、対応表や計測の設定の修正）を選びます。 |
| Excluded・Ignored | 人が集計から外した | UNR は除外しません。人がレビュー候補を確かめ、除外するなら理由・根拠・承認者を kirimasim-regress の計画に書きます。候補の `exclude_draft` がその下書きです。 |
| Disabled | 最初から測っていない | kirimasim の `--code-coverage` で選ばなかった種類の点は、カバレッジにないので照合できず `MAPPING_ERROR`（`NOT_FOUND`）です。kirimasim が数えない点（`unmeasured`。宣言の初期化など）は `UNSUPPORTED`（`UNMEASURED`）で、kirimasim の理由を残します。 |

一般的な使い方とは、次の4点が違います。

- **シミュレーションだけでは Uncovered と決めません。** シミュレーションのレポートの Uncovered は、ふつうは「通っていない」ことしか表しません。UNR はこれを未達（`MISS`）と呼び、到達例の再生で到達できると示すか、検査した証明で到達できないと示すまで、undetermined の側に置きます。
- **UNR（Unreachable）も、すぐには除外しません。** 到達不能を自動で判定するツールでも、誤判定のおそれがあるので設計者と確かめるとされます。UNR は証明書を別の検査器で確かめ、2値の証明が取りこぼす4値の動作や強すぎる仮定も調べたうえで、判断を人に任せます。証明が正しくても、仕様で起きるはずの点なら RTL の不具合です。
- **undetermined の点を、件数を0にするために他の状態へ寄せません。** 理由を付けたまま残します。
- **分母を変えません。** Covered・Uncovered・UNR（Unreachable）・undetermined の点は、どれもカバレッジの分母に残ります。分母から外れるのは、人が除外した点だけです。

この分け方の「UNR」は点の状態の名前です。このリポジトリの名前の UNR（unreachability）は、未達の点を調べて分ける解析のことで、`UNREACHABLE` はその答えの1つです。同じ表は[はじめての人向けの解説](docs/what-is-unr.ja.md#covered--uncovered--unr--undetermined-との対応)にもあります。

## 資料

設計の資料は現在、日本語だけです。

| 読む資料 | 内容 |
| --- | --- |
| [UNR とは何か（はじめての人向け）](docs/what-is-unr.ja.md) | 未達の理由、UNR が出す3つの答え、Covered / Uncovered / UNR / undetermined との対応、全体の流れ、UNR がしないこと、いまできること |
| [使い方の手引き](docs/user-guide.ja.md) | 自分の設計で未達の点を調べる手順。カウンターの例、計画の項目、条件を変えたときの答え、レビューの見方 |
| [理由コード一覧](docs/reasons.ja.md) | `report.json` の理由ごとの意味、判定、終了値、次にすること |
| [行・分岐・トグルの調べ方](docs/code-coverage.ja.md) | 対応表と監視、到達不能の証明を点の判定に使う条件、証明が見落とす動作、対応範囲 |
| [内部構造](docs/architecture.ja.md) | モジュール、処理の順序、再生の時刻、証拠のファイル、信頼する範囲 |
| [用語集](docs/glossary.ja.md) | カバレッジ、形式検証、UNR の入出力、scan の分類、判定、終了値、関連するツールの言葉 |
| [FAQ](docs/faq.ja.md) | 判定の考え方、scan の終了値と警告の読み方、除外と運用についての疑問 |
| [Z3 の解説](docs/z3.ja.md) | SMT ソルバー Z3 の答え（`sat`、`unsat`、`unknown`）、シリーズの中で Z3 を使う場所、BMC と証明での使われ方、UNR が答えをそのまま信じない理由 |
| [UNR を先に開発する理由と実装順](docs/development-priorities.ja.md) | 段階ごとの順序と開始条件、例題のはしご、他リポジトリへの要求、判断の時点、先に決めること |
| [開発引き継ぎ](HANDOFF.md) | Claude Code の開始点、初回の実装範囲、完了条件 |
| [要求・動作仕様](docs/spec.ja.md) | 入力、照合、到達判定、証明、レビュー、段階別の計画 |
| [受け入れ試験](docs/acceptance.ja.md) | 正常系、誤除外を防ぐ試験、両エンジンの不一致 |
| [FSM の再現手順](docs/example/README.md) | シミュレーション、2つの有界検査、上流 IC3 の参考実験 |
| [検証計画の例](docs/example/plan.json) | 実装予定の入力契約を具体化した JSON |
| [例題 L1](docs/example-l1/README.md) | 教材の2回路（リセット、多ビット、深さ15の到達）で U1c を確かめた手順、結果、見つかった課題 |
| [U2a の調査記録](docs/notes/u2a-investigation-2026-12-14.ja.md) | 上流シェルの証明書、固定版の検査器、不変条件を RTL の名前に戻す方法、計画の形式と U2b の設計の提案 |
| [計画レビューの記録](docs/notes/plan-review-2026-12-13.ja.md) | 固定版のソースと実測で確かめた範囲、見つけた問題、仕様 0.2 への反映、未決定の点 |

## kirimasim シリーズ

このリポジトリは kirimasim シリーズの一つとして開発しています。下の図は、[kirimasim の README](https://github.com/kurochan001/kirimasim/blob/main/README.ja.md#関連リポジトリ) の図をもとにしています。U0 を終えた後、[kirima-meta#6](https://github.com/kurochan001/kirima-meta/pull/6) で [kirima-meta](https://github.com/kurochan001/kirima-meta) の管理対象に加わり、スイートの基準構成 [`2026.12.1`](https://github.com/kurochan001/kirima-meta/blob/b0da79695d9199122cf5a9d8840fe8ccd28cb1c6/manifest.lock.json) に記録されました。2 つの検証器と共通の試験は [kirima-meta#9](https://github.com/kurochan001/kirima-meta/pull/9) で加わりました。青緑の枠が kirima-meta の管理範囲です。

![kirimasim シリーズの中の kirimasim-unr。kirima-meta は kurochan001 の slang のフォークを含む 17 リポジトリを管理し、上流の slang は対象外です。kirimasim-unr は kirimasim が書く結果ファイルとカバレッジを読みます。kirimasim-regress と kirimasim-bench は kirimasim を実行し、kirimasim は slang で設計を解析して適合テストや RTL の例を実行します。kirimasim-ams は kirimasim と kirimaspice をつなぎ、kirimasim-fmi との連携は計画中です。kirimasim-unr は、到達例と証明を kirimasim-formal と kirimasim-formal-native に探させます。](docs/diagrams/related-repositories.ja.svg)

### UNR の立ち位置

kirimasim-unr は、シミュレーションの後、カバレッジの完了判定の前で働きます。kirimasim-regress は検証計画を実行して、カバレッジがどこまで達したかを報告します。UNR はそこで未達のまま残った点を受け取り、未達の理由を調べます。UNR 自身はシミュレーションも証明もせず、除外を適用することもありません。

1. **読む（U0、実装済み）。** kirimasim が書いた結果ファイルとカバレッジを読み、その実行を根拠に使えるかを確かめ、計画に書いた点と照合します。図の kirimasim-unr から kirimasim への矢印がこれです。
2. **探して再生する（U1、U1a〜U1c は実装済み）。** 未達の名前付き cover ごとに、検証器の kirimasim-formal と kirimasim-formal-native に到達する入力列を探させ、その入力列を元の設計で kirimasim の 4 値のシミュレーションにより再生します。再生できた点は、テストが足りないことを示します。図の下段の 2 つの検証器への矢印がこれです。
3. **証明とレビュー（U2、U2b の経路 A は実装済み）。** 到達不能とするのは、証明を出した検証器とは独立に、その証明を検査できた点だけです。そうした点はレビュー候補になります。除外するかどうかは人が決め、kirimasim-regress の計画に書きます。UNR はカバレッジも計画も書き換えません。

つまり UNR は、シミュレータと検証器の間に立ち、結論をカバレッジのデータベースではなく人に渡します。

| リポジトリ | UNR との関係 |
| --- | --- |
| [kirimasim](https://github.com/kurochan001/kirimasim) | SystemVerilog シミュレータ本体です。UNR は結果ファイル（`--result`）とカバレッジファイル（`--coverage`）を読み、到達例を 4 値のシミュレーションで再生します |
| [kirimasim-formal](https://github.com/kurochan001/kirimasim-formal) | InFormal のフォークです。追加の CLI が有界モデル検査を実行し、到達例を VCD で出力します。U1a から使います。U2b では同梱の上流シェルに証明書を出させます |
| [kirimasim-formal-native](https://github.com/kurochan001/kirimasim-formal-native) | slang と Z3 による独自の検証器です。U1b で kirimasim-formal と比較します |
| [kirimasim-formal-tests](https://github.com/kurochan001/kirimasim-formal-tests) | 2つの検証器に共通の仕様と試験です。UNR は検算・再生の手順と結果の契約をここに合わせます |
| [kirimasim-regress](https://github.com/kurochan001/kirimasim-regress) | 回帰テストのツールです。承認済みの除外はこちらで適用し、UNR は元のカバレッジを書き換えません |
| [lsi-verification-handbook](https://github.com/kurochan001/lsi-verification-handbook) | LSI 検証の手引きです。例 `local-coverage-unreachable` の分類の語彙に合わせ、その回路を2つ目の例題に使います |

## ライセンス

Apache License 2.0 with LLVM Exceptions（`Apache-2.0 WITH LLVM-exception`）です。kirimasim と同じライセンスです。
[正式な LICENSE](LICENSE)、[日本語参照訳](LICENSE.ja.md)を参照してください。別の表示がないファイルはこのライセンスです。
