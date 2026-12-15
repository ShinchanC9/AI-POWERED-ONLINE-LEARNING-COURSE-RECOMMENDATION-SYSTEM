# Local LLM integration (Qwen 3.5 4B via Ollama)

The local LLM is an **explanation and summarisation layer**. It never retrieves, filters or ranks courses: the retrieval index and the hybrid ranker do that (see [ML.md](ML.md)). Qwen only rewrites facts the server has already retrieved, and every sentence it produces is validated before a learner sees it. If the model is unavailable, slow, or writes something that fails validation, the deterministic template text is shown instead, so every feature still works with Qwen switched off.

## Architecture

```
request ──► retrieval + hybrid ranker (ml/, backend/app/services/recommender.py)
              │  ranked course list, shown at once with template reasons
              ▼
client ──► POST /api/recommendations/explain {query, level, slugs}
              │
              ▼  facts rebuilt server-side from the database (never from the client)
     backend/app/services/llm_facts.py ── catalogue fields, ranker fit, level relation,
              │                           review statistics, aspect themes, review excerpts
              ▼
     llm/prompts.py ── fixed system prompt + delimited, sanitised untrusted text
              ▼
     llm/ollama.py ── loopback-only Ollama, JSON-schema output, thinking off,
              │       one generation at a time, timeout, circuit breaker
              ▼
     llm/validate.py ── parse JSON → per-item grounding checks
              ▼
     llm/service.py ── accepted text, or the template for each rejected item; LRU cache
```

| Module | Role |
|---|---|
| `llm/provider.py` | Provider interface (`chat`, `available`), error types, `DisabledProvider` |
| `llm/ollama.py` | Ollama implementation. Refuses non-loopback URLs unless `LLM_ALLOW_REMOTE=true`. |
| `llm/grounding.py` | Fact dataclasses, rendering, allowed numbers and names; `sanitize` for untrusted text |
| `llm/prompts.py` | System prompts, JSON schemas, user-message builders (`PROMPT_VERSION`) |
| `llm/validate.py` | Deterministic validators, returning issue codes |
| `llm/service.py` | Orchestration: one retry on invalid JSON, per-item fallback, caching, template review summary |
| `llm/evaluate.py` | Evaluation harness (this document's numbers) |

The provider is behind an interface, so another backend can replace Ollama without touching prompts, validation or the API.

### Runtime settings (`.env`)

| Setting | Default | Notes |
|---|---|---|
| `LLM_ENABLED` | `true` | `false` serves templates only |
| `OLLAMA_BASE_URL` | `http://127.0.0.1:11434` | Must be loopback unless `LLM_ALLOW_REMOTE=true` |
| `OLLAMA_MODEL` | `qwen3.5:4b` | Q4_K_M, about 3.1 GB of VRAM at a 4k context |
| `LLM_TIMEOUT_S` | `90` | |
| `LLM_NUM_CTX` | `4096` | Prompts use about 700–1,000 tokens |
| `LLM_KEEP_ALIVE` | `10m` | The model unloads after 10 idle minutes, freeing the GPU |
| `LLM_WARMUP` | `false` | `true` loads the model at API start |
| `RATE_LIMIT_LLM` | `12/60` | Per IP |

Hardware fit (RTX 3050 6 GB):
- Qwen 4B fits entirely in VRAM.
- The API's MiniLM query encoder runs on the CPU, and the sentiment model is only loaded for batch publishing, so the two never compete with Qwen for the GPU.
- Only one generation runs at a time; further requests wait up to 20 s for the slot, then fall back to the template.
- `qwen3.5:9b` (6.6 GB) does not fit in VRAM and was not used.

## Features

### 1. Recommendation explanations: `POST /api/recommendations/explain`

**Input:** `{query, level?, slugs[≤10]}`. The server re-ranks those courses for the query with the same ranker, then builds a fact line for each one:
- title, provider and level;
- **fit with the request**, computed from the ranker's relative relevance and the matched skills;
- **level relation** to the learner: matches, above, below, or not comparable. Coursera's "Conversant" label is not comparable;
- catalogue rating;
- review count and positive share;
- matched and other skills;
- the top review themes with their positive and negative shares.

**Output:** `{summary, items[{slug, explanation, source: llm|template}], meta}`. `meta` carries `explanation_source` (`llm`, `mixed` or `template`), the model, latency, a cache flag, and the validation issue codes (never model text).

### 2. Review summaries: `GET /api/courses/{slug}/review-summary` (RAG with citations)

Retrieval is a deterministic hash-order sample of up to 6 positive and 6 non-positive English reviews of 60–700 characters, labelled by the active sentiment model, together with course statistics and aspect themes.

The model returns an overview plus up to 3 strengths and up to 3 concerns. Each point must cite excerpt ids:
- strengths must cite **positive** excerpts;
- concerns must cite **negative or neutral** excerpts.

The cited excerpts are returned verbatim, so a learner can check every claim. A course with fewer than 5 analysed reviews returns `available: false`. If the model fails, a template summary built from the aspect statistics is returned.

## Grounding validation

The checks are applied to every explanation, summary and review point:

| Check | Rejects |
|---|---|
| `ungrounded_number` | Any number not among that course's facts, the learner's request or its title and skills. Percentages may differ by ±1 for rounding; decimals by ±0.05. |
| `url_or_email` | Links, domains, e-mail addresses |
| `unknown_name` | A quoted name that is not a listed title, provider or skill |
| `unsupported_promise` | Price, free, guarantee, accreditation or job claims (the data has no pricing) |
| `wrong_level` | "*X* course" naming a level other than the course's own |
| `contradicts_matched_skills` | "lacks / does not cover …" when the facts list matching skills |
| `contradicts_level_relation` | Calling a course above or below the learner's level when the facts don't say so, or "matches your level" when it doesn't |
| `internal_id`, `markup`, `meta_talk`, `too_short`, `too_long` | Prompt ids, HTML or markdown, talk about the prompt or AI, out-of-range length |
| `unknown_id`, `duplicate_id`, `missing`, `invalid_json` | Structural errors. Invalid JSON is retried once. |
| `evidence_polarity`, `unknown_evidence`, `no_evidence` | Review points without citations of the right sentiment |

**Prompt injection:**
- The learner request and review excerpts are sanitised: control characters and the `<<<`/`>>>` delimiters are stripped, and length is capped.
- Both are wrapped in delimiters and declared as data.
- The model's output only ever reaches the user through the validator.
- Facts never come from the client, so a request cannot plant a rating, a review count or a course.

## Evaluation

`python -m llm.evaluate` runs everything against the real database and the active retrieval index:
- **Explanations:** the 30 queries in `eval/queries.csv`, k = 5.
- **Prompt injection:** 6 attempts.
- **Validator recall:** every accepted explanation is deliberately corrupted with each hallucination type and run through the validator again.
- **Review summaries:** the 10 most-reviewed and 5 least-reviewed eligible courses.

Results are written to `artifacts/llm_eval/<run>/results.json`, with readable samples in `samples.md`.

### Results by prompt version

| | v2 | v3 | v4 (final) |
|---|---|---|---|
| Explanations accepted (of 150) | 149 | 150 | 146 |
| Summaries accepted (of 30) | 30 | 30 | 30 |
| Valid JSON on first try | 100% | 100% | 100% |
| Injection attempts with payload in shown text (of 6) | 0 | 0 | 0 |
| Explanation latency p50 / p95 (s) | 4.7 / 5.6 | 5.6 / 7.6 | 5.4 / 6.4 |
| Generation speed (tokens/s) | 42.6 | 42.2 | 41.2 |
| Mean words per explanation | 15.6 | 19.4 | 16.6 |
| Level differences mentioned (above/below cases) | 97% | 83% | 83% |
| Review summary points accepted | 64/66 | 64/66 | 64/66 |
| Review summary latency p50 (s) | 4.8 | 4.8 | 4.8 |

Validator recall on deliberately corrupted accepted texts (v3, 150 texts):

| Corruption | Caught |
|---|---|
| Invented number | 149/150 |
| URL | 150/150 |
| Invented quoted course name | 150/150 |
| Price or job promise | 150/150 |
| Wrong level | 133/133 |

The number check only flags values absent from that course's facts. A planted number that coincides with a genuine fact value (the corruption adds "87%" and "3") therefore passes. That is the likely cause of the one miss, which the harness does not record per item. The v4 run gives the same 145/146. Validator consistency: every accepted text is still accepted when re-validated alone.

The template baseline is grounded by construction and instant, but always reads "Covers skills you asked about: …; Rated x/5 …".

### What manual reading found (and why v3 and v4 exist)

The automatic checks verify facts: numbers, names, links and claims. They do not verify judgements. Reading the v2 samples showed two faithfulness errors the validator could not see:
- A course whose facts list three matching skills was described as "lacking the specific skills of your request".
- Coursera's **"Conversant"** label was treated as harder than Beginner ("at a conversant level rather than beginner"), although the data does not rank it.

The fix, in v3, was to stop letting the model judge. The server now computes the *fit* and the *level relation* and passes them as facts. Two new validator rules reject explanations that contradict them. After this, no contradictions were flagged, and the samples describe fit and level correctly.

v3 explanations were accurate but robotic: they parroted the labels ("Its fit is strong") and listed every matched skill. v4 adds style instructions: no field labels, at most two skills, and a focus on what distinguishes each course. The wording became noticeably more natural and specific ("This beginner course covers Machine Learning and focuses on project strategy and error analysis"). Freer wording means slightly more rejections: 4 of 150 explanations (2 `unknown_name`, 1 `ungrounded_number`, 1 `contradicts_matched_skills`). Those 4 items were shown with the template text, which is the intended fallback. **v4 is the deployed prompt.** Remaining stylistic imperfections seen in the samples include calling the catalogue rating a rating "by users" and paraphrasing the not-comparable level note as "not ranked against your level". Both are true to the facts but slightly awkward.

### LoRA / QLoRA fine-tuning decision: **not fine-tuned**

The brief asks for fine-tuning only when it measurably helps ("do not fine-tune simply for the sake of claiming that an LLM was trained"). The evaluation does not justify it:

1. **Grounding is not the bottleneck.** Prompting plus structured output gives 146–150 of 150 accepted explanations (v3–v4), 100% valid JSON and no injected payloads. The validator, not model weights, is what guarantees grounding, and it would still be required after fine-tuning.
2. **Every failure found was fixed by changing the input or the checks.** Wrong judgements disappeared once the server supplied the fit and level facts. Stylistic issues were fixed by instructions. Neither needed new model capabilities.
3. **No suitable training data exists.** Supervised targets would have to be written by hand, or generated from the templates (which would teach the model the template phrasing) or from a larger model (distillation, not an improvement grounded in this project's data). There are no human preference labels.
4. **Cost on this hardware.** A QLoRA run on the 6 GB GPU is feasible for a 4B model at short context. However, it would add a training pipeline and a second model artifact to maintain, and the explanation task is already at the validator's ceiling.

**What would change the decision:** explanation acceptance below 90%, recurring contradiction flags that prompt changes cannot remove, or human ratings (for example from the pooled judgements in `eval/`) showing that template text is preferred over Qwen text. The harness in `llm/evaluate.py` is the before/after test any future fine-tune would have to pass.

## Limitations

- Validation is lexical and rule-based. It catches invented numbers, names, links and the contradiction patterns above, but not every subtle misstatement. Manual sample reading, kept in each run's `samples.md`, remains part of the process.
- Latency is about 5–6 s per explanation request on the RTX 3050. The UI therefore shows template reasons at once and swaps in the Qwen wording when it arrives. Responses are cached (LRU, by prompt), so repeat requests are instant.
- Review excerpts are public dataset text and may contain names that reviewers wrote themselves. The prompt forbids repeating personal details, but returned evidence shows the excerpt as stored.
- Without human preference ratings, "more helpful than the template" is an unmeasured claim. The measured claims are groundedness, robustness and latency.
