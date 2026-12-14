"""Build a small instrumented version of the bundled example, then replay three inputs."""

import argparse
import subprocess
import tempfile
from pathlib import Path


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--clang", default="clang")
    args = parser.parse_args()
    source = Path(__file__).resolve().with_suffix(".c")
    with tempfile.TemporaryDirectory() as folder:
        work = Path(folder)
        (work / "valid.txt").write_text("8 6 10\n", encoding="ascii")
        (work / "negative.txt").write_text("8 -3 10\n", encoding="ascii")
        binary = work / "replay.exe"
        subprocess.run([args.clang, "-std=c11", "-Wall", "-Wextra", str(source), "-o", str(binary)],
                       check=True)
        subprocess.run([str(binary)], cwd=work, check=True)


if __name__ == "__main__":
    main()
