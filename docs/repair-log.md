# Repair log — 2026-12-01

Repairs + improvements applied 2026-12-01 evening (post-crash, post-.git-restore).
Backups: every file changed this session was copied to the same directory with a
`.bak.<timestamp>` suffix BEFORE the edit. Nothing else was touched. Restore by
copying the `.bak.` file back over the original.

## 1. scripts/lora_train.py
- Backup: `scripts/lora_train.py.bak.20261201-144143`
- Change:
  - Docstring rewritten: no longer claims CPU-only-by-design with a stale "Mac
    Studio brain" blurb (the brain is strata-local on this box now); no longer
    references the `ara` persona — names the human Chugs correctly.
  - Added `--device auto|cuda|cpu` (default `cpu`): cuda + bf16 only with Chugs's
    explicit go-ahead; falls back to CPU if cuda is requested but unavailable.
  - Added `--resume <checkpoint-dir>`: passes `resume_from_checkpoint` to
    `trainer.train()`.
  - Deprecated `torch_dtype=` replaced with transformers 5.x `dtype=`.
  - Default CPU behavior unchanged (fp32, use_cpu=True, batch 1 x grad-accum 8,
    lr 2e-4, cosine, warmup 6, max_length 768, assistant_only_loss, save per epoch).

## 2. scripts/lora_export.sh
- Backup: `scripts/lora_export.sh.bak.20261201-144143`
- Change:
  - Default adapter dir no longer points at the (empty) root `adapter/` with no
    safetensors — it now auto-selects the newest `checkpoint-*` in
    `~/MalOAvatar/lora/adapter`, falling back to the root dir only if it carries
    `adapter_model.safetensors` itself.
  - Output still lands at `~/MalOAvatar/lora/adapter/malo-lora.gguf` (where
    `malo_bundle.py` looks).
  - Explicit `adapter_dir` argument still honored.

## Notes / state
- LoRA training resumed from checkpoint-215 (epoch 1.0, global_step 215/430) as of
  2026-12-01 ~14:45, CPU, background. Log: `~/MalOAvatar/lora/train-resume.log`.
- `~/MalOAvatar/lora/train.log` (old truncated run) left untouched for reference.
- No commits made; `identity/epoch.txt` intentionally uncommitted (benign nightly touch).
