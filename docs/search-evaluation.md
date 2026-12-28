# Document search evaluation

The API now uses the BGE retrieval instruction, the best chunk per document
and a cosine cutoff of 0.55. We prioritized the order of the first five
results. On validation queries, nDCG@5 rose from 0.690 to 0.771 while
recall@5 fell from 0.698 to 0.667. The search still misses residential
bills for `address proof` in the 90-document corpus.

## Results

The [judgments](../scripts/data/relevance.json) cover 90 synthetic documents
(197 chunks). The two splits share the corpus and have distinct queries.
Ranking metrics average over 16 calibration and 8 validation queries.
The last column counts queries that returned anything when we expected
an empty result.

| Split | Search | nDCG@5 | Recall@5 | MRR@10 | False positives |
| --- | --- | ---: | ---: | ---: | ---: |
| Calibration | Full-text only | 0.333 | 0.289 | 0.500 | 0/4 |
| Calibration | Semantic only, original settings | 0.602 | 0.522 | 0.853 | 3/4 |
| Calibration | Hybrid, original | 0.617 | 0.569 | 0.821 | 3/4 |
| Calibration | Hybrid, current API | 0.644 | 0.596 | 0.810 | 2/4 |
| Validation | Hybrid, original | 0.690 | 0.698 | 0.854 | 2/2 |
| Validation | Hybrid, current API | 0.771 | 0.667 | 0.917 | 2/2 |

The original baseline embedded the raw query, weighted chunks by squared
similarity and used a 0.50 cutoff. With the selected prefix, pooling and
cutoff, all seven RRF constants tied on calibration metrics. We kept k=1.
Only 9 of 20 calibration queries produced keyword matches, limiting the
opportunity for fusion to change the order.

## What changed

- **Ranking.** For `bond sales to pay living costs`, the first result changed
  from *Coupon credit advices* to *Drawdown and cash reconciliation*.
  nDCG@5 rose from 0.242 to 0.726. Across the eight positive validation
  queries, three improved, three tied and two declined.
- **Document length.** Holding the BGE instruction, cutoff and k fixed,
  switching from p=2 to maximum similarity increased relevant multi-chunk
  hits in the calibration top five from 13 to 20 out of 40 judged pairs.
  Irrelevant multi-chunk hits also rose from 23 to 30. Single-chunk hits
  fell from 18 to 16 out of 38 relevant pairs. This comparison counts
  query-document pairs across the 16 positive queries.
- **Missed intent.** None of the 601 configurations placed any of the three
  target bills in the top ten for `address proof`. The selected configuration
  ranked postal instructions first. Even on the original 24 documents, the
  June bill now falls below 0.55 for both `address proof` (0.492) and
  `proof of residence` (0.541). The original baseline returned it for both.
  Two strict expected failures track this regression in the API tests.
- **False positives.** Both configurations returned a
  mortgage statement for `early repayment charge waiver` without evidence
  of a waiver.

The validation set is small and synthetic. Future evaluations should use
more adviser queries that distinguish evidence of residence from mailing
instructions and include more cases where the correct response is empty.

[Reproduce the evaluation](../README.md#evaluate-document-search)
