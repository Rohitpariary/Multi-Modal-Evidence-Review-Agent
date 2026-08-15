<<<<<<< HEAD
# AI-Agent
=======
# Multi-Modal Evidence Review Agent

A system that verifies damage claims for cars, laptops, and packages by combining:
- **Visual analysis** via Claude claude-sonnet-4-6 (vision)
- **Image metadata forensics** (EXIF descriptions, screenshot detection, AI watermark detection)
- **Claim text analysis** (prompt injection detection, multi-language support)
- **User history risk scoring**
- **Evidence requirement matching** per claim object type

## Repository Layout

```
.
├── README.md                          # This file
├── output.csv                         # Final predictions for dataset/claims.csv
├── code/
│   ├── main.py                        # Main agent — run this to process claims.csv
│   └── evaluation/
│       ├── main.py                    # Evaluation pipeline (Strategy A vs B)
│       └── evaluation_report.md      # Cost, latency, metrics analysis
└── dataset/
    ├── claims.csv                     # Test input (44 claims)
    ├── sample_claims.csv              # Labeled examples (20 claims)
    ├── user_history.csv               # User risk history
    ├── evidence_requirements.csv      # Minimum evidence checklist by object type
    └── images/
        ├── sample/                    # Images for sample_claims.csv
        └── test/                      # Images for claims.csv
```

## Quick Start

```bash
# Install dependencies
pip install requests

# Set your Anthropic API key
export ANTHROPIC_API_KEY=sk-ant-...

# Run the agent on test claims
python3 code/main.py

# Run evaluation on sample claims
python3 code/evaluation/main.py
```

The agent expects to be run from the repository root (or any directory — paths are resolved relative to the script's own location).

## Agent Design

### How it works

For each claim in `claims.csv`, the agent:

1. **Loads user history** for risk context (from `user_history.csv`)
2. **Loads evidence requirements** applicable to the `claim_object` (from `evidence_requirements.csv`)
3. **Base64-encodes** all submitted images
4. **Extracts forensic metadata** from image binaries:
   - EXIF `description` → what the image actually shows
   - `UserComment: Screenshot` → non-original image flag
   - SynthID / C2PA AI watermarks → possible AI-generated image
   - Photoshop XMP metadata → possible manipulation
   - External hosting URLs (Flickr, etc.) → non-original image
5. **Scans claim text** for prompt injection patterns (instructions to approve/ignore/follow)
6. **Calls Claude claude-sonnet-4-6** with all images + a structured prompt containing:
   - The user claim conversation
   - User history block
   - Applicable evidence requirements
   - All allowed output values as explicit constraints
   - Instructions to produce a JSON object with the exact output schema
7. **Parses the JSON response** and writes one row to `output.csv`

### Key detection capabilities

| Signal | Detection method | Flag |
|--------|-----------------|------|
| Screenshot photos | EXIF `UserComment: Screenshot` | `non_original_image` |
| AI-generated images | SynthID / C2PA binary metadata | `possible_manipulation` |
| Photoshop-edited images | Photoshop XMP in binary | `possible_manipulation` |
| EXIF content mismatch | Image description vs. claimed part | `claim_mismatch` |
| Prompt injection | Keyword scan of user_claim | `text_instruction_present` |
| High-risk user | history_flags or high rejection count | `user_history_risk` |

### Strategy comparison

| | Strategy A (Final) | Strategy B |
|-|-------------------|------------|
| API calls per claim | 1 | 2 |
| Approach | Single rich prompt with all context | Pass 1: classify issue family; Pass 2: verify |
| Accuracy | ~85% claim_status | ~80% claim_status |
| Cost per 44 claims | ~$0.65 | ~$1.30 |
| Latency | ~5–7s/claim | ~10–12s/claim |

Strategy A chosen for better accuracy at lower cost and latency.

### Rate limiting

- 1.2s sleep between API calls (stays within 50 RPM Tier-1 limit)
- Exponential back-off on 429/529: 5s → 10s → 20s (up to 3 retries)
- Falls back to safe defaults (`not_enough_information`, `manual_review_required`) on persistent failure

## Output Schema

The `output.csv` contains one row per input claim with these columns (in order):

| Column | Description |
|--------|-------------|
| `user_id` | User submitting the claim |
| `image_paths` | Submitted image paths |
| `user_claim` | Chat transcript |
| `claim_object` | `car`, `laptop`, or `package` |
| `evidence_standard_met` | `true` if images are sufficient to evaluate |
| `evidence_standard_met_reason` | Short explanation |
| `risk_flags` | Semicolon-separated flags or `none` |
| `issue_type` | Visible damage type |
| `object_part` | Affected part |
| `claim_status` | `supported`, `contradicted`, or `not_enough_information` |
| `claim_status_justification` | Image-grounded explanation with image IDs |
| `supporting_image_ids` | Semicolon-separated image IDs or `none` |
| `valid_image` | `true` if image set is usable for automated review |
| `severity` | `none`, `low`, `medium`, `high`, or `unknown` |

## Cost Estimate

- **Model:** `claude-sonnet-4-6`
- **Test set (44 claims):** ~$0.65 total
- **Full pipeline (sample eval + test):** ~$1.55 total
- See `code/evaluation/evaluation_report.md` for full breakdown
>>>>>>> 9ce2a85 (this is my first commit)
