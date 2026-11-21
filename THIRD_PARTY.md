# 参考来源与组件

- DSL/转换思路：本地 `/home/wyb/AI_tools/Test_IRjson_Model`，irjson_model0.2.0，commit8398f1227355db7436ad3cd696ce372620a80117。README声明MIT，但当前目录未发现单独LICENSE文件；内部模块采用重新实现，不整文件复制原源码。保留此来源说明。
- 生成模板思路：https://github.com/wybgit/ai_test_json_generator 。新工具延续JSON中间产物、模板和错误反馈思路。
- 标准协议与schema：ONNX，项目通过onnx Python包使用标准ModelProto/GraphProto/OpSchema。
- 宿主：DeepSeek Harness https://github.com/deepseek-ai/deepseek-harness ，锁定安装版本并记录运行时。
- 工具适配依据：https://gitee.com/HiSpark/modelzoo/tree/master/samples/samples_GPL/built-in/yolov5 。SVP工具包不提交源码仓库，用户在本地环境提供。
