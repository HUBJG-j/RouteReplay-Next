param([string]$InputBc,[string]$OutputObject,[string]$Triple,[string]$CompilerDirectory=$env:LLVM_ANDROID_DIR)
$ErrorActionPreference='Stop'
if(!$CompilerDirectory){$CompilerDirectory=Join-Path $PSScriptRoot '..\..\.tools\build\android-15'}
if(Test-Path -LiteralPath $CompilerDirectory){$env:PATH=$CompilerDirectory+';'+$env:PATH}
Add-Type -TypeDefinition @'
using System;
using System.Runtime.InteropServices;
public static class LlvmProbeCompiler {
 const string D="libLLVM_android.dll";
 [DllImport(D,CallingConvention=CallingConvention.Cdecl)] public static extern IntPtr LLVMContextCreate();
 [DllImport(D,CallingConvention=CallingConvention.Cdecl)] public static extern int LLVMCreateMemoryBufferWithContentsOfFile(string p,out IntPtr b,out IntPtr error);
 [DllImport(D,CallingConvention=CallingConvention.Cdecl)] public static extern int LLVMParseBitcodeInContext2(IntPtr c,IntPtr b,out IntPtr module);
 [DllImport(D,CallingConvention=CallingConvention.Cdecl)] public static extern void LLVMInitializeAArch64TargetInfo();
 [DllImport(D,CallingConvention=CallingConvention.Cdecl)] public static extern void LLVMInitializeAArch64Target();
 [DllImport(D,CallingConvention=CallingConvention.Cdecl)] public static extern void LLVMInitializeAArch64TargetMC();
 [DllImport(D,CallingConvention=CallingConvention.Cdecl)] public static extern void LLVMInitializeAArch64AsmPrinter();
 [DllImport(D,CallingConvention=CallingConvention.Cdecl)] public static extern void LLVMInitializeAArch64AsmParser();
 [DllImport(D,CallingConvention=CallingConvention.Cdecl)] public static extern void LLVMInitializeX86TargetInfo();
 [DllImport(D,CallingConvention=CallingConvention.Cdecl)] public static extern void LLVMInitializeX86Target();
 [DllImport(D,CallingConvention=CallingConvention.Cdecl)] public static extern void LLVMInitializeX86TargetMC();
 [DllImport(D,CallingConvention=CallingConvention.Cdecl)] public static extern void LLVMInitializeX86AsmPrinter();
 [DllImport(D,CallingConvention=CallingConvention.Cdecl)] public static extern void LLVMInitializeX86AsmParser();
 [DllImport(D,CallingConvention=CallingConvention.Cdecl)] public static extern int LLVMGetTargetFromTriple(string triple,out IntPtr target,out IntPtr error);
 [DllImport(D,CallingConvention=CallingConvention.Cdecl)] public static extern IntPtr LLVMCreateTargetMachine(IntPtr target,string triple,string cpu,string features,int opt,int reloc,int model);
 [DllImport(D,CallingConvention=CallingConvention.Cdecl)] public static extern void LLVMSetTarget(IntPtr module,string triple);
 [DllImport(D,CallingConvention=CallingConvention.Cdecl)] public static extern IntPtr LLVMCreateTargetDataLayout(IntPtr machine);
 [DllImport(D,CallingConvention=CallingConvention.Cdecl)] public static extern void LLVMSetModuleDataLayout(IntPtr module,IntPtr data);
 [DllImport(D,CallingConvention=CallingConvention.Cdecl)] public static extern int LLVMTargetMachineEmitToFile(IntPtr machine,IntPtr module,string file,int type,out IntPtr error);
 [DllImport(D,CallingConvention=CallingConvention.Cdecl)] public static extern int LLVMParseIRInContext(IntPtr c,IntPtr b,out IntPtr module,out IntPtr error);
 public static void Emit(string input,string output,string triple) {
  LLVMInitializeAArch64TargetInfo();LLVMInitializeAArch64Target();LLVMInitializeAArch64TargetMC();LLVMInitializeAArch64AsmPrinter();LLVMInitializeAArch64AsmParser();
  LLVMInitializeX86TargetInfo();LLVMInitializeX86Target();LLVMInitializeX86TargetMC();LLVMInitializeX86AsmPrinter();LLVMInitializeX86AsmParser();
  IntPtr b,e,m,t; var c=LLVMContextCreate();
  if(LLVMCreateMemoryBufferWithContentsOfFile(input,out b,out e)!=0)throw new Exception(Marshal.PtrToStringAnsi(e));
  if(LLVMParseIRInContext(c,b,out m,out e)!=0)throw new Exception(Marshal.PtrToStringAnsi(e));
  if(LLVMGetTargetFromTriple(triple,out t,out e)!=0)throw new Exception(Marshal.PtrToStringAnsi(e));
  var machine=LLVMCreateTargetMachine(t,triple,"generic","",2,2,0);
  if(machine==IntPtr.Zero)throw new Exception("Target machine creation failed");
  LLVMSetTarget(m,triple);LLVMSetModuleDataLayout(m,LLVMCreateTargetDataLayout(machine));
  if(LLVMTargetMachineEmitToFile(machine,m,output,1,out e)!=0)throw new Exception(Marshal.PtrToStringAnsi(e));
 }
}
'@
[LlvmProbeCompiler]::Emit($InputBc,$OutputObject,$Triple)
