"""Start an isolated mgv HTTP service for browser tests."""
import argparse
import json
import os
from pathlib import Path

import numpy as np
import uvicorn

from app import main
from app.api import harness
from app.tools import mindcmd_adapter
from tests.support import RegressionLLM


class BrowserJobManager(main.JobManager):
    def _register_default_stages(self):
        super()._register_default_stages()
        self.register_stage("atc_compile", self._fixture_compile)

    @staticmethod
    async def _fixture_compile(manager, job, case):
        attempt = manager.case_dir(job, case)
        out = attempt / "npu"
        out.mkdir()
        dumps = []
        for reference in (attempt / "golden").glob("*.npy"):
            dump = out / (reference.stem + ".0.1.bin")
            values = np.load(reference, allow_pickle=False).astype(np.float32)
            if "精度定位回归" in job.prompt:
                values *= 2
            values.tofile(dump)
            dumps.append(str(dump))
        case.npu_report = {"sim_dump": dumps[0], "sim_dumps": dumps}
        if job.options.get("harness_pair"):
            (out / "target.json").write_text(json.dumps({"observed_soc": job.options["soc"]}))
        for line in ("ATC fixture line one", "ATC fixture line two"):
            manager.store.emit(job.job_id, "stage.log", {"line": line, "level": "info"},
                               case_id=case.case_id, stage="atc_compile")
        return {"image": "fixture-local", "soc": "fixture"}


def serve():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, required=True)
    args = parser.parse_args()
    main.LLMClient = RegressionLLM
    main.JobManager = BrowserJobManager
    async def resolve_fixture_image(image):
        return "sha256:" + "1" * 64

    mindcmd_adapter.resolve_image = resolve_fixture_image
    async def probe_fixture_backend(manager, target, image):
        return {"ok": True, "image": image, "image_id": "sha256:" + ("1" if target == "Hi3519DV500" else "2") * 64}

    harness.probe_backend = probe_fixture_backend
    app = main.build_app(web_dist=Path(os.environ["MGV_E2E_WEB_DIST"]))
    uvicorn.run(app, host="127.0.0.1", port=args.port, log_level="warning")


if __name__ == "__main__":
    serve()
