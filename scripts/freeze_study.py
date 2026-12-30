#!/usr/bin/env python3
"""Write the SHA-256 of the inputs of a study to its study.json.

Usage: freeze_study.py studies/04-mutation-feedback
"""

import hashlib
import json
import pathlib
import subprocess
import sys

INPUTS = ("PREREGISTRATION.md", "harness.json", "prompts", "scripts", "container", "data")


def main():
    study = pathlib.Path(sys.argv[1])
    # Only tracked files, so that a local cache does not enter the list.
    listing = subprocess.run(["git", "ls-files", "-z", *INPUTS], cwd=study, check=True, capture_output=True, text=True)
    files = sorted(study / name for name in listing.stdout.split("\0") if name)
    meta = json.loads((study / "study.json").read_text())
    meta["frozen_files"] = {str(p.relative_to(study)): hashlib.sha256(p.read_bytes()).hexdigest() for p in files}
    (study / "study.json").write_text(json.dumps(meta, indent=2, ensure_ascii=False) + "\n")
    print(f"{len(files)} files")


if __name__ == "__main__":
    main()
