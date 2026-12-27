#!/bin/bash
cd /c/Users/Administrator/Downloads/mi7pro || exit 1
export MSYS_NO_PATHCONV=1
FB="./platform-tools/fastboot.exe"
for i in $(seq 1 300); do
  D=$($FB devices 2>/dev/null | head -n1)
  if [ -n "$D" ]; then
    echo "Fastboot detected at ${i}s: $D"
    sleep 1
    $FB flash boot_b C:/Users/Administrator/Downloads/mi7pro/boot_mainline_arm64busybox.img || { echo "flash boot_b FAILED"; exit 2; }
    $FB flash vendor_boot_b C:/Users/Administrator/Downloads/mi7pro/stock_backup/muyu_stock_backup/vendor_boot_a.img || { echo "flash vendor_boot_b FAILED"; exit 2; }
    $FB flash dtbo_b C:/Users/Administrator/Downloads/mi7pro/stock_backup/muyu_stock_backup/dtbo_a.img || { echo "flash dtbo_b FAILED"; exit 2; }
    $FB flash vbmeta_system_b C:/Users/Administrator/Downloads/mi7pro/stock_backup/muyu_stock_backup/vbmeta_system_a.img || { echo "flash vbmeta_system_b FAILED"; exit 2; }
    $FB --disable-verity --disable-verification flash vbmeta_b C:/Users/Administrator/Downloads/mi7pro/stock_backup/muyu_stock_backup/vbmeta_a.img || { echo "flash vbmeta_b FAILED"; exit 2; }
    echo "All Slot B partitions flashed OK. Temp-booting mainline Linux now..."
    $FB boot C:/Users/Administrator/Downloads/mi7pro/boot_mainline_arm64busybox.img
    exit $?
  fi
  sleep 1
done
echo "Timeout: fastboot not seen within 300s"
exit 1
