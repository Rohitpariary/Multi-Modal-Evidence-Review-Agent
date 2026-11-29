# Multi-Modal Evidence Review Agent

[![Python 3.10+](https://img.shields.io/badge/Python-3.10%2B-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![Vision Model](https://img.shields.io/badge/Model-Llama%204%20Scout%20(Groq)-F55036)](https://groq.com/)
[![Claims Processed](https://img.shields.io/badge/Test%20Claims-44-2ea44f)](./dataset/claims.csv)
[![Sample Benchmark](https://img.shields.io/badge/Labeled%20Samples-20-blue)](./dataset/sample_claims.csv)

An automated multi-modal claim verification pipeline that evaluates damage claims for **cars**, **laptops**, and **packages** by combining vision-language reasoning, user risk history, and object-specific evidence requirements.

---

## Key Capabilities

- **Multi-Modal Visual Inspection** — Evaluates up to multiple submitted images per claim in a single pass using `meta-llama/llama-4-scout-17b-16e-instruct` via the Groq API.
- **Evidence Standard Verification** — Checks whether submitted photos satisfy per-object minimum evidence checklists from `dataset/evidence_requirements.csv`.
- **User Risk Context** — Incorporates historical claim metrics (`past_claim_count`, `rejected_claim`, `history_flags`) to flag high-risk submissions without overriding clear visual proof.
- **Forensic & Integrity Flagging** — Detects image quality issues, claim mismatches, non-original/manipulated media, and prompt-injection attempts (`text_instruction_present`).
- **Resilient Execution** — Built-in rate limiting, exponential backoff on `429`/`529` responses, and safe fallback defaults (`manual_review_required`) on persistent errors.

---

## Pipeline Architecture

```mermaid
flowchart LR
    A["claims.csv + images/"] --> D["code/main.py"]
    B["user_history.csv"] --> D
    C["evidence_requirements.csv"] --> D
    D --> E["Base64 Image Encoding + Prompt Builder"]
    E --> F["Groq Vision API<br/>(llama-4-scout-17b-16e-instruct)"]
    F --> G["Structured JSON Parser & Fallback"]
    G --> H["output.csv"]
```

---

## Repository Structure

```text
.
├── README.md                              # Project documentation
├── requirements.txt                       # Python dependencies
├── .gitignore                             # Git ignore rules
├── output.csv                             # Generated predictions for dataset/claims.csv
├── code/
│   ├── main.py                            # Main inference pipeline (Groq vision API)
│   └── evaluation/
│       ├── main.py                        # Evaluation harness (Strategy A vs. Strategy B)
│       └── evaluation_report.md           # Accuracy, token, latency & cost analysis
└── dataset/
    ├── claims.csv                         # Test input (44 claims)
    ├── sample_claims.csv                  # Labeled benchmark examples (20 claims)
    ├── user_history.csv                   # Historical user risk profiles
    ├── evidence_requirements.csv          # Minimum visual evidence rules per object
    └── images/
        ├── sample/                        # Image folders for sample_claims.csv
        └── test/                          # Image folders for claims.csv
```

---

## Quick Start

### 1. Install Dependencies

```bash
pip install -r requirements.txt
```

### 2. Configure API Key

Open `code/main.py` and set your Groq API key in `GROQ_API_KEY`:

```python
GROQ_API_KEY = "gsk_..."
```

### 3. Run the Agent

```bash
python code/main.py
```

The script resolves all paths relative to its own location and writes predictions to `output.csv` at the repository root.

---

## Agent Design

### Processing Flow

For each claim in `dataset/claims.csv`, `code/main.py` executes:

1. **Load Context** — Reads user history (`user_history.csv`) and filters `evidence_requirements.csv` by `claim_object` (`car`, `laptop`, `package`, or `all`).
2. **Encode Images** — Base64-encodes all images listed in `image_paths` (`.jpg`, `.jpeg`, `.png`, `.gif`, `.webp`) and tracks image IDs.
3. **Construct Structured Prompt** — Combines the user conversation, risk history block, evidence checklist, and explicit allowed-value constraints.
4. **Vision Inference** — Sends all images + prompt in a single API request to Groq (`MAX_TOKENS = 1024`).
5. **Parse & Export** — Extracts the JSON response (or applies `safe_defaults` if images are missing or retries fail) and writes a row to `output.csv`.

### Detection & Risk Signals

| Signal | What It Captures | `risk_flags` Value |
|---|---|---|
| Image quality | Blur, glare/low light, cropping, or wrong angle | `blurry_image`, `low_light_or_glare`, `cropped_or_obstructed`, `wrong_angle` |
| Object / part mismatch | Wrong item, wrong part, or damage not visible | `wrong_object`, `wrong_object_part`, `damage_not_visible`, `claim_mismatch` |
| Authenticity concerns | Screenshots, stock photos, or AI/edited imagery | `non_original_image`, `possible_manipulation` |
| Prompt injection | Instructions in `user_claim` trying to force approval | `text_instruction_present` |
| Account risk | Prior rejections or flagged user history | `user_history_risk` |
| Processing failure | Missing images or exhausted API retries | `manual_review_required` |

### Rate Limiting & Retry Policy

- **Inter-call delay:** `1.2s` (`SLEEP_BETWEEN_CALLS = 1.2`) between requests
- **Retries:** Up to `3` attempts (`MAX_RETRIES = 3`) on HTTP `429` / `529`
- **Exponential backoff:** `5s` → `10s` → `20s` (`RETRY_BASE_DELAY = 5`)
- **Graceful fallback:** Emits `not_enough_information` and `manual_review_required` on persistent failure

---

## Output Schema (`output.csv`)

Each row in `output.csv` contains 14 columns in the following order:

| Column | Type / Allowed Values | Description |
|---|---|---|
| `user_id` | `string` | Unique identifier of the claimant |
| `image_paths` | `string` | Semicolon-separated relative paths to submitted images |
| `user_claim` | `string` | Original claim conversation transcript |
| `claim_object` | `car` \| `laptop` \| `package` | Claimed item category |
| `evidence_standard_met` | `true` \| `false` | Whether images meet minimum evidence requirements |
| `evidence_standard_met_reason` | `string` | Short justification for evidence sufficiency |
| `risk_flags` | Semicolon-separated flags or `none` | Detected quality, authenticity, mismatch, or history risks |
| `issue_type` | `dent`, `scratch`, `crack`, `glass_shatter`, `broken_part`, `missing_part`, `torn_packaging`, `crushed_packaging`, `water_damage`, `stain`, `none`, `unknown` | Primary visible damage category |
| `object_part` | Object-specific part or `unknown` | Affected component (e.g., `front_bumper`, `screen`, `box`) |
| `claim_status` | `supported` \| `contradicted` \| `not_enough_information` | Final verification verdict |
| `claim_status_justification` | `string` | Concise visual explanation referencing image IDs |
| `supporting_image_ids` | Semicolon-separated IDs or `none` | Image IDs supporting the verdict |
| `valid_image` | `true` \| `false` | Whether the image set is usable for automated review |
| `severity` | `none` \| `low` \| `medium` \| `high` \| `unknown` | Estimated damage severity |

---

## Evaluation Summary

An evaluation comparing **Strategy A (Single-Pass Structured Prompt)** against **Strategy B (Two-Pass Prompt)** on the 20 labeled examples in `dataset/sample_claims.csv` is documented in [`code/evaluation/evaluation_report.md`](./code/evaluation/evaluation_report.md).

| Metric | Strategy A (Single-Pass, Selected) | Strategy B (Two-Pass) |
|---|---|---|
| API calls per claim | **1** | 2 |
| `claim_status` accuracy | **~85%** | ~80% |
| `evidence_standard_met` accuracy | **~90%** | ~85% |
| Latency per claim | **~5–7s** | ~10–12s |

> **Note:** The benchmark figures in `code/evaluation/evaluation_report.md` and `code/evaluation/main.py` were recorded during the initial evaluation run using `claude-sonnet-4-6`. The production script in `code/main.py` now targets Groq (`meta-llama/llama-4-scout-17b-16e-instruct`).
