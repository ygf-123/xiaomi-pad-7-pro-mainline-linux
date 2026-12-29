#!/usr/bin/env bash
# 本仓库静态自检脚本（本地与 GitHub Actions 通用）。
# 思路参考 code002-2/ubuntu-sheng 的 .github/workflows/validate.yml：
#   * shell 脚本语法检查（bash -n / sh -n）
#   * Python 脚本 AST 语法检查
#   * shellcheck（warning 级，存在则跑、不阻断）
#   * 关键文件 / 清单 / 补丁 / XML / boot 头完整性检查
# 针对 muyu(小米平板 7 Pro) 仓库额外增加了：
#   * ubuntu/rootfs 下 59 个设备的 SHA256SUMS 逐字节校验与文件数一致性
#   * kernel/patches/*.patch 均能被 git apply 解析
#   * make_bootimg.py 模板头检查与重打包自检
set -u

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
cd "$ROOT" || exit 1

fail=0
warn=0
ok() { printf '  [ OK ] %s\n' "$1"; }
bad() { printf '  [FAIL] %s\n' "$1"; fail=1; }
note() { printf '  [WARN] %s\n' "$1"; warn=1; }

echo "== 1. rootfs 清单校验（SHA256SUMS 与文件数量）"
if [ -f ubuntu/rootfs/SHA256SUMS ]; then
  if (cd ubuntu/rootfs && sha256sum -c --quiet SHA256SUMS >/dev/null 2>&1); then
    ok "59 个 rootfs 文件 SHA256 全部匹配"
  else
    bad "rootfs SHA256SUMS 校验失败（列出不匹配项）："
    (cd ubuntu/rootfs && sha256sum -c --quiet SHA256SUMS) || true
  fi
  manifest_count="$(wc -l < ubuntu/rootfs/SHA256SUMS | tr -d ' ')"
  actual_count="$(find ubuntu/rootfs -type f ! -name SHA256SUMS | wc -l | tr -d ' ')"
  if [ "$manifest_count" = "$actual_count" ]; then
    ok "清单条目数=$manifest_count，与 rootfs 实际文件数一致"
  else
    bad "清单条目数=$manifest_count 与 rootfs 实际文件数=$actual_count 不一致（漏登记/多登记）"
  fi
else
  bad "缺少 ubuntu/rootfs/SHA256SUMS"
fi

echo "== 2. Shell 语法检查（bash -n / sh -n，不依赖扩展名）"
sh_files=()
while IFS= read -r -d '' f; do
  first="$(head -n1 "$f" 2>/dev/null | tr -d '\000' || true)"
  case "$first" in
    '#!'*bash*|'#!'*/sh|'#!'*'/sh '*|'#!'*env\ sh*) sh_files+=("$f") ;;
    '#!'*dash*|'#!'*ash*) sh_files+=("$f") ;;
  esac
done < <(find ubuntu/rootfs ubuntu/tools dualboot -type f -print0 2>/dev/null)
# 额外纳入仓库里的 *.sh（哪怕没有 shebang）
while IFS= read -r -d '' f; do
  sh_files+=("$f")
done < <(find . -path ./.git -prune -o -type f -name '*.sh' -print0)
# 去重
mapfile -t sh_files < <(printf '%s\n' "${sh_files[@]}" | sort -u)
sh_bad=0
for f in "${sh_files[@]}"; do
  interp="$(head -n1 "$f" 2>/dev/null | tr -d '\000' || true)"
  case "$interp" in
    '#!'*bash*|'#!'*env\ bash*) bash -n "$f" 2>/dev/null || { bad "bash 语法错误：$f"; sh_bad=1; } ;;
    '#!'*dash*|'#!'*ash*|'#!'*'/sh'|'#!'*env\ sh*) sh -n "$f" 2>/dev/null || { bad "sh 语法错误：$f"; sh_bad=1; } ;;
    *) bash -n "$f" 2>/dev/null || { bad "bash 语法错误：$f"; sh_bad=1; } ;;
  esac
done
[ "$sh_bad" = 0 ] && ok "检查了 ${#sh_files[@]} 个 shell 脚本，语法均通过"

echo "== 3. Python 语法检查（ast.parse，不生成 __pycache__）"
if python3 - "$ROOT" <<'PY'
import ast, pathlib, sys
root = pathlib.Path(sys.argv[1])
bad = 0
count = 0
for p in sorted(root.rglob('*.py')):
    if '.git' in p.parts:
        continue
    count += 1
    try:
        ast.parse(p.read_text(encoding='utf-8'), filename=str(p))
    except Exception as e:
        print(f'  [FAIL] Python 语法错误: {p.relative_to(root)}: {e}')
        bad = 1
if bad == 0:
    print(f'  [ OK ] 检查了 {count} 个 Python 文件，语法均通过')
sys.exit(bad)
PY
then :; else fail=1; fi

echo "== 4. shellcheck（warning 级，若已安装；不阻断）"
if command -v shellcheck >/dev/null 2>&1 && [ "${#sh_files[@]}" -gt 0 ]; then
  if shellcheck --severity=warning --exclude=SC1090,SC1091 "${sh_files[@]}" >/tmp/muyu-shellcheck.log 2>&1; then
    ok "shellcheck 无 warning 及以上问题"
  else
    note "shellcheck 报告了问题（不阻断，日志前 20 行如下）："
    sed -n '1,20p' /tmp/muyu-shellcheck.log || true
  fi
else
  echo "  [SKIP] 未安装 shellcheck 或没有 shell 脚本"
fi

echo "== 5. 内核补丁格式检查（git apply --numstat）"
patch_bad=0
patch_n=0
for f in kernel/patches/*.patch; do
  [ -e "$f" ] || continue
  patch_n=$((patch_n + 1))
  if ! git apply --numstat "$f" >/dev/null 2>&1; then
    bad "补丁无法解析：$f"
    patch_bad=1
  fi
done
if [ -f kernel/patches/0042-Input-novatek-nt36532-spi-hold-contacts-across-brief-blank-frames.patch ]; then
  ok "0042 触摸屏补丁存在"
else
  bad "缺少 0042 触摸屏补丁"
fi
[ "$patch_bad" = 0 ] && ok "检查了 $patch_n 个内核补丁，格式均可解析"

echo "== 6. 关键文件与可执行位"
for f in \
  ubuntu/rootfs/sbin/muyu-init \
  ubuntu/rootfs/usr/local/bin/run-kbd \
  ubuntu/rootfs/usr/local/bin/pwrkey-daemon.py \
  ubuntu/rootfs/usr/local/sbin/switch-desktop \
  ubuntu/rootfs/usr/local/sbin/start-plasma \
  ubuntu/images/boot_kbd2.img \
  ubuntu/images/ubuntu-muyu-rootfs.tar.gz \
  ubuntu/tools/make_bootimg.py; do
  if [ -e "$f" ]; then ok "存在 $f"; else bad "缺少 $f"; fi
done
for f in \
  ubuntu/rootfs/sbin/muyu-init \
  ubuntu/rootfs/usr/local/bin/run-kbd \
  ubuntu/rootfs/usr/local/sbin/switch-desktop \
  ubuntu/rootfs/usr/local/sbin/start-plasma; do
  [ -x "$f" ] || bad "缺少可执行位：$f"
done

echo "== 7. no-snapd apt pin 检查"
if grep -q '^Pin: version \*$' ubuntu/rootfs/etc/apt/preferences.d/no-snapd \
   && grep -q '^Pin-Priority: -1$' ubuntu/rootfs/etc/apt/preferences.d/no-snapd; then
  ok "no-snapd 使用 Pin: version * + Pin-Priority: -1"
else
  bad "no-snapd 应使用更稳妥的 Pin: version *（见 code002-2/ubuntu-sheng 15-nosnap.sh）"
fi

echo "== 8. 双系统磁贴 AndroidManifest 检查"
if python3 - <<'PY'
import sys, xml.etree.ElementTree as ET
p = 'dualboot/muyu-linux-tile/AndroidManifest.xml'
try:
    root = ET.parse(p).getroot()
except Exception as e:
    print(f'  [FAIL] XML 解析失败: {e}')
    sys.exit(1)
ns = {'android': 'http://schemas.android.com/apk/res/android'}
labels = [el.get('{http://schemas.android.com/apk/res/android}label') for el in root.iter()]
if '切换Linux' in labels:
    print('  [ OK ] AndroidManifest 可解析，磁贴/应用显示名为「切换Linux」')
else:
    print(f'  [FAIL] AndroidManifest 中未找到「切换Linux」标签: {labels}')
    sys.exit(1)
PY
then :; else fail=1; fi

echo "== 9. boot 模板头检查与重打包自检（make_bootimg.py）"
if python3 ubuntu/tools/make_bootimg.py --check ubuntu/images/boot_kbd2.img >/tmp/muyu-boot-check.log 2>&1; then
  ok "boot_kbd2.img 头检查通过：$(tail -n1 /tmp/muyu-boot-check.log)"
else
  bad "boot 模板头检查失败：$(cat /tmp/muyu-boot-check.log)"
fi
if python3 ubuntu/tools/make_bootimg.py --self-test ubuntu/images/boot_kbd2.img >/tmp/muyu-boot-selftest.log 2>&1; then
  ok "$(tail -n1 /tmp/muyu-boot-selftest.log)"
else
  bad "make_bootimg 自检失败：$(tail -n2 /tmp/muyu-boot-selftest.log)"
fi

echo
if [ "$fail" = 0 ]; then
  echo "校验完成：全部通过（warn=$warn）"
  exit 0
else
  echo "校验完成：存在失败项（warn=$warn）"
  exit 1
fi