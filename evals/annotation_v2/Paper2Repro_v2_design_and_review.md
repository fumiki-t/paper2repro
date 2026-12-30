# Paper2Repro: 検索評価アノテーションの詳細形式 v2

## この文書の位置づけ

`paper2repro_annotation_schema_v2.json` は詳細アノテーションの構造を定義する **JSON Schema（Draft 2020-12）** です。
`soccermaster_claims_v2.json` はSoccerMasterの既存19 claimを移行したデータです。**ファイル検索の正解（gold）ではありません。**

- 入力ソース: この会話に添付されている `soccermaster.pdf`（24ページ、SHA-256: `2a5c25de02eecf7b709a9f371c21f12ade6a5913d08a7b8ed806fed25b3970bd`）。
- 19 claimは元の `soccermaster_claim_candidates_v1.json` の主張・数値・条件・比較対象を継承し、表とPDFページ位置を添付PDFに合わせて訂正。
- 論文の出典について、表セルを19件、本文からの追加の短い引用を2件、計21箇所の `paper_evidence` として保存。
- `repository_evidence` と `evidence_groups` はすべて空。**未着手を意味し、関係するファイルが存在しないという意味ではありません。**
- 対応コードのリポジトリSHAは **未固定** (`commit_sha: null`)。ファイル正解付与前に確定すること。
- 独立した人間の意味的レビューは未実施。論文引用のページ・数値の存在確認と、主張が実験で成立するかの検証は別です。

## 位置情報で修正した内容

| claim | v1の位置情報 | v2での位置情報（添付PDF、1始まり） |
|---|---|---|
| SM01 | Table 1, PDF p.4 | Table 1, PDF p.5 |
| SM02–SM09 | Table 3, PDF p.7 | Table 3, PDF p.8 |
| SM10–SM13 | Table 4, PDF p.7 | Table 4, PDF p.8 |
| SM14 | Table 6, PDF p.8 | **Table 5**, PDF p.8 |
| SM15 | Table 7, PDF p.8 | **Table 6**, PDF p.8（本文引用はp.9） |
| SM16–SM19 | Table 5, PDF p.8 | **Table 7**, PDF p.9 |

以前の `printed_page` は `legacy_locator` に残してありますが、v2の有効な出典位置としては使用しません。PDFページを基準にしてください。

## 対応関係の設計

- **1 claim → 複数の論文証拠**: `paper_evidence[]`。表セル・本文引用・付録などを `kind` で区別。`source_id` でPDFバージョンも指定。
- **1 claim → 複数のコードファイル**: `repository_evidence[]`。相対 `path`、`relevance`（direct/context/irrelevant/uncertain）、`roles[]`、説明、`evidence_spans[]` を保存。
- **1ファイル → 複数の根拠**: `evidence_spans[]` にそれぞれの該当行・抜粋を保存。
- **複数ファイルの組合せ**: `evidence_groups[]` に `logic: all|any` と関連ファイルを記録可能。ただし現時点では空であり、推測で埋めない。
- **確認状況**: `review_state` は個別候補、`labeling` はclaim全体のカバレッジ／確認状況。特定候補の引用が実在しても、全正解ファイルを網羅したことにはならない。

## 評価への書き出し規則（Codex側の実装で守ること）

1. まずリポジトリを特定のcommit SHAに固定する。PDFもこのファイルのSHA-256と一致することを確認する。
2. 既存retrieverが返した上位候補だけを見て正解を定義しない。広範に探索してから各候補に関連度と役割を付ける。
3. すべての `uncertain` 候補が解消されたとは限らない。`coverage_assessment` が不完全なclaimを正式評価から除外するか、結果に警告を残す。
4. 現行PR #3の評価器の入力は、queryごとに `relevant_paths` が1件以上必要な `schema_version: 1` のJSON。変換時には `relevance=direct` のパスだけを選び、重複を除く。`context` や `uncertain` を自動的に正解へ格上げしない。
5. `gold` として出力する条件は、ラベル付けの網羅性・候補の確認・claimの根拠・リポジトリSHAがすべて確認済みであること。AIのみの案は `silver` と明示し、厳密な評価では十分性／未判定の扱いを記録する。
6. 正解パスがゼロのclaimを、適当な正解で埋めない。現行評価器に入力できない場合は除外・保留し、その理由を出力する。
7. ファイル引用の実在性はdeterministicな照合で確認する。文章の一致は意味的な関連性や再現成功を保証しない。

## 段階的な実装の境界

今回：Pydantic等によるv2検証、v1→v2のサンプル読込、v2→PR #3形式への**条件付き変換**、テスト、レビュー用Markdown、ドキュメント。

次段階：高性能モデルによるコード探索とファイル関連度候補の生成。必要ならレビューUI。

対象外：Paper2Repro本体のLLMパイプラインの大規模変更、BM25/embedding導入、実験の実行・再現、複雑な検索品質指標の実装。
