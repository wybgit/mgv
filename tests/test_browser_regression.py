"""Chromium workflows against the built UI and an isolated FastAPI server."""
import os
from pathlib import Path
import re
import shutil
import socket
import subprocess
import sys
import time
from urllib.error import URLError
from urllib.parse import parse_qs, urlsplit
from urllib.request import urlopen

import pytest

pytestmark = pytest.mark.skipif(os.environ.get("MGV_E2E_BROWSER") != "1", reason="opt-in Chromium regression")


@pytest.fixture(scope="module")
def git_remote(tmp_path_factory):
    root = tmp_path_factory.mktemp("mgv-browser-git")
    return root / "cases.git"


@pytest.fixture(scope="module")
def web_url(tmp_path_factory, git_remote):
    base = tmp_path_factory.mktemp("mgv-browser")
    dist = os.environ.get("MGV_E2E_WEB_DIST")
    if not dist or not (Path(dist) / "index.html").is_file():
        pytest.fail("Build test assets using python -m tests.regression --browser")
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    address = f"http://127.0.0.1:{port}"
    logfile = base / "server.log"
    env = {**os.environ, "MGV3_DATA": str(base / "data"), "MGV_GIT_LOCAL_ROOT": str(git_remote.parent)}
    env.pop("INTERN_API_KEY", None)
    with logfile.open("w+", encoding="utf-8") as log:
        proc = subprocess.Popen([sys.executable, "-m", "tests.browser_app", "--port", str(port)],
                                env=env, stdout=log, stderr=log)
        try:
            for _ in range(100):
                if proc.poll() is not None:
                    pytest.fail("Test web server exited: " + logfile.read_text("utf-8"))
                try:
                    with urlopen(address + "/api/jobs", timeout=1) as response:
                        if response.status == 200:
                            break
                except (URLError, TimeoutError):
                    time.sleep(.1)
            else:
                pytest.fail("Test web server did not start: " + logfile.read_text("utf-8"))
            yield address
        finally:
            proc.terminate()
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()


@pytest.fixture
def browser(web_url):
    from playwright.sync_api import sync_playwright

    with sync_playwright() as pw:
        engine = pw.chromium.launch()
        context = engine.new_context(base_url=web_url, accept_downloads=True)
        try:
            yield context
        finally:
            context.close()
            engine.close()


def test_job_browser_workflow(browser):
    from playwright.sync_api import expect

    page = browser.new_page()
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.goto("/")
    expect(page.get_by_role("heading", name="任务中心")).to_be_visible()
    expect(page.get_by_role("button", name="新建验证任务")).to_have_count(0)
    page.get_by_role("navigation", name="主导航").get_by_role("button", name="新建任务", exact=True).click()
    page.get_by_role("button", name="使用固定模型模板").click()
    expect(page.get_by_label("任务描述")).to_have_value(re.compile(re.escape("Conv + Relu")))
    page.get_by_role("button", name="使用参数泛化模板").click()
    expect(page.get_by_label("任务描述")).to_have_value(re.compile("泛化 Conv 参数"))
    expect(page.get_by_role("button", name="使用固定模型模板")).to_be_visible()
    page.get_by_label("任务模式").select_option("standard")
    page.get_by_label("任务描述").fill("浏览器回归 · 单个固定输入卷积")
    expect(page.get_by_role("heading", name=re.compile("测试知识库"))).to_be_visible()
    page.get_by_text("浏览知识库", exact=True).click()
    general = page.get_by_role("region", name="通用场景")
    operator = page.get_by_role("region", name="算子种类")
    expect(general.get_by_text("常用参数", exact=True)).to_be_visible()
    expect(operator.get_by_text("卷积与池化", exact=True)).to_be_visible()
    search_knowledge = page.get_by_role("searchbox", name="搜索测试知识库")
    search_knowledge.fill("滑窗")
    expect(operator.get_by_role("button", name="查看 滑窗、填充与步长 的测试点")).to_be_visible()
    expect(general).to_have_count(0)
    expect(page.locator(".scenario-list").get_by_role("checkbox")).to_have_count(0)
    search_knowledge.clear()
    page.get_by_role("button", name="增加子场景").click()
    page.get_by_label("场景名称").fill("回归自定义场景")
    page.get_by_label("Prompt 1").fill("覆盖小尺寸静态输入")
    page.get_by_role("button", name="保存场景").click()
    expect(general.get_by_role("button", name="查看 回归自定义场景 的测试点")).to_be_visible()
    page.get_by_role("checkbox", name="使用测试知识库").check()
    page.get_by_text("高级执行设置", exact=True).click()
    page.get_by_label("自动分析用例和任务结果").uncheck()
    page.get_by_role("button", name="提交任务").click()
    page.wait_for_url("**/jobs/*")
    case_list = page.locator(".case-list")
    expect(case_list.locator("thead th")).to_have_text(["用例名称", "所属子任务", "验证意图"])
    expect(case_list.get_by_role("link", name="回归自定义场景 · conv")).to_be_visible(timeout=20000)
    page.get_by_role("button", name="分析任务完备度").click()
    expect(page.get_by_text("覆盖已核对", exact=True)).to_be_visible()
    page.get_by_role("button", name="添加子任务").click()
    expect(page.get_by_text("沿用测试知识库 · 回归自定义场景", exact=True)).to_be_visible()
    page.get_by_label("新增用例描述").fill("增加未覆盖的合法边界")
    page.get_by_role("button", name="预览候选用例").click()
    page.get_by_label("回归自定义场景 · extra").check()
    page.get_by_role("button", name="加入并执行（1）").click()
    expect(case_list.get_by_role("link", name="回归自定义场景 · extra")).to_be_visible()
    expect(page.get_by_text("用例清单已更新，请重新分析完备度。")).to_be_visible()

    search_cases = page.get_by_role("searchbox", name="搜索用例")
    search_cases.fill("conv")
    case_list.get_by_role("link", name="conv", exact=True).click()
    expect(page.get_by_role("button", name="输出内容")).to_have_attribute("aria-pressed", "true")
    page.get_by_role("button", name="思考过程").click()
    expect(page.get_by_text("回归测试的思考日志", exact=True)).to_be_visible()
    models = []
    page.on("response", lambda r: models.append(r) if "/files?path=" in r.url and "model.onnx" in r.url else None)
    page.get_by_role("button", name="查看 ONNX 模型").click()
    viewer = page.frame_locator("iframe[title='ONNX 模型查看器']")
    expect(viewer.locator(".graph-node").first).to_be_visible(timeout=15000)
    assert models and models[0].ok and "application/octet-stream" in models[0].headers["content-type"]
    viewer.locator("body").click(position={"x": 12, "y": 120})
    page.keyboard.press("Escape")
    expect(page.get_by_title("ONNX 模型查看器")).to_have_count(0)
    if shutil.which("dot"):
        page.get_by_role("button", name="查看 IR 图").click()
        expect(page.get_by_role("img", name="IR 计算图")).to_be_visible()
        canvas = page.locator(".ir-canvas")
        height = canvas.bounding_box()["height"]
        page.get_by_role("button", name="DOT 源码").click()
        expect(canvas.locator("pre")).to_contain_text("digraph")
        assert canvas.bounding_box()["height"] == height
        page.get_by_role("button", name="图", exact=True).click()
        page.get_by_role("button", name="显示参数与形状").click()
        expect(page.get_by_role("img", name="IR 计算图")).to_be_visible()
        assert canvas.bounding_box()["height"] == height
        expect(page.get_by_role("button", name="简图")).to_be_visible()
    page.get_by_role("button", name="模型转换", exact=True).click()
    lines = page.locator(".log-output .tl")
    expect(lines).to_have_count(2)
    assert lines.all_text_contents() == ["ATC fixture line one", "ATC fixture line two"]

    page.get_by_label("用例 Prompt").fill("使用新描述重跑")
    page.get_by_role("button", name="保存并从头执行").click()
    rounds = page.get_by_label("执行尝试")
    expect(rounds.get_by_role("option", name="第 2 次（最新）")).to_be_attached()
    rounds.select_option("0")
    page.get_by_text("本轮使用的 Prompt", exact=True).click()
    expect(page.locator(".case-prompt-history")).to_have_text("基础 Conv 模型")

    page.get_by_role("button", name="← 返回任务").click()
    expect(search_cases).to_have_value("conv")
    page.locator(".job-tabs").get_by_text("执行总览", exact=True).click()
    page.get_by_role("button", name="运行 AI 归因").click()
    expect(page.get_by_text("执行证据已核对", exact=True)).to_be_visible()
    expect(page.get_by_role("heading", name="用例结果")).to_be_visible()
    page.get_by_role("navigation", name="任务视图").get_by_role("link", name="用例").click()
    original = page.locator(".job-prompt").inner_text()
    page.get_by_role("button", name="修改需求并再次提交").click()
    dialog = page.get_by_role("dialog", name="修改原始需求")
    expect(dialog.get_by_label("原始需求", exact=True)).to_have_value(original)
    dialog.get_by_label("原始需求", exact=True).fill("编辑后的卷积验证需求")
    dialog.get_by_role("button", name="再次提交", exact=True).click()
    expect(page.locator(".job-prompt")).to_have_text("编辑后的卷积验证需求")
    expect(page.get_by_role("link", name="原任务")).to_be_visible()
    assert not errors


def test_settings_and_theme_browser(browser):
    from playwright.sync_api import expect

    page = browser.new_page()
    page.goto("/settings")
    expect(page.get_by_role("heading", name="Docker 模型验证后端")).to_be_visible()
    page.get_by_label("验证镜像").fill("fixture/mindcmd:regression")
    page.get_by_role("button", name="保存", exact=True).click()
    expect(page.get_by_text("已保存", exact=True)).to_be_visible()
    page.reload()
    expect(page.get_by_label("验证镜像")).to_have_value("fixture/mindcmd:regression")
    page.get_by_role("button", name="切换为深色主题").click()
    expect(page.locator("html")).to_have_attribute("data-theme", "dark")
    page.reload()
    expect(page.locator("html")).to_have_attribute("data-theme", "dark")


def test_harness_review_and_run_in_browser(browser):
    from playwright.sync_api import expect

    page = browser.new_page()
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    planned = page.request.post("/api/harness/plan", data={"description": "验证 Conv 8×12 和 12×16"})
    assert planned.ok
    plan = planned.json()
    submitted = page.request.post("/api/harness/run", data={
        "description": plan["description"], "plan_id": plan["session_id"],
        "campaign": {"sweep": plan["sweep"], "cases_per_round": 1, "max_rounds": 1, "retention": "failures"},
    })
    assert submitted.ok
    page.goto(submitted.json()["overview"])
    expect(page.get_by_role("heading", name="Conv 泛化进度")).to_be_visible()
    expect(page.get_by_text("未安排的合法组合（1）")).to_be_visible()
    page.get_by_role("button", name="续测原范围（最多 1 例）").click()
    expect(page.get_by_text("已完成 2 轮")).to_be_visible(timeout=20000)
    expect(page.get_by_role("columnheader", name="泛化轮次")).to_be_visible()
    page.get_by_role("link", name=re.compile("Conv 8×12")).click()
    expect(page.get_by_text("泛化第 1 轮")).to_be_visible()
    expect(page.get_by_role("button", name="按原规格重新执行")).to_be_enabled()
    page.get_by_text("产物与种子", exact=True).click()
    expect(page.get_by_role("link", name="下载复现包")).to_be_visible()
    with page.expect_download() as downloaded:
        page.get_by_role("link", name="下载本次执行证据").click()
    assert downloaded.value.suggested_filename == "harness-evidence.json"
    assert not errors


def test_harness_shared_plan_runs_and_compares_both_platforms(browser):
    from playwright.sync_api import expect

    page = browser.new_page()
    targets = ["Hi3519DV500", "Hi3516CV610"]
    planned = page.request.post("/api/harness/plan", data={
        "description": "验证 Conv 8×12 和 12×16", "targets": targets, "scenario_ids": ["boundary"],
    })
    assert planned.ok
    plan = planned.json()
    submitted = page.request.post("/api/harness/run", data={
        "description": plan["description"], "plan_id": plan["session_id"], "targets": targets,
        "campaign": {"sweep": plan["sweep"], "retention": "failures"},
        "options": {"do_atc": True, "do_funcsim": True},
    })
    assert submitted.ok
    page.goto(submitted.json()["overview"])
    table = page.locator(".platform-comparison")
    expect(table.get_by_text("模型与输入一致", exact=True)).to_have_count(2, timeout=25000)
    expect(table.get_by_text("实际 Hi3519DV500", exact=True)).to_have_count(2)
    expect(table.get_by_text("实际 Hi3516CV610", exact=True)).to_have_count(2)
    expect(table.get_by_role("link", name="通过", exact=True)).to_have_count(4)
    peer = table.get_by_role("link", name="Hi3516CV610", exact=True)
    second = peer.get_attribute("href")
    peer.click()
    page.wait_for_url("**" + second)
    expect(table.get_by_text("模型与输入一致", exact=True)).to_have_count(2)


def test_precision_failure_filters_and_links_to_exact_attempt(browser):
    from playwright.sync_api import expect

    page = browser.new_page()
    page.goto("/new")
    page.get_by_label("任务模式").select_option("standard")
    page.get_by_label("任务描述").fill("精度定位回归")
    page.get_by_text("高级执行设置", exact=True).click()
    page.get_by_label("自动分析用例和任务结果").uncheck()
    page.get_by_text("精度判定规则", exact=True).click()
    page.get_by_label("绝对容差").fill("0.001")
    page.get_by_role("button", name="提交任务").click()
    page.wait_for_url("**/jobs/*")
    page.locator(".job-tabs").get_by_text("执行总览", exact=True).click()
    expect(page.get_by_text("执行结束 · 有失败", exact=True)).to_be_visible(timeout=20000)
    precision = page.get_by_role("region", name="实测精度")
    expect(precision.get_by_text("最大绝对误差", exact=True)).to_be_visible()
    expect(precision.get_by_text("0.001", exact=True)).to_be_visible()
    stage_coverage = page.get_by_role("region", name="阶段用例覆盖")
    stage_coverage.get_by_role("button", name=re.compile("精度")).click()
    expect(page.get_by_text("比对通过的用例", exact=True)).to_be_visible()
    expect(page.get_by_text("没有符合筛选条件的用例")).to_be_visible()
    page.get_by_role("button", name="取消阶段筛选").click()
    expect(page.get_by_role("region", name="AI 归因").get_by_text("自动归因已关闭，可手动运行。")).to_be_visible()
    expect(page.get_by_role("link", name="查看比对证据")).to_be_visible()
    expect(page.get_by_role("heading", name="执行总览", exact=True)).to_be_visible()
    compile_column = page.get_by_role("columnheader", name="模型转换", exact=True)
    expect(compile_column).to_have_count(0)
    expect(page.get_by_label("用例状态")).to_have_count(0)
    page.get_by_role("button", name="筛选与列").click()
    page.get_by_role("button", name="显示流水线列").click()
    expect(compile_column).to_be_visible()
    page.get_by_role("button", name="收起流水线列").click()
    expect(compile_column).to_have_count(0)
    page.get_by_label("用例状态").select_option("passed")
    expect(page.get_by_text("没有符合筛选条件的用例")).to_be_visible()
    expect(precision).to_be_visible()
    page.get_by_role("button", name="仅看失败用例").click()
    expect(page.get_by_label("用例状态")).to_have_value("failed")
    page.get_by_label("用例状态").select_option("failed")
    page.get_by_label("场景", exact=True).select_option("scene:")
    page.get_by_label("失败阶段").select_option("atc_compile")
    expect(page.get_by_text("没有符合筛选条件的用例")).to_be_visible()
    page.get_by_label("失败阶段").select_option("compare")
    page.get_by_text("门限与输出", exact=True).click()
    expect(page.get_by_text("绝对容差 0.001", exact=True)).to_be_visible()
    expect(page.get_by_text("1 / 1 输出", exact=True)).to_be_visible()
    search = page.get_by_role("searchbox", name="搜索用例")
    case_name = page.locator(".result-grid tbody tr td:first-child .case-name").first.inner_text()
    search.fill("不存在的用例名")
    expect(page.get_by_text("没有符合筛选条件的用例")).to_be_visible()
    search.fill(case_name)
    expect(page.locator(".result-grid").get_by_role("link", name=case_name)).to_be_visible()
    page.get_by_role("link", name="查看比对证据").click()
    first_url = page.url
    query = parse_qs(urlsplit(first_url).query)
    assert (query["attempt"], query["stage"]) == (["0"], ["compare"])
    expect(page.get_by_role("button", name="任务中心")).to_have_attribute("aria-current", "location")
    page.get_by_role("button", name="返回执行总览").click()
    expect(search).to_have_value(case_name)
    expect(page.get_by_label("用例状态")).to_have_value("failed")
    expect(page.get_by_label("场景", exact=True)).to_have_value("scene:")
    expect(page.get_by_label("失败阶段")).to_have_value("compare")
    page.get_by_role("link", name="查看比对证据").click()
    expect(page.locator(".stage-card.open .err")).to_contain_text("elementwise_tolerance")
    expect(page.get_by_text("个元素超限", exact=False)).to_be_visible()
    expect(page.get_by_role("button", name="新建原样复现任务")).to_be_visible()
    page.get_by_role("button", name="保存并从头执行").click()
    expect(page.get_by_label("执行尝试").get_by_role("option", name="第 2 次（最新）")).to_be_attached()
    page.goto(first_url)
    expect(page.get_by_label("执行尝试")).to_have_value("0")
    expect(page.get_by_role("button", name="比对", exact=True)).to_have_attribute("aria-pressed", "true")
    expect(page.locator(".stage-card.open").get_by_text("report.json", exact=False)).to_be_visible()
    page.get_by_role("button", name="返回执行总览").click()
    page.get_by_role("button", name="清除筛选").click()
    expect(search).to_have_value("")
    expect(page.get_by_label("用例状态")).to_have_value("")
    expect(page.get_by_text("执行结束 · 有失败", exact=True)).to_be_visible(timeout=20000)
    page.get_by_role("button", name="运行 AI 归因").click()
    expect(page.get_by_text("执行证据已核对", exact=True)).to_be_visible()
    page.get_by_text("查看归因明细与复查动作", exact=True).click()
    page.get_by_role("button", name="查看本组 1 个用例").click()
    expect(page.get_by_text("归因分组 · 1 个用例", exact=True)).to_be_visible()
    page.get_by_role("link", name="查看比对证据").click()
    page.get_by_role("button", name="返回执行总览").click()
    expect(page.get_by_text("归因分组 · 1 个用例", exact=True)).to_be_visible()
    page.get_by_role("button", name="取消分组筛选").click()
    expect(page.get_by_text("归因分组 · 1 个用例", exact=True)).to_have_count(0)


def test_continuous_job_can_be_started_and_stopped_from_overview(browser):
    from playwright.sync_api import expect

    page = browser.new_page()
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.goto("/new")
    page.get_by_label("任务模式").select_option("standard")
    page.get_by_label("任务描述").fill("持续泛化页面回归")
    page.get_by_label("持续泛化", exact=True).check()
    page.get_by_role("button", name="开始持续泛化").click()
    page.wait_for_url("**/jobs/*")
    page.locator(".job-tabs").get_by_text("执行总览", exact=True).click()
    expect(page.get_by_text("已完成 2 轮", exact=True)).to_be_visible(timeout=20000)
    expect(page.get_by_role("columnheader", name="泛化轮次")).to_be_visible()
    page.get_by_role("button", name="本轮结束后停止", exact=True).click()
    expect(page.get_by_text("已完成 2 轮 · 已按要求停止", exact=True)).to_be_visible(timeout=20000)
    assert page.request.get("/api/jobs/" + page.url.split("/")[-2]).json()["status"] == "completed"
    page.reload()
    expect(page.get_by_role("heading", name="持续泛化", exact=True)).to_have_count(1)
    expect(page.get_by_role("table", name="用例结果列表")).to_be_visible()
    expect(page.get_by_role("button", name="立即停止泛化")).to_have_count(0)
    assert not errors, errors


def test_onnx_seed_browser_workflow(browser):
    from playwright.sync_api import expect
    from app.dsl.ir2onnx import build_onnx
    from tests.test_units import GOOD_IR

    model, _ = build_onnx(GOOD_IR)
    page = browser.new_page()
    page.goto("/new")
    expect(page.get_by_role("button", name="Conv 泛化", exact=True)).to_have_count(0)
    expect(page.get_by_role("button", name="ONNX 种子", exact=True)).to_have_count(0)
    page.get_by_label("任务模式").select_option("standard")
    page.get_by_label("任务描述").fill("按上传结构生成 Conv 用例")
    file = {"name": "browser-seed.onnx", "mimeType": "application/octet-stream", "buffer": model.SerializeToString()}
    upload = page.get_by_label("上传 ONNX", exact=False)
    upload.set_input_files(file)
    expect(page.get_by_text("browser-seed.onnx", exact=True)).to_be_visible()
    page.get_by_text("查看将追加的 ONNX 结构 JSON").click()
    expect(page.locator("pre.json-code")).to_contain_text('"op_type": "Conv"')
    page.get_by_role("button", name="移除 ONNX").click()
    expect(page.get_by_text("browser-seed.onnx", exact=True)).to_have_count(0)
    expect(page.get_by_label("任务描述")).to_have_value("按上传结构生成 Conv 用例")
    upload.set_input_files(file)
    expect(page.get_by_text("browser-seed.onnx", exact=True)).to_be_visible()
    upload.set_input_files({"name": "invalid.onnx", "mimeType": "application/octet-stream", "buffer": b"invalid"})
    expect(page.get_by_role("alert")).to_be_visible()
    expect(page.get_by_text("browser-seed.onnx", exact=True)).to_be_visible()
    page.get_by_text("高级执行设置", exact=True).click()
    page.get_by_label("指令仿真", exact=True).uncheck()
    page.get_by_label("模型转换", exact=True).uncheck()
    page.get_by_label("自动分析用例和任务结果").uncheck()
    page.get_by_role("button", name="提交任务", exact=True).click()
    page.wait_for_url("**/jobs/*")
    expect(page.get_by_role("link", name="conv", exact=True)).to_be_visible()
    job = page.request.get("/api/jobs/" + page.url.rsplit("/", 1)[-1]).json()
    assert job["prompt"].startswith("按上传结构生成 Conv 用例")
    assert '"op_type": "Conv"' in job["prompt"]
    assert job["options"]["seed_reference"]["kind"] == "upload"


def test_new_job_uses_custom_platform_and_keeps_pipeline_dependencies(browser):
    from playwright.sync_api import expect

    page = browser.new_page()
    result = page.request.put("/api/settings", data={
        "npu": {"profiles": {"FixtureThird": {
            "image": "fixture/third:1", "precision": {"default": {"cosine_min": 0.98}},
        }}},
    })
    assert result.ok
    page.goto("/new")
    soc = page.get_by_label("目标 SoC")
    expect(soc).to_have_value("Hi3519DV500")
    soc.select_option("FixtureThird")
    page.get_by_label("任务模式").select_option("standard")
    page.get_by_label("任务描述").fill("验证自定义平台配置")
    page.get_by_text("高级执行设置", exact=True).click()
    conversion = page.get_by_label("模型转换", exact=True)
    simulation = page.get_by_label("指令仿真", exact=True)
    conversion.uncheck()
    expect(simulation).not_to_be_checked()
    simulation.check()
    expect(conversion).to_be_checked()
    simulation.uncheck()
    page.get_by_label("自动分析用例和任务结果").uncheck()
    retry = page.get_by_label("每个用例的自动修复次数")
    retry.fill("11")
    page.get_by_role("button", name="提交任务", exact=True).click()
    assert page.url.endswith("/new")
    expect(retry).to_be_focused()
    retry.fill("0")
    page.get_by_role("button", name="提交任务", exact=True).click()
    page.wait_for_url("**/jobs/*")
    options = page.request.get("/api/jobs/" + page.url.rsplit("/", 1)[-1]).json()["options"]
    assert options["soc"] == "FixtureThird"
    assert options["docker_image"] == "fixture/third:1"
    assert options["precision"]["default"]["cosine_min"] == 0.98
    assert options["retry_budget"] == 0


@pytest.mark.parametrize("width", [1440, 390])
def test_platform_capability_selection_and_evidence(browser, width):
    from playwright.sync_api import expect

    page = browser.new_page()
    page.set_viewport_size({"width": width, "height": 780})
    received = []
    records = [{
        "recipe": "conv", "capability": "FP32 Conv 基线", "ok": False,
        "image": "fixture/long-mindcmd-repository-name:2026",
        "image_id": "sha256:" + str(index).zfill(64), "requested_soc": "Hi3516CV610",
        "error": "很长的工具诊断 " + ("long_token" * 25),
    } for index in range(12)]

    def fixture(route):
        if route.request.method == "POST":
            data = route.request.post_data_json
            received.append(data)
            records.append({
                "recipe": "conv_relu", "capability": "FP32 Conv → Relu", "ok": True,
                "image": data["image"], "image_id": "sha256:1111111111111",
                "requested_soc": data["target"], "observed_soc": data["target"],
                "atc_toolkits": ["6.10"],
                "fixture": {"model_sha256": "1" * 64, "inputs": [{"name": "X", "shape": [1, 3, 8, 12], "dtype": "float32"}],
                            "outputs": [{"name": "Y", "shape": [1, 4, 8, 12], "dtype": "float32"}],
                            "nodes": [{"name": "conv", "op_type": "Conv", "attributes": {"pads": [1, 1, 1, 1]}}]},
                "precision": {"outputs": {"Y": {"pass": True, "cosine": 0.99999, "shape_matches": True}}},
            })
            route.fulfill(json={"results": records})
        else:
            route.fulfill(json={"recipes": {"conv": "FP32 Conv 基线", "conv_relu": "FP32 Conv → Relu"},
                                "records": records})

    page.route("**/api/harness/capabilities", fixture)
    page.goto("/settings")
    cv610 = page.locator("section.card").filter(has=page.get_by_role("heading", name="Hi3516CV610 验证档案"))
    trigger = cv610.get_by_role("button", name="查看能力矩阵")
    trigger.scroll_into_view_if_needed()
    before = cv610.bounding_box()
    grid = page.locator(".settings-grid")
    assert grid.evaluate("(node) => node.scrollWidth <= node.clientWidth + 1")
    trigger.click()
    panel = page.get_by_role("dialog", name="Hi3516CV610 能力矩阵")
    expect(panel).to_be_visible()
    assert not received
    assert cv610.bounding_box() == before
    assert grid.evaluate("(node) => node.scrollWidth <= node.clientWidth + 1")
    expect(panel.get_by_role("row")).to_have_count(13)
    body = panel.locator(".capability-body")
    assert body.evaluate("(node) => node.scrollHeight > node.clientHeight")
    assert body.evaluate("(node) => node.scrollWidth <= node.clientWidth + 1")
    panel.get_by_label("FP32 Conv 基线", exact=True).uncheck()
    panel.get_by_role("button", name="运行所选测试").click()
    expect(panel.get_by_text("实际目标 Hi3516CV610")).to_be_visible()
    output = panel.get_by_text("1 个比对输出")
    output.scroll_into_view_if_needed()
    expect(output).to_be_in_viewport()
    panel.get_by_text("探测详情", exact=True).click()
    expect(panel.get_by_text("pads=[1,1,1,1]")).to_be_visible()
    expect(panel.get_by_text("参考输出 Y 1×4×8×12 float32")).to_be_visible()
    expect(panel.get_by_text("仿真维度一致", exact=False)).to_be_visible()
    assert body.evaluate("(node) => node.scrollWidth <= node.clientWidth + 1")
    expect(panel.get_by_role("button", name="关闭能力矩阵")).to_be_in_viewport()
    assert received[0]["recipes"] == ["conv_relu"]
    page.keyboard.press("Escape")
    expect(panel).to_have_count(0)
    expect(trigger).to_be_focused()
    assert cv610.bounding_box() == before

@pytest.mark.parametrize("width", [390, 900])
def test_pages_contain_long_content_and_keep_preview_controls_visible(browser, width):
    from playwright.sync_api import expect

    page = browser.new_page()
    page.set_viewport_size({"width": width, "height": 780})
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    response = page.request.post("/api/jobs", data={
        "prompt": "窄屏测试" + "W" * 250,
        "options": {"do_atc": True, "do_funcsim": True, "do_analyze": False},
    })
    assert response.ok
    job_id = response.json()["job_id"]
    main = page.locator(".main")

    def main_fits():
        assert main.evaluate("(node) => node.scrollWidth <= node.clientWidth + 1")

    page.goto("/")
    link = page.get_by_role("link", name=job_id, exact=True)
    expect(link).to_be_visible()
    main_fits()
    expect(page.get_by_role("columnheader", name="状态", exact=True)).to_be_in_viewport()
    link.click()
    row = page.locator(".case-list tbody tr").first
    expect(row.get_by_role("link", name="conv", exact=True)).to_be_visible()
    main_fits()
    page.locator(".job-tabs").get_by_text("执行总览", exact=True).click()
    expect(page.get_by_role("heading", name="用例结果")).to_be_visible()
    main_fits()
    page.get_by_text("执行过程与日志", exact=True).click()
    pipeline = page.get_by_role("list", name="任务流水线")
    assert pipeline.evaluate("(node) => [...node.children].every((item) => item.scrollWidth <= item.clientWidth + 1)")
    filename = "artifact" * 22 + ".json"

    def stage_details(route):
        assert route.request.method == "GET"
        route.fulfill(json={"files": [{"path": "cases/" + "directory" * 10 + "/" + filename, "size": 4156}]})

    page.route("**/stages/compare?*", stage_details)
    page.route("**/files?*", lambda route: route.fulfill(json={"kind": "json", "data": {"note": "V" * 480}}))
    page.locator(".result-grid").get_by_role("link", name="conv", exact=True).click()
    page.get_by_role("button", name="比对", exact=True).click()
    artifact = page.get_by_role("link", name=re.compile(re.escape(filename)))
    artifact.scroll_into_view_if_needed()
    main_fits()
    scroll_before = main.evaluate("(node) => node.scrollTop")
    artifact.click()
    drawer = page.get_by_role("dialog", name=filename, exact=True)
    expect(drawer.get_by_text("复制", exact=True)).to_be_visible()
    close = drawer.get_by_role("button", name="关闭 (Esc)")
    expect(close).to_be_in_viewport()
    assert drawer.locator(".fv-head").evaluate("(node) => node.scrollWidth <= node.clientWidth + 1")
    page.keyboard.press("Escape")
    expect(drawer).to_have_count(0)
    expect(artifact).to_be_focused()
    assert abs(main.evaluate("(node) => node.scrollTop") - scroll_before) <= 1

    long_name = "场景" + "N" * 95
    page.route("**/api/scenarios", lambda route: route.fulfill(json=[{
        "id": "layout-demo", "name": long_name, "version": 1, "prompts": ["P" * 4200], "source": "S" * 480,
    }]))
    page.get_by_role("navigation", name="主导航").get_by_role("button", name="新建任务", exact=True).click()
    expect(page.get_by_role("heading", name="新建验证任务")).to_be_visible()
    assert main.evaluate("(node) => node.scrollTop") == 0
    main_fits()
    page.get_by_text("浏览知识库", exact=True).click()
    scenario = page.get_by_role("button", name=f"查看 {long_name} 的测试点", exact=True)
    scenario.scroll_into_view_if_needed()
    form = page.locator(".main .form")
    before = form.bounding_box()
    scenario.click()
    modal = page.get_by_role("dialog", name=long_name, exact=True)
    expect(modal).to_be_visible()
    assert modal.locator(".scenario-dialog-content").evaluate(
        "(node) => node.scrollWidth <= node.clientWidth + 1 && node.scrollHeight > node.clientHeight")
    assert form.bounding_box() == before
    page.keyboard.press("Escape")
    expect(scenario).to_be_focused()
    assert not errors


def test_navigation_recovers_from_invalid_paths_and_preserves_focus(browser):
    from playwright.sync_api import expect

    page = browser.new_page()
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    for path in ("/unknown-page", "/jobs/%E0%A4%A/overview"):
        page.goto(path)
        expect(page.get_by_role("heading", name="页面不存在")).to_be_visible()

    back = page.get_by_role("link", name="返回任务中心")
    back.focus()
    page.keyboard.press("Enter")
    main = page.get_by_role("main")
    expect(main).to_be_focused()
    nav = page.get_by_role("navigation", name="主导航")
    settings = nav.get_by_role("button", name="设置", exact=True)
    settings.focus()
    page.keyboard.press("Enter")
    expect(main).to_be_focused()
    expect(settings).to_have_attribute("aria-current", "page")
    settings.click()
    page.go_back()
    expect(page.get_by_role("heading", name="任务中心")).to_be_visible()
    assert not errors


def test_settings_recovers_from_failed_load_and_keeps_draft_on_failed_save(browser):
    from playwright.sync_api import expect

    page = browser.new_page()
    settings_api = re.compile(r"/api/settings$")
    page.route(settings_api, lambda route: route.abort())
    page.goto("/settings")
    expect(page.get_by_role("alert")).to_have_text("无法加载设置，请检查连接后重试")
    page.unroute(settings_api)
    page.get_by_role("button", name="重新加载设置").click()

    image = page.get_by_label("验证镜像")
    image.fill("fixture/mindcmd:unsaved")
    page.route(settings_api, lambda route: route.abort())
    save = page.get_by_role("button", name="保存", exact=True)
    save.click()
    expect(page.get_by_role("alert")).to_have_text("设置保存失败，请检查连接后重试")
    expect(image).to_have_value("fixture/mindcmd:unsaved")
    expect(save).to_be_enabled()


def test_task_center_distinguishes_load_failure_and_restores_filters(browser):
    from playwright.sync_api import expect

    page = browser.new_page()
    prompt = "返回时保留搜索条件回归"
    submitted = page.request.post("/api/jobs", data={
        "prompt": prompt + "\n" + "完整描述" * 50 + "\nNearTheEndSearchOnly",
        "options": {"do_atc": False, "do_funcsim": False, "do_analyze": False},
    })
    assert submitted.ok
    job_id = submitted.json()["job_id"]
    attempts = 0

    def list_route(route):
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            route.abort()
        else:
            route.continue_()

    page.route(re.compile(r"/api/jobs$"), list_route)
    page.goto("/")
    expect(page.get_by_role("alert")).to_have_text("任务列表加载失败，请重试。")
    expect(page.get_by_text("暂无任务", exact=True)).to_have_count(0)
    page.get_by_role("button", name="重试", exact=True).click()
    expect(page.get_by_role("link", name=job_id, exact=True)).to_be_visible()
    search = page.get_by_label("搜索任务")
    search.fill("neartheendsearchonly")
    expect(page.get_by_role("link", name=job_id, exact=True)).to_be_visible()
    search.fill(job_id)
    expect(page.get_by_role("link", name=job_id, exact=True)).to_be_visible()
    search.fill(prompt)
    expect(page.locator(".job-list-table tbody tr")).to_have_count(1)
    page.get_by_role("link", name=job_id, exact=True).click()
    expect(page.get_by_role("heading", name=job_id, exact=True)).to_be_visible()
    page.go_back()
    expect(search).to_have_value(prompt)
    expect(page.locator(".job-list-table tbody tr")).to_have_count(1)
    other = page.request.post("/api/jobs", data={
        "prompt": prompt + " 批量删除",
        "options": {"do_atc": False, "do_funcsim": False, "do_analyze": False},
    })
    assert other.ok
    other_id = other.json()["job_id"]
    page.get_by_role("columnheader", name="状态", exact=True).get_by_label("任务状态").select_option("completed")
    expect(page.locator(".job-list-table tbody tr")).to_have_count(2, timeout=15000)
    row = page.get_by_role("row").filter(has=page.get_by_role("link", name=job_id, exact=True))
    expect(row.get_by_role("button", name="删除", exact=True)).to_have_count(0)
    row.get_by_role("checkbox").check()
    expect(page.get_by_role("button", name="删除所选（1）")).to_be_visible()
    page.get_by_role("checkbox", name="全选当前结果中可删除的任务").check()
    delete = page.get_by_role("button", name="删除所选（2）")
    page.once("dialog", lambda dialog: dialog.dismiss())
    delete.click()
    expect(row).to_be_visible()

    blocked = re.compile(r"/api/jobs/" + re.escape(other_id) + "$")
    page.route(blocked, lambda route: route.fulfill(status=409, json={"detail": "任务状态已变化"}))
    page.once("dialog", lambda dialog: dialog.accept())
    delete.click()
    expect(row).to_have_count(0)
    expect(page.get_by_role("alert")).to_contain_text("任务状态已变化")
    expect(page.get_by_text("已删除 1 项任务。", exact=True)).to_be_visible()
    expect(page.get_by_role("checkbox", name="选择任务 " + other_id)).to_be_checked()
    expect(search).to_have_value(prompt)
    expect(page.get_by_label("任务状态")).to_have_value("completed")
    assert page.request.get("/api/jobs/" + job_id).status == 404
    page.unroute(blocked)
    page.once("dialog", lambda dialog: dialog.accept())
    page.get_by_role("button", name="删除所选（1）").click()
    expect(page.get_by_text("没有符合筛选条件的任务")).to_be_visible()
    expect(page.get_by_label("任务状态")).to_be_visible()
    assert page.request.get("/api/jobs/" + other_id).status == 404
    page.get_by_role("button", name="清除筛选").click()
    expect(search).to_have_value("")
    expect(page.get_by_label("任务状态")).to_have_value("")


def test_job_load_and_event_failures_are_distinct_from_deleted_job(browser):
    from playwright.sync_api import expect

    page = browser.new_page()
    submitted = page.request.post("/api/jobs", data={
        "prompt": "任务网络状态回归",
        "options": {"do_atc": False, "do_funcsim": False, "do_analyze": False},
    })
    assert submitted.ok
    job_id = submitted.json()["job_id"]
    job_api = re.compile(r"/api/jobs/" + re.escape(job_id) + "$")
    replay_api = re.compile(r"/api/events/replay\?")
    event_api = re.compile(r"/api/events\?")
    requests = []
    page.on("request", lambda request: requests.append(request.url) if event_api.search(request.url) else None)
    page.route(job_api, lambda route: route.fulfill(status=503, json={"detail": "temporary"}))
    page.route(replay_api, lambda route: route.fulfill(status=503, json={"detail": "temporary"}))
    page.route(event_api, lambda route: route.abort())
    page.goto(f"/jobs/{job_id}/overview")
    expect(page.get_by_text("任务数据加载失败，请重试。")).to_be_visible()
    expect(page.get_by_text("任务不存在", exact=True)).to_have_count(0)
    assert not requests

    page.unroute(job_api)
    page.get_by_role("button", name="重试", exact=True).click()
    expect(page.get_by_text("历史日志加载失败，当前仍可查看任务状态。")).to_be_visible()
    expect(page.get_by_role("heading", name="用例结果")).to_be_visible()
    page.unroute(replay_api)
    page.get_by_role("button", name="重新加载", exact=True).click()
    disconnected = page.get_by_text(re.compile("实时更新已断开"))
    expect(disconnected).to_be_visible()
    expect(page.get_by_role("heading", name="用例结果")).to_be_visible()
    page.unroute(event_api)
    expect(disconnected).to_have_count(0, timeout=10000)

    page.goto("/jobs/nonexistent-layout-check/overview")
    expect(page.get_by_text("任务不存在", exact=True)).to_be_visible()
    expect(page.get_by_text("任务数据加载失败，请重试。")).to_have_count(0)


def test_git_case_workflow_in_browser(browser, git_remote):
    from playwright.sync_api import expect

    subprocess.run(["git", "init", "--bare", str(git_remote)], check=True, capture_output=True)
    page = browser.new_page()
    page.set_viewport_size({"width": 390, "height": 900})
    saved_settings = page.request.get("/api/settings").json()
    try:
        page.goto("/settings")
        page.get_by_label("Git 仓库地址").fill(str(git_remote))
        page.get_by_label("Git 分支").fill("case-fixtures")
        page.get_by_label("用例工程目录").fill("browser")
        page.get_by_role("button", name="保存", exact=True).click()
        expect(page.get_by_text("已保存", exact=True)).to_be_visible()
        page.get_by_role("button", name="检查 Git 连接").click()
        expect(page.get_by_text("已连接，首次上传将创建 case-fixtures 分支")).to_be_visible()
        options = {"do_atc": False, "do_funcsim": False, "do_analyze": False}
        assert page.request.put("/api/settings", data={"verify": options}).ok
        job_id = page.request.post("/api/jobs", data={
            "prompt": "Git 浏览器回归", "options": options, "scenario_ids": ["common"],
        }).json()["job_id"]
        page.goto(f"/jobs/{job_id}")
        page.get_by_role("button", name="上传用例到 Git").click()
        page.get_by_role("checkbox", name="选择用例 conv", exact=True).check()
        page.get_by_role("button", name="上传所选用例（1）").click()
        dialog = page.get_by_role("dialog")
        dialog.get_by_role("button", name="预览上传（1）").click()
        expect(dialog.get_by_text("新增", exact=True)).to_be_visible()
        expect(dialog.get_by_text("Golden 通过 · 转换 未启用 · 仿真 未启用 · 精度 未启用")).to_be_visible()
        dialog.get_by_role("button", name="确认上传（1）").click()
        expect(dialog.get_by_role("status")).to_contain_text("已上传 1 个用例")
        dialog.get_by_role("button", name="关闭").click()
        expect(page.get_by_text("最近上传", exact=True)).to_be_visible()
        page.goto("/")
        page.get_by_role("button", name="从 Git 恢复用例").click()
        dialog.get_by_role("searchbox", name="搜索仓库工程").fill("Git 浏览器回归")
        dialog.get_by_role("button", name=f"恢复工程 {job_id}").click()
        expect(dialog.get_by_text("目标 SoC", exact=True)).to_be_visible()
        dialog.get_by_role("button", name="确认恢复").click()
        execute = page.get_by_role("button", name="执行恢复用例")
        expect(execute).to_be_visible()
        restored_id = page.url.rsplit("/", 1)[-1]
        assert restored_id != job_id
        expect(page.get_by_role("table", name="用例列表").get_by_role("link", name="conv", exact=True)).to_be_visible()
        expect(page.get_by_role("link", name="常用参数 · conv")).to_have_count(0)
        execute.click()
        expect(execute).to_have_count(0)
        expect(page.get_by_role("button", name="上传用例到 Git")).to_be_visible()
        restored = page.request.get(f"/api/jobs/{restored_id}").json()
        assert restored["cases"][0]["status"] == "passed"
    finally:
        page.request.put("/api/settings", data={key: saved_settings[key] for key in ("verify", "git_cases")})
        page.close()


def test_review_plan_before_model_generation(browser):
    from playwright.sync_api import expect

    page = browser.new_page()
    page.set_viewport_size({"width": 390, "height": 900})
    page.goto("/new")
    page.get_by_label("任务模式").select_option("standard")
    page.get_by_label("任务描述").fill("审查计划浏览器回归")
    page.get_by_role("checkbox", name="执行前审查测试计划").check()
    page.get_by_text("高级执行设置", exact=True).click()
    page.get_by_role("checkbox", name="模型转换", exact=True).uncheck()
    page.get_by_role("checkbox", name="自动分析用例和任务结果").uncheck()
    page.get_by_role("button", name="生成测试计划").click()
    expect(page.get_by_role("heading", name="审查测试计划")).to_be_visible()
    page.get_by_text("查看或编辑用例规格").click()
    page.get_by_label("生成 Prompt").fill("确认后执行单个 Conv")
    page.get_by_role("button", name="确认执行（1）").click()
    expect(page.get_by_role("table", name="用例列表").get_by_role("link", name="conv", exact=True)).to_be_visible()
    page.close()


def test_autonomous_workbench(browser):
    from playwright.sync_api import expect
    page = browser.new_page()
    page.goto("/new")
    expect(page.get_by_label("任务模式")).to_have_value("full_auto")
    page.get_by_label("设计审核").select_option("force")
    page.get_by_label("任务描述").fill("自主测试 Conv")
    page.get_by_role("button", name="提交任务").click()
    page.wait_for_url("**/jobs/*/run")
    page.get_by_text("Agent 对话", exact=True).click()
    expect(page.locator(".role-reviewer strong")).to_have_text("审核 Agent B", timeout=20000)
    page.get_by_text("意图识别", exact=True).click()
    expect(page.locator(".wb-steps [aria-pressed=true] strong")).to_have_text("意图识别")
    expect(page.locator(".role-reviewer")).to_have_count(0)
    page.get_by_text("查看全部讨论", exact=True).click()
    expect(page.locator(".role-reviewer strong")).to_have_text("审核 Agent B")
    page.get_by_text("执行总览", exact=True).click()
    expect(page.get_by_text("1 条模型转换通过", exact=True)).to_be_visible(timeout=20000)
    expect(page.locator(".evidence-summary p")).to_contain_text("执行证据已核对", timeout=20000)


def test_batch_limit_and_transcript_filter(browser):
    from playwright.sync_api import expect

    page = browser.new_page()
    page.goto("/new")
    page.get_by_label("设计审核").select_option("force")
    page.get_by_label("任务描述").fill("每批仅一个用例，验证卷积")
    page.get_by_label("持续泛化", exact=True).check()
    page.get_by_label("泛化批次", exact=True).fill("1")
    page.get_by_role("button", name="开始持续泛化").click()
    page.wait_for_url("**/jobs/*/run")
    page.get_by_text("Agent 对话", exact=True).click()
    page.get_by_label("泛化批次", exact=True).select_option("1")
    expect(page.locator(".role-reviewer strong")).to_have_text("审核 Agent B")
    page.locator(".job-tabs").get_by_text("执行总览", exact=True).click()
    expect(page.get_by_text("已完成 1 轮 · 达到轮数上限", exact=True)).to_be_visible(timeout=20000)
