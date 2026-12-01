"""Start an isolated mgv HTTP service for browser tests."""
import argparse
import os
from pathlib import Path

import numpy as np
import uvicorn

from app import main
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
            np.load(reference, allow_pickle=False).astype(np.float32).tofile(dump)
            dumps.append(str(dump))
        case.npu_report = {"sim_dump": dumps[0], "sim_dumps": dumps}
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
    app = main.build_app(web_dist=Path(os.environ["MGV_E2E_WEB_DIST"]))
    uvicorn.run(app, host="127.0.0.1", port=args.port, log_level="warning")


if __name__ == "__main__":
    serve()
