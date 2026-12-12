# ATC 意图规划 Promptfoo 回归

这套评估通过 mgv 的意图解析器检验 Prompt 输出，覆盖 224×224 到 4K UHD 的必测端点、非方形尺寸的高宽顺序、分组和扩张率、带步长的 SAME_UPPER、未确认的 4K、缺少尺寸及首版不支持的算子、批次和类型。新增两条样例分别验证用户补答 UHD 后保留原参数，以及显式选择 Conv → Relu 时只提取 Conv 参数。评估通过表示意图计划满足这些断言。ONNX 和 ATC 转换与仿真由 Harness 和工具链测试判定。

## 运行

在仓库根目录安装 mgv Python 依赖，再设置 Promptfoo 子进程使用同一个 Python。以下命令使用 Node.js 22.22.0 或更高版本及 Promptfoo 0.126.0。

    export PROMPTFOO_PYTHON="$(python -c 'import sys; print(sys.executable)')"
    export PROMPTFOO_DISABLE_TELEMETRY=1
    export PROMPTFOO_DISABLE_SHARING=1
    npx --yes promptfoo@0.126.0 eval -c tests/promptfoo/promptfooconfig.yaml --no-cache --no-write --no-table

低版本 Node 也可执行上述命令，将 `npx --yes promptfoo@0.126.0` 替换为 `npx --yes --package=node@22.22.0 --package=promptfoo@0.126.0 promptfoo`。

离线模式读取固定响应，验证 Promptfoo 和共享解析器，不调用模型。线上模式用项目已配置的 LLM 分别评估 `baseline` 和 `current`。

    mkdir -p tests/promptfoo/results
    MGV_PROMPTFOO_LIVE=1 npx --yes promptfoo@0.126.0 eval -c tests/promptfoo/promptfoo-live.yaml --no-cache --no-write --no-table --max-concurrency 3 --output tests/promptfoo/results/comparison.json

加上 `--filter-providers '^current$'` 可单独检查当前 Prompt。对照评估中，基线断言失败也会使命令返回非零退出码，按报告里的提供方标签查看每组结果。评估向项目配置的 LLM 发送 `cases.json` 中的固定样例。凭证通过 mgv 的本地配置读取，`results/` 中的报告由 Git 忽略。

## 迭代

先按断言诊断归类。重点检查静默默认值、范围端点、高宽顺序和不支持的意图。修改 `app/harness/prompt.py` 的当前版本后，以相同模型、测试集和生成参数复跑。确认修改后的通过率及关键回归，再决定采用。新增问题时向 `cases.json` 增加不依赖表达措辞的断言，并在 `fixtures.json` 中补一个符合规格的离线响应。

参考 [Promptfoo Python Provider](https://www.promptfoo.dev/docs/providers/python/) · [Python 断言](https://www.promptfoo.dev/docs/configuration/expected-outputs/python/)

## 失败归因回归

离线评估检查固定响应与共享的归因校验，在线评估调用当前归因提示词。覆盖同因失败归组、旧 Golden 权重覆盖和日志不足三种情形。已确认分组必须引用每个用例的证据。

    npx --yes promptfoo@0.126.0 eval -c tests/promptfoo/promptfoo-analysis.yaml --no-cache --no-write --no-table
    MGV_PROMPTFOO_LIVE=1 npx --yes promptfoo@0.126.0 eval -c tests/promptfoo/promptfoo-analysis-live.yaml --no-cache --no-write --no-table
