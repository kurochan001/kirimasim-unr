# 使い方の手引き：自分の設計で未達の点を調べる

2026年12月31日 · [UNR とは何か](what-is-unr.ja.md) · [理由コード一覧](reasons.ja.md) · [行・分岐・トグルの調べ方](code-coverage.ja.md) · [FAQ](faq.ja.md) · [要求・動作仕様](spec.ja.md)

自分の RTL とテストベンチで未達になった点を、UNR で調べる手順です。小さなカウンター（[docs/example-counter](example-counter)）を例に、シミュレーションからレビューまでを順に進めます。載せた出力は、kirimasim 0.7.1、kirimasim-formal `8cc1215`、kirimasim-formal-native `350488c` で実際に得たものです。規則の詳細は[要求・動作仕様](spec.ja.md)にあり、この手引きと食い違うときは仕様が正です。

[全体の手順](#全体の手順) · [用意するもの](#用意するもの) · [調べられる設計](#調べられる設計) · [手順1〜7](#1-シミュレーションする) · [条件を変えたときの答え](#条件を変えたときの答え) · [リセットで初期化する設計](#リセットで初期化する設計) · [cover property を調べる](#cover-property-を調べる) · [計画の項目](#計画の項目) · [コマンドと終了値](#コマンドと終了値)

## 全体の手順

![手順は7つです。1でカバレッジ付きのシミュレーションを2つ以上実行し、2で unr-targets を使って行と分岐の対応表を作り、3で計画 plan.json を書きます。4の scan で既達と未達を確かめ、5の analyze で到達例の再生と証明書の検査をし、6で report.json の判定と理由を読みます。REACHABLE の点は到達例を参考にテストを足します。UNREACHABLE の点は、7として候補を人がレビューします。それ以外の点は、理由に沿って計画や設計を直し、計画からやり直します。](diagrams/user-guide-steps.ja.svg)

例のカウンターは、`en` が1の間、0から9まで数えて0に戻ります（[counter.sv](example-counter/counter.sv)）。

```systemverilog
  always_ff @(posedge clk) begin
    if (!rst_n) c <= '0;
    else if (en) begin
      if (c == 4'd9) c <= '0;
      else if (c > 4'd9) c <= 4'd1;
      else c <= c + 4'd1;
    end
  end
```

短いテストでは、9で0に戻る側と、9を超えたときの側がどちらも未達になります。前者はテスト不足、後者は起こらないはずの防御用の分岐です。UNR はこの2つを分けます。

## 用意するもの

| もの | 使う手順 | UNR への渡し方 |
|---|---|---|
| Python 3.12 以降 | すべて | `python3 -m kirimasim_unr` で起動します。追加のパッケージは要りません |
| [kirimasim](https://github.com/kurochan001/kirimasim) 0.7.1 | シミュレーション、再生 | `--kirimasim` か環境変数 `KIRIMASIM` |
| `unr-targets` | 行・分岐、0.2 からトグル、開発版 0.3 では式・FSM の対応表も生成 | 式・FSM の証明を採用するときは `UNR_TARGETS` に指定します。0.7.1 と組み合わせるときは [tools/targets](../tools/targets/README.md) をビルドします。2026年12月23日以降の本体の `main` では、本体と一緒にビルドされます |
| [kirimasim-formal](https://github.com/kurochan001/kirimasim-formal)（フォーク）の `kirimasim-formal` と `informal` | 探索、証明 | `--informal` か `FORK` に `kirimasim-formal` を指定します。`informal` は同じディレクトリに置きます |
| [kirimasim-formal-native](https://github.com/kurochan001/kirimasim-formal-native)（独自版） | 探索（任意） | `--native` か `NATIVE`。使わないときは、計画の `backends` を `["informal"]` にします |
| 証明書の検査器 | 証明 | `tools/build-proof-tools.sh DIR` で作り、`--proof-tools` か `PROOF_TOOLS` に `DIR` を指定します |

`scan` だけなら Python と kirimasim の出力で足ります。到達例の探索だけなら、検査器は要りません。

以下のコマンドは、リポジトリのルートで、次の変数を設定してから実行します。

```bash
export KIRIMASIM=/path/to/kirimasim
export FORK=/path/to/kirimasim-formal
export NATIVE=/path/to/kirimasim-formal-native
export PROOF_TOOLS=/path/to/proof-tools
export UNR_TARGETS=/path/to/unr-targets
```

## 調べられる設計

`analyze` で探索と証明ができるのは、次の条件に合う設計です。合わない設計でも、`scan` で既達と未達は分けられます。

| 条件 | 合わないとき |
|---|---|
| DUT は1つのファイルで完結し、`` `include `` を使わない | `SOURCE_NOT_SELF_CONTAINED` |
| クロックは `clk` という名前の1本で、`posedge clk` だけで動く。非同期リセットを使わない | 計画の誤り（終了値2）か `CLOCK_NOT_SUPPORTED` |
| 入力は幅の決まった4値のビットかベクター。開発版 0.2 では [コンパイル単位の enum](../tools/targets/README.md#本体の開発版-02) も可。`inout`、interface は対象外 | `PORT_NOT_SUPPORTED` か、対応表の生成の失敗 |
| テストベンチが、DUT のパラメーターや階層を変えていない | `PARAMETERS_OVERRIDDEN`、`HIERARCHY_DIFFERS` |
| `cover property` の条件が、1つのサンプルで決まる（`##`、`\|->`、`$past` などを使わない） | `COVER_NOT_SINGLE_SAMPLE` |
| 行・分岐の点が、DUT のトップにある `always_ff` の中にある | `NO_FORMAL_TARGET` か、対応表の生成の失敗 |

`-D` や `-I` を付けたシミュレーションは、読む設計が変わるおそれがあるので終了値2で断ります。行・分岐で使える構文は[生成器の README](../tools/targets/README.md#範囲と検査)にあります。

## 1. シミュレーションする

`--result` と `--coverage` を付けて実行します。行と分岐を調べるなら `--code-coverage=line,branch` も付けます。

```bash
mkdir -p runs/example-counter
for n in 6 20; do
  "$KIRIMASIM" --state=4 --top=tb --code-coverage=line,branch \
    --coverage=runs/example-counter/edges$n.json \
    --result=runs/example-counter/edges$n-result.json \
    docs/example-counter/counter.sv docs/example-counter/tb.sv +edges=$n
done
```

`+edges` はクロックの立ち上がりの回数です。調べたいのは短いほう（6回）の未達です。20回の実行は、対応表の回数を比べる2つ目の実行として使います。行・分岐の到達不能を証明するには、実行が2つ以上要ります。同じ回数になる実行では目標の取り違えを見つけにくいので、点の回数が違うものを選びます。

| 点 | 6回 | 20回 |
|---|---:|---:|
| 15行　`if (c == 4'd9)` の真の側 | 0 | 1 |
| 16行　`if (c > 4'd9)` の真の側 | 0 | 0 |

## 2. 対応表を作る

行と分岐には `cover property` がないので、「その文を実行する条件」を式にした対応表を `unr-targets` で作ります。引数は、トップ、クロック、DUT のファイルです。

```bash
"$UNR_TARGETS" counter clk docs/example-counter/counter.sv > runs/example-counter/targets.json
```

例では、同じコマンドで作った [targets.json](example-counter/targets.json) を計画の隣に置いてあります。DUT を1文字でも変えたら作り直してください。対応表は DUT の SHA-256 を持ち、違えば UNR が終了値2で止まります。

本体の生成器の開発版 0.2 では、内部レジスタのトグルだけを調べる場合に、次のコマンドで別の表を作れます。次の[トグル用の計画](example-counter/plan-toggle.json)で、カウンター `c` の4ビットを両方向とも調べられます。旧版でも[手書きの表](code-coverage.ja.md#トグル)を使えます。

```bash
for n in 6 20; do
  run="runs/example-counter/toggle-edges$n"
  "$KIRIMASIM" --state=4 --top=tb --code-coverage=toggle \
    --coverage="$run.json" --result="$run-result.json" \
    docs/example-counter/counter.sv docs/example-counter/tb.sv +edges=$n
done
"$UNR_TARGETS" --toggle counter clk docs/example-counter/counter.sv > runs/example-counter/targets-toggle.json
python3 -m kirimasim_unr analyze docs/example-counter/plan-toggle.json \
  --rerun-baseline --out runs/example-counter/toggle-analysis
```

本体 0.7.5 では6回の実行で8点中5点が既達でした。未達の `fall@2`、`rise@3`、`fall@3` は、両検証器がそれぞれサンプル4、7、8で見つけ、元の DUT で再生できました。以下の手順3からは行と分岐の例に戻ります。

## 3. 計画を書く

計画は JSON です。例の [plan.json](example-counter/plan.json) は次のとおりです。

```json
{
  "schema": "kirimasim-unr.plan/1",
  "simulation": {
    "result": "../../runs/example-counter/edges6-result.json",
    "coverage": "../../runs/example-counter/edges6.json",
    "top": "tb",
    "instance": "tb.dut",
    "sources": ["counter.sv", "tb.sv"]
  },
  "formal": {
    "top": "counter",
    "source": "counter.sv",
    "clock": "clk",
    "edge": "posedge",
    "initial": "declared_or_free",
    "inputs": [
      {"name": "rst_n", "width": 1},
      {"name": "en", "width": 1}
    ],
    "assumptions": [],
    "assumption_roles": {},
    "depth": 12,
    "backends": ["informal", "native"],
    "timeout_s": 60
  },
  "targets": [
    {"id": "wrap_branch", "kind": "branch", "name": "tb.dut", "source": [1, 15, 7], "ordinal": 0, "arm": "true"},
    {"id": "wrap_line", "kind": "line", "name": "tb.dut", "source": [1, 15, 22], "ordinal": 0, "arm": ""},
    {"id": "guard_branch", "kind": "branch", "name": "tb.dut", "source": [1, 16, 12], "ordinal": 0, "arm": "true"},
    {"id": "guard_line", "kind": "line", "name": "tb.dut", "source": [1, 16, 26], "ordinal": 0, "arm": ""}
  ],
  "code_targets": "targets.json",
  "code_target_runs": [
    {
      "result": "../../runs/example-counter/edges20-result.json",
      "coverage": "../../runs/example-counter/edges20.json"
    }
  ],
  "proof": {"routes": ["certificate"], "timeout_s": 60}
}
```

`targets` には調べる点を書きます。未達の行と分岐は、カバレッジから次のように書き出せます。引数はカバレッジのファイルと、DUT のインスタンス名です。

```bash
python3 - runs/example-counter/edges6.json tb.dut <<'PY'
import json, sys
coverage, instance = sys.argv[1:]
for p in json.load(open(coverage))["code"]["points"]:
    if p["instance"] == instance and p["count"] == 0:
        _, line, column = p["source"]
        print(json.dumps({"id": f"{p['kind']}_{line}_{column}_{p['ordinal']}", "kind": p["kind"],
                          "name": instance, "source": p["source"],
                          "ordinal": p["ordinal"], "arm": p["arm"]}))
PY
```

```text
{"id": "branch_15_7_0", "kind": "branch", "name": "tb.dut", "source": [1, 15, 7], "ordinal": 0, "arm": "true"}
{"id": "line_15_22_0", "kind": "line", "name": "tb.dut", "source": [1, 15, 22], "ordinal": 0, "arm": ""}
{"id": "branch_16_12_0", "kind": "branch", "name": "tb.dut", "source": [1, 16, 12], "ordinal": 0, "arm": "true"}
{"id": "line_16_26_0", "kind": "line", "name": "tb.dut", "source": [1, 16, 26], "ordinal": 0, "arm": ""}
```

書くときの要点は次のとおりです。すべての項目は[計画の項目](#計画の項目)にあります。

- **パスは、計画ファイルの場所から書きます。** コマンドを実行した場所ではありません。
- **`depth` は、目標に着くまでの立ち上がりの回数より大きくします。** カウンターが9になるのはサンプル9なので、10以上が要ります。例は12です。
- **テストの刺激を仮定にしません。** 「このテストでは `en` が0」は設計の制約ではありません。仮定にすると、起こせる点まで到達不能に見えます。

## 4. scan で分類する

```bash
python3 -m kirimasim_unr scan docs/example-counter/plan.json --out runs/example-counter/scan
```

```text
scan を終えました（終了値 0）
  対象 4 点: HIT 0、MISS 4、NO_ATTEMPT 0、UNSUPPORTED 0、MAPPING_ERROR 0
  計画外の測定項目 30 件、レビュー候補 0 件
  出力: runs/example-counter/scan
```

`MAPPING_ERROR` が0件なら、計画の点とカバレッジの行が結び付いています。検証器を動かす前に、ここで計画の書き間違いを直します。`--out` には、まだないディレクトリを指定します。

## 5. analyze で調べる

```bash
python3 -m kirimasim_unr analyze docs/example-counter/plan.json \
  --rerun-baseline --out runs/example-counter/analyze
```

```text
analyze を終えました（終了値 0）
  対象 4 点: REACHABLE 2、UNREACHABLE 2
  guard_branch: UNREACHABLE（CERTIFICATE_CHECKED）レビュー候補
  guard_line: UNREACHABLE（CERTIFICATE_CHECKED）レビュー候補
  レビュー候補 2 件（除外は人がレビューで決めます）
  出力: runs/example-counter/analyze
```

`--rerun-baseline` は、記録された引数で元のシミュレーションをやり直し、RTL が後から変わっていないことを確かめます。レビュー候補を出すには必ず付けます。

## 6. 結果を読む

`report.json` の `results` に、点ごとの判定（`verdict`）と理由（`reason`）があります。判定ごとに、次にすることが違います。

| 判定 | 分かったこと | 次にすること |
|---|---|---|
| `REACHABLE` | 元の DUT で到達する入力列がある | 到達例を参考に、テストを足します |
| `UNREACHABLE` | 到達しないことの証明を、別のツールで検査できた | 候補になっていれば[レビュー](#7-候補をレビューする)します。なっていなければ `withheld` の[理由](reasons.ja.md#候補にしない理由)を解消します |
| `INCONCLUSIVE` | まだ決まらない | 理由を見て、深さ、時間、仮定、2つ目の実行などを見直します |
| `UNSUPPORTED` | 扱えない範囲 | 設計や計測の条件を変えられるか調べます。変えられなければ未達のまま残します |
| `MAPPING_ERROR`、`INCONSISTENT` | 計画か対応表か仮定の誤り | 直して流し直します |
| `ERROR`、`DISAGREEMENT` | ツールの失敗か、結果どうしの食い違い | `evidence/` の記録を調べます。この実行の証明は使いません |
| `NOT_RUN` | 既達か、一度も調べられていない | 既達なら何もしません。`NO_ATTEMPT` なら、クロックや計測の設定を調べます |

理由の1つ1つの意味は[理由コード一覧](reasons.ja.md)にあります。

### 到達例を使ってテストを足す

`REACHABLE` の点の `backends.<検証器>.check` が、到達例の検査記録の場所です。そこの `check.json` に、サンプルごとの値があります。`wrap_line` の到達例は、`rst_n` と `en` を1のまま続けるものでした。

| サンプル | 0 | 1 | 2 | … | 8 | 9 |
|---|---:|---:|---:|---|---:|---:|
| `en` | 1 | 1 | 1 | … | 1 | 1 |
| `c` | 0 | 1 | 2 | … | 8 | 9 |

10回目の立ち上がり（サンプル9）で、0に戻す文を実行します。同じ場所の `replay/replay-10/tb.sv` は、この入力を与えるテストベンチです。UNR はこれで元の DUT を動かし、文の実行回数が9回目までは0、10回目で1になることを確かめています。例のテストベンチなら、`+edges=20` の実行がこの点を通ります。

## 7. 候補をレビューする

候補は `review-candidates.json` にあります。UNR は除外を適用しません。次の欄を見て、人が決めます。

| 欄 | 確かめること |
|---|---|
| `scope` | 仮定なしで到達不能か（`none`）、リセットの仮定だけか（`reset`）、環境の仮定に頼るか（`environment`） |
| `invariant` | なぜ起こらないか。`bad` は「起きてはいけない状態」の式です。例では `c[3] & c[2]` と `c[3] & c[1]` を含み、`c` が10以上にならないと読めます |
| `simulation_check` | 証明の式が、試験の通った状態でも成り立っていたか（`CONSISTENT`） |
| `checked_scope` | 何を確かめ、何を信頼しているか |
| `uninitialized_states` | 初期値のない状態。リセットで必ず決まるかを確かめます。`unrelated_states` にもあるものは、別のアサーションのために検証器が作ったレジスタで、証明に関係しないので見なくて構いません |
| `without_environment`、`without_each` | 環境の仮定を外すと到達するか |

仕様から見て次のどれに当たるかを決めます。

| 見立て | 扱い |
|---|---|
| 仕様でも起こらない。例の `c > 9` は、起こらないはずの値に備えた分岐 | 除外するなら、理由・根拠・承認者と一緒に [kirimasim-regress](https://github.com/kurochan001/kirimasim-regress) の計画に書きます。`exclude_draft` が下書きです |
| 仕様では起こるはず | RTL の不具合です。設計者に報告します |
| 構成や環境の仮定の下でだけ起こらない | 条件を書いて残します。構成が変わったら調べ直します |

`evidence/` には波形とログが、`manifest.json` には実行ファイルの絶対パスが入ります。外に渡す前に確かめ、リポジトリにはコミットしないでください。

レビュー後に人が記入した除外1件は、[`audit` の例](example-u5/README.md)に沿って回帰の測定と新旧の解析に照らせます。結果は照合だけに使い、承認と適用は別に行います。

## 条件を変えたときの答え

同じ例で計画や引数を1か所ずつ変えると、答えは次のように変わりました。

| 変えたこと | `wrap_*`（テスト不足の2点） | `guard_*`（到達不能の2点） | 終了値 |
|---|---|---|---:|
| そのまま | `REACHABLE` | `UNREACHABLE`、候補2件 | 0 |
| `--rerun-baseline` を付けない | `REACHABLE` | `UNREACHABLE`、候補なし（`BASELINE_NOT_RERUN`） | 0 |
| `depth` を8にする | `INCONCLUSIVE`（`SHELL_COVERED`） | `UNREACHABLE`、候補2件 | 4 |
| `code_target_runs` を書かない | `REACHABLE` | `INCONCLUSIVE`（`MAPPING_NOT_PROVEN`） | 4 |
| `proof` を書かない | `REACHABLE` | `INCONCLUSIVE`（`NOT_REACHED_WITHIN_DEPTH`） | 4 |
| `code_targets` を書かない | `UNSUPPORTED`（`NO_FORMAL_TARGET`） | 同じ | 4 |
| `inputs` に `en` を書き忘れる | 実行前に止まり、足りない入力を示す | 同じ | 2 |

深さが足りないときも、探索で見つからないことを到達不能とは言いません。

## リセットで初期化する設計

例のカウンターは `logic [3:0] c = '0;` と初期値を宣言しています。初期値がなく、リセットで決まる設計では、2つの点に手当てが要ります。

**1. リセットの仮定を足します。** 初期値を外しただけのカウンターでは、4点とも `INCONCLUSIVE`（`WITNESS_NEEDS_INITIAL_STATE`）になりました。検証器は `c` を好きな値から始められますが、シミュレーションでは X から始まるためです。DUT の写しの `endmodule` の直前に、最初の立ち上がりでリセットがかかっているという仮定と、その仮定の下でも必ず届くはずの cover を足します。

```systemverilog
  logic at_start = 1'b1;
  always_ff @(posedge clk) at_start <= 1'b0;
  as_initial_reset: assume property (@(posedge clk) !at_start || !rst_n);
  cp_wrap: cover property (@(posedge clk) c == 4'd9 && en);
```

計画の `formal` には、仮定、その役割、必須の cover を書きます。

```json
"assumptions": ["as_initial_reset"],
"assumption_roles": {"as_initial_reset": "reset"},
"required": ["cp_wrap"]
```

シミュレーションも、足した後の DUT で流し直します。必須の cover が仮定の下で到達しなければ、仮定が強すぎるとして `OVERCONSTRAINED` になります。

**2. 対応表を作り直します。** [生成器の開発版 0.4](../tools/targets/README.md#本体の開発版-04) では、仮定と cover を足した後の DUT に対して次のように実行できます。作業用の写しを置いたディレクトリで実行し、計画の `code_targets` を `targets-reset.json` に合わせます。

```bash
"$UNR_TARGETS" --with-properties counter clk counter.sv > targets-reset.json
```

この例では、両検証器がサンプル10で折り返しの分岐と代入に到達し、残る2点がリセットの仮定の下でレビュー候補になりました。手元の版に `--with-properties` がなく、プロパティを含む DUT を断る場合には、次の手順が使えます。

1. 仮定と cover を足す前の DUT で対応表を作る。
2. 仮定と cover を `endmodule` の直前に足す。前の行の位置は変わりません。
3. 対応表の `source_sha256` を、足した後のファイルの SHA-256 に直す。手で直したと分かるように、`generator` の `name` も書き換える。

UNR は、手で直した対応表も同じように、位置、実行回数、構造の監視で検査します。初期値のないカウンターをこの手順で調べると、元の例と同じ `REACHABLE` 2点、`UNREACHABLE` 2点（候補2件、`scope` は `reset`）になりました。

**最初の立ち上がりで X が残る場合**　例えばリセットでレジスタが X から0になっても、1から0への変化には数えません。上のようにリセットの仮定に `reset` を指定すると、初期値に依存したサンプル0のトグルを、同じ深さで2回目の立ち上がりからもう一度探します。後の変化を元の DUT で確認できれば `REACHABLE` です。見つからなければ `INCONCLUSIVE` のままです。

時点0の仮定が未初期化のレジスタのために X になると、`WITNESS_NEEDS_INITIAL_STATE` に信号名と仮定名が出ることがあります。リセット完了を示す信号を cover の条件に加え、必要なら仮定がいつから有効かも確認してください。メモリーを読む設計では、読み出す要素に先に書き込むか、初期化が済むまで読み出しを止めてください。

## cover property を調べる

名前付きの `cover property` には対応表が要りません。`code_targets` と `code_target_runs` を省き、点を次のように書きます。`name` はインスタンス名とラベルをつないだものです。

```json
{"id": "state_10", "kind": "cover-property", "name": "tb.dut.cp_10", "source": [0, 13, 3], "label": "cp_10"}
```

`source` は、カバレッジの `directives` の同じ欄を写します。例は [plan.json](example/plan.json)、手順は [FSM の再現手順](example/README.md)、多ビットの信号とリセットのある例は[例題 L1](example-l1/README.md) です。

generate ブロックの中の cover は、ブロックの名前も付けて書きます。`for` の繰り返しでは、どの回の cover も同じ位置になるので、`name` と `label` の添字で区別します。

```json
{"id": "count_2", "kind": "cover-property", "name": "tb.dut.counts[2].cp", "source": [1, 6, 5], "label": "counts[2].cp"}
```

- いまのフォーク（`informal`）は、generate の中にプロパティがある DUT を終了値3で断ります（[kirimasim-formal#8](https://github.com/kurochan001/kirimasim-formal/issues/8)）。計画の `backends` を `["native"]` にすれば、探索も証明もできます。証明に使うのは、フォークに付属の上流シェルです。
- 下の階層のモジュールの中にある cover は、`SCOPE_NOT_SUPPORTED` です。そのモジュールを `formal.top` にした計画で調べてください。

## 計画の項目

形式は `kirimasim-unr.plan/1` です。知らない項目、重複した項目があれば終了値2で止まります。

### simulation

| 項目 | 必須 | 書くこと |
|---|:-:|---|
| `result`、`coverage` | ○ | kirimasim の `--result` と `--coverage` のファイル |
| `top` | ○ | テストベンチのトップ（`--top`） |
| `instance` | ○ | DUT の完全階層名。例：`tb.dut` |
| `sources` | ○ | シミュレーションに渡したソースの一覧 |
| `source_names` | | `source` のファイル番号に当たる名前の一覧。カバレッジの `sources` と照らし、ファイルの取り違えを見つけます |

### formal

| 項目 | 必須 | 書くこと |
|---|:-:|---|
| `top`、`source` | ○ | DUT のモジュール名とファイル。ファイルは `simulation.sources` のどれか |
| `clock`、`edge`、`initial` | ○ | いまは `clk`、`posedge`、`declared_or_free` だけです |
| `inputs` | ○ | クロック以外の入力の名前と幅（1〜65536） |
| `assumptions` | ○ | DUT にある仮定のラベル。なければ `[]`。generate の中なら `counts[2].as_hold` のように書く |
| `depth` | ○ | 探すサンプルの数（2〜256）。深さ N はサンプル0〜N−1です |
| `backends` | ○ | `informal`（フォーク）、`native`（独自版）、または両方 |
| `timeout_s` | ○ | 検証器を外から止める秒数。検証器の内部の時間制限は延びません |
| `assumption_roles` | `proof` があるとき | 仮定ごとに `reset` か `environment`。仮定がなければ `{}` |
| `required` | `proof` と仮定があるとき | 仮定の下でも必ず到達する cover のラベル。1つ以上 |
| `parameter_overrides` | | `{}` だけを書けます。パラメーターを上書きしていないという申告です |
| `native_budget` | | 独自版の内部の制限。`query_timeout_ms` と `total_timeout_s` |
| `native_antecedents` | | `true` なら、アサーションの前件が成立したかも独自版で調べます |

### targets

[名前付きの bin と cross](example-u5/README.md) を分類する場合は `bin` と `simulation.source_names` を使います。実測が1回でも必要回数が2回なら `MISS` です。

| 項目 | 対象 | 書くこと |
|---|---|---|
| `id` | すべて | 計画の中での名前。結果はこの名前で出ます |
| `kind` | すべて | `cover-property`、`line`、`branch`、`toggle`、`expression`、`fsm` など |
| `name` | すべて | cover は完全階層名、コードの点はインスタンスの完全階層名、bin は covergroup の型名 |
| `bin` | bin・cross | インスタンス ID、点と bin の番号、ラベル、名前、必要回数 |
| `source` | すべて | `[ファイル番号, 行, 列]`。カバレッジの値を写します |
| `label` | cover | cover のラベル。generate の中なら `counts[2].cp` のように、`instance` から下の名前 |
| `ordinal`、`arm` | コードの点 | 同じ位置の中の番号と、方向。カバレッジの値を写します |

`arm` の書き方は種類で違います。

| 種類 | `arm` | `analyze` |
|---|---|---|
| `line` | 空文字列 | 対応表があれば探索・証明 |
| `branch` | `true`、`false`、`case` の項目の番号、`default` | 対応表があれば探索・証明 |
| `toggle` | `rise@3`、`fall@3`（最下位から数えたビット3） | レジスタなら、対応表で探索・証明 |
| `expression`、`fsm` | `true@0`、`state@0`、`arc@0-1` など | [型とパスを指定した対応表で一部を解析](example-u4/README.md) |

### proof、code_targets、code_target_runs

| 項目 | 書くこと |
|---|---|
| `code_targets` | 対応表のファイル。式・FSM は `kind` と `path` を指定 |
| `code_target_runs` | 回数を比べる2つ目以降の実行。`result` と `coverage` の組の一覧。同じ設計で対象の測定回数が異なる実行を用意します |
| `proof.routes` | `["certificate"]`。1ビットの信号だけの設計では `"induction"` も足せます |
| `proof.timeout_s` | 証明と検査の時間の制限（秒） |
| `proof.invariants` | 点の `id` ごとの不変条件の式。`induction` を選んだときに使います |
| `proof.import_invariants` | `true` なら、証明書から不変条件の候補を取り込みます。`induction` を選んだときに使います |

## コマンドと終了値

| コマンド、引数 | 働き |
|---|---|
| `scan 計画 --out DIR` | 照合と分類だけをします |
| `analyze 計画 --out DIR` | 探索、再生、証明もします |
| `--rerun-baseline` | 元のシミュレーションをやり直して照合します |
| `--kirimasim`、`--informal`、`--native`、`--proof-tools` | 環境変数の代わりに実行ファイルを指定します |
| `--regress-out DIR` | [kirimasim-regress](https://github.com/kurochan001/kirimasim-regress) が読む `formal.json` も書きます |

`audit` は [U5 の手順](example-u5/README.md)で除外1件を照合します。結果は標準出力に JSON で書き、一致なら0、再確認が必要なら4を返します。以下は `scan` と `analyze` の終了値です。

| 終了値 | 意味 | まず見るもの |
|---:|---|---|
| 0 | 選んだ点がすべて決まりました | `review-candidates.json` |
| 2 | 計画、入力、照合、仮定の誤り。または出力先が既にあります | 標準エラー。出力先があれば `report.json` |
| 3 | ツールの失敗か、結果の食い違い | `report.json` の `ERROR` と `DISAGREEMENT` の点 |
| 4 | 未決着、対応範囲外、試行0回の点が残っています | `report.json` の点の `reason` |
| 130 | 割り込みで止まりました | `manifest.json` のない出力先は未完成です |

複数の問題があるときは、130、3、2、4、0の順で優先します。
