"""Reproducible coverage for common static ONNX operators."""

import asyncio
import os

import numpy as np
import onnx
import onnxruntime as ort
import pytest

from app import config
from app.core import runner
from app.core.events import EventStore
from app.dsl.ir2onnx import convert
from app.dsl.schema import validate_ir
from app.harness.seeds import copy_reproduction
from app.tools.mindcmd_adapter import MindcmdTool, resolve_image
from tests.operator_matrix import COMMON, CONV_VARIANTS, TOPK_VARIANTS, common_case, conv_case, topk_case


def _run_reference(tmp_path, fixture):
    ir, expected = fixture
    path = convert(validate_ir(ir), tmp_path)
    model = onnx.load(path)
    onnx.checker.check_model(model, full_check=True)
    options = ort.SessionOptions()
    options.intra_op_num_threads = 1
    options.graph_optimization_level = ort.GraphOptimizationLevel.ORT_DISABLE_ALL
    session = ort.InferenceSession(str(path), options, providers=["CPUExecutionProvider"])
    inputs = {item.name: np.load(tmp_path / "input" / f"{item.name}.npy") for item in session.get_inputs()}
    assert inputs.keys() == {item["Name"] for item in ir["Model_Inputs"]}
    assert all(np.array_equal(inputs[item["Name"]].ravel(), item["Data_Value"]) for item in ir["Model_Inputs"])
    assert [item.name for item in session.get_outputs()] == list(expected)
    actual = dict(zip(expected, session.run(None, inputs)))
    for name in expected:
        assert actual[name].shape == expected[name].shape
        assert actual[name].dtype == expected[name].dtype
    return inputs, actual, expected


@pytest.mark.parametrize("kernel,stride,group,asymmetric", CONV_VARIANTS)
def test_conv_bounded_coverage(tmp_path, kernel, stride, group, asymmetric):
    _, actual, expected = _run_reference(tmp_path, conv_case(kernel, stride, group, asymmetric))
    np.testing.assert_array_equal(actual["Y"], expected["Y"])


@pytest.mark.parametrize("axis,full_k,largest,ordered", TOPK_VARIANTS)
def test_topk_values_indices_and_ties(tmp_path, axis, full_k, largest, ordered):
    inputs, actual, expected = _run_reference(tmp_path, topk_case(axis, full_k, largest, ordered))
    indices = actual["Indices"]
    np.testing.assert_array_equal(actual["Values"], np.take_along_axis(inputs["X"], indices, axis))
    if ordered:
        np.testing.assert_array_equal(indices, expected["Indices"])
    else:
        np.testing.assert_array_equal(np.sort(indices, axis=axis), np.sort(expected["Indices"], axis=axis))


@pytest.mark.parametrize("name", COMMON)
def test_common_operator_reference(tmp_path, name):
    _, actual, expected = _run_reference(tmp_path, common_case(name))
    np.testing.assert_allclose(actual["Y"], expected["Y"], rtol=1e-6, atol=1e-7)


@pytest.mark.asyncio
@pytest.mark.skipif(os.environ.get("MGV_E2E_DOCKER") != "1", reason="opt-in native TopK dual-output check")
@pytest.mark.parametrize("target", ("Hi3519DV500", "Hi3516CV610"))
async def test_topk_native_outputs_on_platform(tmp_path, monkeypatch, target):
    source = tmp_path / "source"
    source.mkdir()
    ir, _ = topk_case(-1, False, 1, 1)
    convert(validate_ir(ir), source)
    prepared = tmp_path / "prepared"
    fingerprint = copy_reproduction(source, prepared)
    monkeypatch.setattr(runner, "JOBS_DIR", tmp_path / "jobs")
    image = config.load_settings()["npu"]["profiles"][target]["image"]
    store = EventStore(tmp_path / "operator.db")
    await store.open()
    manager = runner.JobManager(store, None, MindcmdTool())
    try:
        job_id = await manager.submit_prepared_model(
            "TopK 并列最大值、K=1、原生双输出",
            {"soc": target, "docker_image": image, "docker_image_id": await resolve_image(image),
             "strict_soc": True, "do_atc": True, "do_funcsim": True, "do_analyze": False,
             "precision": {"default": {"cosine_min": 0.95},
                           "outputs": {"Indices": {"cosine_min": 0.99999, "atol": 0, "rtol": 0}}}},
            {"kind": "operator-regression", **fingerprint}, prepared,
        )
        await asyncio.wait_for(manager._tasks[job_id], timeout=120)
        case, = manager.jobs[job_id].cases
        assert case.status == "passed", case.stages
        assert case.stages["onnx_build"]["summary"]["model_sha256"] == fingerprint["model_sha256"]
        assert case.stages["atc_compile"]["summary"]["observed_soc"] == target
        report = case.compare_result
        assert report["outputs"] == report["expected_outputs"] == 2
        assert set(report["tensors"]) == {"Values", "Indices"}
        assert report["tensors"]["Indices"]["max_abs"] == 0
    finally:
        await manager.shutdown()
        await store.close()
