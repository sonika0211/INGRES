# INGRES Chatbot Evaluation Report

- **Provider / Model**: `mock` / `gemini-3.5-flash-lite`
- **Total Questions**: 10 (Scored: 10, API Errors excluded: 0)
- **Overall Pass Rate**: 1/10 (10.0%)

## Summary Metrics

| Metric | Value |
|---|---|
| Execution Accuracy (SQL) | 10.0% |
| Valid-SQL Rate | 100.0% |
| First-Try SQL Success Rate | 10.0% |
| Correct-Refusal Rate | 0.0% |
| False-Refusal Rate | 0.0% |
| Entity-Resolution Accuracy | 0.0% |
| Answer Faithfulness (% Verified) | 100.0% |
| Answer Plain Fallback Rate | 0.0% |
| RAG Hit-Rate@k | 0.0% |
| RAG Citation Correctness | 0.0% |
| Latency (Mean / p95) | 0.024s / 0.055s |
| LLM Calls / Question | 3 |

## Error Analysis

| ID | Category | Cause | Reason | Question |
|---|---|---|---|---|
| Q01 | lookup | prompt | result differs from gold | How many blocks are there in Karnataka? |
| Q02 | lookup | prompt | result differs from gold | How many blocks are Over-Exploited in India? |
| Q03 | lookup | prompt | result differs from gold | How many blocks are classified as Safe in Tamil Nadu? |
| Q04 | lookup | prompt | result differs from gold | How many districts does Kerala have in this data? |
| Q05 | lookup | prompt | result differs from gold | What is the stage of extraction of Amta -I block in Howrah? |
| Q07 | filter | prompt | result differs from gold | Which blocks in Punjab are Critical? |
| Q08 | filter | prompt | result differs from gold | List the Over-Exploited blocks in Kalburagi district. |
| Q09 | filter | prompt | result differs from gold | Which blocks in Gujarat have a stage of extraction above 150%? |
| Q10 | filter | prompt | result differs from gold | Show Semi-Critical blocks in Belagavi. |
