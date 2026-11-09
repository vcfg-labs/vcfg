# Builds the physhm creator (stage B) as a static PIE ELF for an ELF loader that runs payloads as separate processes
# (ps4-payload-dev/elfldr, port 9021). No SDK and no libc: creator.c only. Output: build/physhm_creator/physhm_creator.elf
$ErrorActionPreference = 'Stop'
$root = Split-Path (Split-Path $PSScriptRoot -Parent) -Parent
$cfg = Get-Content (Join-Path $root 'config.json') -Raw | ConvertFrom-Json
$ll = $cfg.llvm_bin
$out = Join-Path $root 'build/physhm_creator'
New-Item -ItemType Directory -Path $out -Force | Out-Null
function Run([string]$Exe, [string[]]$Arguments) {
    & $Exe @Arguments
    if ($LASTEXITCODE -ne 0) { throw "$Exe exited with $LASTEXITCODE" }
}
Run "$ll/clang.exe" @('--target=x86_64-pc-freebsd12-elf', '-O1', '-fPIE', '-ffreestanding', '-fno-builtin', '-nostdlib',
    '-fno-stack-protector', '-fno-asynchronous-unwind-tables', '-fvisibility=hidden', '-Wall', '-Wextra', '-Werror',
    '-c', "$PSScriptRoot/creator.c", '-o', "$out/creator.o")
Run "$ll/ld.lld.exe" @("$out/creator.o", '-o', "$out/physhm_creator.elf", '-m', 'elf_x86_64', '-pie', '--no-dynamic-linker',
    '-static', '-e', '_start', '-z', 'max-page-size=0x4000', '--build-id=none')
Get-Item "$out/physhm_creator.elf" | Select-Object FullName, Length
Write-Host "SHA256 $((Get-FileHash "$out/physhm_creator.elf" -Algorithm SHA256).Hash)"
