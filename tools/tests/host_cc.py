"""The host C compiler for suites that build a whole small program (stdio, sscanf, main) out of extracted product code.

They were written for `cc` / `gcc` on Linux (the L0 container). On Windows there is no such name: clang is used, without
the flags its MSVC target cannot use (-fPIC, -lm, -pthread; -fsanitize=...: the sanitizer DLL is not on PATH, so the
program would not start) and without the CRT's "use sscanf_s" warnings, which -Werror turns into errors.
posix=True: the program is written against POSIX (opendir, unistd.h calls, files and pipes without \\r): host_posix/
holds small stand-ins for Windows.

    import host_cc
    subprocess.run(host_cc.cmd("-O1", "-Wall", "-Werror", str(c), "-o", str(exe)), check=True)
"""
import os
import pathlib
import shutil

# in front of the functions a -shared build is loaded for with ctypes (a Windows DLL exports nothing by itself)
EXPORT = "__declspec(dllexport) " if os.name == "nt" else ""
POSIX_INC = pathlib.Path(__file__).resolve().parent / "host_posix"
_NOT_ON_WINDOWS = ("-fPIC", "-lm", "-pthread")


def find(*names: str) -> str | None:
    """The first compiler of `names` (default clang, cc, gcc) that is installed."""
    return next((p for p in map(shutil.which, names or ("clang", "cc", "gcc")) if p), None)


def cmd(*args: str, posix: bool = False, cc: str | None = None) -> list[str]:
    """The compiler command for `args`."""
    cc = cc or find()
    assert cc, "no host C compiler (clang / cc / gcc)"
    if os.name != "nt":
        return [cc, *args]
    out = [cc, "-D_CRT_SECURE_NO_WARNINGS", "-D_CRT_NONSTDC_NO_WARNINGS"]
    if posix:
        out += ["-I", str(POSIX_INC), "-include", str(POSIX_INC / "unistd.h")]
    return out + [a for a in args if a not in _NOT_ON_WINDOWS and not a.startswith("-fsanitize=")]
