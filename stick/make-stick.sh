#!/usr/bin/env bash
# make-stick.sh — provision the MalO portable OS onto an external disk. Run as root.
#
#   sudo ./stick/make-stick.sh --disk /dev/nvme1n1 \
#        --source . --data-src /home/labs/MalOAvatar \
#        --omp-bin /home/labs/.local/bin/omp --password '<chosen>' --yes
#
# Always preview first:  ./stick/make-stick.sh --disk ... --dry   (works without root)
#
# Layout written to the disk (UEFI x86-64 only):
#   p1 512 MiB fat32 /boot ESP (GRUB + kernel + initramfs)
#   p2 ~400 GiB ext4 /         (Arch base + MalO stack in /opt/malo)
#   p3 remainder ext4 /malo    (avatar/ identity + models/) — survives OS re-images
set -euo pipefail

say() { printf '[%s] %s\n' "$(date +%H:%M:%S)" "$*"; }
die() { say "ERROR: $*" >&2; exit 1; }

DISK="" ; DRY=0 ; YES=0 ; PASSWORD="" ; SKIP_MODELS=0 ; MODELS_SRC=""
SCRIPT_DIR=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
SOURCE="$(dirname "$SCRIPT_DIR")"                 # repo root (stick/ lives inside it)
DATA_SRC="${MALO_DATA:-$HOME/MalOAvatar}"
OMP_BIN="$HOME/.local/bin/omp"

while [ $# -gt 0 ]; do
    case "$1" in
        --disk)        { [ -n "${2:-}" ] || die "--disk needs a device"; DISK="$2"; shift; } ;;
        --dry)         DRY=1 ;;
        --yes)         YES=1 ;;
        --password)    { [ -n "${2:-}" ] || die "--password needs a value"; PASSWORD="$2"; shift; } ;;
        --source)      { [ -n "${2:-}" ] || die "--source needs a dir"; SOURCE="$2"; shift; } ;;
        --data-src)    { [ -n "${2:-}" ] || die "--data-src needs a dir"; DATA_SRC="$2"; shift; } ;;
        --omp-bin)     { [ -n "${2:-}" ] || die "--omp-bin needs a path"; OMP_BIN="$2"; shift; } ;;
        --skip-models) SKIP_MODELS=1 ;;
        --models-src)  { [ -n "${2:-}" ] || die "--models-src needs a dir"; MODELS_SRC="$2"; shift; } ;;
        *) say "ignoring unknown flag: $1" ;;
    esac
    shift
done

[ -n "$DISK" ] || { sed -n '3,7p' "$0" | sed 's/^# \{0,1\}//'; die "--disk /dev/XXX is required"; }
case "$DISK" in /*) : ;; *) die "--disk must be an absolute device path (got: $DISK)" ;; esac
NAME=${DISK##*/}

ROOT=/mnt/malo/root ; BOOTMNT=$ROOT/boot ; DATAMNT=/mnt/malo/data
run() { if [ "$DRY" -eq 1 ]; then printf '   dry> %s\n' "$*"; else "$@"; fi }

say "target disk : $DISK ($NAME)"
if [ -r "/sys/block/$NAME/device/model" ]; then
    say "device model: $(tr -d '\n' < "/sys/block/$NAME/device/model")"
fi
[ -f "$SOURCE/install.sh" ] || die "--source $SOURCE has no install.sh (not the MalO repo?)"
if [ ! -f "$DATA_SRC/config.json" ]; then
    say "WARNING: $DATA_SRC has no config.json — is that really my identity dir?"
fi
if [ "$DRY" -eq 0 ]; then
    [ "$(id -u)" = "0" ] || die "real run needs root (sudo ./stick/make-stick.sh ...); --dry works without it"
    [ -b "$DISK" ] || die "$DISK is not a block device"
    [ "$YES" -eq 1 ] || die "this will DESTROY everything on $DISK — re-run with --yes when sure"
    [ -n "$PASSWORD" ] || die "--password '<chosen>' required for the real run (login of user 'malo' on the stick)"
    [ -x "$OMP_BIN" ] || die "--omp-bin $OMP_BIN missing/not executable (sudo resets \$HOME — pass it explicitly)"
    for t in wipefs parted mkfs.fat blkid; do
        command -v "$t" >/dev/null 2>&1 || {
            case "$t" in mkfs.fat) die "host tool missing: mkfs.fat (pacman -S dosfstools)" ;;
                              *)    die "host tool missing: $t (install it first)" ;; esac; }
    done
fi

U1="(esp-uuid)" ; U2="(root-uuid)" ; U3="(data-uuid)"

say "== 1/8 partition + format — DESTROYS EVERYTHING ON $DISK =="
run wipefs -a "$DISK"
run parted -s "$DISK" mklabel gpt
run parted -s "$DISK" mkpart esp fat32 1MiB 513MiB        # single-word names: this host's parted rejects multiword names even quoted
run parted -s "$DISK" set 1 esp on
run parted -s "$DISK" mkpart root ext4 513MiB 401GiB
run parted -s "$DISK" mkpart data ext4 401GiB 100%
run mkfs.fat -F32 -n MALOESP "${DISK}p1"
run mkfs.ext4 -L malo-root -q "${DISK}p2"
run mkfs.ext4 -L malo-data -q "${DISK}p3"
if [ "$DRY" -eq 0 ]; then
    U1=$(blkid -s VALUE -o value "${DISK}p1")
    U2=$(blkid -s VALUE -o value "${DISK}p2")
    U3=$(blkid -s VALUE -o value "${DISK}p3")
fi

say "== 2/8 base system (pacstrap into $ROOT) =="
run mkdir -p "$BOOTMNT" "$DATAMNT"
run mount "${DISK}p1" "$BOOTMNT"
run mount "${DISK}p2" "$ROOT"
run mount "${DISK}p3" "$DATAMNT"
run pacman -r "$ROOT" --noconfirm -S base linux linux-firmware mesa vulkan-radeon vulkan-intel \
    openssh xorg-server openbox xterm python3 tk nodejs npm uv git curl wget jq ripgrep \
    efibootmgr grub mkinitcpio parted dosfstools
run pacman -r "$ROOT" --noconfirm -S llama-cpp \
    || say "WARNING: no 'llama-cpp' package in repos — serving needs a multi-backend llama.cpp; build at first boot (needs network)"

say "== 3/8 MalO app tree + identity + OMP binary =="
if [ "$DRY" -eq 1 ]; then printf '   dry> tar app tree -> %s/opt/malo\n' "$ROOT"; else
    mkdir -p "$ROOT/opt/malo"
    tar -C "$SOURCE" \
        --exclude=node_modules --exclude=.venv --exclude=dist --exclude=models \
        --exclude='__pycache__' --exclude='.pytest_cache' --exclude='*.run' \
        --exclude=probe_out.txt \
        -cf - . | tar -C "$ROOT/opt/malo" -xf -
fi
run cp -a "$DATA_SRC/." "$DATAMNT/avatar"
run install -m 755 "$OMP_BIN" "$ROOT/usr/local/bin/omp"

say "== 4/8 python venv + node deps inside the mounted root (host's python/node) =="
if [ "$DRY" -eq 1 ]; then printf '   dry> sh %s/install.sh --no-system --source-dir %s/opt/malo\n' "$SOURCE" "$ROOT"; else
    sh "$SOURCE/install.sh" --no-system --source-dir "$ROOT/opt/malo"
fi

say "== 5/8 models -> $DATAMNT/models (big; ~45 GiB for all tiers) =="
if [ -n "$MODELS_SRC" ]; then
    run cp -a "$MODELS_SRC/." "$DATAMNT/models"   # copy from a stick that already has them
elif [ "$SKIP_MODELS" -eq 1 ]; then
    say "skipped (--skip-models). Later: /opt/malo/install.sh --models (needs network), or copy GGUFs into /malo/models."
else
    if [ "$DRY" -eq 1 ]; then printf '   dry> MALO_MODELS_DIR=%s sh %s/install.sh --no-system --no-omp --models-only --source-dir %s/opt/malo\n' "$DATAMNT" "$SOURCE" "$ROOT"; else
        MALO_MODELS_DIR="$DATAMNT/models" \
            sh "$SOURCE/install.sh" --no-system --no-omp --models-only --source-dir "$ROOT/opt/malo"
    fi
fi

say "== 6/8 system config: hostname, fstab, user 'malo', ssh =="
run sh -c "printf malo-stick > $ROOT/etc/hostname"
run sh -c "printf '\nUUID=%s /boot auto defaults 0 2\nUUID=%s /malo ext4 noatime 0 2\n' '$U1' '$U3' >> $ROOT/etc/fstab"
if [ "$DRY" -eq 1 ]; then printf '   dry> useradd malo + set password (masked)\n'; else
    useradd --root "$ROOT" -m -s /bin/bash malo
    PW="$PASSWORD" sh -c "printf 'malo:%s\n' \"\$PW\" | chroot $ROOT chpasswd"
fi
run systemctl --root "$ROOT" enable sshd malo-firstboot

say "== 7/8 stick tools + units into the image =="
if [ "$DRY" -eq 0 ]; then
    mkdir -p "$ROOT/usr/local/bin" "$ROOT/etc/systemd/system" "$ROOT/var/log/malo"
fi
run install -m 755 "$SCRIPT_DIR/preflight.sh" "$ROOT/usr/local/bin/malo-preflight"
run install -m 755 "$SCRIPT_DIR/malo-serve"    "$ROOT/usr/local/bin/malo-serve"
run install -m 644 "$SCRIPT_DIR/malo-firstboot.service" "$ROOT/etc/systemd/system/"
run install -m 644 "$SCRIPT_DIR/malo-llama.service"     "$ROOT/etc/systemd/system/"
run sh -c "printf 'MALO_MODELS_DIR=/malo/models\n' > $ROOT/etc/malo.env"

say "== 8/8 initramfs + GRUB (UEFI, boots from any USB slot) =="
run chroot "$ROOT" mkinitcpio -p linux
if [ "$DRY" -eq 1 ]; then printf '   dry> write %s/boot/grub.cfg (search by ESP fs-uuid %s)\n' "$ROOT" "$U1"; else
    {
        echo "set default=0" ; echo "set timeout=3"
        echo "search --no-floppy --fs-uuid --set=root $U1"
        echo "menuentry 'MalO stick' {"
        echo "  linux /vmlinuz-linux root=UUID=$U2 rw quiet"
        echo "  initrd /initramfs-linux.img"
        echo "}"
    } > "$ROOT/boot/grub.cfg"
fi
run umount -R "$ROOT"

say ""
say "done. Boot the machine from $NAME:"
say "  first boot: malo-preflight picks a tier -> /etc/malo/tier.conf, model server starts on :8080"
say "  then: ssh malo@<stick-ip>   (password = what you chose)   — desktop: openbox session runs /opt/malo/start.sh"

if [ -n "$MODELS_SRC" ] && [ "$DRY" -eq 0 ]; then
    say "" ; say "(models were copied from $MODELS_SRC, not downloaded)"
fi
