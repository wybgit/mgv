import copy
import numpy as np
import onnx
import pytest
from onnx import helper, numpy_helper, TensorProto
from harness.dsl import to_model, from_model, operator_catalog, sample
from harness.models import demo_ir, golden


def model(nodes, inputs, outputs, tensors=()):
    return helper.make_model(helper.make_graph(nodes, "test", inputs, outputs, list(tensors)), opset_imports=[helper.make_opsetid("", 13)], ir_version=7)


def vi(name, shape, dtype=TensorProto.FLOAT):
    return helper.make_tensor_value_info(name, dtype, shape)


def test_weight_roundtrip_keeps_values_and_input_order():
    w = np.array([[.01, -.2], [7.25, 9]], dtype=np.float32)
    original = model([helper.make_node("MatMul", ["x", "weights"], ["z"], name="matmul"), helper.make_node("Add", ["z", "bias"], ["y"], name="add")], [vi("bias", [1, 2]), vi("x", [1, 2])], [vi("y", [1, 2])], [numpy_helper.from_array(w, "weights")])
    restored = to_model(from_model(original))
    np.testing.assert_array_equal(numpy_helper.to_array(restored.graph.initializer[0]), w)
    assert [x.name for x in restored.graph.input] == ["bias", "x"]
    assert restored.graph.node[0].input == ["x", "weights"]


def test_opset13_schema_uses_effective_version_not_just_13():
    catalog = {x["name"]: x for x in operator_catalog()}
    assert len(catalog) > 100
    assert catalog["Conv"]["since_version"] < 13
    assert "LayerNormalization" not in catalog


@pytest.mark.parametrize("mutation", ["unknown_attribute", "dangling_input", "wrong_shape", "new_op", "wrong_type"])
def test_invalid_models_are_blocked(mutation):
    ir = demo_ir("baseline")
    n = ir["Nodes"][0]
    if mutation == "unknown_attribute": n["Attributes"] = [{"Name": "not_an_attr", "Value": 1}]
    if mutation == "dangling_input": n["Inputs"][0]["Name"] = "missing"
    if mutation == "wrong_shape": n["Outputs"][0]["Shape"] = [1, 99]
    if mutation == "new_op": n["Op_Type"] = "LayerNormalization"
    if mutation == "wrong_type": n["Inputs"][0]["Data_Type"] = "int64"
    with pytest.raises(Exception): to_model(ir)


def test_optional_empty_input_and_multiple_outputs():
    original = model([helper.make_node("Dropout", ["x", "", ""], ["y", "mask"], name="drop")], [vi("x", [2, 3])], [vi("y", [2, 3]), vi("mask", [2, 3], TensorProto.BOOL)])
    restored = to_model(from_model(original))
    assert list(restored.graph.node[0].input) == ["x", "", ""]
    assert [o.name for o in restored.graph.output] == ["y", "mask"]


def test_tensor_attribute_roundtrip():
    tensor = numpy_helper.from_array(np.array([1.25, -8], dtype=np.float32))
    original = model([helper.make_node("Constant", [], ["y"], name="constant", value=tensor)], [], [vi("y", [2])])
    restored = to_model(from_model(original))
    assert restored.graph.node[0].attribute[0] == original.graph.node[0].attribute[0]


def test_graph_attribute_roundtrip():
    then = helper.make_graph([helper.make_node("Identity", ["x"], ["a"])], "then", [], [vi("a", [2])])
    other = helper.make_graph([helper.make_node("Neg", ["x"], ["b"])], "else", [], [vi("b", [2])])
    original = model([helper.make_node("If", ["cond"], ["y"], name="if", then_branch=then, else_branch=other)], [vi("x", [2]), vi("cond", [], TensorProto.BOOL)], [vi("y", [2])])
    restored = to_model(from_model(original))
    assert list(restored.graph.node[0].attribute) == list(original.graph.node[0].attribute)


def test_exact_input_data_used_by_golden(tmp_path):
    ir = demo_ir("baseline")
    ir["Nodes"][0]["Inputs"][0]["Data_Range"] = [7, 7]
    onnx.save(to_model(ir), tmp_path / "model.onnx")
    feed, outputs = golden(tmp_path / "model.onnx", tmp_path, ir=ir)
    assert np.all(feed["x"] == 7)
    assert np.all(outputs["y"] == 7)
    assert (tmp_path / "input-0.bin").exists()


def test_explicit_bad_values_never_resize_or_randomize():
    with pytest.raises(ValueError, match="DATA_SIZE_MISMATCH"):
        sample({"Name": "x", "Shape": [2], "Data_Type": "float32", "Data_Value": [1]}, np.random.default_rng(42))


def test_other_opset_not_silently_downgraded():
    ir = demo_ir("baseline")
    ir["Opset"] = 18
    with pytest.raises(ValueError, match="OPSET_MISMATCH"): to_model(ir)
