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

## Optional query expansion with GPT-6 Luna

We compared four prompts without examples on the 20 calibration queries.
Each run sent only the prompt and the synthetic query to `gpt-6-luna` with
reasoning effort set to `none`. We replayed the returned phrases through
`search_documents` on the same 90 documents with stable IDs. Each query
contributes once to the metrics. We repeated `address proof` three more
times per prompt to check how often a target bill appeared in the top ten.

| Calibration prompt | nDCG@5 | Recall@5 | MRR@10 | Bill in top 10 |
| --- | ---: | ---: | ---: | ---: |
| Local search | 0.644 | 0.596 | 0.810 | Miss |
| Infer the facts and suggest supporting records | 0.677 | 0.633 | 0.865 | 4/4 |
| Explain keyword and semantic matching | 0.710 | 0.638 | 0.865 | 1/4 |
| Prefer short record names | 0.684 | 0.631 | 0.888 | 4/4 |
| Explain matching and ask for the most common record first | 0.682 | 0.618 | 0.846 | 4/4 |

We prioritized consistent retrieval of a bill for the assignment example,
then nDCG@5. The [selected prompt](../src/wealth_api/infrastructure/query_expansion.md)
asks for the name of the record without describing what it proves. The first
matching bill ranked fifth, fifth, fifth and fourth. Postal instructions still
ranked first in all four runs. All variants returned results for two of the
four queries that should have returned nothing.

Only the selected prompt ran on the ten validation queries.

| Validation search | nDCG@5 | Recall@5 | MRR@10 | False positives |
| --- | ---: | ---: | ---: | ---: |
| Local search | 0.771 | 0.667 | 0.917 | 2/2 |
| Local search with Luna | 0.784 | 0.771 | 0.900 | 2/2 |

Expansion found more relevant documents in the first five results, with a
small drop in reciprocal rank. The sample contains only eight positive
validation queries. Model outputs can vary, and the small differences between
prompts may change on another run. Expansion remains opt-in. The standard
evaluation command reproduces the local baseline only.

## Tuning reciprocal rank fusion for expanded queries

**Decision.** Keep the existing weights. The best calibration settings
moved the first residential bill for `address proof` from fifth to third,
but reduced validation nDCG@5 and recall@5. On the eight positive validation
queries, nDCG@5 improved for one, tied for two and fell for five.

| Split | Expanded search | nDCG@5 | Recall@5 | MRR@10 | False positives |
| --- | --- | ---: | ---: | ---: | ---: |
| Calibration | Current API | 0.684 | 0.631 | 0.888 | 2/4 |
| Calibration | Candidate | 0.763 | 0.712 | 0.927 | 2/4 |
| Validation | Current API | 0.784 | 0.771 | 0.900 | 2/2 |
| Validation | Candidate | 0.668 | 0.635 | 0.833 | 2/2 |

For `recurring purchases of fund units`, *Regular purchase confirmations*
fell from first to second and *Family account distribution schedule* took its
place. For `cash cushion for delayed customer payments`, the candidate
lost every relevant result in the top five. Giving more weight to generated
phrases can suppress the specific intent in the original query.

### Method

The [offline evaluator](../scripts/evaluate_expansion.py) replays one
[recorded Luna response](../scripts/data/luna_expansions.json) per query
from the selected prompt above. It preserves phrase order, including empty
responses. It retrieves the keyword and semantic rankings once per phrase
using the same code as the API. The 90 documents, judgments, BGE settings,
candidate limits and tie-breaking IDs stay fixed. This isolates fusion
from model variability. The replay cannot measure that variability.

Each ranked list contributes `query_weight * path_weight / (k + rank)`.
The original query and keyword path each have weight 1. The first N distinct
alternatives share the expansion weight equally. For an empty response,
the evaluator uses the original local search settings.

| Parameter | Values tested | Current API | Candidate |
| --- | --- | ---: | ---: |
| RRF k | 0, 1, 2, 3, 5, 10, 60 | 1 | 3 |
| Total expansion weight | 0.25, 0.5, 1, 2, 4 | 1 | 4 |
| Semantic path weight | 0.25, 0.5, 1, 2, 4 | 1 | 1 |
| Maximum alternatives | 1, 2, 3 | 3 | 3 |

Of the 525 expanded configurations, 362 retrieved at least one target
bill in the top ten. All returned hits for the same two negative calibration
queries. With positive weights, reordering a nonempty candidate set cannot
make it empty. Addressing false positives would require changing which
documents qualify or when the search returns no results.

Selection required a target bill and no increase in calibration false
positives relative to the expanded baseline. We maximized nDCG@5, breaking
ties by recall@5, MRR@10, preference for the baseline, fewer alternatives
and finally grid order. Only the local control, expanded baseline and
selected candidate ran on validation. Adoption required higher validation
nDCG@5 without lower recall@5 or more false positives.

The small synthetic validation set was also used in earlier evaluations.
A fresh set of adviser queries would give a stronger estimate of performance
before changing the ranking policy.

## Robustness across ten Luna runs

**Keep the current RRF weights and leave expansion opt-in.** With expansion,
validation recall@5 rose from 0.667 to 0.750. Local search had higher
nDCG@5 in eight of ten rounds. The single capture above slightly overstated
the quality of the first five expanded results.

Each round used the same 30 synthetic queries in shuffled order. We replayed
the [300 recorded responses](../scripts/data/luna_samples.jsonl) offline
against the same 90 documents. All 525 configurations saw the same ten
samples per calibration query. We applied the previous selection rule to
the round means, requiring a target bill in every round. We then compared
the winner with the local control, the current API and the earlier candidate
on validation. No other weights were tested on validation.

The table shows mean ± sample standard deviation across ten rounds. All
expanded policies give equal weight to the keyword and semantic paths.

| Validation policy | k | Expansion weight | Max phrases | nDCG@5 | Recall@5 | MRR@10 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Local | 1 | 0 | 0 | 0.771 ± 0.000 | 0.667 ± 0.000 | 0.917 ± 0.000 |
| Current API with Luna | 1 | 1 | 3 | 0.756 ± 0.013 | 0.750 ± 0.025 | 0.875 ± 0.032 |
| Single-run candidate | 3 | 4 | 3 | 0.640 ± 0.028 | 0.627 ± 0.018 | 0.795 ± 0.053 |
| Ten-run candidate | 2 | 2 | 2 | 0.652 ± 0.030 | 0.679 ± 0.025 | 0.771 ± 0.056 |

The ten-run candidate increased calibration nDCG@5 from 0.720 to 0.741,
but the current API beat both candidates on validation nDCG@5 in every
round. Both negative validation queries still returned results under all
four policies. The eight positive and two negative validation queries were
reused. These deviations measure sensitivity to Luna's wording on fixed
queries and cannot establish how well the policy generalizes to new clients.

For the calibration query `address proof`, Luna suggested `utility bill`
in all ten rounds. With the current weights, *September water statement*
ranked fourth four times and fifth six times. Postal instructions still
ranked first. Local search missed all target bills in the top ten.

### Live capture

We used the API's GPT-6 Luna agent with three concurrent requests, no
retries and a six-second request timeout. Median latency was 878 ms and
p95 was 1,898 ms (nearest rank). Timings cover the agent call, excluding
queue time, local embeddings and database work. The provider reported
78,130 input tokens, zero cached tokens and 8,693 output tokens.

All 300 calls succeeded. The 20 empty lists came from `chocolate cake`
and `NevisWealth` in every round. The evaluator keeps these cases in the
denominator and uses the local ranking for empty responses and errors.

[Reproduce the ten-round evaluation](../README.md#replay-ten-luna-rounds)
