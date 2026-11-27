"""Resolve zero-addition reuse against this campaign's actual case evidence."""
import copy
import hashlib
import json
import re
from pathlib import PurePosixPath


def reuse_refs(project, root, references):
    """A real existing case may be planned/failed; existence is not a pass claim."""
    tasks = {task["id"]: task for task in project["tasks"]}
    records = []
    for reference in references:
        if reference.startswith("task:"):
            tid, relative = reference[5:], None
        elif re.fullmatch(r"[a-f0-9]{32}", reference):
            tid, relative = reference, None
        else:
            relative = PurePosixPath(reference)
            if ("\\" in reference or ":" in reference or relative.is_absolute()
                    or ".." in relative.parts or len(relative.parts) < 3
                    or relative.parts[0] != "tasks"):
                raise ValueError("零新增证据必须引用本主题task:<ID>或tasks/<ID>/实际文件")
            tid = relative.parts[1]
        task = tasks.get(tid)
        if task is None:
            raise ValueError("零新增证据引用了不存在或其他主题的用例")
        snapshot = {key: copy.deepcopy(task.get(key)) for key in ("id", "version", "fingerprint", "spec", "status", "model")}
        snapshot["run_ids"] = [run["id"] for run in task.get("runs", [])]
        record = {"reference": reference, "task_id": tid, "task_version": task.get("version", 1),
                  "status_at_design": task["status"], "task_snapshot": snapshot,
                  "task_snapshot_sha256": hashlib.sha256(json.dumps(snapshot, ensure_ascii=False, sort_keys=True).encode()).hexdigest()}
        if relative is not None:
            path = root.joinpath(*relative.parts)
            if any(root.joinpath(*relative.parts[:index]).is_symlink() for index in range(1, len(relative.parts) + 1)):
                raise ValueError("零新增证据不允许符号链接")
            if not path.is_file() or root.resolve() not in path.resolve().parents:
                raise ValueError("零新增证据文件不存在或越界")
            checksum = hashlib.sha256()
            with path.open("rb") as artifact:
                for chunk in iter(lambda: artifact.read(1024 * 1024), b""):
                    checksum.update(chunk)
            record.update(file=relative.as_posix(), sha256=checksum.hexdigest(), bytes=path.stat().st_size)
        records.append(record)
    return records
