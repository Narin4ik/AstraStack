import sys
from pathlib import Path
from subprocess import run
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "astra"))
from common import BASE
from guard import compile_program, policy
from main import parse

for mode in ("monitor", "filter"):
    with TemporaryDirectory() as folder:
        root = Path(folder)
        config = parse(
            [
                "guard",
                "--interface",
                "eth0",
                "--mode",
                mode,
                "--enable-filter",
                "--allow",
                "0.0.0.1",
                "--deny",
                "0.0.0.2",
                "--pps",
                "3",
                "--handshakes",
                "1",
            ]
        )
        header, rules = policy(config)
        compile_program(root, header)
        assert ("counter drop" in rules) == (mode == "filter")
        run(
            [
                "cc",
                "-O2",
                "-DFIXTURE",
                "-I",
                root,
                BASE / "ingress.c",
                "-o",
                root / "fixture",
            ],
            check=True,
        )
        run([root / "fixture"], check=True)
        print(mode, "BPF object + packet fixture OK")
