"""Single-process, atomic JSON persistence. Artifacts are immutable per attempt."""
import json
import os
from pathlib import Path
from threading import RLock
from uuid import uuid4


class Store:
    def __init__(self, root):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)
        self.lock = RLock()

    def read(self, name, default=None):
        with self.lock:
            path = self.root / name
            return json.loads(path.read_text(encoding="utf-8")) if path.exists() else default

    def write(self, name, value):
        with self.lock:
            path = self.root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            tmp = path.with_name(path.name + "." + uuid4().hex + ".tmp")
            tmp.write_text(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False), encoding="utf-8")
            os.replace(tmp, path)

    def update(self, project_id, fn):
        with self.lock:
            name = f"projects/{project_id}/project.json"
            project = self.read(name)
            if project is None:
                raise ValueError("泛化任务不存在")
            fn(project)
            self.write(name, project)
            return project
