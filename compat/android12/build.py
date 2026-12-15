from pathlib import Path
import subprocess,json,hashlib,struct,sys
ROOT=Path(__file__).resolve().parent
PROJECT=ROOT.parents[1]
TOOLS=PROJECT/'.tools/build/android-15'
OUT=PROJECT/'.build/compat010/shim-build';OUT.mkdir(parents=True,exist_ok=True)
# Confirmed on VM7: /data/local is root:root 0751 on ext4
# (rw,seclabel,noatime) and executable; /mnt is tmpfs noexec. Keep this path
# in sync with compat_test7.STAGE_DIR and the pinned SHIM hash.
STOCK_SOURCE='/data/local/mumu-compat12/libnb.original.so'
strings={
 'stock':STOCK_SOURCE,
 'houdini':'/system/lib64/libhoudini.so',
 'interface':'NativeBridgeItf',
 'tag':'MuMuPtraceCompat',
 'ctorok':'NativeBridge wrapper initialized',
 'ctorfail':'NativeBridge wrapper could not load original callbacks',
 'applied':'Applied unsupported-ptrace error response',
 'guardfail':'Runtime byte guard rejected incompatible library',
 'protectfail':'Runtime page permission operation failed',
 'loadfail':'Could not resolve loaded translator interface',
}
def pointer(name):
 n=len(strings[name].encode())+1
 return f'getelementptr inbounds ([{n} x i8], [{n} x i8]* @str_{name}, i64 0, i64 0)'
def log(name):return f'call i32 (i32, i8*, i8*, ...) @__android_log_print(i32 4, i8* {pointer("tag")}, i8* {pointer(name)})'
declarations=[]
for name,value in strings.items():
 raw=value.encode()+b'\0';escaped=''.join(chr(b) if 32<=b<127 and b not in (34,92) else f'\\{b:02X}' for b in raw)
 declarations.append(f'@str_{name} = private unnamed_addr constant [{len(raw)} x i8] c"{escaped}"')
old_stub=int.from_bytes(bytes.fromhex('0f1f40000f1f8000'),'little',signed=True)
new_stub=int.from_bytes(bytes.fromhex('6ada58e9eaffffff'),'little',signed=True)
ir='\n'.join(declarations)+f'''
target triple = "x86_64-linux-android"
@NativeBridgeItf = global [20 x i64] zeroinitializer, align 8
@original_get_trampoline = internal global i8* null
@original_get_trampoline_jni = internal global i8* null
@original_get_trampoline_fp = internal global i8* null
@patch_state = internal global i32 0
@llvm.global_ctors = appending global [1 x {{ i32, void ()*, i8* }}] [{{ i32, void ()*, i8* }} {{ i32 65535, void ()* @wrapper_ctor, i8* null }}]
declare i8* @dlopen(i8*, i32)
declare i8* @dlsym(i8*, i8*)
declare i32 @dladdr(i8*, i8*)
declare i8* @memcpy(i8*, i8*, i64)
declare i8* @memset(i8*, i32, i64)
declare i32 @mprotect(i8*, i64, i32)
declare i32 @getpagesize()
declare i32 @__android_log_print(i32, i8*, i8*, ...)

define internal void @wrapper_ctor() {{
entry:
 %handle = call i8* @dlopen(i8* {pointer('stock')}, i32 1)
 %has_handle = icmp ne i8* %handle, null
 br i1 %has_handle, label %lookup, label %bad_table
lookup:
 %original = call i8* @dlsym(i8* %handle, i8* {pointer('interface')})
 %present = icmp ne i8* %original, null
 %self = bitcast [20 x i64]* @NativeBridgeItf to i8*
 %different = icmp ne i8* %original, %self
 %valid = and i1 %present, %different
 br i1 %valid, label %copy, label %bad_table
copy:
 %ignored = call i8* @memcpy(i8* %self, i8* %original, i64 160)
 %ver_ptr = bitcast [20 x i64]* @NativeBridgeItf to i32*
 %ver = load i32, i32* %ver_ptr, align 8
 %init_slot = getelementptr inbounds [20 x i64], [20 x i64]* @NativeBridgeItf, i64 0, i64 1
 %init_integer = load i64, i64* %init_slot, align 8
 %tramp_slot = getelementptr inbounds [20 x i64], [20 x i64]* @NativeBridgeItf, i64 0, i64 3
 %tramp_integer = load i64, i64* %tramp_slot, align 8
 %ver_ok = icmp eq i32 %ver, 6
 %init_ok = icmp ne i64 %init_integer, 0
 %tramp_ok = icmp ne i64 %tramp_integer, 0
 %slots_ok = and i1 %init_ok, %tramp_ok
 %valid_table = and i1 %slots_ok, %ver_ok
 br i1 %valid_table, label %install, label %bad_table
install:
 %tramp_pointer = inttoptr i64 %tramp_integer to i8*
 store i8* %tramp_pointer, i8** @original_get_trampoline, align 8
 %wrapper = ptrtoint i8* (i8*, i8*, i8*, i32)* @wrapper_get_trampoline to i64
 store i64 %wrapper, i64* %tramp_slot, align 8
 %jni_slot = getelementptr inbounds [20 x i64], [20 x i64]* @NativeBridgeItf, i64 0, i64 18
 %jni_integer = load i64, i64* %jni_slot, align 8
 %jni_ok = icmp ne i64 %jni_integer, 0
 br i1 %jni_ok, label %install_jni, label %check_fp
install_jni:
 %jni_pointer = inttoptr i64 %jni_integer to i8*
 store i8* %jni_pointer, i8** @original_get_trampoline_jni, align 8
 %jni_wrapper = ptrtoint i8* (i8*, i8*, i8*, i32, i32)* @wrapper_get_trampoline_jni to i64
 store i64 %jni_wrapper, i64* %jni_slot, align 8
 br label %check_fp
check_fp:
 %fp_slot = getelementptr inbounds [20 x i64], [20 x i64]* @NativeBridgeItf, i64 0, i64 19
 %fp_integer = load i64, i64* %fp_slot, align 8
 %fp_ok = icmp ne i64 %fp_integer, 0
 br i1 %fp_ok, label %install_fp, label %done
install_fp:
 %fp_pointer = inttoptr i64 %fp_integer to i8*
 store i8* %fp_pointer, i8** @original_get_trampoline_fp, align 8
 %fp_wrapper = ptrtoint i8* (i8*, i8*, i32, i32)* @wrapper_get_trampoline_fp to i64
 store i64 %fp_wrapper, i64* %fp_slot, align 8
 br label %done
done:
 {log('ctorok')}
 ret void
bad_table:
 %self_zero = bitcast [20 x i64]* @NativeBridgeItf to i8*
 %zeroed = call i8* @memset(i8* %self_zero, i32 0, i64 160)
 {log('ctorfail')}
 ret void
}}

define internal i8* @wrapper_get_trampoline(i8* %handle, i8* %name, i8* %shorty, i32 %len) {{
entry:
 %raw = load i8*, i8** @original_get_trampoline, align 8
 %present = icmp ne i8* %raw, null
 br i1 %present, label %invoke, label %failed
invoke:
 %fn = bitcast i8* %raw to i8* (i8*, i8*, i8*, i32)*
 %tramp = call i8* %fn(i8* %handle, i8* %name, i8* %shorty, i32 %len)
 call void @repair_unsupported_ptrace()
 ret i8* %tramp
failed:
 ret i8* null
}}

define internal i8* @wrapper_get_trampoline_jni(i8* %handle, i8* %name, i8* %shorty, i32 %len, i32 %calltype) {{
entry:
 %raw = load i8*, i8** @original_get_trampoline_jni, align 8
 %present = icmp ne i8* %raw, null
 br i1 %present, label %invoke, label %failed
invoke:
 %fn = bitcast i8* %raw to i8* (i8*, i8*, i8*, i32, i32)*
 %tramp = call i8* %fn(i8* %handle, i8* %name, i8* %shorty, i32 %len, i32 %calltype)
 call void @repair_unsupported_ptrace()
 ret i8* %tramp
failed:
 ret i8* null
}}

define internal i8* @wrapper_get_trampoline_fp(i8* %fnptr, i8* %name, i32 %len, i32 %calltype) {{
entry:
 %raw = load i8*, i8** @original_get_trampoline_fp, align 8
 %present = icmp ne i8* %raw, null
 br i1 %present, label %invoke, label %failed
invoke:
 %fn = bitcast i8* %raw to i8* (i8*, i8*, i32, i32)*
 %tramp = call i8* %fn(i8* %fnptr, i8* %name, i32 %len, i32 %calltype)
 call void @repair_unsupported_ptrace()
 ret i8* %tramp
failed:
 ret i8* null
}}
define internal void @repair_unsupported_ptrace() {{
entry:
 %done = load i32, i32* @patch_state, align 4
 %already = icmp ne i32 %done, 0
 br i1 %already, label %return, label %resolve
resolve:
 %handle = call i8* @dlopen(i8* {pointer('houdini')}, i32 1)
 %h_ok = icmp ne i8* %handle, null
 br i1 %h_ok, label %lookup_symbol, label %load_failed
lookup_symbol:
 %iface = call i8* @dlsym(i8* %handle, i8* {pointer('interface')})
 %iface_present = icmp ne i8* %iface, null
 br i1 %iface_present, label %locate, label %load_failed
locate:
 %info = alloca [4 x i8*], align 8
 %info_bytes = bitcast [4 x i8*]* %info to i8*
 %located = call i32 @dladdr(i8* %iface, i8* %info_bytes)
 %l_ok = icmp ne i32 %located, 0
 br i1 %l_ok, label %base, label %load_failed
base:
 %base_slot = getelementptr inbounds [4 x i8*], [4 x i8*]* %info, i64 0, i64 1
 %module_base = load i8*, i8** %base_slot, align 8
 %branch_bytes = getelementptr inbounds i8, i8* %module_base, i64 3335749
 %padding_bytes = getelementptr inbounds i8, i8* %module_base, i64 3335765
 %probe_info = alloca [4 x i8*], align 8
 %probe_bytes = bitcast [4 x i8*]* %probe_info to i8*
 %probe_located = call i32 @dladdr(i8* %branch_bytes, i8* %probe_bytes)
 %probe_ok = icmp ne i32 %probe_located, 0
 %probe_slot = getelementptr inbounds [4 x i8*], [4 x i8*]* %probe_info, i64 0, i64 1
 %probe_base = load i8*, i8** %probe_slot, align 8
 %same_base = icmp eq i8* %probe_base, %module_base
 %map_ok = and i1 %probe_ok, %same_base
 br i1 %map_ok, label %read_bytes, label %guard_failed
read_bytes:
 %branch = bitcast i8* %branch_bytes to i16*
 %padding = bitcast i8* %padding_bytes to i64*
 %branch_value = load i16, i16* %branch, align 1
 %padding_value = load i64, i64* %padding, align 1
 %branch_original = icmp eq i16 %branch_value, 49203
 %padding_original = icmp eq i64 %padding_value, {old_stub}
 %compatible = and i1 %branch_original, %padding_original
 br i1 %compatible, label %permissions, label %guard_failed
permissions:
 %page_size_32 = call i32 @getpagesize()
 %ps_ok = icmp sgt i32 %page_size_32, 0
 br i1 %ps_ok, label %page_ready, label %permission_failed
page_ready:
 %page_size = sext i32 %page_size_32 to i64
 %mask = sub i64 0, %page_size
 %address = ptrtoint i8* %branch_bytes to i64
 %page_integer = and i64 %address, %mask
 %page = inttoptr i64 %page_integer to i8*
 %writable = call i32 @mprotect(i8* %page, i64 %page_size, i32 7)
 %write_ok = icmp eq i32 %writable, 0
 br i1 %write_ok, label %patch, label %permission_failed
patch:
 store volatile i64 {new_stub}, i64* %padding, align 1
 fence seq_cst
 store volatile i16 3819, i16* %branch, align 1
 fence seq_cst
 %restored = call i32 @mprotect(i8* %page, i64 %page_size, i32 5)
 %restore_ok = icmp eq i32 %restored, 0
 br i1 %restore_ok, label %success, label %permission_failed
success:
 store i32 1, i32* @patch_state, align 4
 {log('applied')}
 ret void
guard_failed:
 store i32 -1, i32* @patch_state, align 4
 {log('guardfail')}
 ret void
permission_failed:
 store i32 -2, i32* @patch_state, align 4
 {log('protectfail')}
 ret void
load_failed:
 {log('loadfail')}
 ret void
return:
 ret void
}}
'''
# Android12: retain the exact 18-slot stock ABI and change only TRACEME's synthetic success.
ir=ir.replace('[20 x i64]','[18 x i64]').replace('i64 160','i64 144')
a=ir.index(' %jni_slot =');b=ir.index('done:',a)
ir=ir[:a]+' br label %done\n'+ir[b:]
a=ir.index('define internal i8* @wrapper_get_trampoline_jni');b=ir.index('define internal void @repair_unsupported_ptrace',a)
ir=ir[:a]+ir[b:]
ir=ir.replace('i64 3335749','i64 3271268').replace('i64 3335765','i64 3271782')
ir=ir.replace('%branch = bitcast i8* %branch_bytes to i16*','%branch = bitcast i8* %branch_bytes to i64*')
ir=ir.replace('%branch_value = load i16, i16* %branch, align 1','%branch_value = load i64, i64* %branch, align 1')
ir=ir.replace('%branch_original = icmp eq i16 %branch_value, 49203','%branch_original = icmp eq i64 %branch_value, 1223500912705587')
ir=ir.replace('%padding_original = icmp eq i64 %padding_value, 36062946308136719','%padding_original = icmp eq i64 %padding_value, 140870884007695')
ir=ir.replace('store volatile i64 -90574366102, i64* %padding, align 1','store volatile i64 -6648989427094, i64* %padding, align 1')
ir=ir.replace('store volatile i16 3819, i16* %branch, align 1','%prior_branch = atomicrmw xchg i64* %branch, i64 1222656930217449 seq_cst')
# LLVM requires target declarations before global definitions.
ir=ir.replace('target triple = "x86_64-linux-android"\n','')
ir='target triple = "x86_64-linux-android"\n'+ir
(OUT/'compat_bridge.ll').write_text(ir,'utf8')
def inject_dt_init(path, symbol='wrapper_ctor'):
    # LLD 9.0.7 ignores -init for this link; inject DT_INIT explicitly.
    sys.path.insert(0, str(ROOT))
    import elf_review as elf
    data=bytearray(Path(path).read_bytes())
    e=elf.load(str(path))
    st=elf.sec(e,'.symtab'); strt=elf.sec(e,'.strtab')
    if st is None or strt is None: raise RuntimeError('no symtab')
    sd=bytes(data[strt[4]:strt[4]+strt[5]])
    ctor=None
    for i in range(st[5]//st[9]):
        o=st[4]+i*st[9]
        nm,info,oth,shn,val,sz=struct.unpack_from('<IBBHQQ',data,o)
        z=sd.find(b'\x00',nm)
        if sd[nm:z].decode('latin1')==symbol: ctor=val; break
    if ctor is None: raise RuntimeError('ctor symbol not found')
    dyn=elf.sec(e,'.dynamic'); es=dyn[9] or 16
    # No free tag slot: reuse DT_FLAGS/DF_SYMBOLIC (link-time -Bsymbolic already bound refs)
    # or DT_RELACOUNT as a last resort, keeping the DT_NULL terminator intact.
    victim=None
    for i in range(dyn[5]//es):
        o=dyn[4]+i*es
        tg=struct.unpack_from('<q',data,o)[0]
        if tg==30: victim=o; break
        if tg==0x6ffffff9 and victim is None: victim=o
    if victim is None: raise RuntimeError('no tag slot for DT_INIT')
    struct.pack_into('<qQ',data,victim,12,ctor)
    Path(path).write_bytes(data)
    return ctor

def run(*args):
 r=subprocess.run(list(map(str,args)),capture_output=True,encoding='utf8',errors='replace',timeout=45,creationflags=0x08000000)
 if r.returncode:raise RuntimeError(r.stdout+r.stderr)
 return r.stdout+r.stderr
run('C:/Windows/SysWOW64/WindowsPowerShell/v1.0/powershell.exe','-NoProfile','-ExecutionPolicy','Bypass','-File',ROOT/'Emit-IR.ps1','-InputBc',OUT/'compat_bridge.ll','-OutputObject',OUT/'compat_bridge.o','-Triple','x86_64-linux-android')
stub=PROJECT/'.build/compat010/stub.o'
for name in ('libc.so','libdl.so','liblog.so'):
 run(TOOLS/'lld.exe','-flavor','gnu','-m','elf_x86_64','-shared','-soname',name,'-o',OUT/name,stub)
run(TOOLS/'lld.exe','-flavor','gnu','-m','elf_x86_64','-shared','-Bsymbolic','-soname','libmumucompat.so','--no-as-needed','-L'+str(OUT),'-lc','-ldl','-llog','-o',OUT/'libmumucompat.so',OUT/'compat_bridge.o')
print(json.dumps({'dt_init':hex(inject_dt_init(OUT/'libmumucompat.so'))}))
data=(OUT/'libmumucompat.so').read_bytes()
assert struct.unpack_from('<H',data,18)[0]==62
print(json.dumps({'file':str(OUT/'libmumucompat.so'),'bytes':len(data),'sha256':hashlib.sha256(data).hexdigest()},indent=2))
