# Hotfix: Visual Weight Path Mapping

## Problem

Qwen3.6-NVFP4-heretic stores visual encoder weights under `model.language_model.visual.*`
(333 keys). vLLM's `hf_to_vllm_mapper` had a generic mapping:

```
"model.language_model.": "language_model.model."
```

This mapped `model.language_model.visual.*` → `language_model.model.visual.*`
(incorrect — nests visual under language_model.model instead of top-level `visual.*`).

**Result**: ALL 333 visual weights "skip loading" → `image_url` requests crash with HTTP 500.

## Two Fix Approaches

| Approach | When to use | Time | Downtime |
|---|---|---|---|
| **A: hotfix script** | Quick fix for running container, rebuild is slow | ~10s | Container restart needed |
| **B: rebuild image** | Permanent fix, new containers already have it | ~45-75 min | N/A (done during build) |

### Approach A: hotfix script (recommended for running containers)

Apply the fix directly to the running container without rebuilding:

```bash
/opt/qwen36/hotfix-apply.sh
docker restart vllm-qwen36-heretic   # caller manages restart
```

The script:
1. Copies a Python patch script into the container
2. Modifies `qwen3_vl.py` in-place — inserts the correct mapping line
3. Verifies the fix is applied
4. Does NOT restart the container (caller decides when to restart)

The script is **idempotent** — safe to run multiple times.

#### systemd integration

The `vllm-hotfix.service` oneshot unit is designed to run before `vllm-qwen36.service`:

```bash
systemctl enable vllm-hotfix
systemctl start vllm-hotfix  # apply now
systemctl stop vllm-hotfix   # disable future runs (oneshot)
```

`vllm-qwen36.service` has been updated to depend on `vllm-hotfix.service`:

```ini
Requires=vllm-hotfix.service
After=vllm-hotfix.service
```

### Approach B: rebuild image (permanent)

```bash
cd /opt/qwen36
docker build -t vllm-spark-omni-q36:v1.2 -f Dockerfile .
docker tag vllm-spark-omni-q36:v1.2 ghcr.io/aeon-7/vllm-spark-omni-q36:v1.2
docker push ghcr.io/aeon-7/vllm-spark-omni-q36:v1.2
```

The Dockerfile bakes the patch into the image at build time. New containers
start with the fix already applied — no manual intervention needed.

This is the approach used for the current `v1.2` image.

## Verification

After applying either approach, verify:

```bash
# Check the fix is in qwen3_vl.py
docker exec vllm-qwen36-heretic grep '"model.language_model.visual.": "visual."' \
  /usr/local/lib/python3.12/dist-packages/vllm/model_executor/models/qwen3_vl.py

# Should output:
#             "model.language_model.visual.": "visual.",
```

Then test with an image_url request:

```bash
curl -s -X POST http://localhost:1234/v1/chat/completions \
  -H "Content-Type: application/json" \
  -d '{
    "model": "qwen3.5-35b-a3b",
    "messages": [{"role": "user", "content": [
      {"type": "image_url", "image_url": {"url": "https://example.com/image.jpg"}},
      {"type": "text", "text": "Describe this image"}
    ]}]
  }' | head -1
```

Expected: HTTP 200 with response, instead of HTTP 500.

## What the fix does

In `qwen3_vl.py` → `hf_to_vllm_mapper.orig_to_new_prefix`:

```python
# Before (broken):
orig_to_new_prefix = {
    "model.visual.": "visual.",
    "model.language_model.": "language_model.model.",
}

# After (fixed):
orig_to_new_prefix = {
    "model.visual.": "visual.",
    "model.language_model.visual.": "visual.",  # <-- inserted
    "model.language_model.": "language_model.model.",
}
```

The new entry `"model.language_model.visual.": "visual."` must appear **before**
the generic `"model.language_model."` entry so it is matched first. Without this,
the generic entry captures visual keys and sends them to the wrong path.

## Notes

- The fix is a single-line insertion — minimal, surgical, low risk.
- This patch is needed until vLLM upstream adds the mapping in a stable release.
- The hotfix approach modifies source files at runtime — changes survive as long
  as the container runs (lost on restart unless reapplied).
- For permanent durability, use Approach B (rebuild image) or wait for upstream.
