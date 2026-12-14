# 試験用の固定入力

`l0/` は例題 L0（[docs/example](../../docs/example/README.md)）の手順1の出力を、実行せずに再構成したものです。シミュレータのビルドなしで U0 の受け入れ試験 S01〜S15 を動かすために使います。

`u1/` には U1a で使う手書きの DUT の変種があります。偽のフォークは例題の到達例を試験時に生成します。説明は [u1/README.md](u1/README.md) にあります。

`u3b/` の `targets-fsm.json` は、例題 L0 の `fsm.sv` の `if (en)` の文・2つの向き・2つの代入を書いた手書きの対応表です。cover と行・分岐を混ぜた計画の U3b の試験で使います。

`u3a/c01/` は受け入れ試験 C01 の回路（`c01.sv`、`tb.sv`）と、`--code-coverage=line,branch` 付きの `idle`・`drive` の出力（kirimasim main の b88a32a6 の作業用ビルドで、`timing` だけを0にした）、手書きの対応表、`idle` で未達の7点の計画です。

`u4a/` は U4a の試験で使う、基準回路を `--code-coverage=toggle` 付きで実行した出力（`idle-toggle.json`、`drive-toggle.json` とその結果ファイル。kirimasim main の b88a32a6 の作業用ビルドで、`timing` だけを0にした）と、受け入れ試験 C02 の回路 `c02/`（`toggles.sv`、`tb.sv`、対応表、計画。実ツールの試験が kirimasim で実行して使う）、ビットを最下位ビットからの位置で読むことを確かめる `offsets/`（`logic [4:3]` と `byte`。同じく実ツールの試験だけが使う）です。

`u3c/` の `targets-proof-swapped.json` は、基準回路の12行目と13行目の `if` の向きと代入文の条件を、文ごと入れ替えた対応表です。構造は保たれ、`idle` の回数も合うので、2つ目の実行（`drive`）の回数か、到達例の再生でしか見つかりません（U3c の C12）。

`u3a/` は U3a の試験で使う、[cover のない基準回路](../../docs/example-u3/README.md)を `--code-coverage=line,branch` 付きで実行した出力（`idle.json`、`drive.json` とその結果ファイル。kirimasim main の b88a32a6 の作業用ビルドで、`timing` だけを0にした）と、間違った対応表3つ（`targets-swapped.json`、`targets-shifted.json`、`targets-narrow.json`）です。

`u3/` は U3 の入口の試験で使う、例題の手順1を `--code-coverage=line,branch` 付きで実行した出力です（`idle-code.json`、`drive-code.json` とその結果ファイル）。kirimasim 0.6.1 の 7576f3bf でリポジトリのルートから実行し、`timing` だけを0にしました。`tool.commit` は実行した版のままです。main の 93613a0b の出力とも `tool` と `timing` 以外が同じです。`--code-coverage` を付けると `design` は計測情報を含むので、`l0/` の値と違います。

| ファイル | 内容 |
|---|---|
| `idle.json`、`drive.json` | `kirimasim.coverage/1` のカバレッジ。`+idle` と `+drive` の実行 |
| `idle-result.json`、`drive-result.json` | `kirimasim.result/1` の結果ファイル |

## 値の出どころ

- 次の値は[再現例の確認記録](../../docs/example/README.md#確認記録)のとおりです。`design`、2つの cover の `source`（`[0,12,3]` と `[0,13,3]`）、`attempts=4`、`vacuous=0`、成功数（`idle` は0と0、`drive` は1と0）、`exit_code=0`、`end.reason=finish`、終了時刻 40 ns。
- `args` と `files.coverage` は、再現手順1のコマンドをリポジトリのルートで実行したときの値です（与えたとおりの相対パス）。
- 項目の名前と並び順は、kirimasim `2772e55f` の `docs/spec/CLI.ja.md` 2.8 節、`src/driver/result.cpp`、`src/driver/coverage_file.cpp` に合わせました。
- `timing` は実行時間を含めないため0にしています。
- 2026年12月13日に kirimasim 0.6.1 の 1210d784 と 7576f3bf の実出力と比べ、キーの集合と並び、値が `tool.commit` と `timing` 以外すべて同じことを確かめました。`tool.commit` は確認記録の固定版 `2772e55f5980` のままにしています。

## 使い方

試験は毎回一時ディレクトリに、リポジトリの `docs/example`（`plan.json`、`fsm.sv`、`tb.sv`）と、ここにある4ファイルを `runs/example` として複製します。異常系は複製の該当箇所だけを書き換えます。ここにあるファイルは書き換えません。個人のパスと実行時間は含めません。

実際の kirimasim 0.6.1 の出力との照合は、環境変数 `KIRIMASIM` を設定したときだけ `tests/test_example_kirimasim.py` が行います。
