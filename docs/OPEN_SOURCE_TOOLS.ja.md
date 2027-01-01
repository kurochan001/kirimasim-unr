# kirimasim-unr が認めているオープンソースツールと用途

[English](OPEN_SOURCE_TOOLS.md) · [README](../README.ja.md) · [AI 開発方針](../AI_POLICY.ja.md)

未達の点はまず未決着として扱います。到達可能とする前に証拠となる入力列を再生します。除外には証明と仮定、レビューの判断を残します。

表では最低要件（≥）、固定版、動作確認例を区別します。ツールは記載した用途に限って使います。

| ツール | 認められている用途 | 利用条件と制限 | 根拠 |
| --- | --- | --- | --- |
| kirimasim | カバレッジを取得し、元の DUT 上で入力列を再生します。 | 目標と観測サイクルを照合し、再生記録を保存します。 | [README](../README.ja.md) |
| kirimasim-formal、kirimasim-formal-native | 計画の仮定に従って入力列を探索します。 | 検査器、版、深さを記録します。上限まで見つからない場合は未決着です。 | [README](../README.ja.md) · [仕様](spec.ja.md) |
| InFormal、AIGER、Certifaiger、Kissat | 到達不能の証明書を生成し、独立に検査します。 | 固定した版を使い、到達不能の判定を採用する前に証明書の検査に合格したことを確認します。 | [build-proof-tools.sh](../tools/build-proof-tools.sh) · [README](../README.ja.md) |
| Python ≥ 3.12、unittest | テストと報告書の検査を行います。 | 外部ツールが必要でスキップした検査と成立した証明を区別します。 | [check.sh](../check.sh) |

## 一覧にない用途とソースコードの扱い

一覧にないツールや用途は、名前、版、目的、根拠にしたい情報を添えて事前に[保守者に確認](https://github.com/kurochan001/kirimasim-unr/issues/new/choose)してください。CI で使用した実績だけで、出力を期待値の根拠にはできません。

ツールの実行許可はソースの閲覧や移植の許可を含みません。実装担当には GPL・LGPL のソースを渡しません。[商用 EDA ツールの制限と承認手順](../AI_POLICY.ja.md)に従ってください。
