"""Contract tests shared by the deterministic ATC sweep and its LLM planner."""

import json

import onnx
import pytest
from pydantic import ValidationError

from app.dsl.ir2onnx import convert
from app.dsl.schema import validate_ir
from app.harness.prompt import intent_messages, parse_intent
from app.harness.spec import (
    ConvCase, ConvSweep, build_ir, enumerate_cases, pairwise_coverage, pick_batch, validate_onnx,
)


def sweep(**overrides):
    return ConvSweep.model_validate({
        "resolutions": [[224, 224], [720, 1280], [2160, 3840]],
        "input_channels": [1, 4], "output_channels": [2, 4], "kernel_sizes": [1, 3],
        "strides": [1, 2], "dilations": [1], "groups": [1, 2], "paddings": ["same", "valid"],
        **overrides,
    })


@pytest.mark.parametrize("overrides", [
    {"input_channels": [True]}, {"kernel_sizes": ["3"]}, {"groups": []},
    {"resolutions": [[224]]}, {"resolutions": [[1, 0]]}, {"paddings": ["oversize"]},
    {"layout": "NHWC"}, {"batch": 2},
])
def test_sweep_rejects_unspecified_or_invalid_values(overrides):
    with pytest.raises(ValidationError):
        sweep(**overrides)


def test_combination_limit_and_unreachable_resolution_are_explicit():
    axes = list(range(1, 9))
    with pytest.raises(ValidationError, match="参数组合超过"):
        sweep(input_channels=axes, output_channels=axes, kernel_sizes=axes, dilations=axes)
    infeasible = sweep(input_channels=[256], output_channels=[256], kernel_sizes=[1],
                       groups=[1], resolutions=[[224, 224], [2160, 3840]])
    with pytest.raises(ValueError, match="2160×3840"):
        enumerate_cases(infeasible)


def test_batch_preserves_endpoints_and_exhausts_legal_space():
    config = sweep()
    candidates = enumerate_cases(config)
    assert 0 < len(candidates) < config.combination_count
    assert all(c.input_channels % c.groups == c.output_channels % c.groups == 0 for c in candidates)

    first = pick_batch(candidates, set(), 2)
    assert [c.resolution for c in first] == [(224, 224), (2160, 3840)]
    assert first == pick_batch(list(reversed(candidates)), set(), 2)

    seen = {c.key for c in first}
    before = pairwise_coverage(candidates, seen)
    while batch := pick_batch(candidates, seen, 7):
        assert len(batch) <= 7
        batch_keys = {c.key for c in batch}
        assert len(batch_keys) == len(batch) and not seen.intersection(batch_keys)
        seen.update(batch_keys)
    after = pairwise_coverage(candidates, seen)
    assert len(seen) == len(candidates)
    assert before["covered_pairs"] < after["covered_pairs"] == after["total_pairs"]

    only_baseline = pick_batch(candidates, [], 1)
    then_boundary = pick_batch(candidates, [only_baseline[0].key], 1)
    assert then_boundary[0].resolution == (2160, 3840)


def test_grouped_dilated_conv_and_asymmetric_same_roundtrip(tmp_path):
    case = ConvCase([8, 11], 4, 6, 2, 2, 3, 2, "same")
    assert case.input_shape == (1, 4, 8, 11)
    assert case.weight_shape == (6, 2, 2, 2)
    assert case.output_shape == (1, 6, 4, 6)
    assert case.pads == (1, 1, 1, 2)

    model_path = convert(validate_ir(build_ir(case)), tmp_path, seed=7)
    validate_onnx(case, model_path)

    model = onnx.load(model_path)
    next(attr for attr in model.graph.node[0].attribute if attr.name == "dilations").ints[:] = [1, 1]
    onnx.save(model, model_path)
    with pytest.raises(ValueError, match="参数不符合规格"):
        validate_onnx(case, model_path)


def test_onnx_shape_claimed_by_model_must_match_case(tmp_path):
    case = ConvCase((8, 9), 4, 6, 3, 1, 1, 2, "valid")
    path = convert(validate_ir(build_ir(case)), tmp_path)
    model = onnx.load(path)
    model.graph.output[0].type.tensor_type.shape.dim[3].dim_value = 9
    onnx.save(model, path)
    with pytest.raises(ValueError, match="Y"):
        validate_onnx(case, path)


def test_planner_contract_is_either_executable_or_clarification():
    config = sweep()
    ready = parse_intent(json.dumps({"sweep": config.model_dump(), "clarifications": []}))
    assert ready.sweep == config
    clarify = parse_intent('{"sweep":null,"clarifications":["4K 是 UHD 还是 DCI？"]}')
    assert clarify.sweep is None and clarify.clarifications
    for invalid in [{"sweep": None, "clarifications": []},
                    {"sweep": config.model_dump(), "clarifications": ["确认？"]}]:
        with pytest.raises(ValidationError):
            parse_intent(json.dumps(invalid))

    baseline = intent_messages("224×224 到 4K", "baseline")
    current = intent_messages("224×224 到 4K")
    assert baseline[0] != current[0]
    assert current[1] == baseline[1]
    assert "UHD" in current[0]["content"] and "DCI" in current[0]["content"]
