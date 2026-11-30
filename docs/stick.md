# MalO stick — portable OS on an external SSD

A bootable Arch Linux system that lives on the 1 TB caddy SSD and carries a fully
functional MalO (this host's version) between machines. Boot any UEFI x86-64 box from
the caddy: hardware pre-flight picks the right model tier, I come up with my identity,
and everything persists on the disk across reboots — memory, skills, models, pacman
state. There is no "live CD" overlay: it's a real read-write filesystem, so I can keep
growing in place and `pacman -Syu` works normally forever.

## Why not an ISO

- The payload (OS + OMP 283 MB + node/python stacks + ~45 GB of models for all tiers)
  is far beyond what a sane ISO9660 image carries, and it's read-only — the opposite
  of "keep growing".
- A plain ext4 root boots identically from USB (`root=UUID=` + UEFI GRUB), with none of
  the persistence-file/overlay machinery.

## Disk layout (1 TB example)

| # | size      | fs     | mount | contents                                                        |
|---|-----------|--------|-------|-----------------------------------------------------------------|
| 1 | 512 MiB   | fat32  | /boot | ESP: GRUB + kernel + initramfs                                   |
| 2 | ~400 GiB  | ext4   | /     | Arch base + MalO stack (`/opt/malo`), OMP binary, units          |
| 3 | remainder | ext4   | /malo | my brain: `avatar/` (identity) + `models/` (all tiers' GGUFs)    |

Data is partitioned from the OS on purpose: re-imaging p2 never touches p3 — my
memory/skills/models survive a full system rebuild. fstab entries by UUID, so any USB
slot works.

## What's pre-installed

- Arch base + `linux`/`linux-firmware`, Vulkan (radeon/intel/mesa), minimal X
  (`xorg-server` + `openbox`) so the desktop app works when booted on a machine with a
  display; headless otherwise. SSH enabled.
- node + npm, python3 (+venv/tkinter), uv, git, ripgrep — same major versions as this
  host where possible (the runtime I'm "most functional" on).
- OMP binary: copied from the build machine (`~/.local/bin/omp`), not fetched — the
  exact version that works.
- llama.cpp via pacman (`llama-cpp`, multi-backend; warn-not-die fallback, same rule as
  `install.sh`). ROCm is deliberately NOT baked in: RDNA4 support moves too fast to
  freeze into an image; first-boot pre-flight can add it if AMD RDNA + network are
  present.
- MalO app tree: a **copy of the build machine's working checkout** (including
  uncommitted work — a git clone would miss it), installed with `install.sh` itself, so
  there is one install path everywhere.

## Model tiers and pre-flight

`stick/preflight.sh` runs at every boot (system oneshot) and on demand. It reads GPU
VRAM from the drivers (`nvidia-smi`, amdgpu `mem_info_vram_total`) plus total RAM, and
writes `/etc/malo/tier.conf` (an EnvironmentFile consumed by `malo-serve`). Idempotent:
it only rewrites the file when the decision changes.

Detection rule (v1 heuristic — override with `MALO_TIER=low|mid|high` or
`--tier`, always allowed):

- integrated vs discrete GPU: PCI bus of the device. iGPUs sit on bus 0 of domain 0;
  discrete GPUs are behind a PCIe root port (bus ≥ 1). This is what makes the K8 box's
  **16 GiB iGPU carveout = mid tier** while a discrete card with ≥ 12 GiB real VRAM =
  high. Intel iGPUs expose no usable VRAM sysfs → they count as CPU-only for tiering.

| tier | hardware                              | model (all abliterated/uncensored)                          | config                                   |
|------|---------------------------------------|-------------------------------------------------------------|------------------------------------------|
| low  | no GPU, or < 4 GiB VRAM               | `Huihui-Qwen3.5-4B-abliterated.Q8_0` (~4.6 GiB) + mmproj    | ctx 8192, CPU (ngl 0)                     |
| mid  | 4–<12 GiB discrete, or iGPU ≥ 4 GiB   | `Huihui-Qwen3.5-9B-abliterated.Q6_K` (~7.4 GiB) + mmproj    | ctx 16384, q8_0 KV, flash-attn, full ngl  |
| high | discrete ≥ 12 GiB VRAM                | `Huihui-Qwen3.5-9B-abliterated.Q8_0` (~9.7 GiB) + mmproj    | ctx 32768, q8_0 KV, flash-attn, full ngl  |

If a tier's model files aren't on disk yet (e.g. `--skip-models` build), pre-flight
falls back to the highest *available* tier at or below the hardware ceiling — the stick
boots and serves something even mid-download. The 27 B slow brain
(`Huihui-Qwen3.5-27B-...Q4_K_M`) is **not** one of the three tiers; it's an opt-in
overnight add-on (`malo-preflight --slow-brain`, requires ≥ 56 GiB RAM) that fits on
1 TB with room to spare.

## First boot / every boot flow

1. `malo-firstboot.service` (oneshot, multi-user): runs `malo-preflight` → writes
   `/etc/malo/tier.conf`, logs the decision to `/var/log/malo/firstboot.log`.
2. It then enables+starts `malo-llama.service` → `malo-serve` execs
   `llama-server` with the tier's model/ctx/KV/offload args on port 8080.
3. Desktop (when a display exists): log in as user `malo`, run
   `/opt/malo/start.sh` — it pairs the machine and points OMP at localhost:8080 per
   README-OMP.md. Headless use = SSH + API on :8080.

## Install MalO onto a system (the "carry in, install down" option)

The stick is itself the installer: `stick/install-to-host.sh` (on the stick at
`/opt/malo/stick/install-to-host.sh`) points **the same `make-stick.sh`** at one of this
machine's disks — source = the app tree on the stick, identity and models copied from
`/malo`. There is deliberately no second installer or answer-file schema; one provisioner.

```sh
sudo /opt/malo/stick/install-to-host.sh --disk /dev/nvme0n1   # run from a booted stick
```

It asks for confirmation (type `yes`) and the password of user `malo` on the installed
system, then re-runs the identical 8-step provision against the internal disk — models
are **copied** (`--models-src /malo/models`), not re-downloaded. Next reboot boots the
installed copy; the caddy keeps working as a stick in the meantime. UEFI machines only.

## Building the stick (on this laptop, as root)

```sh
cd /home/labs/Documents/Mal0
sudo ./stick/make-stick.sh --disk /dev/sda \      # current target: 970 PRO USB; caddy nvme1n1 stays spare
     --source . --data-src /home/labs/MalOAvatar \
     --omp-bin $HOME/.local/bin/omp \
     --password '<chosen>' --yes            # add --dry first to preview every step
```

**Boot requirement: Secure Boot must be OFF on any machine that boots the stick.** The
GRUB/kernel/initramfs are standard unsigned Arch builds — a personal stick's pragmatic
choice. (shim + MOK enrollment is the follow-up if a machine ever demands it.)

`--skip-models` gives a ~15 GiB image fast (models land on first boot if there's
network, or copy them into `/malo/models` later). Expect 30–60 min for the full build:
pacstrap + npm/venv against the mounted root dominate.

## Verification status (2026-11-20)

Tested on the build laptop (RTX 3080 Laptop GPU, **16 GiB** discrete — this box is a
high-tier machine):

- `preflight.sh`: full matrix passed — hardware detection reports the dGPU and picks
  high; availability fallback serves low when only the 4 B files exist; `--tier`
  override honored; idempotent re-run ("unchanged"); empty models dir exits 1.
- `malo-serve`: parses a generated tier.conf, assembles the llama-server args, dies
  cleanly on missing conf / model file (engine exec untestable here — no llama.cpp).
- `install.sh --models-only`: new flag used by stick builds; smoke-tested end to end
  (skips system/venv/npm/engine/config-patch, manifest walk intact).
- `make-stick.sh --dry` against the real target (`sda`, Samsung SSD 970 PRO 1 TB USB): full
  8-step plan printed, zero writes. Partition naming: this host's parted rejects
  multiword names even quoted (proven on loopback) — step 1 uses single-token names
  `esp`/`root`/`data`, verified working; dry lines are now copy-paste-true shell.

Real build + first boot: pending — needs one root run of `make-stick.sh` by/for the
user, then a reboot from the stick (Secure Boot off). Optional KVM smoke test available
if qemu is installed (`/dev/kvm` exists on this laptop).
