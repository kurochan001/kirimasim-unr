# U1a の試験用の入力

[偽のフォーク](../../fakes/fake_fork.py)の `fsm_witness_vcd()` が、[例題 L0](../../../docs/example/fsm.sv) の `cp_10` の到達例を試験時に作ります。`en=1` を続けたときの立ち上がり直前の状態を `00, 01, 10` とし、サンプル2で初めて到達フラグを立てます。テスト専用のデータで、実行時に採取した波形は使いません。

`test_u1_units.py` は生成した VCD を読み、`test_u1_acceptance.py` はその再生と誤った証拠の検出を確かめます。リポジトリ内に `fsm.cp_10.vcd` を用意する必要はありません。

| ファイル | 内容 | 使う試験 |
|---|---|---|
| `contra.sv` | 例題に `as_on: assume property (... en)` と `as_late: assume property (... !hi)` を足し、cover を `cp_10` と `cp_01` にした DUT。2つの仮定の下では、サンプル1の後に合法な経路がなくなります | `test_example_formal.py` の B08 |
| `failing.sv` | 例題に `ap_never_10: assert property (... !(hi && !lo))` を足した DUT。`cp_10` に届く経路で assert が破れます | B10 |
| `free.sv` | 例題から2つの宣言初期値を外した DUT | B12 |
| `xval.sv` | `hi <= !hi && lo` を `hi <= 1'bx` にした DUT | B11 |

4つの `.sv` は UNR の試験のために手で書いたものです。実際の検証器での結果（2026年12月14日）は次のとおりです。UNR の判定はフォーク単独のときのものです。両方式でも同じ判定になります（`failing.sv` の `cp_11` だけ、独自版が探索を終えるので `NOT_REACHED_WITHIN_DEPTH`）。

| DUT | フォーク（深さ3） | 独自版（深さ3） | UNR の判定 |
|---|---|---|---|
| `contra.sv`（仮定2つ） | `INCONSISTENT`、`assumption_depth_raw=1`、終了値2。`cp_01` はサンプル1で `COVERED` | `INCONSISTENT`、`first_illegal=2`、終了値2。`cp_01` はサンプル1で `COVERED` | 2点とも `INCONSISTENT`（`LEGAL_PATHS_END`）、終了2。`cp_01` の到達例は再生して残す |
| `failing.sv` | `FAILED`、終了値1。`ap_never_10` はサンプル2で `FAILED`、`cp_10` はサンプル2で `COVERED` | `FAILED`、終了値1。同じサンプル。`cp_11` は `NOT_REACHED` | `cp_10` は `REACHABLE`、assert の違反は所見、`cp_11` は `INCONCLUSIVE`、終了4 |
| `free.sv` | `COVERED`、終了値0。2つの cover ともサンプル0で `COVERED` | 同じ | 2点とも `INCONCLUSIVE`（`WITNESS_NEEDS_INITIAL_STATE`）、終了4 |
| `xval.sv` | `cp_10` はサンプル2で `COVERED`、終了値0。X は2値に置き換わっている | `X/Z or non-scalar literal` で終了値2。出力先を作らない | `UNSUPPORTED`（`FOUR_STATE_DIFFERENCE`）、終了4 |
