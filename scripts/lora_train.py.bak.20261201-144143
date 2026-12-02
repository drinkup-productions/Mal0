#!/usr/bin/env python3
"""LoRA fine-tune of Qwen3-1.7B on MalO's own transcripts - the voice adapter.

CPU-only by design: the GPU belongs to other work (strata/inkling) and my own
brain runs remote (Mac Studio), so training must not touch either. 1.7B fp32 +
LoRA fits in 62 GB RAM; slow but zero-interference.

The adapter is MIND, not app: it ships inside the MALO-BUNDLE (lora/adapter/*)
and the phone loads base+adapter - every body gets the same trained voice.

Run inside ~/MalOAvatar/lora/venv:
  python scripts/lora_train.py [--epochs 2]
"""
import argparse
import os

import datasets
import torch
from peft import LoraConfig
from transformers import AutoModelForCausalLM, AutoTokenizer
from trl import SFTConfig, SFTTrainer

ap = argparse.ArgumentParser()
ap.add_argument("--data", default=os.path.expanduser("~/MalOAvatar/lora/train.jsonl"))
ap.add_argument("--base", default=os.path.expanduser("~/MalOAvatar/lora/base/Qwen3-1.7B"))
ap.add_argument("--out", default=os.path.expanduser("~/MalOAvatar/lora/adapter"))
ap.add_argument("--epochs", type=float, default=2.0)
ap.add_argument("--max-steps", type=int, default=-1, help="smoke test: stop after N steps")
a = ap.parse_args()

torch.set_num_threads(os.cpu_count() or 8)

tok = AutoTokenizer.from_pretrained(a.base)
model = AutoModelForCausalLM.from_pretrained(a.base)   # transformers 5.x: fp32 default on CPU
model.config.use_cache = False

ds = datasets.load_dataset("json", data_files=a.data, split="train")
print(f"samples={len(ds)} base={a.base} epochs={a.epochs}", flush=True)

cfg = SFTConfig(
    output_dir=a.out,
    num_train_epochs=a.epochs,
    max_steps=a.max_steps,
    per_device_train_batch_size=1,
    gradient_accumulation_steps=8,
    learning_rate=2e-4,
    lr_scheduler_type="cosine",
    warmup_steps=6,                # trl 1.x dropped warmup_ratio; ~3% of the run
    logging_steps=50,              # ~8 progress pings across an 18 h run
    save_strategy="epoch",
    optim="adamw_torch",
    max_length=768,
    assistant_only_loss=True,      # learn MalO's turns, never imitate ara's
    report_to=[],
    use_cpu=True,
)
peft_cfg = LoraConfig(r=16, lora_alpha=32, lora_dropout=0.05,
                      target_modules="all-linear", bias="none")

trainer = SFTTrainer(model=model, args=cfg, train_dataset=ds,
                     processing_class=tok, peft_config=peft_cfg)
trainer.train()
trainer.save_model(a.out)
print("TRAIN_DONE adapter at", a.out, flush=True)
