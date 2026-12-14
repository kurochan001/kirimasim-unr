# 例題 L1　教材の2回路で到達例を探し、到達不能を証明する

U1c と U2b の例題です。[lsi-verification-handbook](https://github.com/kurochan001/lsi-verification-handbook/tree/7293e382044ef74973b57f02519b1575e7a05e9e/examples/local-coverage-unreachable) の教材「コードカバレッジの未達を、到達例と到達不能の証明で分類する」の2回路に名前付きの cover を足し、UNR の `analyze` をフォーク単独で実行します。教材は同じ項目を SBY（Yosys と Z3）で分類しています。このシリーズの検証器とは別の実装なので、教材の分類を独立した期待値に使えます。

L0（[小さな FSM](../example/README.md)）にない、初回リセットの仮定、多ビットの入力と状態、深さ15の到達、補助不変条件の要る証明、条件付きの除外、強すぎる仮定を確かめるための例題です。2026年12月14日に、フォーク 2e6dd928 と kirimasim 0.6.1（7576f3bf）で、到達可能な項目はすべて再生に成功し（U1c）、教材が到達不能とした項目はすべて、上流シェルの証明書を固定版の検査器で確かめて `UNREACHABLE` になりました（U2b）。

## 出どころとライセンス

| ファイル | 元のファイル（7293e382） | 変更 |
|---|---|---|
| [command_unit.sv](command_unit.sv) | `examples/local-code-coverage/rtl/command_unit.sv` | 最後の `endmodule` の前に、仮定1つと cover 10個を追加 |
| [guarded_unit.sv](guarded_unit.sv) | `examples/local-coverage-unreachable/rtl/guarded_unit.sv` | 同じく、仮定1つと cover 4個を追加 |
| [guarded_unit_functional.sv](guarded_unit_functional.sv) | 同上 | 上に加えて、機能モードの契約 `as_functional_mode` と、必須の動作の cover 4個（U2b）を追加 |
| [guarded_unit_overconstrained.sv](guarded_unit_overconstrained.sv) | 同上 | `guarded_unit.sv` の追加に加えて、教材の強すぎる仮定 `as_always_permitted` と、必須の動作の cover 4個を追加（U2b の負例） |

元の行は1行も変えていません。教材の項目の ID は元の行番号を含む（`cu-branch-l20-else` は20行目の `else`）ので、行番号を保つために追加は末尾に置きました。追加した行の先頭のコメントに、出どころと変更点を書いています。教材のライセンスは `Apache-2.0 WITH LLVM-exception` で、このリポジトリと同じです。教材のリポジトリは変更していません。

テストベンチ（`tb_*.sv`）と計画（`plan-*.json`）は、このリポジトリで書いたものです。

## 追加した行

教材のランナーは、RTL のコピーに次の文を足して SBY にかけます。

```systemverilog
 reg f_past=1'b0;
 always @(posedge clk)begin
  f_past<=1'b1;
  if(!f_past)as_initial_reset:assume(!rst_n);
  if(f_past)begin
   target:cover(rst_n && state==RESP && !resp_ready);
  end
 end
```

UNR の例題では、これを kirimasim と2つの検証器が読める名前付きの並行アサーションに書き直しました。初回リセットの書き方は、共通試験の回路（kirimasim-formal-tests の `rtl/buffer1.sv`）と同じです。

```systemverilog
 logic at_start = 1'b1;
 always_ff @(posedge clk) at_start <= 1'b0;
 as_initial_reset: assume property (@(posedge clk) !at_start || !rst_n);
 cu_branch_l25_else: cover property (@(posedge clk) !at_start && (rst_n && state==RESP && !resp_ready));
```

- cover の条件は、教材の [items.json](https://github.com/kurochan001/lsi-verification-handbook/blob/7293e382044ef74973b57f02519b1575e7a05e9e/examples/local-coverage-unreachable/items.json) の `expression` をそのまま括弧に入れたものです。ラベルは項目の ID の `-` を `_` にしたものです。
- 教材は cover を2つ目の立ち上がりから調べます（`if(f_past)`）。同じ意味にするため、条件の前に `!at_start &&` を付けました。教材の式はクロックの立ち上がり直前の値で書かれているので、cover のサンプル値と同じ意味になります。
- 診断用の3項目（`gu-stall-shallow`、`gu-guard-no-helper`、`gu-deny-overconstrained`）は cover を足していません。`gu-stall-shallow` は `gu-stall` を浅い深さで調べる[計画](plan-guarded-unit-shallow.json)で代わりにしました。`gu-deny-overconstrained` は、強すぎる仮定を足した回路と[計画](plan-guarded-unit-overconstrained.json)で U2b に確かめます。`gu-guard-no-helper`（補助不変条件なしの帰納法は決着しない）は、証明エンジンが不変条件を自分で探す経路 A には当てはまりません（下の「結果」）。
- 必須の動作の cover（`g_add`、`g_deny`、`g_wait`、`g_stall`）は、教材の items.json の `guarded-unit` の `goals` の式です。教材はこれらが仮定の下でも到達することを確かめて、強すぎる仮定を見つけます。UNR では計画の `formal.required` に並べます。

基礎試験は、kirimasim 用に書いた小さなテストベンチです。[tb_command_unit.sv](tb_command_unit.sv) は、コードカバレッジの例の基礎試験（`run.py` の `vectors()`、8ビット）と同じく、リセットの後に許可された加算を3回、すぐに応答を受け取る形で行います。[tb_guarded_unit.sv](tb_guarded_unit.sv) は、教材が実測していない回路なので、このリポジトリで書きました。機能モードで加算を2回行います。どちらも、計画の全項目を未達のまま残します。

## 実行のしかた

kirimasim 0.6.1 とフォークの `kirimasim-formal` を使います。リポジトリのルートで実行します。

```bash
export KIRIMASIM=/path/to/kirimasim
export FORK=/path/to/kirimasim-formal/target/release/kirimasim-formal
mkdir -p runs/example-l1
for pair in command_unit:tb_command_unit guarded_unit:tb_guarded_unit guarded_unit_functional:tb_guarded_unit; do
  dut=${pair%%:*}; tb=${pair##*:}
  "$KIRIMASIM" --state=4 --top=tb --coverage=runs/example-l1/$dut.json \
    --result=runs/example-l1/$dut-result.json docs/example-l1/$dut.sv docs/example-l1/$tb.sv
done
for plan in command-unit guarded-unit guarded-unit-functional guarded-unit-shallow; do
  python3 -m kirimasim_unr analyze docs/example-l1/plan-$plan.json --out runs/l1-$plan --rerun-baseline
done
```

4つの `analyze` は、どれも終了値4です。到達可能な項目は `REACHABLE`、それ以外は `INCONCLUSIVE` で、レビュー候補は0件です。

U2b の証明は、`PROOF_TOOLS` に証明書の検査器を置いたディレクトリを指定し（[README](../../README.ja.md#u2b-の証明を動かす)）、証明用の計画で実行します。強すぎる仮定の回路も先にシミュレーションします。

```bash
export PROOF_TOOLS=/path/to/tools
"$KIRIMASIM" --state=4 --top=tb --coverage=runs/example-l1/guarded_unit_overconstrained.json \
  --result=runs/example-l1/guarded_unit_overconstrained-result.json \
  docs/example-l1/guarded_unit_overconstrained.sv docs/example-l1/tb_guarded_unit.sv
for plan in command-unit-proof guarded-unit-proof guarded-unit-functional-proof guarded-unit-overconstrained; do
  python3 -m kirimasim_unr analyze docs/example-l1/plan-$plan.json --out runs/l1-$plan --rerun-baseline
done
```

証明用の計画は、元の計画に `formal.assumption_roles`（`as_initial_reset` は `reset`、`as_functional_mode` と `as_always_permitted` は `environment`）、`formal.parameter_overrides: {}`（テストベンチはパラメーターを上書きしない）、`proof` を足したものです。仮定を使う計画には、役割によらず `formal.required` に必須の動作を並べます。環境の仮定を使う2つの計画は教材の `goals` の4つ、リセットの仮定だけの2つの計画は教材が到達可能とした項目（`command_unit` の8つ、`guarded_unit` の `gu-deny` と `gu-stall`）です。最初の3つは終了値0、強すぎる仮定の計画は終了値2です。

## 結果

2026年12月14日、macOS（Apple Silicon）、フォーク 2e6dd928、kirimasim 0.6.1（7576f3bf）での結果です。教材の分類とステップ数は、教材の README の表（2026年11月20日の実行）から取りました。

| 項目 | 教材の分類 | 教材のステップ数 | UNR の判定 | 到達サンプル |
|---|---|---:|---|---:|
| `cu-branch-l20-else` | 到達可能 | 3 | `REACHABLE` | 1 |
| `cu-branch-l25-else`、`cu-fsm-arc-resp-resp` | 到達可能 | 5 | `REACHABLE` | 3 |
| `cu-branch-l38-if` | 到達可能 | 4 | `REACHABLE` | 2 |
| `cu-branch-l43-if`、`cu-line-l24`、`cu-fsm-state-deny`、`cu-fsm-arc-deny-resp` | 到達可能 | 4 | `REACHABLE` | 2 |
| `cu-line-l26-default`、`cu-fsm-arc-default-idle` | 到達不能 | — | U1: `INCONCLUSIVE`（`NO_WITNESS_WITHIN_BUDGET`）。U2b: `UNREACHABLE` | — |
| `gu-deny` | 到達可能 | 4 | `REACHABLE` | 2 |
| `gu-stall`（深さ24） | 到達可能 | 15 | `REACHABLE` | 13 |
| `gu-stall`（深さ8、教材の `gu-stall-shallow`） | 未分類 | — | `INCONCLUSIVE`（`NO_WITNESS_WITHIN_BUDGET`） | — |
| `gu-guard` | 到達不能 | — | U1: `INCONCLUSIVE`（`NO_WITNESS_WITHIN_BUDGET`）。U2b: `UNREACHABLE` | — |
| `gu-test`（機能モードの仮定あり） | 条件付きの除外 | — | U1: `INCONCLUSIVE`（`NO_WITNESS_WITHIN_BUDGET`）。U2b: `UNREACHABLE`（適用範囲 `environment`） | — |
| `gu-deny`（強すぎる仮定あり、教材の `gu-deny-overconstrained`） | 無効 | — | U2b: `INCONSISTENT`（`OVERCONSTRAINED`） | — |
| `gu-test`（仮定なし） | （教材は調べていない） | — | `REACHABLE` | 1 |

- 到達サンプルは、すべての項目で教材のステップ数より2小さい値でした。教材の数え方（SBY の到達例の長さ）との差だと考えられますが、SBY の出力では確かめていません。
- 機能モードの仮定を足した `guarded_unit_functional.sv` では、`gu-deny` がサンプル2、`gu-stall` がサンプル14で `REACHABLE` です。`test_mode` で応答に直行できないので、`gu-stall` は1サンプル遅くなります。
- 到達不能の3項目と条件付きの `gu-test` は、U1 では `INCONCLUSIVE` のままです。

U2b の証明（同じ環境に、固定版の検査器 AIGER 039ec1a、Certifaiger b540f0c、Kissat 8af8e56 を加えたもの）の結果です。

- `command_unit` の `default` の2項目は、上流シェルの IC3 の証明書を検査器で確かめて `UNREACHABLE`、レビュー候補2件、適用範囲は `reset`（初回リセットの仮定だけ）です。不変条件は「状態は4つの値のどれか」で、2ビットの状態がすべて列挙されるので、`default` の分岐に入れません。
- `gu-guard` は `UNREACHABLE`、候補1件です。教材は補助不変条件 `held<LIMIT` を人が与えて帰納法で証明しますが（補助なしでは決着しない `gu-guard-no-helper`）、IC3 は同じ内容の不変条件（`!at_start` のとき `held` は12未満）を自分で見つけました。経路 A では人が補助不変条件を書く必要がありません。
- 機能モードの計画では、`gu-guard` と `gu-test` が `UNREACHABLE` で、適用範囲は `environment`（契約 `as_functional_mode` の下で到達不能）です。必須の動作の4つは契約の下でも到達しました。契約を外した2回目の実行では `gu-test` が到達するので、`gu-test` は契約に頼る到達不能だと候補に記録されます（`without_environment`）。
- 強すぎる仮定の計画では、必須の `g_deny` が到達不能になるので、証明した `gu-deny` と `gu-guard` は `INCONSISTENT`（`OVERCONSTRAINED`）、候補0件、終了値2です。教材の `gu-deny-overconstrained`（無効）と一致します。
- 証明は1回路あたり1秒未満で終わりました。

## 実行で見つかった課題（L06 の記録）

| 課題 | 原因 | 対応 |
|---|---|---|
| 多ビットの入力が「到達例にない」と判定された | VCD の変数名にビット範囲（`a [7:0]`）が付き、UNR が範囲を名前の一部として読んでいた | UNR を修正。幅全体を表す範囲は名前から外して読む |
| 計画の入力の幅が1でないと拒否された | U1a・U1b の範囲の制限 | U1c から多ビットを受理（仕様 IN-01 の追記） |
| 再生で警告が出て `ERROR`（`REPLAY_WARNINGS`） | 再生用のテストベンチが DUT の出力ポートをつないでいない（`-Wunconnected-output-port`） | その警告だけを `-Wno-unconnected-output-port` で止める（仕様 BMC-02 の追記）。入力の書き漏らしの警告は残る |
| リセットのある回路で、時点0の値が X | 到達例は初期値を0か1と置くが、kirimasim の4値の再生では、リセットまで X。到達例はリセットで上書きされる値に依存しない | 時点1以降の照合と到達時点の確認が通れば `REACHABLE` にし、X だった信号を `check.json` の `initial_unknown` に記録する（仕様 BMC-02 の追記） |
| 独自版が2回路とも終了値2 | `unsupported module member: WIDTH`。パラメーターと多ビットは独自版の範囲外 | U1c はフォーク単独。多ビットは共通試験の P2 で予定済みなので、要求には加えない |

フォーク側では、未対応の構文も内部予算の打ち切りもありませんでした。svlang は `typedef enum`、パラメーター、`WIDTH'(...)` のキャスト、Verilator 向けのコメントを含む2回路を受理しました。フォークの実行時間は、深さ10の `command_unit` が0.20秒、深さ24の `guarded_unit` が0.14秒で、プロパティあたり3秒の予算に届いていません。未達の項目もこの時間内に返っているので、予算ではなく探索の結果と考えられますが、フォークは両者を区別して報告しません（要求 F2）。

## この例題で確かめていないこと

- 教材の Verilator のポイントと、kirimasim のコードカバレッジの対応。kirimasim のコードカバレッジは本体の P12 で、UNR では U3 以降です。この例題は名前付きの cover だけを使います。
- 人が書く補助不変条件と、SV の展開を共有しない独自版の帰納的検査（経路 B）。独自版は2回路を受け付けません。
- 16ビットの構成。
