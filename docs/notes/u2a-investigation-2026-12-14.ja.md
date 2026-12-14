# U2a　証明経路の調査記録

2026年12月14日 · [開発の優先順位](../development-priorities.ja.md#証明経路の進め方) の U2a · [仕様 PR-01](../spec.ja.md#pr-01証明の採用条件)

U2a は、実装を変えずに、到達不能の証明を UNR が受け取る経路を調べる段階です。開発の優先順位に挙げた5つの問いに、L0（[小さな FSM](../example/README.md)）と L1（[教材の2回路](../example-l1/README.md)）で答えます。最後に U2b の設計を提案します。UNR のコード、検証器、シミュレータには手を入れていません。

## 結論

| 問い | 答え |
|---|---|
| 1. 上流のシェルは証明書を出すか | 出す。L0 の `cp_11`、L1 の `default` の2項目と `gu_guard`、機能モードの `gu_test` の5件すべてに、IC3（`informal-ic3`）の不変条件の証明書が出た。到達した cover には到達例（AIGER のトレース）が出た |
| 2. 固定版の検査器で検査が通るか | 通る。Certifaiger、AIGER ツール、Kissat を上流の固定版でビルドし、5件の証明書と14件の到達例がすべて確認された。無効は0件 |
| 3. 不変条件を RTL の名前に戻せるか | 戻せる。証明書の記号表、ビットレベルのモデル、Btor2 の状態名をたどる。ただしビットレベルのモデルには記号表がなく、InFormal のビット展開の順序を信頼する必要がある |
| 4. 独自版に帰納的検査を足す最小の変更 | 既存の `transition()` と `eval()` を使う関数を1つ足せばよい。ただし独自版は1ビットの回路だけなので、L1 には使えない（多ビットは共通試験の P2） |
| 5. 計画の書き方 | `formal.parameters`、`formal.assumption_roles`、`formal.required` と、新しい `proof` の節を提案する（下の「計画の形式の提案」） |

**U2b への提案**　経路 A（証明書）を先に実装します。L0 と L1 の到達不能の項目は、いまの上流シェルと固定版の検査器だけで検査できるからです。経路 A だけの結果も、確かめた範囲を表示してレビュー候補に含めることを推奨します。経路 B（独自版の帰納的検査）は、独自版の N2 と多ビット対応を待って加えます。

## 環境と版

| 構成 | 版 | 入手と構築 |
|---|---|---|
| macOS | Apple Silicon、Apple clang | — |
| 上流シェル `informal` | フォーク 2e6dd928 のリリースビルド（`informal 0.1.0`、CaDiCaL c6073042） | U1a で作ったもの |
| AIGER ツール | 039ec1a（2026-01-08） | `./configure.sh && make aigsim aigsplit aigtocnf aigtoaig aigfuzz` |
| Certifaiger | b540f0c（10.4.1） | 下の注を参照 |
| Kissat | 8af8e56（`rel-4.0.4`） | `./configure && make` |
| 検査の手順 | フォーク 2e6dd928 の `scripts/certificate_check.py` | `INFORMAL_TOOLS_DIR` に上の3つを置いて実行 |

版はフォークの [third-party.md](https://github.com/kurochan001/kirimasim-formal/blob/2e6dd928f2a91f3792948bd2de36adc9cdc6eb3f/docs/third-party.md) の固定版です。3つとも MIT 系のライセンス（AIGER は既定が MIT、Certifaiger と Kissat は MIT License）であることを、取得したソースの LICENSE で確かめました。調査のためのビルドは作業用のディレクトリだけで行い、どのリポジトリにも加えていません。UNR の手順に組み込むかは、U2b の提案と一緒に決めます。

Certifaiger は、上流の手順の1行（`g++ -std=c++23 ... -x c++ src/certifaiger.cpp -x c ../aiger/aiger.c`）では macOS で通りませんでした。2つの問題があり、次のように回避しました。

- Apple clang は `-std=c++23` を C のファイルにも当てて止まる。`aiger.c` を `cc` で先にオブジェクトにした。
- `-I ../aiger` にすると、AIGER の `version` という名前のファイルが C++ 標準の `<version>` を隠す。`aiger.h` だけを別のディレクトリに置いて、そこを `-I` にした。

## 1. 証明書が出るか

上流シェルを `--certificate` 付きで動かしました。L0 は既存の [probe.tcl](../example/probe.tcl)、L1 は同じ形の Tcl（`analyze -sv12`、`elaborate -top ... -disable_auto_bbox`、`clock clk`、`reset -none`、`set_engines informal-bmc informal-kind informal-ic3`、`prove -all -time_limit 5s -total_time_limit 60s`）です。初回リセットは DUT の中の `as_initial_reset` で与え、シェルのリセットは使っていません。

| DUT | 項目 | シェルの答え | エンジン | 証明書 |
|---|---|---|---|---|
| L0 `fsm.sv` | `cp_11` | `unreachable` | informal-ic3 | 不変条件（Certifaiger 用） |
| L1 `command_unit.sv` | `cu_line_l26_default`、`cu_fsm_arc_default_idle` | `unreachable` | informal-ic3 | 不変条件 |
| L1 `guarded_unit.sv` | `gu_guard` | `unreachable` | informal-ic3 | 不変条件 |
| L1 `guarded_unit_functional.sv` | `gu_guard`、`gu_test` | `unreachable` | informal-ic3 | 不変条件 |
| 上の4つ | 到達した cover（L0 の1件、L1 の13件） | `covered` | informal-bmc か informal-ic3 | 到達例（aigsim 用） |

- 到達した深さは、U1 のフォークの CLI の到達サンプルと一致しました（`gu_stall` は13、機能モードでは14）。
- 1つの性質あたり 0.01 秒程度で決着しました。内部予算に近づいた例はありません。
- 教材が補助不変条件 `held<LIMIT` を人が与えて証明した `gu_guard` も、補助なしで IC3 が証明しました（3節）。
- 証明書が出ない場合（2以上の k-induction で単純経路の条件を使ったもの、外部エンジン、式で与えた初期値、ワードレベルの BMC）は、上流の [certificates.md](https://github.com/kurochan001/kirimasim-formal/blob/2e6dd928f2a91f3792948bd2de36adc9cdc6eb3f/docs/certificates.md) に一覧があります。今回の例題では1件も当たりませんでした。

## 2. 固定版の検査器での検査

`certificate_check.py` は、到達不能の証明書を Certifaiger で条件ごとの回路にし、`aigsplit`、`aigtocnf` で CNF にして、Kissat がすべて充足不能（終了値20）と答えることを確かめます。到達例は `aigsim` でモデルの上を動かし、目標に届くことを確かめます。

| DUT | 確かめた答え | 確認 | 検査できない | 無効 |
|---|---:|---:|---:|---:|
| L0 | 2（不変条件1、到達例1） | 2 | 0 | 0 |
| L1 `command_unit` | 10（不変条件2、到達例8） | 10 | 0 | 0 |
| L1 `guarded_unit` | 4（不変条件1、到達例3） | 4 | 0 | 0 |
| L1 `guarded_unit_functional` | 4（不変条件2、到達例2） | 4 | 0 | 0 |

確かめられる範囲は仕様 PR-01 の経路 A のとおりです。検査の対象は InFormal が SV から作ったビットレベルのモデル（`*.model.aig`）なので、svlang の展開、Btor2 への変換、ビット展開は信頼したままです。各証明書の要約（`*.cert.json`）にも `checked at bit level: the bit-blaster is trusted` と書かれています。

## 3. 不変条件を RTL の名前に戻す

証明書（`*.cert.aig`）の記号表は、証明書の入力とラッチをモデルのリテラルに対応づけます（`l0 = 6` など）。モデル（`*.model.aig`）には記号表がありません。モデルのラッチは Btor2 の `state` の順、各状態の中は下位ビットから、という InFormal のビット展開の順序で並んでいると仮定すると、Btor2 の状態名（`guarded_unit.held` など）に戻せます。入力も同じく Btor2 の `input` の順です。この対応で、5件の不変条件を次のように読めました。

| 項目 | 証明書の悪い状態（不変条件の否定）を RTL の名前で書いたもの | 読み方 |
|---|---|---|
| L0 `cp_11` | `hi & lo` | 性質そのもの `!(hi && lo)` が帰納的。開発の優先順位の見立てどおり |
| `cu_line_l26_default`、`cu_fsm_arc_default_idle` | `state` が4つの値のどれでもなく、`rst_n & !at_start` | 2ビットの4値をすべて列挙しているので、悪い状態そのものが充足不能 |
| `gu_guard` | `held[3] & held[2] & !at_start`（または、それに `state==RESP & rst_n` を足したもの） | `!at_start` のとき `held < 12`。教材が人手で与えた補助 `held<LIMIT` を IC3 が自分で見つけた |
| `gu_test`（機能モード） | `state==IDLE & rst_n & req_valid & test_mode & !at_start` | 制約 `!test_mode` の下では成り立たない。証明が仮定 `as_functional_mode` に依存することが、証明書の制約として見える |

どの証明書にも、仮定が制約として入っていました。`as_initial_reset` は `!(at_start & rst_n)`、`as_functional_mode` は `!test_mode` です。UNR は、証明書の制約の数と計画の `formal.assumptions` を照らせます。

この対応は、ビット展開の順序を信頼して初めて成り立ちます。モデルに記号表があれば、その信頼は要りません。フォークへの要求 F7 として加えます（下の「他リポジトリへの要求」）。

## 4. 独自版の帰納的検査

独自版（71b5a55、`src/main.cpp`）の有界探索は、`run()` の中で、初期値の制約、時点ごとの `transition()`、仮定の `holds()` を1つの Z3 のソルバーに積んでいきます。仕様 PR-01 の3つの式は、同じ部品で書けます。

| 検査 | 独自版の部品での書き方 |
|---|---|
| 初期状態の包含 `I ∧ ¬P` | `run()` と同じ初期値の制約と時点0の仮定に、`!P(0)` を足して充足不能か |
| 閉包 `P ∧ A ∧ T ∧ ¬P'` | 初期値の制約を入れない新しいソルバーで、時点 t の状態を自由にし、`P(t)`、t と t+1 の仮定、`transition(t)` に `!P(t+1)` を足して充足不能か |
| 排他性 `P ∧ A ∧ G` | 同じく自由な状態で `P(t)`、仮定、目標 `G(t)` が充足不能か |

`P` は目標の否定と、DUT に `assert property` で書いた補助不変条件の論理積にします。補助は仮定にせず、同じ3式で一緒に証明します。`|=>` を使う性質は時点 t-1 の値を読むので、閉包の検査は2時点の窓（t-1、t、t+1）にする必要があります。報告は `kirimasim-formal/1` を広げ、性質ごとに `PROVED`（帰納法で成立）か、不成立の理由を返す形が考えられます。

ただし、独自版は1ビットの信号だけを扱い、L1 の2回路は `unsupported module member: WIDTH` で受け付けません（[例題 L1 の記録](../example-l1/README.md#実行で見つかった課題l06-の記録)）。経路 B で検査できるのは、当面 L0 の `cp_11` だけです。L1 には多ビット対応（共通試験の P2）が先に要ります。要求 N2 の内容はこの節のとおりで、独自版のリポジトリで提案します。

## 5. 計画の形式の提案

仕様 PR-01 と PR-02 が求める、パラメーターの一致、仮定の役割、必須の動作の一覧を、計画に次のように書くことを提案します。U2b の実装で確定し、仕様に書きます。

```json
"formal": {
  "assumptions": ["as_initial_reset", "as_functional_mode"],
  "assumption_roles": {"as_initial_reset": "reset", "as_functional_mode": "environment"},
  "parameters": {"WIDTH": 4},
  "required": ["g_add", "g_deny", "g_wait", "g_stall"]
},
"proof": {
  "route": "certificate",
  "engines": ["informal-ic3", "informal-kind"],
  "time_limit_s": 5,
  "total_time_limit_s": 60,
  "helpers": []
}
```

| 欄 | 意味と検査 |
|---|---|
| `formal.assumption_roles` | 仮定ごとの役割。`reset`（初期化）か `environment`（契約などの環境）。`formal.assumptions` のすべてに1つずつ。教材の分類との対応（仕様 PR-02 の表）で、`reset` だけの証明は到達不能、`environment` を含む証明は条件付き（適用範囲つき）になる |
| `formal.parameters` | DUT のパラメーターの値。本体の `kirimasim inspect`（要求 K2）が入るまでは照合できないので、シミュレーションのソースで DUT のインスタンスがパラメーターを上書きしていたら候補を出さない（PR-02）。上書きがなければ、宣言の既定値と一致することを文字列で確かめる |
| `formal.required` | 必須の動作。DUT の中の cover のラベル。`environment` の仮定を使う証明では、同じ DUT と仮定で、これらと既達の対象のすべてが U1 の手順で `REACHABLE`（到達例を再生できた）でなければならない。1つでも届かなければ `INCONSISTENT`、理由 `OVERCONSTRAINED` |
| `proof.route` | `certificate`（経路 A）か `induction`（経路 B）。両方を選べる |
| `proof.helpers` | 経路 B の補助不変条件。DUT の中の `assert property` のラベル。仮定にはしない |

必須の動作の一覧は、教材の `goals` と同じものです。教材の強すぎる仮定の負例（`as_always_permitted: assume property (enable && authorized)`）を上流シェルで試すと、`gu_deny` と一緒に必須の `g_deny` も `unreachable` になり、他の3つは到達しました。`formal.required` の検査で、この負例を `OVERCONSTRAINED` にできます（受け入れ試験 L05）。

## U2b の設計の提案

1. **経路 A の実行**　UNR が計画から上流シェルの Tcl を作り、`informal shell --certificate` で動かします。Tcl は U1 の DUT と同じファイルを読み、仮定は DUT の中にあるものだけです。実行の証拠（Tcl、ログ、報告、証明書、モデル）は U1 と同じく `evidence/` に置きます。
2. **検査器の呼び出し**　UNR が Certifaiger、`aigsplit`、`aigtocnf`、Kissat を自分で呼びます。フォークの `certificate_check.py` は InFormal の一部なので、検査の手順に使いません。検査器の版とハッシュは `manifest.json` に記録します。
3. **証明書と計画の照合**　Btor2 の `bad` の名前が `<formal.top>.<label>` であること、証明書の制約の数が計画の仮定の数と合うこと、要約の `verdict` が `safe`、`evidence` が `invariant` か `k-induction` であることを確かめます。どれかが違えば `ERROR` です。
4. **不変条件の表示**　3節の対応で、不変条件を RTL の名前に戻してレビューの記録に添えます。ビット展開の順序を信頼した表示であることも書きます。
5. **必須の動作の検査**　`environment` の仮定がある証明では、`formal.required` と既達の対象を U1 の `analyze` と同じ手順で探して再生します。
6. **候補の範囲**　経路 A だけで確かめた点も、確かめた範囲（「証明書を外部の検査器で確認。SV の展開とビット展開は InFormal を信頼」）を候補ごとに表示して、レビュー候補に含めます。UNR は自動除外しないので、候補は人のレビューを経ます。経路 B が通った点は、範囲の表示を「SV の展開を共有しない検査」にします。

経路 A だけの結果を候補に含めるかは、仕様 PR-01 で「U2a の提案で保守者が決める」とした点です。L1 の到達不能の項目は、独自版の多ビット対応まで経路 B で検査できません。経路 A を候補から外すと、U2b では L0 の `cp_11` しか候補を出せません。この提案の推奨は「含める。ただし範囲を表示する」です。

### U2b の実装で提案から変えた点（2026年12月14日）

同日に U2b を推奨案で実装しました。仕様は [PR-01 の「U2b の実装（経路 A）」](../spec.ja.md#u2b-の実装経路-a)、実装の判断は [HANDOFF の U2b の実装記録](../../HANDOFF.md#u2b-の実装記録2026年12月14日)にあります。上の提案から次の点を変えました。

| 提案 | 実装 | 理由 |
|---|---|---|
| `formal.parameters`（値） | `formal.parameter_overrides: {}`（上書きなしの申告） | 本体の K2 が入るまで、シミュレーションの実際の値を照合できない。宣言の既定値を文字列で読むのも保守的にできないので、「テストベンチは上書きしない」ことだけを人が申告し、DUT に `parameter` の語があって申告がなければ候補にしない |
| `proof.route`、`engines`、`time_limit_s`、`total_time_limit_s` | `proof.routes: ["certificate"]`、`proof.timeout_s`。エンジンは `informal-bmc informal-ic3` に固定 | 2以上の k-induction は証明書を出さない。U2a の到達不能はすべて IC3 だった。計画で選べるのは経路と時間だけにした |
| `proof.helpers` | なし | 補助不変条件は経路 B のもの。経路 A では IC3 が自分で見つけ、L1 でも要らなかった |
| 4. 不変条件の表示 | 候補に入れない | モデルに記号表がなく、ビット展開の順序を信頼するため。要求 F7 の後に加える |
| 5. 必須の動作は U1 の手順で探して再生 | 同じ上流シェルの証明の実行で、必須の cover が到達（トレースを `aigsim` で確認）すれば足りる | 必須の cover は DUT の中にあるので、証明の実行が全 cover をかけるときに一緒に答えが出る。仮定が1つでもあれば検査し、`environment` の仮定に限らない |
| 必須の動作と既達の対象 | 既達の対象を上流シェルが到達不能と答えたら `DISAGREEMENT`（`PROOF_AGAINST_SIMULATION`） | シミュレーションの既達は再生よりも強い到達の証拠なので、仮定の強さの問題ではなく食い違いとして扱う |

## 他リポジトリへの要求（追加）

| ID | 先 | 要求 | 理由 |
|---|---|---|---|
| F7 | kirimasim-formal | 証明書と一緒に書くビットレベルのモデル（`*.model.aig`）に、Btor2 の名前とビットを表す記号表を付ける | 不変条件を RTL の名前に戻すときに、ビット展開の順序を信頼しなくて済む |

既存の F4（非有界のモードと証明書の受け渡し）は、上流シェルの `--certificate` で用が足ります。共通の CLI に証明のモードを足すかは、U2b で Tcl を作る手間と比べて決めます。N2（帰納的検査）の内容は4節のとおりです。

## この調査で確かめていないこと

- Linux での構築と実行。
- k-induction の証明書。今回の5件はすべて IC3 の不変条件でした。
- 証明書が出ない場合（上の1節の一覧）の UNR の扱い。U2b では `INCONCLUSIVE` にする予定です。
- 経路 B の実装。独自版のリポジトリは変更していません。
