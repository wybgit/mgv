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
from urllib.request import urlopen

import pytest

pytestmark = pytest.mark.skipif(os.environ.get("MGV_E2E_BROWSER") != "1", reason="opt-in Chromium regression")


@pytest.fixture(scope="module")
def web_url(tmp_path_factory):
    base = tmp_path_factory.mktemp("mgv-browser")
    dist = os.environ.get("MGV_E2E_WEB_DIST")
    if not dist or not (Path(dist) / "index.html").is_file():
        pytest.fail("Build test assets using python -m tests.regression --browser")
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    address = f"http://127.0.0.1:{port}"
    logfile = base / "server.log"
    env = {**os.environ, "MGV3_DATA": str(base / "data")}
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
    page.get_by_role("button", name="新建验证任务").click()
    page.get_by_role("button", name="使用固定模型模板").click()
    expect(page.get_by_label("任务描述")).to_have_value(re.compile(re.escape("Conv + Relu")))
    page.get_by_label("任务描述").fill("浏览器回归 · 单个固定输入卷积")
    page.get_by_text("常用参数", exact=True).wait_for()
    page.get_by_role("button", name="增加场景").click()
    page.get_by_label("场景名称").fill("回归自定义场景")
    page.get_by_label("Prompt 1").fill("覆盖小尺寸静态输入")
    page.get_by_role("button", name="保存场景").click()
    expect(page.get_by_label("回归自定义场景", exact=True)).to_be_checked()
    page.get_by_label("执行结束后自动 AI 归因").uncheck()
    page.get_by_role("button", name="提交任务").click()
    page.wait_for_url("**/jobs/*")
    case_list = page.locator(".case-list")
    expect(case_list.locator("thead th")).to_have_text(["用例名称", "所属子任务", "验证意图"])
    expect(case_list.get_by_role("link", name="回归自定义场景 · conv")).to_be_visible(timeout=20000)
    page.get_by_role("button", name="分析任务完备度").click()
    expect(page.get_by_text("覆盖已核对", exact=True)).to_be_visible()
    page.get_by_role("button", name="添加子任务").click()
    expect(page.get_by_text("沿用测试场景 · 回归自定义场景", exact=True)).to_be_visible()
    page.get_by_label("新增用例描述").fill("增加未覆盖的合法边界")
    page.get_by_role("button", name="预览候选用例").click()
    page.get_by_label("回归自定义场景 · extra").check()
    page.get_by_role("button", name="加入并执行（1）").click()
    expect(case_list.get_by_role("link", name="回归自定义场景 · extra")).to_be_visible()
    expect(page.get_by_text("用例清单已更新，请重新分析完备度。")).to_be_visible()

    case_list.get_by_role("link", name="conv", exact=True).click()
    expect(page.get_by_role("button", name="输出内容")).to_have_attribute("aria-pressed", "true")
    page.get_by_role("button", name="思考过程").click()
    expect(page.get_by_text("回归测试的思考日志", exact=True)).to_be_visible()
    if shutil.which("dot"):
        expect(page.get_by_role("img", name="IR 计算图")).to_be_visible()
        page.get_by_role("button", name="显示参数与形状").click()
        expect(page.get_by_role("button", name="简图")).to_be_visible()
    page.get_by_role("button", name="ATC编译").click()
    lines = page.locator(".log-output .tl")
    expect(lines).to_have_count(2)
    assert lines.all_text_contents() == ["ATC fixture line one", "ATC fixture line two"]

    page.get_by_label("用例 Prompt").fill("使用新描述重跑")
    page.get_by_role("button", name="保存并从头执行").click()
    rounds = page.get_by_label("执行轮次")
    expect(rounds.get_by_role("option", name="第 2 轮（最新）")).to_be_attached()
    rounds.select_option("0")
    page.get_by_text("本轮使用的 Prompt", exact=True).click()
    expect(page.locator(".case-prompt-history")).to_have_text("基础 Conv 模型")

    page.get_by_role("button", name="← 返回任务").click()
    page.locator(".job-tabs").get_by_text("执行总览", exact=True).click()
    page.get_by_role("button", name="运行 AI 归因").click()
    expect(page.get_by_text("执行证据已核对", exact=True)).to_be_visible()
    expect(page.get_by_role("heading", name="结果网格")).to_be_visible()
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
