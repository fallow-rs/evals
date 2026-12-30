#!/usr/bin/env python3
"""Write the SHA-256 of the inputs of a study to its study.json.

Usage: freeze_study.py studies/04-mutation-feedback
"""

import hashlib
import json
import pathlib
import sys

INPUTS = ("PREREGISTRATION.md", "harness.json", "prompts", "scripts", "container", "data")


def main():
    study = pathlib.Path(sys.argv[1])
    paths = [p for name in INPUTS for p in ([study / name] if (study / name).is_file() else (study / name).rglob("*"))]
    files = sorted(p for p in paths if p.is_file() and "__pycache__" not in p.parts)
    meta = json.loads((study / "study.json").read_text())
    meta["frozen_files"] = {str(p.relative_to(study)): hashlib.sha256(p.read_bytes()).hexdigest() for p in files}
    (study / "study.json").write_text(json.dumps(meta, indent=2, ensure_ascii=False) + "\n")
    print(f"{len(files)} files")


if __name__ == "__main__":
    main()
