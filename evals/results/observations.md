# Retrieval evaluation

The benchmark runs in GitHub Actions on a CPU runner after indexing through the upload and ingestion code with BGE-small. It runs the same labeled questions after one warm-up and records individual rankings, claims, excerpts and retrieval times in the benchmark JSON files.

## Fixture corpus

Three original eight-page PDF handbooks for a fictional field station contain short passages. The held-out split has 17 answerable questions and 3 absent-fact questions.

| Held-out mode | Any expected page in top 5 | MRR | Correct abstentions (3 absent) | False refusals | Retrieval p95 |
|---|---:|---:|---:|---:|---:|
| Keyword | 0.824 | 0.824 | 2/3 | 4/17 (23.5%) | 10.5 ms |
| Vector | 1.000 | 1.000 | 2/3 | 4/17 (23.5%) | 17.7 ms |
| Hybrid | 1.000 | 1.000 | 2/3 | 4/17 (23.5%) | 19.3 ms |
| Reranked | 1.000 | 0.931 | 2/3 | 4/17 (23.5%) | 49.0 ms |

The rerank threshold of −0.17826 maximized balanced answerability accuracy among the candidate cutoffs on the development split. Q28 asks how many employees work at the east gate. The assistant cited the correct page for its claim that the gate opens at six, but that page gives no staffing count. The answer should have abstained. Q23 retrieved both requested pages but returned only the meter-reading day. Q12, Q13, Q14 and Q17 were answerable but refused. Ranking, citation support and answer completeness measure different things.

The reranked held-out run emitted 15 claim–excerpt pairs. The CSV includes all 15. The review marks whether the excerpt supports the claim and whether the claim addresses the question. The excerpt supports the claim in 15 of 15 pairs. The claim answers the question in 10 of 15 pairs. The incomplete pairs are Q23, Q24, both Q25 claims and Q28. Run `python evals/review.py --score evals/results/citation-review.csv` to compute both rates.

## Real study material

The realistic corpus has five sets of study notes on database systems, operating systems, computer networks, machine learning and algorithms. These are real technical definitions rather than fictional handbook passages. The held-out split has 66 answerable questions and 10 absent-fact questions.

| Held-out mode | Any expected page in top 5 | MRR | Correct abstentions (10 absent) | False refusals | Retrieval p95 |
|---|---:|---:|---:|---:|---:|
| Keyword | 1.000 | 0.985 | 9/10 | 3/66 (4.5%) | 22.8 ms |
| Vector | 1.000 | 0.985 | 9/10 | 3/66 (4.5%) | 38.7 ms |
| Hybrid | 1.000 | 0.985 | 9/10 | 3/66 (4.5%) | 41.4 ms |
| Reranked | 1.000 | 0.992 | 9/10 | 3/66 (4.5%) | 85.5 ms |

The false-refusal rate on this real material is 4.5% (3 of 66 answerable held-out questions) for each mode. The refused questions were rq020 (the trade-off of controlled redundancy), rq044 (when slow start stops doubling the congestion window) and rq084 (the running time of Bellman-Ford). All modes share the same evidence score cutoff, so the refusal counts match. One absent-fact question, rq110 (the number of bits in an IPv6 address), was not refused: retrieval returned the CIDR subnetting passage with the nearby phrase "24-bit network prefix and 8 bits". That passage does not answer the IPv6 question, and the claim was unsupported.

The workflow runs both datasets and publishes the two JSON result files with the two results videos. Run the evaluator locally with `EVAL_DATASET=realistic` to reproduce the real-material metrics. The full per-question records remain in the benchmark JSON and CI artifact.
