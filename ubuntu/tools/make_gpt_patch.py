import struct, uuid, zlib, os, json

LINUX_GIB = 225
SECTOR = 4096

d = open('partition_backup/sda_head_40.bin', 'rb').read()
tail = open('partition_backup/sda_tail_10.bin', 'rb').read()

hdr_orig = bytes(d[SECTOR:2*SECTOR])
fields = list(struct.unpack_from('<8sIIIIQQQQ16sQIII', hdr_orig, 0))
sig, rev, hsz, hcrc, res, cur_lba, bak_lba, first_lba, last_lba, dguid, part_lba, num_parts, part_sz, pcrc = fields
assert sig == b'EFI PART' and hsz == 92 and part_sz == 128
assert num_parts == 32 and part_lba == 2

# Backup header from tail dump: tail starts at LBA 128628726
tail_base_lba = last_lba - 4
bak_hdr_off = (bak_lba - tail_base_lba) * SECTOR
orig_bak_hdr = tail[bak_hdr_off:bak_hdr_off+SECTOR]
bf = struct.unpack_from('<8sIIIIQQQQ16sQIII', orig_bak_hdr, 0)
bak_part_lba = bf[10]
assert bak_part_lba == last_lba + 1, f"unexpected backup part lba {bak_part_lba}"
assert bf[0] == b'EFI PART'

entries_orig = bytes(d[part_lba*SECTOR : part_lba*SECTOR + num_parts*part_sz])
assert zlib.crc32(entries_orig) & 0xffffffff == pcrc

# Ensure linux doesn't already exist
names = []
ud_idx = None
for i in range(num_parts):
    off = i*part_sz
    if entries_orig[off:off+16] == b'\x00'*16: continue
    nm = entries_orig[off+56:off+128].decode('utf-16le').rstrip('\x00')
    names.append(nm)
    if nm == 'linux':
        raise SystemExit('linux partition already exists!')
    if nm == 'userdata':
        ud_idx = i

assert ud_idx is not None
max_entries = (first_lba - part_lba) * SECTOR // part_sz
new_num_parts = min(max_entries, ((num_parts // 32) + 1) * 32)
free_idx = num_parts
print('Expanding num_parts:', num_parts, '->', new_num_parts, 'max_entries:', max_entries)

entries = bytearray(entries_orig) + bytearray((new_num_parts - num_parts) * part_sz)

ud_off = ud_idx * part_sz
ud_tguid, ud_uguid, ud_flba, ud_llba, ud_attrs = struct.unpack_from('<16s16sQQQ', entries, ud_off)
linux_lbas = (LINUX_GIB * 1024**3) // SECTOR
linux_flba = ((ud_llba - linux_lbas + 1) // 256) * 256
linux_llba = ud_llba
new_ud_llba = linux_flba - 1

new_ud_gib = (new_ud_llba - ud_flba + 1) * SECTOR / (1024**3)
new_lx_gib = (linux_llba - linux_flba + 1) * SECTOR / (1024**3)
print(f"Plan: userdata LBA {ud_flba}..{new_ud_llba} ({new_ud_gib:.2f} GiB)")
print(f"Plan: linux    LBA {linux_flba}..{linux_llba} ({new_lx_gib:.2f} GiB)")
assert new_ud_gib > 200 and abs(new_lx_gib - LINUX_GIB) < 0.1

struct.pack_into('<Q', entries, ud_off + 40, new_ud_llba)
lx_off = free_idx * part_sz
lx_tguid = uuid.UUID('0FC63DAF-8483-4772-8E79-3D69D8477DE4').bytes_le
lx_uguid = uuid.uuid4().bytes_le
lx_name = 'linux'.encode('utf-16le').ljust(72, b'\x00')
struct.pack_into('<16s16sQQQ72s', entries, lx_off, lx_tguid, lx_uguid, linux_flba, linux_llba, 0, lx_name)
# pad entries to whole sectors
entries_padded = bytearray(entries) + b'\x00' * (((-len(entries)) % SECTOR))

new_pcrc = zlib.crc32(entries_padded[:new_num_parts*part_sz]) & 0xffffffff

hdr = bytearray(hdr_orig)
struct.pack_into('<II', hdr, 80, new_num_parts, part_sz)
struct.pack_into('<I', hdr, 88, new_pcrc)
struct.pack_into('<I', hdr, 16, 0)
struct.pack_into('<I', hdr, 16, zlib.crc32(hdr[:hsz]) & 0xffffffff)

bak_hdr = bytearray(hdr)
struct.pack_into('<QQ', bak_hdr, 24, bak_lba, cur_lba)
struct.pack_into('<Q', bak_hdr, 72, bak_part_lba)
struct.pack_into('<I', bak_hdr, 16, 0)
struct.pack_into('<I', bak_hdr, 16, zlib.crc32(bak_hdr[:hsz]) & 0xffffffff)

os.makedirs('gpt_patch', exist_ok=True)
open('gpt_patch/primary_entries.bin', 'wb').write(entries_padded)          # write at part_lba (2)
open('gpt_patch/primary_header.bin', 'wb').write(hdr)                      # write at cur_lba (1)
open('gpt_patch/backup_entries.bin', 'wb').write(entries_padded)           # write at bak_part_lba (last_lba+1)
open('gpt_patch/backup_header.bin', 'wb').write(bak_hdr)                   # write at bak_lba

meta = dict(linux_flba=linux_flba, linux_llba=linux_llba, ud_flba=ud_flba, new_ud_llba=new_ud_llba,
            part_lba=part_lba, bak_part_lba=bak_part_lba, bak_lba=bak_lba, num_parts=new_num_parts,
            new_pcrc=new_pcrc, size_bytes=(linux_llba-linux_flba+1)*4096)
json.dump(meta, open('gpt_patch/meta.json', 'w'), indent=2)

# Round-trip verify
for label, h in [('primary', bytes(hdr)), ('backup', bytes(bak_hdr))]:
    ff = list(struct.unpack_from('<8sIIIIQQQQ16sQIII', h, 0))
    chk = bytearray(h[:ff[2]])
    struct.pack_into('<I', chk, 16, 0)
    assert zlib.crc32(chk) & 0xffffffff == ff[3], label
print('Meta:', meta)
print('GPT patch generated and CRC verified OK.')
