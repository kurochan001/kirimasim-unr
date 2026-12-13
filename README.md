# kirimasim-unr

シミュレーションで未達だったカバレッジ点を、到達例を作れるもの、到達不能を証明できたもの、まだ判断できないものに分けるためのツールです。RTL の不具合、テスト不足、過剰な仮定を見分けることを目的とします。

**開発状況**　仕様案 0.2 と、既存ツールで試せる小さな例を収録しています。`kirimasim-unr` コマンドは未実装です。現在の資料だけでカバレッジの除外設定を変更することはありません。2026年12月13日に計画をレビューし、段階の分割、例題、他リポジトリへの要求を加えました。

| 読む資料 | 内容 |
|---|---|
| [UNR を先に開発する理由と実装順](docs/development-priorities.ja.md) | 段階ごとの順序と開始条件、例題のはしご、他リポジトリへの要求、判断の時点、先に決めること |
| [開発引き継ぎ](HANDOFF.md) | Claude Code の開始点、初回の実装範囲、完了条件 |
| [要求・動作仕様](docs/spec.ja.md) | 入力、照合、到達判定、証明、レビュー、段階別の計画 |
| [受け入れ試験](docs/acceptance.ja.md) | 正常系、誤除外を防ぐ試験、両エンジンの不一致 |
| [FSM の再現手順](docs/example/README.md) | シミュレーション、2つの有界検査、上流 IC3 の参考実験 |
| [検証計画の例](docs/example/plan.json) | 実装予定の入力契約を具体化した JSON |
| [計画レビューの記録](docs/notes/plan-review-2026-12-13.ja.md) | 固定版のソースと実測で確かめた範囲、見つけた問題、仕様 0.2 への反映、未決定の点 |

## 何を判断するか

例題では状態機械が `00 → 01 → 10 → 00` の順に進みます。入力を止めると `10` と `11` はどちらも未達です。入力を動かすと `10` に到達します。`11` が到達不能だと結論するには、どの入力列でも到達しないことを示す別の根拠が必要です。

最初は kirimasim が既に出力する名前付き `cover property` を使います。文、分岐、トグル、FSM などのコードカバレッジは、測定点の意味とシミュレータの出力契約を確認してから追加します。到達不能な箇所はレビュー候補として出力し、元のカバレッジを保持します。

同じ分類を SBY と Verilator で行う教材が [lsi-verification-handbook の `local-coverage-unreachable`](https://github.com/kurochan001/lsi-verification-handbook/tree/7293e382044ef74973b57f02519b1575e7a05e9e/examples/local-coverage-unreachable) にあります。UNR は分類の語彙をこの教材に合わせ、教材の回路を2つ目の例題に使います。承認済みの除外を適用するのは [kirimasim-regress](https://github.com/kurochan001/kirimasim-regress) です。
