# Retrieval evaluation

The benchmark generated three original eight-page PDF handbooks for a fictional field station. Each page contains a short passage. It indexed them through the upload and ingestion code with BGE-small and queried PostgreSQL on a GitHub Actions CPU runner. Each mode ran the same 10 development and 20 held-out questions after one warm-up. The benchmark JSON records individual rankings, claims, excerpts and retrieval times. These results describe this small corpus and the default extractive answer provider.

| Held-out mode | Any expected page in top 5 (17 answerable) | MRR | Correct abstentions (3 absent) | False abstentions | Retrieval p95 |
|---|---:|---:|---:|---:|---:|
| Keyword | 5/17 | 0.294 | 3/3 | 12 | 1.1 ms |
| Vector | 17/17 | 1.000 | 0/3 | 0 | 7.9 ms |
| Hybrid | 17/17 | 1.000 | 0/3 | 0 | 8.5 ms |
| Reranked | 17/17 | 0.931 | 2/3 | 4 | 96.7 ms |

The rerank threshold of −0.17826 maximized balanced answerability accuracy among the candidate cutoffs on the development split. Q28 asks how many employees work at the east gate. The assistant cited the correct page for its claim that the gate opens at six, but that page gives no staffing count. The answer should have abstained. Q23 retrieved both requested pages but returned only the meter-reading day. Ranking, citation support and answer completeness measure different things.

The reranked held-out run emitted 15 claim–excerpt pairs. The CSV includes all 15. A human reviewer should mark whether the excerpt supports the claim and whether the claim addresses the question. Record unsupported claims as errors even when the page and chunk ID exist. Run `python evals/review.py --score <completed.csv>` to compute both rates. The human score is pending.
