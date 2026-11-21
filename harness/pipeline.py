"""Small deterministic dependency runner. AI never controls state transitions."""
from dataclasses import dataclass
from datetime import datetime, timezone
import traceback


def timestamp():
    return datetime.now(timezone.utc).isoformat()


@dataclass(frozen=True)
class Stage:
    id: str
    run: object
    requires: tuple = ()
    always: bool = False


class Pipeline:
    def __init__(self, stages):
        self.stages = list(stages)
        seen = set()
        for stage in self.stages:
            if stage.id in seen or any(dep not in seen for dep in stage.requires):
                raise ValueError("Stages must have unique IDs and topologically ordered dependencies")
            seen.add(stage.id)

    def run(self, context, observer=None):
        results = {}
        for stage in self.stages:
            started = timestamp()
            if not stage.always and any(results[dep]["status"] != "passed" for dep in stage.requires):
                result = {"stage": stage.id, "status": "skipped", "reason": "dependency_failed"}
            else:
                try:
                    result = dict(stage.run(context) or {})
                    result.update(stage=stage.id)
                    result.setdefault("status", "passed")
                except Exception as exc:
                    result = {"stage": stage.id, "status": "failed", "error_code": type(exc).__name__, "error": str(exc)}
                    if context.get("folder"):
                        # Stage IDs are constructed by trusted code, not model-provided paths.
                        filename = "pipeline-" + stage.id.replace(":", "-") + ".log"
                        (context["folder"] / filename).write_text(traceback.format_exc(), encoding="utf-8")
                        result["log"] = filename
            result.update(started_at=started, finished_at=timestamp())
            results[stage.id] = result
            if observer:
                observer(list(results.values()))
        return list(results.values())
