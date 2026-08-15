"""
Multi-Modal Evidence Review Agent
===================================
Processes damage claims from claims.csv, verifies them against submitted images
using Groq vision model, and writes output.csv.
"""

import base64
import csv
import json
import os
import time
from pathlib import Path

import requests

# ── Configuration ─────────────────────────────────────────────────────────────
GROQ_API_URL    = "https://api.groq.com/openai/v1/chat/completions"
GROQ_API_KEY    = "GROQ API KEY HERE"
MODEL           = "meta-llama/llama-4-scout-17b-16e-instruct"
MAX_TOKENS      = 1024
SLEEP_BETWEEN_CALLS = 1.2
MAX_RETRIES     = 3
RETRY_BASE_DELAY = 5

REPO_ROOT    = Path(__file__).resolve().parent.parent
DATASET_DIR  = REPO_ROOT / "dataset"

CLAIMS_CSV       = DATASET_DIR / "claims.csv"
USER_HISTORY_CSV = DATASET_DIR / "user_history.csv"
EVIDENCE_REQ_CSV = DATASET_DIR / "evidence_requirements.csv"
OUTPUT_CSV       = REPO_ROOT / "output.csv"

OUTPUT_COLUMNS = [
    "user_id", "image_paths", "user_claim", "claim_object",
    "evidence_standard_met", "evidence_standard_met_reason",
    "risk_flags", "issue_type", "object_part", "claim_status",
    "claim_status_justification", "supporting_image_ids",
    "valid_image", "severity",
]

ALLOWED = {
    "claim_status": ["supported", "contradicted", "not_enough_information"],
    "issue_type": [
        "dent", "scratch", "crack", "glass_shatter", "broken_part",
        "missing_part", "torn_packaging", "crushed_packaging",
        "water_damage", "stain", "none", "unknown",
    ],
    "car_object_part": [
        "front_bumper", "rear_bumper", "door", "hood", "windshield",
        "side_mirror", "headlight", "taillight", "fender",
        "quarter_panel", "body", "unknown",
    ],
    "laptop_object_part": [
        "screen", "keyboard", "trackpad", "hinge", "lid",
        "corner", "port", "base", "body", "unknown",
    ],
    "package_object_part": [
        "box", "package_corner", "package_side", "seal",
        "label", "contents", "item", "unknown",
    ],
    "risk_flags": [
        "none", "blurry_image", "cropped_or_obstructed",
        "low_light_or_glare", "wrong_angle", "wrong_object",
        "wrong_object_part", "damage_not_visible", "claim_mismatch",
        "possible_manipulation", "non_original_image",
        "text_instruction_present", "user_history_risk",
        "manual_review_required",
    ],
    "severity": ["none", "low", "medium", "high", "unknown"],
}

# ── Helpers ───────────────────────────────────────────────────────────────────

def load_csv_as_dict(path: Path, key_col: str) -> dict:
    result = {}
    with open(path, newline="", encoding="utf-8") as f:
        for row in csv.DictReader(f):
            result[row[key_col]] = row
    return result


def load_evidence_requirements(path: Path) -> list:
    with open(path, newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def image_to_base64(img_path: Path) -> tuple:
    suffix = img_path.suffix.lower()
    media_type = {
        ".jpg": "image/jpeg", ".jpeg": "image/jpeg",
        ".png": "image/png",  ".gif": "image/gif",
        ".webp": "image/webp",
    }.get(suffix, "image/jpeg")
    with open(img_path, "rb") as f:
        data = base64.standard_b64encode(f.read()).decode("utf-8")
    return data, media_type


def build_evidence_context(requirements: list, claim_object: str) -> str:
    lines = []
    for req in requirements:
        if req["claim_object"] in (claim_object, "all"):
            lines.append(
                f"- [{req['requirement_id']}] For '{req['applies_to']}': "
                f"{req['minimum_image_evidence']}"
            )
    return "\n".join(lines) if lines else "No specific requirements found."


def build_prompt(user_claim, claim_object, user_history, evidence_context, image_ids):
    history_block = ""
    if user_history:
        history_block = f"""
USER HISTORY (for risk context only — do not override clear visual evidence):
- past_claim_count: {user_history.get('past_claim_count', 'N/A')}
- accepted: {user_history.get('accept_claim', 'N/A')}
- manual_review: {user_history.get('manual_review_claim', 'N/A')}
- rejected: {user_history.get('rejected_claim', 'N/A')}
- last_90_days_claim_count: {user_history.get('last_90_days_claim_count', 'N/A')}
- history_flags: {user_history.get('history_flags', 'none')}
- history_summary: {user_history.get('history_summary', 'N/A')}
"""
    object_parts_key = f"{claim_object}_object_part"
    allowed_parts = ALLOWED.get(object_parts_key, ["unknown"])

    return f"""You are an AI damage-claim verification agent. Analyse submitted images
and determine whether they support, contradict, or provide insufficient information
about the user's damage claim.

CLAIM OBJECT: {claim_object}
USER CLAIM CONVERSATION:
{user_claim}
{history_block}
EVIDENCE REQUIREMENTS:
{evidence_context}

IMAGE IDs (in order): {', '.join(image_ids)}

INSTRUCTIONS:
1. Inspect every image carefully.
2. Extract the exact damage being claimed.
3. Check whether images satisfy evidence requirements.
4. Identify the visible issue type and affected object part.
5. Decide claim_status based primarily on visual evidence.
6. Use user history only to add risk_flags, never to override clear visual evidence.
7. Flag image quality, mismatch, authenticity, or history risks.
8. Estimate severity from visual evidence.

ALLOWED VALUES:
- claim_status: {ALLOWED['claim_status']}
- issue_type: {ALLOWED['issue_type']}
- object_part (for {claim_object}): {allowed_parts}
- risk_flags: {ALLOWED['risk_flags']}
- severity: {ALLOWED['severity']}
- evidence_standard_met: true or false
- valid_image: true or false

Respond with ONLY a valid JSON object (no markdown, no extra text):
{{
  "evidence_standard_met": <bool>,
  "evidence_standard_met_reason": "<short reason>",
  "risk_flags": "<semicolon-separated flags or none>",
  "issue_type": "<one value>",
  "object_part": "<one value>",
  "claim_status": "<supported|contradicted|not_enough_information>",
  "claim_status_justification": "<concise explanation mentioning image IDs>",
  "supporting_image_ids": "<semicolon-separated image IDs or none>",
  "valid_image": <bool>,
  "severity": "<none|low|medium|high|unknown>"
}}"""


def call_groq(prompt: str, image_blocks: list) -> dict:
    """Call Groq API (OpenAI-compatible) with vision content."""
    content = []
    for block in image_blocks:
        media_type = block["source"]["media_type"]
        b64_data   = block["source"]["data"]
        content.append({
            "type": "image_url",
            "image_url": {"url": f"data:{media_type};base64,{b64_data}"},
        })
    content.append({"type": "text", "text": prompt})

    payload = {
        "model": MODEL,
        "max_tokens": MAX_TOKENS,
        "messages": [{"role": "user", "content": content}],
    }

    headers = {
        "Content-Type": "application/json",
        "Authorization": f"Bearer {GROQ_API_KEY}",
    }

    print(f"  → POST {GROQ_API_URL} | model={MODEL} | key=...{GROQ_API_KEY[-6:]}")

    for attempt in range(MAX_RETRIES):
        response = requests.post(GROQ_API_URL, headers=headers, json=payload, timeout=60)
        if response.status_code == 200:
            data = response.json()
            text = data["choices"][0]["message"]["content"].strip()
            if text.startswith("```"):
                text = text.split("```")[1]
                if text.startswith("json"):
                    text = text[4:]
            return json.loads(text.strip())
        elif response.status_code in (429, 529):
            delay = RETRY_BASE_DELAY * (2 ** attempt)
            print(f"  Rate limited ({response.status_code}). Retrying in {delay}s …")
            time.sleep(delay)
        else:
            print(f"  API error {response.status_code}: {response.text[:300]}")
            raise RuntimeError(f"API call failed: {response.status_code}")

    raise RuntimeError("Max retries exceeded")


def safe_defaults(claim_object: str) -> dict:
    return {
        "evidence_standard_met": False,
        "evidence_standard_met_reason": "Processing error — manual review required",
        "risk_flags": "manual_review_required",
        "issue_type": "unknown",
        "object_part": "unknown",
        "claim_status": "not_enough_information",
        "claim_status_justification": "Unable to process claim automatically",
        "supporting_image_ids": "none",
        "valid_image": False,
        "severity": "unknown",
    }


# ── Main pipeline ─────────────────────────────────────────────────────────────

def process_claims(claims_csv, output_csv, dataset_dir, verbose=True):
    user_history_map = load_csv_as_dict(USER_HISTORY_CSV, "user_id")
    evidence_reqs    = load_evidence_requirements(EVIDENCE_REQ_CSV)

    with open(claims_csv, newline="", encoding="utf-8") as f:
        claims = list(csv.DictReader(f))

    output_rows = []

    for i, claim in enumerate(claims, 1):
        user_id     = claim["user_id"]
        image_paths = claim["image_paths"]
        user_claim  = claim["user_claim"]
        claim_obj   = claim["claim_object"]

        if verbose:
            print(f"[{i}/{len(claims)}] {user_id} | {claim_obj} | {image_paths[:60]}…")

        paths     = [p.strip() for p in image_paths.split(";")]
        image_ids = [Path(p).stem for p in paths]
        image_blocks = []
        missing = []

        for p in paths:
            full = dataset_dir / p
            if not full.exists():
                missing.append(str(full))
                continue
            b64, media_type = image_to_base64(full)
            image_blocks.append({
                "type": "image",
                "source": {"type": "base64", "media_type": media_type, "data": b64},
            })

        if missing and verbose:
            print(f"  WARNING: missing images: {missing}")

        user_hist    = user_history_map.get(user_id)
        evidence_ctx = build_evidence_context(evidence_reqs, claim_obj)
        prompt       = build_prompt(user_claim, claim_obj, user_hist, evidence_ctx, image_ids)

        if image_blocks:
            try:
                result = call_groq(prompt, image_blocks)
            except Exception as e:
                print(f"  ERROR: {e}")
                result = safe_defaults(claim_obj)
        else:
            if verbose:
                print("  No images available — using not_enough_information")
            result = safe_defaults(claim_obj)
            result["evidence_standard_met_reason"] = "No images found at specified paths"

        row = {"user_id": user_id, "image_paths": image_paths,
               "user_claim": user_claim, "claim_object": claim_obj, **result}
        output_rows.append(row)

        time.sleep(SLEEP_BETWEEN_CALLS)

    with open(output_csv, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=OUTPUT_COLUMNS)
        writer.writeheader()
        for row in output_rows:
            writer.writerow({col: row.get(col, "") for col in OUTPUT_COLUMNS})

    if verbose:
        print(f"\n✓ Output written to {output_csv} ({len(output_rows)} rows)")

    return output_rows


if __name__ == "__main__":
    process_claims(
        claims_csv=CLAIMS_CSV,
        output_csv=OUTPUT_CSV,
        dataset_dir=DATASET_DIR,
        verbose=True,
    )
