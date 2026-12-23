# U2b の試験用の入力：2値の証明が4値の動作を取りこぼす DUT

受け入れ試験 P14 と仕様 PR-02 の `FOUR_STATE_GAP`、`UNINITIALIZED_STATE` を、実際の上流シェルと kirimasim で確かめるための DUT です。UNR の試験のために手で書きました。どれも `c_flag` は、2ビットの値の4通りを全部並べた `case` の `default` でだけ立つ `flag` を見ます。2値のモデルでは値は必ず4通りのどれかなので `default` に入らず、4値のシミュレーションでは X が `default` に入ります。

| ファイル | X の出どころ | 上流シェル（フォーク 2e6dd928） | kirimasim 0.6.1（7576f3bf） | UNR の記録 |
|---|---|---|---|---|
| `xgap_literal.sv` | `s <= 2'bxx`（明示的な X） | `c_flag` は IC3 で到達不能、証明書あり。モデルでは X が自由な入力 `informal_x_0` | `idle` は未達、`+drive` は5回中3回成功 | `FOUR_STATE_GAP`（`free_inputs`） |
| `xgap_undriven.sv` | 代入のない `s` | 同じ。`s` が自由な入力 `xgap.s_undriven` | 同じ | `FOUR_STATE_GAP`（`free_inputs`） |
| `xgap_uninit.sv` | 初期値もリセットもなく、自分を保持するだけの `s` | 同じ。`s` は `init` のない状態 | 同じ | `UNINITIALIZED_STATE`（`uninitialized_states`） |
| `tb_xgap.sv` | — | — | `+drive` のときだけ最初のクロックで `en=1` | — |
| `tb_xgap_time0.sv` | — | — | 時刻0に `en` を決める。`+drive` なら1のまま変わらない | — |
| `xgap_reset.sv` | リセットの仮定（`as_reset`）があり、`t` と `flag` はリセットするが、`s` はリセットせず、`ld` で後から 0 を入れる | `c_flag` は IC3 で到達不能、証明書あり（フォーク 2e6dd928）。`s` は `init` のない状態 | main 93613a0b の後のビルド（b88a32a6）で、`idle` は未達、`+drive` はリセット直後の `en=1` で X が `t` に入って到達 | `UNINITIALIZED_STATE`（`states_after_reset` で `s` がリセット後のクロックに X） |
| `tb_xgap_reset.sv` | — | — | 最初のクロックでリセットし、`+drive` のときだけ次のクロックで `en=1`。どちらも後で `ld=1` を1クロック | — |

`tb_xgap_time0.sv` は `test_model_gap` のテストベンチです。DUT は試験が `xgap_literal.sv` をもとに作り、組み合わせループ、感度リストの漏れ、変わらない信号を待つ `always @(*)`、2つのプロセスの実行順、アサーションの動作文、0での除算を1つずつ入れます。どれもシェルは `c_flag` を到達不能と証明し、`+drive` では到達します。2026年12月23日に加えた、展開した DUT を調べる規則（仕様 PR-02）がなければ候補になっていました。

`xgap_reset.sv` は `test_register_the_reset_leaves_x` が確かめます。リセットの仮定があるので初期値のない状態だけでは候補を止めず、不変条件の照合（P15）も `CONSISTENT`、自由な入力もありません。2026年12月14日に加えた、基準再実行でリセットが効いた後に X の状態を見る規則がなければ、除外の候補になっていました。最後のクロックだけを見る規則でも、試験の終わりには `ld` で `s` が 0 になるので見逃します（独立レビューの指摘で、この形にしました）。

`tests/test_example_proof.py` の `test_four_state_gap` が、`idle` の結果を入力にして、3つとも `UNREACHABLE`（`CERTIFICATE_CHECKED`）で候補0になることを確かめます。2026年12月14日に、上の版と固定版の検査器で合格しました。仕様のこの規則がなければ、3つとも除外の候補になっていました。証明の不変条件は3つとも `!flag` で、不変条件を `idle` の基準再実行の波形に照らす検査（P15）では破れません。`idle` は X の経路を通らないからです。この差は、モデルの自由な入力、初期値のない状態、`+drive` の結果を入力にしたときの既達の検査で見つけます。
