# Builds tools/vpad_daemon/vpad_daemon.c as a freestanding, zero-relocation raw flat binary (vpad_daemon.bin)
# for GoldHEN BinLoader (:9090), plus runs a host unit test on the command/packet parser.
$ErrorActionPreference = 'Stop'
$root = Split-Path (Split-Path $PSScriptRoot -Parent) -Parent
$cfg = Get-Content (Join-Path $root 'config.json') -Raw | ConvertFrom-Json
$ll = $cfg.llvm_bin
$out = Join-Path $root 'build/vpad_daemon'
New-Item -ItemType Directory -Path $out -Force | Out-Null

function Run([string]$Exe, [string[]]$Arguments) {
    & $Exe @Arguments
    if ($LASTEXITCODE -ne 0) { throw "$Exe exited with $LASTEXITCODE" }
}

Run "$ll/clang.exe" @('--target=x86_64-pc-freebsd12-elf', '-O1', '-fPIE', '-ffreestanding', '-fno-builtin', '-nostdlib',
    '-fno-stack-protector', '-fno-asynchronous-unwind-tables', '-fvisibility=hidden', '-Wall', '-Wextra', '-Werror',
    '-c', "$PSScriptRoot/vpad_daemon.c", '-o', "$out/vpad_daemon.o")

Run "$ll/ld.lld.exe" @("$out/vpad_daemon.o", '-o', "$out/vpad_daemon.elf", '-m', 'elf_x86_64', '-pie', '--no-dynamic-linker',
    '-static', '-e', '_start', '-z', 'max-page-size=0x4000', '--build-id=none')

$rel = & "$ll/llvm-readelf.exe" @('-r', "$out/vpad_daemon.elf") 2>&1 | Out-String
if ($rel -match 'R_X86_64_RELATIVE' -or $rel -match 'R_X86_64_GLOB_DAT' -or $rel -match 'R_X86_64_JUMP_SLOT') {
    throw "vpad_daemon has runtime relocations - raw .bin would not relocate:`n$rel"
}
$sec = & "$ll/llvm-readelf.exe" @('-S', "$out/vpad_daemon.elf") 2>&1 | Out-String
if ($sec -match '\.got' -or $sec -match '\.rela\.dyn') {
    throw "vpad_daemon has a GOT or .rela.dyn:`n$sec"
}
Write-Host "[OK] reloc check: zero R_X86_64_RELATIVE / GOT / .rela.dyn"

Run "$ll/ld.lld.exe" @("$out/vpad_daemon.o", '-o', "$out/vpad_daemon.bin", '-m', 'elf_x86_64', '-e', '_start',
    '--oformat', 'binary', '-T', "$PSScriptRoot/raw.ld", '--build-id=none')

$bin = Get-Item "$out/vpad_daemon.bin"
Write-Host ("{0}  {1} bytes  SHA256 {2}" -f $bin.Name, $bin.Length, (Get-FileHash $bin -Algorithm SHA256).Hash)

$py = if ($cfg.python) { $cfg.python } else { 'python' }
Run $py @((Join-Path (Split-Path $PSScriptRoot -Parent) 'tests/test_vpad_daemon.py'))
