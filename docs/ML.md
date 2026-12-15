# Machine learning: design and evaluation

All numbers below come from processed data version `20261214T225623Z-5f6f`. Each model's `artifacts/<component>/<version>/metadata.json` records its exact parameters, data version and library versions, and the `ml_models` table registers the active version of each component.

The four ML parts are kept separate:

| Part | Code | Output |
|---|---|---|
| Sentiment classifier (training and inference) | `ml/sentiment/` | `review_sentiment` table |
| Aspect themes | `ml/themes.py` | `course_aspects` table |
| Retrieval index (content-based) | `ml/retrieval/` | `artifacts/retrieval/...` |
| Hybrid ranking and explanations | `ml/ranking.py` | computed at request time |

## 1. Why there is no collaborative filtering

Neither dataset has a user ID. The reviews carry a reviewer *name* in a 2017 scrape, but names are not unique, are personal data and do not link across courses reliably. Collaborative filtering needs a user × item interaction matrix, and building one from this data would mean fabricating interactions, which the brief forbids. Recommendations are therefore content-based plus quality and sentiment signals. If the web app later collects real interactions (saves, ratings), collaborative filtering can be added on that data.

## 2. Sentiment analysis

### Labels and split

- Labels come from the review's star rating: 1–2 → negative, 3 → neutral, 4–5 → positive. A rating is a noisy proxy for the text's sentiment, and the metrics should be read with that in mind.
- Texts are normalised before splitting. 18,483 duplicate texts are collapsed into one example each. 758 texts whose duplicates carry conflicting labels are excluded, and 48 groups with tied labels are dropped.
- The split is decided by a hash of the normalised text (80/10/10), so the same text can never appear in both train and test.

| Split | Negative | Neutral | Positive | Total |
|---|---|---|---|---|
| train | 4,141 | 4,544 | 85,578 | 94,263 |
| validation | 545 | 553 | 10,731 | 11,829 |
| test | 528 | 535 | 10,659 | 11,722 |

The classes are heavily imbalanced (91% positive), so **macro-F1 is the selection metric**. Accuracy is reported but misleading: predicting "positive" for everything scores 0.91.

### Approaches compared (same test set, never used for any choice)

| Approach | Macro-F1 | Balanced acc. | Accuracy | F1 negative | F1 neutral | F1 positive |
|---|---|---|---|---|---|---|
| TF-IDF (word + char) + logistic regression | 0.608 | 0.664 | 0.891 | 0.548 | 0.323 | 0.952 |
| Pretrained zero-shot `cardiffnlp/twitter-xlm-roberta-base-sentiment` | 0.545 | 0.638 | 0.873 | 0.502 | 0.189 | 0.943 |
| **Fine-tuned `xlm-roberta-base` (active)** | **0.699** | **0.727** | **0.928** | **0.696** | **0.429** | **0.971** |

- **Baseline:** class_weight balanced. The regularisation strength is chosen on validation from {0.5, 1, 2, 4}; 2 is best (val macro-F1 0.619).
- **Fine-tune:**
  - Setup: max length 128, batch 32, AdamW lr 2e-5, 6% linear warm-up, fp16, seed 13.
  - Class weights: square-root inverse frequency (2.75 / 2.63 / 0.61).
  - Ran 2 epochs on an RTX 3050 6 GB, taking about 3.1 h. Validation macro-F1 was 0.689 after epoch 1 and 0.709 after epoch 2; the best epoch was kept.

Fine-tuned confusion matrix on test (rows are true labels, columns predicted):

| | pred. negative | pred. neutral | pred. positive |
|---|---|---|---|
| negative | 367 | 121 | 40 |
| neutral | 107 | 282 | 146 |
| positive | 52 | 377 | 10,230 |

Results by language (fine-tuned):

| Subset | n | Macro-F1 |
|---|---|---|
| English | 9,217 | 0.705 |
| Other detected language | 2,120 | 0.666 |
| Undetermined / short text (< 15 chars) | 385 | 0.623 |

**Published:** the active model labelled all 137,304 reviews into `review_sentiment` in about 2.5 minutes on the GPU. Its predictions agree with the star-derived labels on 94.8% of reviews. That figure includes training reviews, so it is not a test metric.

**Limitations:**
- Neutral is the weakest class. Three-star reviews are genuinely mixed, and many read as positive.
- Labels are inferred from stars, not annotated by humans.
- The reviews date from 2017.

## 3. Content-based retrieval

Each course becomes one document built from its name, description, skills and category. Three representations are compared:
- TF-IDF (word 1–2-grams, sublinear tf).
- Sentence embeddings:
  - `all-MiniLM-L6-v2`
  - `paraphrase-multilingual-MiniLM-L12-v2`
- Blends of TF-IDF and embedding cosine scores (α = weight of the embedding score).

### Evaluation without human labels

There are no relevance judgements in the data, so two **proxy tasks** use the dataset's own categories:
- **A. Similar courses** (3,419 queries): for each course, the other courses in the same subdomain count as relevant. Subdomains with fewer than 5 courses are skipped.
- **B. Topic queries** (45 queries): the subdomain name is the query, and that subdomain's courses are relevant.

Category membership is a weak proxy: a relevant course in a neighbouring category counts as a miss. So the absolute numbers are lower bounds, and they are best used to compare configurations against each other.

| Config | A P@10 | A NDCG@10 | A MRR | A coverage@10 | B P@10 | B NDCG@10 | B Recall@50 |
|---|---|---|---|---|---|---|---|
| Random baseline | 0.035 | 0.036 | 0.115 | 1.000 | 0.029 | 0.024 | 0.016 |
| Highest-rated baseline | 0.042 | 0.037 | 0.103 | 0.003 | 0.022 | 0.022 | 0.012 |
| TF-IDF | 0.500 | 0.537 | 0.768 | 0.997 | 0.538 | 0.570 | 0.360 |
| MiniLM | 0.490 | 0.522 | 0.737 | 0.986 | 0.564 | 0.577 | 0.379 |
| Multilingual MiniLM | 0.462 | 0.494 | 0.723 | 0.974 | 0.569 | 0.586 | 0.371 |
| **Blend MiniLM α=0.25 (active)** | **0.521** | **0.556** | **0.773** | **0.994** | **0.582** | **0.615** | **0.405** |
| Blend MiniLM α=0.5 | 0.519 | 0.553 | 0.768 | 0.992 | 0.593 | 0.615 | 0.406 |
| Blend multilingual α=0.5 | 0.510 | 0.547 | 0.774 | 0.987 | 0.598 | 0.632 | 0.397 |

- The configuration is selected on task A NDCG@10, which has far more queries (3,419 against 45).
- On task B, blend multilingual α=0.5 scores higher. With only 45 queries that difference isn't reliable, so the selection stays on task A.
- Every content configuration beats both baselines by more than 10× on every metric.

`eval/queries.csv` holds 30 realistic learner queries. `python -m ml.retrieval.judgments pool` exports their pooled top results for **human** grading into `eval/judgments.csv`. Grades are never auto-generated. Metrics on human judgements will be added once grading is done.

## 4. Hybrid ranking and explanations

The final score combines four signals, each scaled to 0–1:

```
score = 0.70 · relevance + 0.15 · quality + 0.10 · sentiment + 0.05 · level_match
```

- **relevance:** the active retrieval score, normalised per query.
- **quality:** a Bayesian-shrunk course rating. Courses with few ratings are pulled toward the catalogue mean, so a 5.0 from 3 ratings doesn't outrank a 4.8 from 30,000.
- **sentiment:** the share of positive minus negative reviews, shrunk the same way. This signal applies only to the 1,152 courses that have linked reviews; the others get a neutral value and no bonus or penalty.
- **level_match:** whether the course's level matches the learner's requested level.

Candidates below half the top relevance score are dropped, so popularity cannot lift an off-topic course into the list. Every result carries a structured explanation: matched query terms and skills, the rating and its count, the review-sentiment summary and the level match. A template turns this into text, and that template is the fallback whenever the local LLM is unavailable. The LLM (next phase) will only rephrase these grounded facts; it never ranks.

The weights are design choices, not learned: no interaction data exists to fit them against. The relevance-only metrics above evaluate retrieval; the extra signals are there to break ties in favour of better-reviewed courses.

## 5. Aspect themes

A keyword lexicon (`ml/themes.py`) maps sentences of English reviews to these aspects:
- instructor
- explanations
- content
- assignments
- pace/difficulty
- practical value
- platform/technical
- certificate/cost
- workload

Each matched *sentence* is classified by the active sentiment model, so one review can praise the instructor and criticise the grading. Per-course aggregates go to `course_aspects`: mentions, reviews, and positive and negative share, with at least 5 mentions per course and aspect. Common complaints are bi- and tri-grams over-represented in negative sentences compared with all sentences (log-ratio weighted by frequency).

Published run: 81,165 aspect mentions were found and scored in about 40 s, producing 2,909 course-aspect rows.

This is a transparent, rule-based component. The lexicon is not validated against human labels; the shares should be read as indicative only.

## 6. LLM fine-tuning (LoRA / QLoRA) decision

Not done in this phase. The brief asks for fine-tuning only if it measurably helps. The Qwen 4B model's job is to rephrase grounded, retrieved facts, which prompting with validated output should handle. That decision will be evaluated against the template fallback in the LLM-integration phase: groundedness checks, invented-fact rate and latency. LoRA will be trained only if prompting demonstrably fails there.

## 7. Reproduce

```powershell
. .\scripts\env.ps1
python -m ml.sentiment.train baseline
python -m ml.sentiment.train zeroshot
python -m ml.sentiment.train finetune --model xlm-roberta-base --epochs 2 --batch-size 32
python -m ml.sentiment.train compare
python -m ml.sentiment.train activate <version>
python -m ml.retrieval.build --device cuda
python -m ml.publish sentiment ; python -m ml.publish themes ; python -m ml.publish retrieval
```
