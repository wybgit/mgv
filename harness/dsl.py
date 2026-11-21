"""Project-owned IR JSON codec, retaining the original Case/Nodes DSL.

ONNX owns operator semantics. No external irjson_model import or subprocess.
Protobuf JSON sidecars preserve attributes/types that legacy scalar fields cannot.
"""
import copy
import json
from pathlib import Path

import numpy as np
import onnx
from google.protobuf.json_format import MessageToDict, ParseDict
from onnx import AttributeProto, TensorProto, defs, helper, numpy_helper

DSL_VERSION = "1.0"
MAX_ELEMENTS = 2_000_000


def proto_dict(value):
    return MessageToDict(value, preserving_proto_field_name=True)


def parse_proto(data, cls):
    return ParseDict(data, cls())


def schema_for(op, domain=""):
    if domain not in ("", "ai.onnx"):
        raise ValueError("CUSTOM_DOMAIN_UNSUPPORTED: " + domain)
    try:
        return defs.get_schema(op, 13, "")
    except Exception as exc:
        matches = {s.name for s in defs.get_all_schemas_with_history() if s.domain == "" and s.since_version <= 13 and s.name.lower() == op.lower()}
        if len(matches) == 1:
            return defs.get_schema(matches.pop(), 13, "")
        raise ValueError("OPSET13_UNKNOWN_OPERATOR: " + op) from exc


def operator_catalog(names=None):
    """Use effective schemas at opset13, including operators introduced earlier."""
    names = names or sorted({s.name for s in defs.get_all_schemas_with_history() if s.domain == "" and s.since_version <= 13})
    result = []
    for name in names:
        s = schema_for(name)
        result.append({"name": s.name, "since_version": s.since_version,
                       "inputs": [{"name": i.name, "type": i.type_str, "option": str(i.option)} for i in s.inputs],
                       "outputs": [{"name": i.name, "type": i.type_str, "option": str(i.option)} for i in s.outputs],
                       "attributes": {k: {"type": str(v.type), "required": v.required, "description": v.description} for k, v in s.attributes.items()},
                       "type_constraints": [{"parameter": t.type_param_str, "allowed": list(t.allowed_type_strs)} for t in s.type_constraints]})
    return result


def shape_of(raw):
    if isinstance(raw, str):
        raw = [int(x.strip()) for x in raw.split(",")] if raw.strip() else []
    if not isinstance(raw, list) or any(type(x) is not int or x < 0 for x in raw):
        raise ValueError("STATIC_SHAPE_REQUIRED: Shape 必须为非负整数数组或逗号分隔字符串")
    return raw


def dtype_of(value):
    if type(value) is int:
        return value
    aliases = {"float32": "FLOAT", "float64": "DOUBLE", "float16": "FLOAT16", "bfloat16": "BFLOAT16", "bool": "BOOL", "string": "STRING"}
    try:
        return TensorProto.DataType.Value(aliases.get(value.lower(), value.upper()))
    except Exception as exc:
        raise ValueError("UNKNOWN_DTYPE: " + str(value)) from exc


def sample(info, rng):
    shape = shape_of(info["Shape"])
    size = int(np.prod(shape, dtype=object))
    if size > MAX_ELEMENTS:
        raise ValueError("TENSOR_TOO_LARGE")
    dtype = helper.tensor_dtype_to_np_dtype(dtype_of(info["Data_Type"]))
    if "Data_Value" in info:
        data = np.asarray(info["Data_Value"], dtype=dtype)
        if data.size != size:
            raise ValueError("DATA_SIZE_MISMATCH: " + info["Name"])
        return data.reshape(shape)
    low, high = info.get("Data_Range", [-1, 1])
    if not np.isfinite([low, high]).all() or low > high:
        raise ValueError("INVALID_DATA_RANGE")
    if np.issubdtype(dtype, np.floating):
        return rng.uniform(low, high, shape).astype(dtype)
    if np.issubdtype(dtype, np.integer):
        bounds = np.iinfo(dtype)
        if low < bounds.min or high > bounds.max or int(low) != low or int(high) != high:
            raise ValueError("INTEGER_RANGE_OUT_OF_BOUNDS")
        return rng.integers(int(low), int(high), shape, endpoint=True, dtype=dtype)
    if dtype == np.bool_:
        return rng.integers(0, 2, shape).astype(dtype)
    raise ValueError("EXPLICIT_VALUE_REQUIRED_FOR_DTYPE: " + str(dtype))


def tensor_info(item):
    if "ONNX_Value_Info" in item:
        return parse_proto(item["ONNX_Value_Info"], onnx.ValueInfoProto)
    return helper.make_tensor_value_info(item["Name"], dtype_of(item["Data_Type"]), shape_of(item["Shape"]))


def normalize(ir):
    ir = copy.deepcopy(ir)
    if "Nodes" not in ir and "Op_Type" in ir:
        ir["Nodes"] = [{k: ir[k] for k in ("Node_Name", "Op_Type", "Inputs", "Outputs", "Attributes") if k in ir}]
        ir["Nodes"][0].setdefault("Node_Name", "node0")
    if ir.get("Opset", 13) != 13:
        raise ValueError("OPSET_MISMATCH: 首版不静默转换其他 opset")
    ir.setdefault("Opset", 13)
    ir.setdefault("DSL_Version", DSL_VERSION)
    nodes = ir.get("Nodes")
    if not isinstance(nodes, list) or not nodes:
        raise ValueError("NODES_REQUIRED")
    if len(nodes) > 1000:
        raise ValueError("NODE_LIMIT_EXCEEDED")
    # Accept legacy string references only if their tensor declaration exists.
    declarations = {x["Name"]: copy.deepcopy(x) for x in ir.get("Tensor_Declarations", [])}
    for n in nodes:
        for x in n.get("Inputs", []) + n.get("Outputs", []):
            if isinstance(x, dict) and x.get("Name"):
                name = x["Name"]
                previous = declarations.setdefault(name, {})
                for field, value in x.items():
                    if field == "Shape":
                        value = shape_of(value)
                    if field in previous and previous[field] != value and field not in ("Data_Format",):
                        raise ValueError(f"CONFLICTING_TENSOR: {name}.{field}")
                    previous[field] = value
                    x[field] = value
    for n in nodes:
        n["Inputs"] = [copy.deepcopy(declarations.get(x, {"Name": x})) if isinstance(x, str) else x for x in n.get("Inputs", [])]
        n["Outputs"] = [copy.deepcopy(declarations.get(x, {"Name": x})) if isinstance(x, str) else x for x in n.get("Outputs", [])]
    ir.setdefault("Model_Inputs", [x["Name"] for x in nodes[0]["Inputs"] if x.get("Data_Format", "Online") == "Online" and x["Name"]])
    ir.setdefault("Model_Outputs", [x["Name"] for x in nodes[-1]["Outputs"] if x["Name"]])
    return ir


def to_model(ir):
    ir = normalize(ir)
    seed = ir.get("Seed", 42)
    rng = np.random.default_rng(seed)
    inputs, initializers, node_names = [], {}, set()
    declarations = {x["Name"]: copy.deepcopy(x) for x in ir.get("Tensor_Declarations", [])}
    for node in ir["Nodes"]:
        name = node["Node_Name"]
        if not isinstance(name, str) or (name and name in node_names):
            raise ValueError("DUPLICATE_OR_EMPTY_NODE_NAME")
        node_names.add(name)
        for item in node["Inputs"] + node["Outputs"]:
            if item["Name"]:
                declarations.setdefault(item["Name"], {}).update(item)
    for name in ir["Model_Inputs"]:
        if name not in declarations:
            raise ValueError("UNDECLARED_MODEL_INPUT: " + name)
        inputs.append(tensor_info(declarations[name]))
    for node in ir["Nodes"]:
        for item in node["Inputs"]:
            if not item["Name"] or item.get("Data_Format") != "Offline":
                continue
            if item["Name"] in ir["Model_Inputs"]:
                raise ValueError("INPUT_INITIALIZER_CONFLICT")
            if item["Name"] in initializers:
                continue
            tensor = parse_proto(item["Tensor_Proto"], TensorProto) if "Tensor_Proto" in item else numpy_helper.from_array(sample(item, rng), item["Name"])
            if tensor.data_location == TensorProto.EXTERNAL or tensor.external_data:
                raise ValueError("EXTERNAL_WEIGHT_UNSUPPORTED: inline weights required")
            if tensor.name != item["Name"]:
                raise ValueError("TENSOR_NAME_MISMATCH")
            initializers[item["Name"]] = tensor
    built = []
    for item in ir["Nodes"]:
        schema = schema_for(item["Op_Type"], item.get("Domain", ""))
        attr_aliases = {name.lower(): name for name in schema.attributes}
        node = helper.make_node(schema.name, [x["Name"] for x in item["Inputs"]], [x["Name"] for x in item["Outputs"]], name=item["Node_Name"], domain="")
        if item.get("Node_Extras"):
            if any(k in item["Node_Extras"] for k in ("name", "op_type", "domain", "input", "output", "attribute")):
                raise ValueError("NODE_EXTRAS_CANNOT_OVERRIDE_GRAPH")
            extra = parse_proto(item["Node_Extras"], onnx.NodeProto)
            node.MergeFrom(extra)
        names = set()
        for attr in item.get("Attributes", []):
            name = attr_aliases.get(attr["Name"].lower())
            if name is None or name in names:
                raise ValueError("UNKNOWN_OR_DUPLICATE_ATTRIBUTE: " + attr["Name"])
            names.add(name)
            expected = int(schema.attributes[name].type)
            if "ONNX_Attribute" in attr:
                value = parse_proto(attr["ONNX_Attribute"], AttributeProto)
                if value.name != name or value.type != expected:
                    raise ValueError("ATTRIBUTE_PROTO_MISMATCH")
            else:
                value_data = attr.get("Value", attr.get("Data_Value"))
                kind = AttributeProto.AttributeType.Name(expected)
                if kind == "TENSOR":
                    value_data = parse_proto(value_data, TensorProto)
                elif kind == "GRAPH":
                    value_data = parse_proto(value_data, onnx.GraphProto)
                elif kind == "TENSORS":
                    value_data = [parse_proto(v, TensorProto) for v in value_data]
                elif kind == "GRAPHS":
                    value_data = [parse_proto(v, onnx.GraphProto) for v in value_data]
                elif kind in ("SPARSE_TENSOR", "SPARSE_TENSORS", "TYPE_PROTO", "TYPE_PROTOS"):
                    raise ValueError("USE_ONNX_ATTRIBUTE_FOR_COMPLEX_TYPE: " + kind)
                value = helper.make_attribute(name, value_data, attr_type=expected)
            node.attribute.append(value)
        missing = [name for name, value in schema.attributes.items() if value.required and name not in names]
        if missing:
            raise ValueError("MISSING_REQUIRED_ATTRIBUTES: " + str(missing))
        built.append(node)
    outputs = [tensor_info(declarations[name]) for name in ir["Model_Outputs"]]
    if any(k in ir.get("Graph_Extras", {}) for k in ("node", "input", "output", "initializer", "name")):
        raise ValueError("GRAPH_EXTRAS_CANNOT_OVERRIDE_GRAPH")
    graph = parse_proto(ir.get("Graph_Extras", {}), onnx.GraphProto)
    graph.name = ir.get("Case_Name", "harness")
    graph.node.extend(built)
    graph.input.extend(inputs)
    graph.output.extend(outputs)
    graph.initializer.extend(initializers.values())
    if any(k in ir.get("Model_Extras", {}) for k in ("graph", "opset_import", "ir_version")):
        raise ValueError("MODEL_EXTRAS_CANNOT_OVERRIDE_OPSET")
    model = parse_proto(ir.get("Model_Extras", {}), onnx.ModelProto)
    model.graph.CopyFrom(graph)
    model.ir_version = ir.get("IR_Version", 7)
    model.opset_import.extend([helper.make_opsetid("", 13)])
    if not model.doc_string and ir.get("Case_Purpose"):
        model.doc_string = ir["Case_Purpose"]
    # This is the acceptance gate, never a warning-and-continue.
    onnx.checker.check_model(model, full_check=True)
    return model


def build(ir, path):
    model = to_model(ir)
    onnx.save(model, str(path))
    return model


def from_model(model):
    standard = next((x.version for x in model.opset_import if x.domain in ("", "ai.onnx")), None)
    if standard != 13:
        raise ValueError(f"OPSET_MISMATCH: got {standard}, expected 13; original ONNX retained")
    if any(x.domain not in ("", "ai.onnx") for x in model.opset_import):
        raise ValueError("CUSTOM_DOMAIN_UNSUPPORTED: preserve original model")
    model = copy.deepcopy(model)
    onnx.checker.check_model(model, full_check=True)
    graph = model.graph
    declarations = {}
    for value in list(graph.input) + list(graph.output) + list(graph.value_info):
        item = {"Name": value.name, "ONNX_Value_Info": proto_dict(value)}
        if value.type.HasField("tensor_type"):
            typ = value.type.tensor_type
            item["Data_Type"] = str(helper.tensor_dtype_to_np_dtype(typ.elem_type))
            if all(d.HasField("dim_value") for d in typ.shape.dim):
                item["Shape"] = [d.dim_value for d in typ.shape.dim]
        declarations[value.name] = item
    for value in graph.initializer:
        declarations[value.name] = {"Name": value.name, "Shape": list(value.dims), "Data_Type": str(helper.tensor_dtype_to_np_dtype(value.data_type)), "Data_Format": "Offline", "Tensor_Proto": proto_dict(value)}
    ir = {"DSL_Version": DSL_VERSION, "Case_Name": graph.name, "Case_Purpose": model.doc_string, "Framework": "onnx", "Opset": 13, "IR_Version": model.ir_version, "Model_Inputs": [x.name for x in graph.input], "Model_Outputs": [x.name for x in graph.output], "Tensor_Declarations": [declarations[x.name] for x in graph.input], "Nodes": []}
    for n in graph.node:
        def item(name):
            value = copy.deepcopy(declarations.get(name, {"Name": name}))
            value.setdefault("Data_Format", "Online")
            return value
        attrs = []
        for a in n.attribute:
            # Complete protobuf representation plus a human-readable scalar/list view.
            attr = {"Name": a.name, "Type": AttributeProto.AttributeType.Name(a.type), "ONNX_Attribute": proto_dict(a)}
            if a.type in (AttributeProto.FLOAT, AttributeProto.INT, AttributeProto.FLOATS, AttributeProto.INTS):
                v = helper.get_attribute_value(a)
                attr["Value"] = list(v) if a.type in (AttributeProto.FLOATS, AttributeProto.INTS) else v
            attrs.append(attr)
        node_extra = copy.deepcopy(n)
        for field in ("name", "op_type", "domain", "input", "output", "attribute"):
            node_extra.ClearField(field)
        ir["Nodes"].append({"Node_Name": n.name, "Op_Type": n.op_type, "Domain": n.domain, "Inputs": [item(x) for x in n.input], "Outputs": [item(x) for x in n.output], "Attributes": attrs, "Node_Extras": proto_dict(node_extra)})
    extras = copy.deepcopy(graph)
    for field in ("node", "input", "output", "initializer", "name"):
        extras.ClearField(field)
    ir["Graph_Extras"] = proto_dict(extras)
    model.ClearField("graph")
    model.ClearField("opset_import")
    model.ClearField("ir_version")
    ir["Model_Extras"] = proto_dict(model)
    return ir


def load(path):
    return from_model(onnx.load(str(path)))


IR_GUIDE = '''Return ONLY JSON using existing IR JSON DSL, not Python. Opset must be 13.
{"Case_Name":"relu_case","Case_Purpose":"test Relu","Framework":"onnx","Opset":13,"Seed":42,
"Model_Inputs":["x"],"Model_Outputs":["y"],"Nodes":[{"Node_Name":"relu1","Op_Type":"Relu",
"Inputs":[{"Name":"x","Shape":[1,3,8,8],"Data_Type":"float32","Data_Format":"Online","Data_Range":[-1,1]}],
"Outputs":[{"Name":"y","Shape":[1,3,8,8],"Data_Type":"float32"}],"Attributes":[]}]}
Weights are Inputs with Data_Format=Offline, explicit Shape/Data_Type and Data_Value or Data_Range.
Connections share identical names and compatible Shape/Data_Type. Attributes: [{"Name":"axis","Type":"INT","Value":1}].
Use effective ONNX opset13 schemas, including earlier operators. Optional missing inputs use Name="".
Static tensor inputs/outputs only in automatic generation. No custom domains. Max 2,000,000 elements/tensor.
Do not change requested test goals to make a model valid. Do not use a newer opset's attributes/inputs.'''
