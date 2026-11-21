# 工具与环境适配

## SS928 ATC-only
工具种类 `docker_atc`，首版 `soc_version=SS928V100`，引擎SVP_NNN。

```json
{
  "id": "ss928-svp-1_0_6",
  "kind": "docker_atc",
  "enabled": true,
  "image": "mgv/ss928-atc:1.0.6.0",
  "tool_version": "SVP_NNN_PC_1.0.6.0/CANN_6.10.T01.030.B600",
  "soc_version": "SS928V100",
  "setup_script": "",
  "extra_args": [],
  "timeout": 1200,
  "cpus": 4,
  "memory": "4g",
  "threshold": 0.95
}
```

运行时 inspect 并使用 image ID，不自动拉镜像，不以可变标签作为唯一证据。
原模型、输入只读挂载 `/input`；独立工具产物目录挂载 `/output`；网络禁用。每轮独立容器名，结束/超时删除本轮容器。
退出0且存在非空model.om才是conversion_passed。simulation/accuracy固定not_run。未找到镜像是environment_error。
首版仅已验证单输入FP32校准BIN格式；多输入返回adapter_unsupported，而不是冒充编译器不支持/bug。多输入DSL能力独立存在，后续需要确认该版本image_list规范后接入。
`extra_args`由可信管理员配置，不得覆盖model/output/input_shape/image_list/soc_version等所有者参数；新增芯片要单独适配器/档案。

## 包来源与构建
官方包 https://hispark-obs.obs.cn-east-3.myhuaweicloud.com/SVP_NNN_PC_V1.0.6.0.tgz
本次下载SHA256：bc299b05b20b583f50ad8695502f7f1e30b4cdbd4635b0ba63e19849b071b314。
包内Docker/docker.tar.gz是构建脚本，并不是可docker load的镜像。
原CPU Dockerfile含训练框架、AMCT、GUI和交叉编译依赖，不需要为ATC-only全部安装。本项目提供最小Dockerfile，只包含提取后的ATC及其随包库；需在所选基础系统真实验证。
先安全解包，官方run用 `--noexec --extract=<path>` 解出，不在宿主安装。ATC子包同样提取；使用其包含atc/目录作为build context。

```bash
docker build -f /mnt/d/wyb/mgv/docker/ss928/Dockerfile \
  -t mgv/ss928-atc:1.0.6.0 /home/wyb/.cache/mgv/toolkits/atc-extracted
```

本地可能复用已有Linux镜像作为开发base；该行为必须记入开发环境记录，不能声称是厂商推荐操作系统验收。生产建议固定批准base digest后重验。

## 扩展契约
新工具贡献：配置schema、支持能力、预检、argv构建、输出解析、错误分类与测试样例。不要向生成器添加工具分支。
新推理适配器必须明确输入顺序、dtype/layout、输出映射、反量化方式；确认后才开启精度。阈值归属工具配置。
旧 `command` 适配器仅为诊断实验接口，不作为公开多用户产品的任意命令入口。
