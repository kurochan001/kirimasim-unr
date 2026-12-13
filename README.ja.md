# kirimasim-unr

[English](README.md)

[開発の状況](#開発の状況) · [何を判断するか](#何を判断するか) · [資料](#資料) · [kirimasim シリーズ](#kirimasim-シリーズ) · [要求・動作仕様](docs/spec.ja.md) · [受け入れ試験](docs/acceptance.ja.md) · [FSM の再現手順](docs/example/README.md)

[![仕様は 0.2 の案](https://img.shields.io/badge/spec-0.2%20draft-875400)](docs/spec.ja.md)
[![次の段階は U0 の scan](https://img.shields.io/badge/next-U0%20scan-40556B)](docs/development-priorities.ja.md#開発の順序と依存関係)
[![Python 3.12 以降（予定）](https://img.shields.io/badge/Python-3.12%2B%20planned-326487?logo=python&logoColor=white)](docs/spec.ja.md#2-開発段階)
[![ライセンス：Apache-2.0 WITH LLVM-exception](https://img.shields.io/badge/license-Apache--2.0%20WITH%20LLVM--exception-blue)](LICENSE)

kirimasim-unr は、シミュレーションで未達だったカバレッジ点を、到達例を作れるもの、到達不能を証明できたもの、まだ判断できないものに分けるための、提案中のツールです。RTL の不具合、テスト不足、過剰な仮定を見分けることを目的とします。

未達の点ごとに、到達する入力列、到達不能の証明、または判断できない理由を示します。証明とレビューを分け、根拠が足りない点をカバレッジの分母から落としません。到達不能と判定した点もレビュー候補として出すだけで、除外を自動では適用しません。[シミュレータ本体の kirimasim](https://github.com/kurochan001/kirimasim) · [要求・動作仕様](docs/spec.ja.md)

## 開発の状況

仕様案 0.2 と、既存ツールで試せる小さな例を収録しています。`kirimasim-unr` コマンドは未実装です。現在の資料だけでカバレッジの除外設定を変更することはありません。2026年12月13日に計画をレビューし、段階の分割、例題、他リポジトリへの要求を加えました。[計画レビューの記録](docs/notes/plan-review-2026-12-13.ja.md)

| 段階 | 内容 | 状態 |
| --- | --- | --- |
| U0 | 既存のシミュレーション結果を読み、計画に登録した名前付き `cover property` を照合・分類する `scan` | 次に着手 |
| U1a〜U1d | 有界モデル検査で到達例を探し、元の DUT で再生する。独自版との比較、2つ目の例題、回帰への接続 | 未着手 |
| U2a〜U2c | 到達不能の証明を独立に検査し、レビュー候補を出す | 未着手 |
| U3〜U5 | 文・分岐・トグル・FSM などのコードカバレッジ、機能カバレッジ、承認済み除外の受け渡し | 未着手 |

段階ごとの開始条件と順序は[開発の優先順位](docs/development-priorities.ja.md)にあります。

## 何を判断するか

例題では状態機械が `00 → 01 → 10 → 00` の順に進みます。入力を止めると `10` と `11` はどちらも未達です。入力を動かすと `10` に到達します。`11` が到達不能だと結論するには、どの入力列でも到達しないことを示す別の根拠が必要です。

| 未達点 | 既存ツールで確認したこと | UNR が案内する次の作業 |
| --- | --- | --- |
| `cp_10` | 深さ2では未達です。深さ3では両方式がサンプル2で到達し、シミュレーションでも `+drive` で1回成功しました。 | 到達例を元の DUT で再生し、テストに追加します。 |
| `cp_11` | 深さ20でも両方式は未達です。上流の InFormal シェルでは IC3 が `unreachable` を返しました。 | U1 では未決着とします。U2 で初期値と不変条件を検査し、仕様上も到達しない設計かレビューします。 |

最初は kirimasim が既に出力する名前付き `cover property` を使います。文、分岐、トグル、FSM などのコードカバレッジは、測定点の意味とシミュレータの出力契約を確認してから追加します。到達不能な箇所はレビュー候補として出力し、元のカバレッジを保持します。

同じ分類を SBY と Verilator で行う教材が [lsi-verification-handbook の `local-coverage-unreachable`](https://github.com/kurochan001/lsi-verification-handbook/tree/7293e382044ef74973b57f02519b1575e7a05e9e/examples/local-coverage-unreachable) にあります。UNR は分類の語彙をこの教材に合わせ、教材の回路を2つ目の例題に使います。承認済みの除外を適用するのは [kirimasim-regress](https://github.com/kurochan001/kirimasim-regress) です。

## 資料

設計の資料は現在、日本語だけです。

| 読む資料 | 内容 |
| --- | --- |
| [UNR を先に開発する理由と実装順](docs/development-priorities.ja.md) | 段階ごとの順序と開始条件、例題のはしご、他リポジトリへの要求、判断の時点、先に決めること |
| [開発引き継ぎ](HANDOFF.md) | Claude Code の開始点、初回の実装範囲、完了条件 |
| [要求・動作仕様](docs/spec.ja.md) | 入力、照合、到達判定、証明、レビュー、段階別の計画 |
| [受け入れ試験](docs/acceptance.ja.md) | 正常系、誤除外を防ぐ試験、両エンジンの不一致 |
| [FSM の再現手順](docs/example/README.md) | シミュレーション、2つの有界検査、上流 IC3 の参考実験 |
| [検証計画の例](docs/example/plan.json) | 実装予定の入力契約を具体化した JSON |
| [計画レビューの記録](docs/notes/plan-review-2026-12-13.ja.md) | 固定版のソースと実測で確かめた範囲、見つけた問題、仕様 0.2 への反映、未決定の点 |

## kirimasim シリーズ

このリポジトリは kirimasim シリーズの一つとして開発しています。リポジトリどうしの関係は [kirimasim の README](https://github.com/kurochan001/kirimasim/blob/main/README.ja.md#関連リポジトリ)にあります。[kirima-meta](https://github.com/kurochan001/kirima-meta) のシリーズの表には、U0 の完了後に登録します。

| リポジトリ | UNR との関係 |
| --- | --- |
| [kirimasim](https://github.com/kurochan001/kirimasim) | SystemVerilog シミュレータ本体です。UNR は結果ファイル（`--result`）とカバレッジファイル（`--coverage`）を読み、到達例を 4 値のシミュレーションで再生します |
| [kirimasim-formal](https://github.com/kurochan001/kirimasim-formal) | InFormal のフォークです。追加の CLI が有界モデル検査を実行し、到達例を VCD で出力します。U1a から使います |
| [kirimasim-formal-native](https://github.com/kurochan001/kirimasim-formal-native) | slang と Z3 による独自の検証器です。U1b で kirimasim-formal と比較します |
| [kirimasim-formal-tests](https://github.com/kurochan001/kirimasim-formal-tests) | 2つの検証器に共通の仕様と試験です。UNR は検算・再生の手順と結果の契約をここに合わせます |
| [kirimasim-regress](https://github.com/kurochan001/kirimasim-regress) | 回帰テストのツールです。承認済みの除外はこちらで適用し、UNR は元のカバレッジを書き換えません |
| [lsi-verification-handbook](https://github.com/kurochan001/lsi-verification-handbook) | LSI 検証の手引きです。例 `local-coverage-unreachable` の分類の語彙に合わせ、その回路を2つ目の例題に使います |

## ライセンス

Apache License 2.0 with LLVM Exceptions（`Apache-2.0 WITH LLVM-exception`）です。kirimasim と同じライセンスです。
[正式な LICENSE](LICENSE)、[日本語参照訳](LICENSE.ja.md)を参照してください。別の表示がないファイルはこのライセンスです。
