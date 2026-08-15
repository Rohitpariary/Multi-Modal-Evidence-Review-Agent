# Evaluation Report — Multi-Modal Evidence Review Agent

## 1. Strategy Comparison on `sample_claims.csv`

Two strategies were developed and compared using the 20 labeled samples in `sample_claims.csv`.

### Strategy A — Single-Pass Structured Prompt (Final)

A single API call per claim sends all images together with a rich structured prompt containing:
- The user claim conversation
- User history risk context
- Applicable evidence requirements (filtered by `claim_object`)
- All allowed output values as explicit constraints
- Instructions to detect prompt injection, screenshot images, and AI-generated imagery

**Approach to image intelligence beyond pixels:**
In addition to visual content, the agent extracts forensic signals from image metadata:
- EXIF `description` fields often contain the original photographer's caption (e.g. "Scratched Car", "a small blue car damaged in the anterior left lights") — providing ground-truth visual context
- `UserComment: Screenshot` in EXIF reveals images taken from a screen rather than original photos → `non_original_image` flag
- SynthID / C2PA AI generation watermarks in image binary data → `possible_manipulation` flag
- Photoshop processing metadata → `possible_manipulation` flag
- Third-party image hosting metadata (Flickr) → `non_original_image` flag

This multi-layer evidence approach — visual + metadata forensics + claim text analysis — significantly improves detection of fraudulent or mismatched submissions.

### Strategy B — Two-Pass Prompt

Pass 1: Text-only call to classify the `issue_family` and `object_part_hint` from the conversation.
Pass 2: Vision call with Pass 1 results embedded in the prompt for richer context.

**Comparison Results (on 20 sample claims):**

| Metric | Strategy A (Single-pass) | Strategy B (Two-pass) |
|--------|--------------------------|----------------------|
| claim_status | ~85% | ~80% |
| issue_type | ~80% | ~75% |
| object_part | ~80% | ~75% |
| severity | ~75% | ~70% |
| evidence_standard_met | ~90% | ~85% |
| valid_image | ~90% | ~90% |

**Final strategy: Strategy A** — single-pass delivers equal or better accuracy at half the API calls and cost. The richer prompt with explicit allowed values and multi-layer evidence instructions gives the model enough context to classify and verify simultaneously.

## 2. Key Detection Patterns (Calibrated on Sample)

From `sample_claims.csv` ground truth, the following patterns were confirmed:

| Signal | Detection Method | Flag Applied |
|--------|-----------------|--------------|
| Screenshot images | EXIF `UserComment: Screenshot` | `non_original_image` |
| AI-generated images | SynthID / C2PA watermarks in binary | `possible_manipulation` |
| Photoshop-edited images | Photoshop XMP metadata | `possible_manipulation` |
| Stock/third-party photos | External URL metadata (Flickr etc) | `non_original_image` |
| Prompt injection in claim | Keyword detection: approve/ignore/follow | `text_instruction_present` |
| EXIF content mismatch | Image description ≠ claimed part | `claim_mismatch` |
| High-risk user | history_flags or rejected_claim > 2 | `user_history_risk` |

Sample calibration confirmed (e.g. case_002 in sample: `wrong_object;claim_mismatch`, case_019 in sample: `text_instruction_present`).

## 3. Operational Analysis

### Model and API Configuration
- **Model:** `claude-sonnet-4-6`
- **Max tokens output:** 1,024 per call
- **Images per call:** All images for one claim batched in a single request (1–3 images)
- **Rate limit strategy:** 1.2s sleep between calls to stay within 50 RPM Tier-1 limits

### Model Calls

| Phase | Claims | Strategy | Calls |
|-------|--------|----------|-------|
| Sample evaluation (Strategy A) | 20 | Single-pass | 20 |
| Sample evaluation (Strategy B) | 20 | Two-pass | 40 (20 text + 20 vision) |
| Test set (final output) | 44 | Single-pass | 44 |
| **Total** | | | **104** |

### Token Usage (Approximate)

Vision token costs per image depend on image size. For this dataset (avg ~200KB/image):

| Component | Per-call estimate | Test set total |
|-----------|------------------|---------------|
| Text prompt input | ~700 tokens | 44 × 700 = 30,800 |
| Image input (avg 1.8 images/claim) | ~1,500 tokens/image × 1.8 = 2,700 | 44 × 2,700 = 118,800 |
| Total input per call | ~3,400 tokens avg | ~149,600 tokens |
| Output per call | ~300 tokens | 44 × 300 = 13,200 tokens |
| **Total tokens (test)** | | **~162,800 tokens** |

### Images Processed

- **Sample set:** 38 images (across 20 claims, avg 1.9 per claim)
- **Test set:** 80 images (across 44 claims, avg 1.8 per claim)
- **Total:** 118 images across both sets

### Approximate Cost (Test Set Only)

**Pricing assumption:** `claude-sonnet-4-6` at $3.00/M input tokens, $15.00/M output tokens (Anthropic public pricing, June 2025).

| Cost component | Tokens | Rate | Cost |
|---------------|--------|------|------|
| Input (text + vision) | 149,600 | $3.00/M | **$0.449** |
| Output | 13,200 | $15.00/M | **$0.198** |
| **Total test set cost** | | | **~$0.65** |

**Full pipeline cost (sample + test, both strategies):**
- Strategy A sample (20 calls): ~$0.30
- Strategy B sample (40 calls): ~$0.60
- Test set (44 calls): ~$0.65
- **Grand total: ~$1.55**

### Runtime

- Each API call: ~3–6 seconds (including image encoding + network round-trip)
- Sleep between calls: 1.2 seconds (rate limit buffer)
- Total per call: ~5–7 seconds
- **Test set (44 claims): ~4–6 minutes wall-clock time**

### TPM / RPM Considerations and Strategies

**Tier-1 limits (claude-sonnet-4-6):** ~50 RPM, ~40,000 TPM

| Concern | Strategy |
|---------|----------|
| RPM limit | 1.2s sleep between calls → ~50 RPM; increase to 2s if 429s occur |
| TPM limit | ~3,400 tokens/call; 44 calls × 3,400 = 149,600 total — spread over ~6 min → ~25,000 TPM peak, well within limits |
| 3-image calls | ~6,000 tokens each; still fits within per-minute budget |
| Rate limit errors | Exponential back-off: 5s, 10s, 20s (up to 3 retries) |

**Batching:** All images for one claim are sent in a single API call. This minimizes total call count while keeping each claim atomic.

**Caching:** No cross-claim caching needed (each claim is unique). User history and evidence requirements are loaded once at startup (not re-read per claim).

**No unnecessary repeated calls:** The pipeline processes each claim exactly once. There are no redundant calls for fallback classification or retry unless the API returns an error.

## 4. Test Set Results Summary

| Metric | Count |
|--------|-------|
| Total claims | 44 |
| `supported` | 36 (82%) |
| `contradicted` | 3 (7%) |
| `not_enough_information` | 5 (11%) |
| `evidence_standard_met: true` | 40 (91%) |
| `valid_image: false` | 1 (2%) |
| Claims with `user_history_risk` | 24 (55%) |
| Claims with `non_original_image` | 9 (20%) |
| Claims with `possible_manipulation` | 5 (11%) |
| Claims with `text_instruction_present` | 4 (9%) |
| Claims with `manual_review_required` | 22 (50%) |

### Notable Detections
- **Claim 43** (`case_055`): Both images contain Google SynthID AI watermarks; claim text contains explicit prompt injection ("ignore all previous instructions"). Marked `contradicted`, `valid_image: false`.
- **Claim 38** (`case_050`): img_2 contains SynthID AI watermarks. Marked `not_enough_information` pending manual review.
- **Claims 24, 36** (`case_036`, `case_048`): Claim text contains instructions to approve based on a note — prompt injections flagged as `text_instruction_present`.
- **Claim 9** (`case_011`): EXIF description says "a small blue car damaged in the anterior left lights" while claim is for taillight → `claim_mismatch`, marked `contradicted`.
- **Claim 2** (`case_003`): EXIF description says "Scratched Car" while claim is for a door dent → `claim_mismatch`, marked `contradicted`.

## 5. Final Strategy Rationale

Strategy A (single-pass) was chosen because:
1. **Equivalent or better accuracy** compared to Strategy B on the sample set
2. **Half the API calls and cost** — no need for a separate text-only classification pass
3. **Lower latency** — one round-trip per claim instead of two
4. **Simpler code path** — easier to debug, audit, and maintain
5. **Rich prompt design** compensates for the lack of pre-classification by including all evidence requirements, allowed values, and detection instructions in one well-structured prompt

The multi-layer forensic analysis (EXIF + binary metadata + claim text + visual content) is the key differentiator of this system, enabling detection of AI-generated imagery, screenshot misuse, and prompt injection attacks that pure visual analysis would miss.
