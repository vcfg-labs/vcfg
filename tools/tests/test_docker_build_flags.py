"""Static: the Docker build compiles both plugins with the same flags as build.ps1 and classic/build.ps1."""
import pathlib
import re
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[2]
# Flags that change the code or the warnings; paths (-I, -isystem) and linker options are not compared.
FLAG = re.compile(r"""(?<![\w-])(--target=[\w-]+|-(?:f[a-z][\w-]*|mstack[\w-]*|W[\w=-]*|O\w|D\w+(?:=\w+)?))""")
# Values that a script takes from its arguments or files: only the name is compared.
BY_NAME = {"-DVCFG_VER", "-DVCFG_GIT_SHA", "-DVCFG_2BUF_TEST", "-DVCFG_BENCH", "-DVCFG_DEV_REMOTE"}


def rd(*p: str) -> str:
    return ROOT.joinpath(*p).read_text(encoding="utf-8").replace("\r\n", "\n")


def flags(text: str) -> set[str]:
    out = set()
    for f in FLAG.findall(text):
        name = f.split("=")[0]
        out.add(name if name in BY_NAME else f)
    return out


def one(pattern: str, text: str) -> str:
    m = re.findall(pattern, text, re.S | re.M)
    if len(m) != 1:
        raise AssertionError(f"{len(m)} matches for {pattern!r}")
    return m[0]


def ps1_list(name: str, text: str) -> str:
    return one(rf"^\${name} = @\((.*?)\)\n", text)


def sh_array(name: str, text: str) -> str:
    return one(rf"^{name}=\((.*?)\)$", text)


class TestDockerBuildFlags(unittest.TestCase):
    def setUp(self) -> None:
        self.sh = rd("tools", "docker-build", "build_inner.sh")
        self.shared = sh_array("WARN", self.sh) + " " + sh_array("COMMON_DEF", self.sh)
        self.plugin = one(r"^# 1\. New engine(.*?)^# 2\. Classic", self.sh)
        self.classic = one(r"^# 2\. Classic engine(.*?)^# 2b\.", self.sh)

    def same(self, windows: set[str], docker: set[str]) -> None:
        self.assertGreater(len(windows), 15)
        self.assertEqual(sorted(windows), sorted(docker))

    def test_plugin(self) -> None:
        ps = rd("build.ps1")
        stages = re.findall(r"'(\w+=\w+)'", ps1_list("release", ps))
        self.assertTrue(stages)
        text = " ".join([ps1_list("flags", ps), ps1_list("def", ps), *re.findall(r'^\$def \+= "(.*?)"', ps, re.M)])
        self.same(flags(text) | {f"-D{s}" for s in stages},
                  flags(" ".join([self.shared, sh_array("DEF", self.plugin), sh_array("FL", self.plugin)])))

    def test_classic(self) -> None:
        compile_line = one(r"^( *clang .*)$", self.classic)
        self.assertIn('"${xf[@]}"', compile_line)
        self.same(flags(ps1_list("flags", rd("classic", "build.ps1"))),
                  flags(" ".join([self.shared, sh_array("FL", self.classic), compile_line])))

    def test_classic_files_with_flags_of_their_own(self) -> None:
        names, own = one(r"\$fileFlags = if \(\$src\.BaseName -in (.*?)\) \{ @\((.*?)\) \}", rd("classic", "build.ps1"))
        sh_names, sh_own = one(r"in ([\w|]+)\) xf=\((.*?)\);;", self.classic)
        self.assertEqual(sorted(re.findall(r"'(\w+)'", names)), sorted(sh_names.split("|")))
        self.assertEqual(flags(own), flags(sh_own))
        self.assertTrue(flags(own))

    def test_dev_classic_is_compiled_the_same_way(self) -> None:
        dev = one(r"^# 2b\. Dev classic(.*?)^if \[ \"\$TESTS\"", self.sh)
        self.assertIn('classic_objs "$BD" 1', dev)
        self.assertNotRegex(dev, r"(?m)^\s*clang ")

    def test_git_sha_has_the_same_length(self) -> None:
        want = one(r"rev-parse --short=(\d+) HEAD", rd("build.ps1"))
        self.assertEqual(want, one(r"rev-parse --short=(\d+) HEAD", rd("tools", "docker-build", "build_all.sh")))


if __name__ == "__main__":
    unittest.main()
