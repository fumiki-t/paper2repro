# 詳細アノテーション v2 のレビューと書き出し

v2 は論文の根拠、コードの根拠候補、人の確認状況を保存する形式です。採点には既存の v1 評価器を使います。SoccerMaster の同梱データには19件の主張と21件の論文根拠があり、コード側のラベル付けは未着手です。

## まず付属データをレビューする

```bash
uv run --offline python scripts/convert_annotations.py \
  --annotations evals/annotation_v2/soccermaster_claims_v2.json \
  --pdf soccermaster_uploaded_pdf=local_data/soccermaster.pdf \
  --output outputs/soccermaster-v2-review
```

PDF が手元にない場合は `--pdf` を省いてレビューできます。照合できなかったソースは明示されます。出力には毎回新しいディレクトリを指定してください。

| 出力 | 読み方 |
|---|---|
| `review.md` | claimごとの実験条件、出典PDF・ページ・表の行列、抜粋、ファイル候補の役割と確認状態、保留理由を人が確認する |
| `decisions.json` | 全件の判定、保留理由、固定SHA、ファイル照合状態、goldに足りない確認事項を機械で読む |
| `evaluation-set.json` | 選択した区分で1件以上採用できた場合にだけ生成される、既存の評価器用のv1入力 |

同梱の19件では **書き出し0件、保留19件** になります。主な理由は `revision_unpinned`（コードの版が未固定）、`labeling_not_started`（未着手）、`no_direct_paths`（採用できる直接根拠が0件）です。空の候補リストから関連ファイルの有無は判断できません。

## ラベル確認後の操作

次は将来のレビュー済みデータを使う例です。左辺は各ソースの `source_id`、右辺は手元のパスです。複数ソースには引数を繰り返します。

```bash
uv run --offline python scripts/convert_annotations.py \
  --annotations /data/reviewed-v2.json \
  --repo code=/data/pinned-checkout --pdf paper=/data/paper.pdf \
  --output outputs/reviewed-gold

uv run --offline python scripts/evaluate_retrieval.py \
  --dataset outputs/reviewed-gold/evaluation-set.json \
  --top-k 1 3 5 10 --output outputs/reviewed-scores
```

暫定ラベルだけを調べる場合は、変換コマンドに `--label-type silver` を加え、別の出力先を指定します。評価器は書き出された絶対パスから作業ツリーを読みます。評価が終わるまで照合時のcheckoutを保持してください。出力先は対象repoの外に置きます。

## 書き出しの境界

| 条件 | 処理 |
|---|---|
| どの区分でも必須 | claimに紐づく全PDFのSHA-256・ページ数が一致。現行のページ位置と値／原文について入力側の確認記録があり、repoのHEADが固定SHAと一致する |
| ファイル | 棄却済みの候補を外す。現役の候補は固定commitにある通常ファイルであること、記載された引用は全て一致することが必要。未解決の `uncertain` があればclaim全体を保留 |
| 正解パス | 理由と照合できる抜粋を持つ `direct` のみ。0件なら保留。表セルの値から論文の原文引用を合成しない |
| gold（既定） | 上記に加え、全論文根拠の意味的な人手確認、現役候補の承認、直接根拠の全spanの `exact_match` 申告、網羅性と作業の完了、網羅性の確認者・確認日時が必要 |
| silver（明示指定） | 共通条件を満たし、人手確認や網羅性などのgold条件が残るclaimのみ。gold適格分との混載・格下げを防ぐ。網羅性が不十分ならRecall・Precisionの解釈も暫定的 |

検証ではIDの一意性、論文・repo・グループの参照先、正規の相対パスとその重複、PDFのページ範囲、SHAと固定状態、レビュー状態の整合を確認します。行範囲は両端を含む1始まりで、両方がnullならファイル全体で引用を照合します。コード引用は固定commitのUTF-8本文内の部分文字列として確認し、改行形式（CRLF/LF）のみ揃えます。追跡・未追跡・ignoredの変更があるcheckoutは保留します。未追跡の文書もv1の検索対象に入り得るためです。

v2には複数の論文根拠、ファイル、引用、役割、`all`／`any` のグループを保持します。v1はファイル単位の二値評価なので、直接根拠パスの集合だけを採点します。グループが揃ったか、意味的に主張を裏づけるか、実験を再現できるかは別の検討事項です。PDF照合で新たに確かめるのはファイルの同一性とページ数です。論文の表・原文やレビュー担当者の判断は入力データの確認記録に依存します。

## レビュー順と次の作業

1. `annotation_v2.py` の `AnnotationSet` で受入れ条件を、`annotation_export.py` の `review_claim()` で共通条件とgold追加条件を確認します。
2. `tests/test_annotation_v2.py` で、直接根拠が2件の架空claimがv1に渡るケース、引用が別の行にしかないケース、19件が保留されるケースを比較できます。
3. 次段階ではrepoの対象範囲とcommitを固定し、候補にファイル・役割・引用・理由を記録します。AI候補は未承認で取り込み、人が各候補と網羅性を確認します。旧レポートの検索順位をそのままラベルに使うと、評価する検索手法に有利な正解集合になります。

配布元の定義と移行時の記録も参照できます。[JSON Schema](../evals/annotation_v2/paper2repro_annotation_schema_v2.json)・[移行時の設計メモ](../evals/annotation_v2/Paper2Repro_v2_design_and_review.md)・[検索指標の仕様](RETRIEVAL_EVALUATION_JA.md)
