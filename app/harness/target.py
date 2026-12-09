"""Extract the target from executed ATC command lines."""
from __future__ import annotations

from pathlib import Path
import re
from typing import Annotated

from pydantic import StringConstraints

TARGET_PATTERN = r"^[A-Za-z][A-Za-z0-9_]{0,63}$"
Target = Annotated[str, StringConstraints(pattern=TARGET_PATTERN)]

_ATC_PATH = re.compile(r"(?:^|\s)[\"']?(?P<path>\S*/atc/bin/atc)(?=[\s\"'])")
_SOC = re.compile(r"--soc_version(?:=|\s+)[\"']?(?P<soc>[A-Za-z0-9_]+)", re.IGNORECASE)
_TARGETS = {"hi3519dv500": "Hi3519DV500", "19dv500": "Hi3519DV500",
            "hi3516cv610": "Hi3516CV610", "cv610": "Hi3516CV610"}


def target_evidence(log_path: Path, requested: str) -> dict:
    targets: set[str] = set()
    toolkits: set[str] = set()
    if log_path.is_file():
        with log_path.open(encoding="utf-8", errors="replace") as log:
            for line in log:
                if "[exec_command]" not in line:
                    continue
                command = _ATC_PATH.search(line)
                soc = _SOC.search(line)
                if command and soc:
                    value = soc["soc"]
                    targets.add(_TARGETS.get(value.casefold(), value))
                    match = re.search(r"/ascend-toolkit/([^/]+)/", command["path"])
                    if match:
                        toolkits.add(match[1])
    observed = next(iter(targets)) if len(targets) == 1 else None
    expected = _TARGETS.get(requested.casefold(), requested)
    status = "match" if observed == expected else "mismatch" if targets else "unknown"
    return {"requested_soc": requested, "observed_soc": observed,
            "observed_targets": sorted(targets), "atc_toolkits": sorted(toolkits),
            "target_attestation": status}
