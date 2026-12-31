#!/usr/bin/env python3
"""The deepest call chain below each hook of the plugin, in bytes of stack, read out of the built ELF.

    python tools/stack_depth.py build/classic/vcfg_classic.elf [--objdump llvm-objdump] [--check] [--top 12] [--via NAME]

A game may call a hook on a stack of its own that has only a few KB (CUSA08034, CUSA08809: job fibers with 16 KB). own_stack.h moves the
flip and submit hooks to a stack of ours there, and it takes OS_NEED bytes for what they may use. --check (classic/build.ps1): exit 1 when
one of them goes deeper than OS_NEED without OS_LIBS. Then make a big array smaller or static, or raise OS_NEED and OS_SLOT.

The sum of the frames along direct calls. Not in it: what the system libraries use, and calls through a pointer (the functions in
the chain that make one are marked with *). So it is a lower bound; OS_LIBS is for the rest.
"""
import argparse
import pathlib
import re
import subprocess
import sys

MOVED = ("sceGnmSubmitAndFlipCommandBuffers_hook", "sceGnmSubmitAndFlipCommandBuffersForWorkload_hook", "sceVideoOutSubmitFlip_hook",
         "sceGnmSubmitCommandBuffers_hook", "sceGnmSubmitCommandBuffersForWorkload_hook")


HEADER = pathlib.Path(__file__).resolve().parents[1] / "classic" / "source" / "own_stack.h"


def limit() -> int:
    text = HEADER.read_text(encoding="utf-8")
    need, libs = (int(re.search(rf"^#define {n} (0x[0-9a-f]+)u", text, re.M).group(1), 16) for n in ("OS_NEED", "OS_LIBS"))
    return need - libs


def frames(lines):
    """name -> (bytes of its frame with the return address, direct callees, makes calls through a pointer)"""
    out, cur = {}, None
    for line in lines:
        m = re.match(r"^[0-9a-f]+\s+<([^>]+)>:", line)
        if m:
            cur = out.setdefault(m.group(1), dict(push=set(), align=0, sub=0, calls=set(), pointer=False))
            continue
        if cur is None or "\t" not in line:
            continue
        op = line.split("\t", 1)[1].strip()
        if m := re.match(r"pushq?\s+(%r\w+)", op):
            cur["push"].add(m.group(1))      # each register once: there can be a second way in
        elif m := re.match(r"subq?\s+\$(0x[0-9a-f]+|\d+), %rsp", op):
            size = int(m.group(1), 0)
            cur["sub"] = max(cur["sub"], size if size < 1 << 31 else 0)
        elif m := re.match(r"andq?\s+\$-(0x[0-9a-f]+|\d+), %rsp", op):      # a frame on a multiple of that
            cur["align"] = max(cur["align"], int(m.group(1), 0) - 8)
        elif re.match(r"(callq?|j[a-z]+)\s", op):
            m = re.search(r"<([^>+]+)>", op)
            if m:
                cur["calls"].add(m.group(1))
            elif op.startswith("call") and "*" in op:
                cur["pointer"] = True
    return {n: (8 + 8 * len(f["push"]) + f["align"] + f["sub"], f["calls"], f["pointer"]) for n, f in out.items()}


def deepest(table):
    """name -> (bytes, chain). In a recursion each function counts once."""
    memo = {}

    def walk(name, open_):
        if name in memo and open_.isdisjoint(memo[name][1]):
            return memo[name] + (True,)
        if name not in table or name in open_:
            return 0, (), name not in open_
        best, whole = (0, ()), True      # whole: no part was left out because it is open further up, so the result holds for every caller
        for callee in sorted(table[name][1]):
            if callee != name:
                size, chain, w = walk(callee, open_ | {name})
                best, whole = max(best, (size, chain)), whole and w
        r = (table[name][0] + best[0], (name,) + best[1])
        if whole or not open_:
            memo[name] = r
        return r + (whole,)

    sys.setrecursionlimit(20000)
    for name in table:
        walk(name, frozenset())
    return memo


def show(table, chain):
    return " > ".join(f"{n}{'*' if table[n][2] else ''} {table[n][0]}" for n in chain)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("elf")
    ap.add_argument("--objdump", default="llvm-objdump")
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--top", type=int, default=0, help="that many other hooks as well, the deepest first")
    ap.add_argument("--via", default="", help="the deepest chain of this function too")
    a = ap.parse_args()
    p = subprocess.Popen([a.objdump, "-d", "--no-show-raw-insn", a.elf], stdout=subprocess.PIPE, text=True, encoding="utf-8", errors="replace")
    table = frames(p.stdout)
    if p.wait() or not table:
        print(f"stack_depth: {a.objdump} could not read {a.elf}")
        return 2
    deep = deepest(table)
    missing = [h for h in MOVED if h not in deep]
    if missing:
        print("stack_depth: not in the ELF: " + ", ".join(missing))
        return 2
    worst = max(deep[h][0] for h in MOVED)
    for h in sorted(MOVED, key=lambda h: -deep[h][0]):
        print(f"stack_depth: {deep[h][0]:6d} B  {show(table, deep[h][1])}")
    for h in sorted((n for n in deep if n.endswith("_hook") and n not in MOVED), key=lambda n: -deep[n][0])[:a.top]:
        print(f"stack_depth: {deep[h][0]:6d} B, on the caller's stack  {show(table, deep[h][1])}")
    if a.via:
        print(f"stack_depth: {deep[a.via][0]:6d} B  {show(table, deep[a.via][1])}")
    if a.check:
        print(f"stack_depth: the deepest is {worst} B of {limit()} B (own_stack.h, OS_NEED without OS_LIBS)")
        return worst > limit()
    return 0


if __name__ == "__main__":
    sys.exit(main())
