#!/usr/bin/env python3
"""Fix visual weight path mapping in Qwen3VL hf_to_vllm_mapper.

Background:
  Qwen3.6-NVFP4-heretic stores visual encoder weights under
  `model.language_model.visual.*` (333 keys) — the same nesting used by
  the original multimodal architecture before prefix-stripping.
  However, vLLM's Qwen3VLForConditionalGeneration expects visual weights
  at top-level `visual.*` (no `language_model.` wrapper).

  The original `hf_to_vllm_mapper.orig_to_new_prefix` contains:
      "model.language_model.": "language_model.model."
  This maps `model.language_model.visual.*` → `language_model.model.visual.*`
  (WRONG — nests visual under language_model.model instead of top-level visual).

  Result: ALL 333 visual weights "skip loading" → image_url requests crash.

Fix:
  Add an explicit mapping for the visual path:
      "model.language_model.visual.": "visual."
  This must appear BEFORE the generic `model.language_model.` entry so it
  is matched first. Without this, the generic entry captures visual keys
  and sends them to `language_model.model.visual.*`.

Why the generic mapping is wrong for visual:
  For most keys, `model.language_model.X.*` → `language_model.model.X.*` is correct
  (e.g. `model.language_model.layers.0.attention.wq_proj` → `language_model.model.layers.0.attention.wq_proj`).
  But visual is a special case — it lives directly under `self.visual`, not under
  `self.language_model.model.visual`.

Idempotent — safe to run multiple times.
"""
import sys
from pathlib import Path

# Check both in-container and local paths
CANDIDATES = [
    Path("/usr/local/lib/python3.12/dist-packages/vllm/model_executor/models/qwen3_vl.py"),
    Path("qwen3_vl.py"),  # for local patch
]

TARGET = None
for c in CANDIDATES:
    if c.exists():
        TARGET = c
        break

if TARGET is None:
    print(f"[patch_visual_weight_mapping] No target found, tried: {CANDIDATES}", file=sys.stderr)
    sys.exit(1)

src = TARGET.read_text()

# Idempotency guard
if '"model.language_model.visual.": "visual."' in src:
    print(f"[{TARGET.name}] already applied")
    sys.exit(0)

# Anchor: the generic visual mapping line. We insert after this line.
# Original line 1622 (within WeightsMapper):
#     "model.visual.": "visual.",
# We need to add:
#     "model.language_model.visual.": "visual.",
# IMMEDIATELY after it (within the orig_to_new_prefix dict).

OLD_BLOCK = (
    '            "model.visual.": "visual.",'
)

NEW_BLOCK = (
    '            "model.visual.": "visual.",\n'
    '            "model.language_model.visual.": "visual.",'
)

if OLD_BLOCK not in src:
    raise RuntimeError(
        f"Anchor not found in {TARGET}.\n"
        "vLLM qwen3_vl.py layout may have changed — re-inspect with:\n"
        f"  grep -n 'model.visual' {TARGET}"
    )

new_src = src.replace(OLD_BLOCK, NEW_BLOCK, 1)
TARGET.write_text(new_src)
print(f"[patch_visual_weight_mapping] applied visual weight mapping fix in {TARGET}")
