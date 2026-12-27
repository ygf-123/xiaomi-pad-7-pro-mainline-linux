#!/bin/bash
cd /c/Users/Administrator/Downloads/mi7pro || exit 1
export MSYS_NO_PATHCONV=1
FB="./platform-tools/fastboot.exe"
for i in $(seq 1 600); do
  D=$($FB devices 2>/dev/null | head -n1)
  if [ -n "$D" ]; then
    echo "Fastboot detected at ${i}s"
    $FB getvar current-slot 2>&1
    $FB boot C:/Users/Administrator/Downloads/mi7pro/boot_mainline_arm64busybox.img 2>&1
    echo "boot exit=$?"
    exit 0
  fi
  sleep 1
done
echo "Timeout waiting for fastboot"
exit 1
