# INGRES Chatbot Evaluation Report

- **Provider / Model**: `gemini` / `gemini-3.5-flash-lite`
- **Total Questions**: 25 (Scored: 25, API Errors excluded: 0)
- **Overall Pass Rate**: 22/25 (88.0%)

## Summary Metrics

| Metric | Value |
|---|---|
| Execution Accuracy (Strict) | 60.0% |
| Execution Accuracy (Lenient) | 88.0% |
| Valid-SQL Rate | 100.0% |
| First-Try SQL Success Rate | 88.0% |
| Correct-Refusal Rate | n/a |
| False-Refusal Rate | 0.0% |
| Entity-Resolution Accuracy | n/a |
| Answer Faithfulness (% Verified) | 100.0% |
| Answer Plain Fallback Rate | 0.0% |
| RAG Hit-Rate@k | n/a |
| RAG Citation Correctness | n/a |
| Latency (Mean / p95) | 12.134s / 26.353s |
| LLM Calls / Question | 2.96 |

## Error Analysis

| ID | Category | Cause | Reason | Question |
|---|---|---|---|---|
| Q13 | aggregate | prompt | result differs from gold | What is the average stage of extraction in Haryana? |
| Q16 | ranking | prompt | result differs from gold | Top 5 districts in Punjab by average stage of extraction |
| Q22 | comparison | prompt | result differs from gold | What percentage of blocks in Gujarat are Over-Exploited? |
