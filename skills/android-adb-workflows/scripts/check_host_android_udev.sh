#!/usr/bin/env bash
# Read-only host-side check for Android adb/fastboot udev permissions (Ubuntu/Debian).
# Usage: ./check_host_android_udev.sh [--verbose]
set -u

VERBOSE=0
[ "${1:-}" = "--verbose" ] && VERBOSE=1

# Vendor IDs treated as Android-capable for display purposes.
ANDROID_VIDS=" 18d1 2717 0e8d 05c6 2d01 04ca 31ef 0bb4 04e8 12d1 22b8 1004 19d2 2b4c 0489 0b05 0502 091e 201e 0930 2116 24e3 04c5 0486 f000 413c 0781 "

err=0
warn=0
say() { printf '%s\n' "$*"; }
sec() { printf '\n== %s ==\n' "$*"; }

sec "udev"
if ! command -v udevadm >/dev/null; then
  say "udevadm not found"; exit 2
fi
say "udevadm version: $(udevadm --version)"

sec "android rule files"
rule_files=$(ls -1 /etc/udev/rules.d/*android*.rules /usr/lib/udev/rules.d/*android*.rules 2>/dev/null)
if [ -z "$rule_files" ]; then
  say "no *android* rule files found"; err=1
fi
while IFS= read -r f; do
  [ -n "$f" ] || continue
  out=$(udevadm verify --no-summary "$f" 2>&1)
  invalid=$(printf '%s\n' "$out" | grep -c 'Invalid key/value')
  style=$(printf '%s\n' "$out" | grep -c 'style:')
  say "-- $f"
  say "   invalid_lines=$invalid style_warnings=$style"
  if [ "$invalid" -gt 0 ]; then
    err=1
    [ "$VERBOSE" = 1 ] && printf '%s\n' "$out" | grep 'Invalid key/value' | head -10 | sed 's/^/   /'
  fi
done <<< "$rule_files"

sec "shadowing (/etc wins over same basename in /usr/lib)"
for f in /etc/udev/rules.d/*android*.rules; do
  [ -e "$f" ] || continue
  b=$(basename "$f")
  if [ -e "/usr/lib/udev/rules.d/$b" ]; then
    say "SHADOW: $f hides /usr/lib/udev/rules.d/$b"; warn=1
  fi
done

sec "plugdev group"
if getent group plugdev >/dev/null; then
  say "plugdev: $(getent group plugdev)"
  if id -nG | tr ' ' '\n' | grep -qx plugdev; then
    say "user $(id -un) is in plugdev: OK"
  else
    say "user $(id -un) is NOT in plugdev"; err=1
  fi
else
  say "plugdev group missing"; err=1
fi

is_phone_model() {
  printf '%s' "$1" | grep -qiE 'pixel|nexus|android|oneplus|xiaomi|redmi|poco|oppo|vivo|iqoo|huawei|honor|galaxy|motorola|moto|nothing|xperia|realme|meizu|nubia|zte'
}

sec "connected devices with Android-capable vendor IDs"
found=0
for n in /dev/bus/usb/*/*; do
  [ -c "$n" ] || continue
  props=$(udevadm info -q property -n "$n" 2>/dev/null) || continue
  vid=$(printf '%s\n' "$props" | sed -n 's/^ID_VENDOR_ID=//p')
  [ -n "$vid" ] || continue
  case "$ANDROID_VIDS" in
    *" $vid "*) ;;
    *) continue ;;
  esac
  found=1
  pid=$(printf '%s\n' "$props" | sed -n 's/^ID_MODEL_ID=//p')
  model=$(printf '%s\n' "$props" | sed -n 's/^ID_MODEL=//p')
  owner=$(stat -c '%A %U:%G' "$n")
  say "$n  ${vid}:${pid}  ${model}  ${owner}"
  if [ -r "$n" ] && [ -w "$n" ]; then
    say "   current user can open it: OK"
  else
    say "   current user CANNOT open it"
    if is_phone_model "$model" || [ "$vid" = 18d1 ] || [ "$vid" = 2717 ]; then
      err=1
    else
      say "   (non-phone device sharing this VID; not counted as a failure)"
    fi
  fi
done
[ "$found" -eq 0 ] && say "(no matching Android device currently connected)"

sec "tools"
for t in adb fastboot; do
  p=$(command -v "$t" 2>/dev/null || true)
  if [ -n "$p" ]; then say "$t -> $p"; else say "$t not found in PATH"; warn=1; fi
done
if command -v adb >/dev/null; then
  say "adb devices:"
  adb devices 2>&1 | sed 's/^/   /'
fi

sec "repair reminder"
cat <<'EOF'
- udev has no inline comments: a trailing "# ..." invalidates the rule.
- Same basename in /etc/udev/rules.d shadows /usr/lib/udev/rules.d.
- After editing:
    sudo udevadm control --reload
    sudo udevadm trigger --subsystem-match=usb --action=change
  then unplug/replug (fastboot re-enumerates on its own).
EOF

if [ "$err" -gt 0 ]; then say ""; say "RESULT: problems found"; exit 1; fi
if [ "$warn" -gt 0 ]; then say ""; say "RESULT: warnings only"; exit 0; fi
say ""; say "RESULT: OK"
