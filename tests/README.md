# U0 の試験

標準ライブラリの `unittest` だけを使います。リポジトリのルートで実行します。

```bash
python3 -m unittest discover -s tests -v   # 単体試験
./check.sh                                 # 単体試験と例題の scan
```

各試験は一時ディレクトリに例題（`docs/example`）と[固定入力](fixtures/README.md)を複製して実行します。実行の前後で入力ファイルの SHA-256 が変わらないことも毎回検査します。リポジトリの `runs/` には書き込みません（`check.sh` の出力を除く）。

## 受け入れ試験との対応

[受け入れ試験](../docs/acceptance.ja.md)の S01〜S15 は `test_u0_acceptance.py` にあります。試験名の先頭が ID です。

| ID | 試験 | 確かめること |
|---|---|---|
| S01 | `test_s01_idle_scan_reports_two_misses` | `idle` で MISS 2点、NOT_RUN、終了0、4つの JSON とハッシュ |
| S02 | `test_s02_drive_scan_reports_one_hit_and_one_miss` | `drive` で `state_10` が HIT、`state_11` が MISS |
| S03 | `test_s03_one_selected_point_with_reversed_rows` | 1点だけ選び、行の順序を逆にしても同じ対応。計画外1件 |
| S04 | `test_s04_zero_attempts_is_no_attempt_with_exit_4` | 試行0回は NO_ATTEMPT、終了4 |
| S05 | `test_s05_vacuous_successes_are_a_miss_with_a_warning` | 空成功だけの点は MISS と警告。`vacuous` を差し引かない |
| S06 | `test_s06_*`（3件） | bin、cross、cover sequence、未計測は計画外の件数だけが変わる。選んだら UNSUPPORTED、終了4。選んだ bin は計画外の件数に残り、警告が出る |
| S07 | `test_s07_*`（5件） | 別インスタンスの同名点では対応が変わらない。行の削除、行・列のずれ、種類の違いは MAPPING_ERROR、終了2 |
| S08 | `test_s08_*`（5件） | 計画の不備（13種）、重複キー、カウンターの範囲外・負・真偽値は終了2。入力と欄を示し、出力先を作らない |
| S09 | `test_s09_*`（5件） | 終了理由、失敗、中断、別トップ、終了0のままのアサーション失敗、受理しないオプション（`-D`、`--code-coverage` など）、`--seed` と `seed` の不一致、別ディレクトリの同名ファイル、別の DUT は終了2。`--seed` と `--fail-on-error` は受理して記録する |
| S10 | `test_s10_*`（7件） | 別の場所から実行、絶対パスの計画、空白を含むパス、`./` を含む `--result`、すべて絶対パスの引数。`--result` が絶対パスで他が相対、`..` を含む `--result` は終了2 |
| S11 | `test_s11_*`（3件） | 既存の出力先（ディレクトリ・ファイル）は変えずに終了2。書き込み中の SIGINT は終了130で manifest.json なし |
| S12 | `test_s12_keys_follow_their_parts` | 出力先だけではキーが変わらない。depth・timeout_s・backends は run_key だけ、RTL・仮定・入力は model_key も変わる |
| S13 | `test_s13_*`（2件） | `successes + vacuous > attempts` と、試行0回で成功ありは終了2 |
| S14 | `test_s14_source_changed_after_simulation_is_not_detected` | シミュレーション後の RTL 変更は U0 では検出できない。manifest に変更後のハッシュ、report に警告 |
| S15 | `test_s15_*`（2件） | ファイル番号だけの違いは SOURCE_FILE_NUMBER_CHANGED の警告で終了0。同じ種類と名前の行が2つなら MAPPING_ERROR、終了2 |

`test_cli.py` は S01〜S15 以外の CLI の基本動作（`analyze` が成功を返さないこと、使い方の誤り、版の表示）と JSON の読み方を確かめます。

## 実際の kirimasim で確かめる試験

`test_example_kirimasim.py` は、環境変数 `KIRIMASIM` に kirimasim 0.6.1 の実行ファイルを指定したときだけ実行します。例題の手順1を一時ディレクトリで実行し、[確認記録](../docs/example/README.md#確認記録)と照合してから、実出力で S01・S02 を確かめます。指定がないときは「未実施」として skip します。2026年12月13日に kirimasim 0.6.1 の 1210d784、64047b27、7576f3bf で3件とも合格しました。

```bash
KIRIMASIM=/path/to/kirimasim ./check.sh
```

`runs/example` に手順1の実出力があるときは、`check.sh` の例題の scan もその実出力を使います。

## 自動化していない試験: S11 のキーボードからの割り込み

自動試験は、出力ファイルを書く直前に scan が自分に SIGINT を送ります。キーボードの Ctrl-C は、1秒もかからない scan の書き込み中に合わせられないため自動化していません。手動では、`report.json` を書く前に30秒待つようにして実行し、その間に Ctrl-C を押します。

```bash
python3 -c '
import sys, time
from kirimasim_unr import cli, report
real_write = report.write_file
def slow_write(path, data):
    if path.name == "report.json":
        print("report.json の前で30秒待ちます。Ctrl-C を押してください", file=sys.stderr, flush=True)
        time.sleep(30)
    real_write(path, data)
report.write_file = slow_write
sys.exit(cli.main(sys.argv[1:]))
' scan docs/example/plan.json --out runs/s11-manual
echo "終了値 $?"          # 130
ls runs/s11-manual        # points.json だけ。manifest.json はない
```

例題の `runs/example` が必要です（ない場合は `tests/fixtures/l0` の4ファイルを `runs/example` に複製します）。2026年12月13日に、同じ手順を外部から SIGINT を送って確かめました。
