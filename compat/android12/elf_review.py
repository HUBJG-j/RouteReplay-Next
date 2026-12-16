import struct, sys, hashlib, os

def rd(d, off, fmt, end='<'):
    return struct.unpack_from(end + fmt, d, off)

P32 = 'HHIIIIIHHHHHH'
P64 = 'HHIQQQIHHHHHH'
SH32 = 'IIIIIIIIII'
SH64 = 'IIQQQQIIQQ'
PH32 = 'IIIIIIII'
PH64 = 'IIQQQQQQ'

class E:
    pass

def load(path, listall=True):
    d = open(path, 'rb').read()
    e = E()
    e.d = d; e.path = path; e.out = []
    A = e.out.append
    A('== FILE %s size=%d' % (path, len(d)))
    A('sha256=%s' % hashlib.sha256(d).hexdigest())
    if d[:4] != b'\x7fELF':
        A('NOT ELF'); return e
    e.is64 = d[4] == 2
    end = '<' if d[5] == 1 else '>'
    e.end = end
    A('class=%d data=%d' % (d[4], d[5]))
    if e.is64:
        v = rd(d, 16, P64, end)
        e.phfmt, e.phsz, e.shfmt, e.shsz = PH64, 56, SH64, 64
    else:
        v = rd(d, 16, P32, end)
        e.phfmt, e.phsz, e.shfmt, e.shsz = PH32, 32, SH32, 40
    (e_type, e_machine, e_ver, e_entry, e_phoff, e_shoff, e_flags, e_ehsize,
     e_phentsize, e_phnum, e_shentsize, e_shnum, e_shstrndx) = v
    A('type=%d machine=%d entry=0x%x flags=0x%x phnum=%d shnum=%d' % (e_type, e_machine, e_entry, e_flags, e_phnum, e_shnum))
    secs = []
    for i in range(e_shnum):
        secs.append(rd(d, e_shoff + i * e_shentsize, e.shfmt, end))
    e.secs = secs
    shstr = secs[e_shstrndx]
    shd = d[shstr[4]:shstr[4]+shstr[5]]
    def sname(o):
        z = shd.find(b'\x00', o)
        return shd[o:z].decode('latin1')
    e.names = [sname(s[0]) for s in secs]
    A('--- SECTIONS ---')
    for i, s in enumerate(secs):
        A('[%2d] %-16s type=%d flags=0x%x addr=0x%x off=0x%x size=0x%x link=%d info=%d entsize=%d' % (i, e.names[i], s[1], s[2], s[3], s[4], s[5], s[6], s[7], s[9]))
    A('--- SEGMENTS ---')
    for i in range(e_phnum):
        ph = rd(d, e_phoff + i * e_phentsize, e.phfmt, end)
        if e.is64:
            pt, pf, po, pv, pp, pfs, pms, pa = ph
        else:
            pt, po, pv, pp, pfs, pms, pf, pa = ph
        A('PH[%d] type=%d flags=0x%x off=0x%x vaddr=0x%x filesz=0x%x memsz=0x%x' % (i, pt, pf, po, pv, pfs, pms))
    return e

def sec(e, name):
    for i, n in enumerate(e.names):
        if n == name:
            return e.secs[i]
    return None

def getstr(e, off, tab):
    z = tab.find(b'\x00', off)
    return tab[off:z].decode('latin1')

def dynsyms(e):
    ss = sec(e, '.dynsym'); st = sec(e, '.dynstr')
    out = []
    if not ss or not st:
        return out
    if e.is64:
        fmt, esz = 'IBBHQQ', 24
    else:
        fmt, esz = 'IIIBBH', 16
    n = ss[5] // (ss[9] or esz)
    tab = e.d[st[4]:st[4]+st[5]]
    for i in range(n):
        o = ss[4] + i * (ss[9] or esz)
        if e.is64:
            nm, info, other, shndx, val, sz = rd(e.d, o, fmt, e.end)
        else:
            nm, val, sz, info, other, shndx = rd(e.d, o, fmt, e.end)
        out.append(dict(name=getstr(e, nm, tab), value=val, size=sz, info=info, other=other, shndx=shndx))
    return out

def dump(e):
    A = e.out.append
    d = e.d
    ds = e.secs
    A('--- DYNAMIC ---')
    dyn = sec(e, '.dynamic')
    tags = {1:'NEEDED',2:'PLTRELSZ',3:'PLTGOT',4:'HASH',5:'STRTAB',6:'SYMTAB',7:'RELA',8:'RELASZ',9:'RELAENT',10:'STRSZ',11:'SYMENT',12:'INIT',13:'FINI',14:'SONAME',15:'RPATH',16:'SYMBOLIC',17:'REL',18:'RELSZ',19:'RELENT',20:'PLTREL',21:'DEBUG',22:'TEXTREL',23:'JMPREL',24:'BIND_NOW',25:'INIT_ARRAY',26:'FINI_ARRAY',27:'INIT_ARRAYSZ',28:'FINI_ARRAYSZ',29:'RUNPATH',30:'FLAGS',0x6ffffef5:'GNU_HASH',0x6ffffff0:'VERSYM',0x6ffffffb:'FLAGS_1',0x6ffffff9:'RELACOUNT'}
    if dyn:
        entsz = dyn[9] or (16 if e.is64 else 8)
        n = dyn[5] // entsz
        for i in range(n):
            if e.is64:
                tg, vl = rd(d, dyn[4] + i * entsz, 'qQ', e.end)
            else:
                tg, vl = rd(d, dyn[4] + i * entsz, 'iI', e.end)
            nm = tags.get(tg, hex(tg))
            if nm in ('STRTAB','SYMTAB','STRSZ','SYMENT','HASH','GNU_HASH','PLTGOT'):
                continue
            A('DYN %-12s 0x%x' % (nm, vl))
    syms = dynsyms(e)
    e.syms = syms
    A('--- DYNSYM count=%d ---' % len(syms))
    for s in syms:
        typ = s['info'] & 0xf
        bind = s['info'] >> 4
        if not s['name']:
            continue
        A('SYM %-34s val=0x%-6x size=%-5d type=%d bind=%d shndx=%d' % (s['name'], s['value'], s['size'], typ, bind, s['shndx']))
    extern = [s for s in syms if s['shndx'] == 0 and s['name']]
    A('--- UNDEFINED (imported) ---')
    for s in extern:
        A('IMP %s' % s['name'])
    A('--- RELOCATIONS ---')
    for i, sn in enumerate(e.names):
        if sn in ('.rela.dyn', '.rela.plt', '.rel.dyn', '.rel.plt'):
            s = ds[i]
            rela = s[1] == 4
            esz = s[9] or ((24 if rela else 16) if e.is64 else (12 if rela else 8))
            n = s[5] // esz
            syms2 = dynsyms(e)
            for k in range(n):
                o = s[4] + k * esz
                if e.is64:
                    if rela:
                        ro, ri, add = rd(d, o, 'QQq', e.end)
                    else:
                        ro, ri = rd(d, o, 'QQ', e.end); add = 0
                    styp = ri & 0xffffffff; sidx = ri >> 32
                else:
                    if rela:
                        ro, ri, add = rd(d, o, 'IIi', e.end)
                    else:
                        ro, ri = rd(d, o, 'II', e.end); add = 0
                    styp = ri & 0xff; sidx = ri >> 8
                nm = syms2[sidx]['name'] if sidx < len(syms2) else '?'
                A('REL %s off=0x%x type=%d sym=%s add=0x%x' % (sn, ro, styp, nm, add & 0xffffffffffffffff))
    A('--- STRINGS ---')
    seen = set()
    for i, sn in enumerate(e.names):
        if sn not in ('.rodata', '.data', '.data.rel.ro', '.comment', '.text'):
            continue
        s = ds[i]
        blob = d[s[4]:s[4]+s[5]]
        cur = []
        for j, b in enumerate(blob):
            if 32 <= b <= 126:
                cur.append(chr(b))
            else:
                if len(cur) >= 4:
                    t = ''.join(cur)
                    if t not in seen:
                        seen.add(t)
                        A('STR [%s+0x%x] %s' % (sn, j - len(cur), t[:140]))
                cur = []
        if len(cur) >= 4:
            t = ''.join(cur); seen.add(t); A('STR [%s+0x%x] %s' % (sn, len(blob)-len(cur), t[:140]))
    return e

def v2o(e, addr):
    for s in e.secs:
        if s[1] in (8, 0):
            continue
        if s[3] <= addr < s[3] + s[5]:
            return s[4] + (addr - s[3])
    return None

def near(e, val):
    best = None
    for s in e.syms:
        if not s['name'] or s['shndx'] == 0:
            continue
        if (s['info'] & 0xf) != 2 and (s['info'] & 0xf) != 1:
            continue
        if s['value'] <= val and (best is None or s['value'] > best['value']):
            best = s
    if best and val - best['value'] <= 0x2000:
        return '%s+0x%x' % (best['name'], val - best['value'])
    return None

def ptrs(e, label, addr, count, relocs):
    A = e.out.append
    A('--- %s vaddr=0x%x ---' % (label, addr))
    off = v2o(e, addr)
    if off is None:
        A('  not in file'); return
    words = []
    for i in range(count):
        if e.is64:
            v = rd(e.d, off + i * 8, 'Q', e.end)[0]
        else:
            v = rd(e.d, off + i * 4, 'I', e.end)[0]
        words.append(v)
    relmap = {}
    for r in e.relocs:
        if addr <= r[0] < addr + count * (8 if e.is64 else 4):
            relmap[r[0]] = r
    for i, v in enumerate(words):
        cur = addr + i * (8 if e.is64 else 4)
        extra = ''
        if relmap.get(cur):
            rr = relmap[cur]
            extra = ' RELOC sym=%s add=0x%x type=%d' % (rr[2], rr[3], rr[1])
            v = rr[3] & 0xffffffffffffffff
        A('  [%2d] 0x%016x %s%s' % (i, v, near(e, v) or '(data/none)', extra))

def coll_relocs(e):
    d = e.d; out = []
    for i, sn in enumerate(e.names):
        if sn not in ('.rela.dyn', '.rela.plt', '.rel.dyn', '.rel.plt'):
            continue
        s = e.secs[i]
        rela = s[1] == 4
        esz = s[9] or ((24 if rela else 16) if e.is64 else (12 if rela else 8))
        n = s[5] // esz
        for k in range(n):
            o = s[4] + k * esz
            if e.is64:
                if rela:
                    ro, ri, add = rd(d, o, 'QQq', e.end)
                else:
                    ro, ri = rd(d, o, 'QQ', e.end); add = 0
                styp = ri & 0xffffffff; sidx = ri >> 32
            else:
                if rela:
                    ro, ri, add = rd(d, o, 'IIi', e.end)
                else:
                    ro, ri = rd(d, o, 'II', e.end); add = 0
                styp = ri & 0xff; sidx = ri >> 8
            nm = e.syms[sidx]['name'] if sidx < len(e.syms) else ''
            out.append((ro, styp, nm, add))
    return out

def scan_kw(path, kws):
    d = open(path, 'rb').read()
    print('== SCAN %s size=%d sha256=%s' % (path, len(d), hashlib.sha256(d).hexdigest()))
    for kw in kws:
        print('kw %-16s count=%d' % (kw, d.count(kw.encode() if isinstance(kw, str) else kw)))

if __name__ == '__main__':
    import sys
    nb_path = sys.argv[1] if len(sys.argv) > 1 else 'runtime/libnb.so'
    houdini_path = sys.argv[2] if len(sys.argv) > 2 else 'runtime/libhoudini.so'
    e = load(nb_path)
    dump(e)
    e.syms = dynsyms(e)
    e.relocs = coll_relocs(e)
    hit = False
    for s in e.syms:
        if 'NativeBridge' in s['name'] or 'Itf' in s['name'] or 'itf' in s['name']:
            hit = True
            e.out.append('CANDIDATE data/func symbol: %s val=0x%x size=%d type=%d shndx=%d' % (s['name'], s['value'], s['size'], s['info'] & 0xf, s['shndx']))
            n = max(4, (s['size'] // (8 if e.is64 else 4)) if s['size'] else 24)
            ptrs(e, 'STRUCT ' + s['name'], s['value'], min(n, 32), e.relocs)
    if not hit:
        e.out.append('NO symbol containing NativeBridge/Itf in dynsym')
    init = sec(e, '.init_array')
    if init:
        ptrs(e, '.init_array', init[3], init[5] // (8 if e.is64 else 4), e.relocs)
    for sn in ('.data.rel.ro', '.data'):
        s = sec(e, sn)
        if s and s[5] >= 8 and s[5] <= 4096:
            ptrs(e, sn, s[3], s[5] // (8 if e.is64 else 4), e.relocs)
    print('\n'.join(e.out))
    scan_kw(houdini_path, ['ptrace', 'ENOSYS', 'NativeBridge', 'libnb.so', 'TracerPid', 'getenv'])
