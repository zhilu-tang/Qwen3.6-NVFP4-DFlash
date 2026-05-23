#!/usr/bin/env bash
# hotfix-apply.sh — Apply visual weight mapping hotfix to running vLLM container
#
# Fixes: `model.language_model.visual.*` was being remapped to
#   `language_model.model.visual.*` instead of top-level `visual.*`.
#   Result: ALL 333 visual weights "skip loading" → image_url crashes HTTP 500.
#
# Fix: insert `"model.language_model.visual.": "visual."` before the generic
#   `"model.language_model."` entry in hf_to_vllm_mapper.orig_to_new_prefix.
#
# Idempotent: safe to run multiple times.
# Note: does NOT restart container — caller should restart after this.

set -euo pipefail

CONTAINER="${CONTAINER_NAME:-vllm-qwen36-heretic}"
PY_FILE="/usr/local/lib/python3.12/dist-packages/vllm/model_executor/models/qwen3_vl.py"

echo "[$(date -Iseconds)] Applying visual weight mapping hotfix to container: ${CONTAINER}"

# Write Python patch script to temp file, then copy into container
PATCH_TMP=$(mktemp /tmp/visual_hotfix_XXXXXX.py)
trap "rm -f ${PATCH_TMP}" EXIT

cat > "${PATCH_TMP}" <<'PYEOF'
import sys
from pathlib import Path

PY_FILE = Path("/usr/local/lib/python3.12/dist-packages/vllm/model_executor/models/qwen3_vl.py")

src = PY_FILE.read_text()

# Idempotency guard
if '"model.language_model.visual.": "visual."' in src:
    print(f"[hotfix] already applied in {PY_FILE.name}")
    sys.exit(0)

OLD_BLOCK = '            "model.visual.": "visual.",'

NEW_BLOCK = (
    '            "model.visual.": "visual.",\n'
    '            "model.language_model.visual.": "visual.",'
)

if OLD_BLOCK not in src:
    raise RuntimeError(
        f"Anchor not found in {PY_FILE}.\n"
        "vLLM qwen3_vl.py layout may have changed — re-inspect with:\n"
        f"  grep -n 'model.visual' {PY_FILE}"
    )

new_src = src.replace(OLD_BLOCK, NEW_BLOCK, 1)
PY_FILE.write_text(new_src)
print(f"[hotfix] applied visual weight mapping fix in {PY_FILE}")
PYEOF

docker cp "${PATCH_TMP}" "${CONTAINER}:/tmp/visual_hotfix.py"
docker exec "${CONTAINER}" python3 /tmp/visual_hotfix.py

# Verify the fix is applied
echo "[$(date -Iseconds)] Verifying fix..."
docker exec "${CONTAINER}" python3 -c "
import sys
f = open('${PY_FILE}')
src = f.read()
f.close()
if '\"model.language_model.visual.\": \"visual.\"' in src:
    print('OK: visual weight mapping fix is applied')
    sys.exit(0)
print('FAIL: visual weight mapping fix NOT applied')
sys.exit(1)
"

echo "[$(date -Iseconds)] Hotfix applied. Please restart the container to pick up the patch."
