"""Location of the operator's library when running on the same computer."""

import os
from pathlib import Path


def local_library_directory() -> Path | None:
    directory = os.getenv("FOODSEEK_LIBRARY_DIRECTORY")
    if os.getenv("FOODSEEK_LOCAL") == "1" and directory:
        return Path(directory).expanduser().resolve()
    return None
