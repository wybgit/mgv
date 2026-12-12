"""Versioned test case definitions in a Git branch. No checkout is required."""

from __future__ import annotations

from collections import Counter
from contextlib import contextmanager
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import subprocess
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from .config import load_settings
from .case_evidence import ExecutionEnvironment, execution_environment, execution_record
from .dsl.contract import CaseContract
from .stages.analysis_evidence import FAILURE_FILES, failure_materials

JOB_ID = r"\d{8}-\d{6}-[a-f0-9]{6}"
CASE_SUFFIX = r"-(?:c\d+|m[a-f0-9]{12})"
CASE_ID = JOB_ID + CASE_SUFFIX
FOLDER = r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}"
MAX_FILE = 64 * 1024 * 1024
MAX_PROJECT = 256 * 1024 * 1024
MAX_CASES = 1000


class GitCaseError(ValueError):
    pass


class RepositorySettings(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    url: str = Field(default="", max_length=500)
    branch: str = Field(default="main", min_length=1, max_length=120)
    project: str = Field(default="mgv", pattern=rf"^{FOLDER}$")

    def checked(self):
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._/-]*", self.branch) or any(
                not part or part.startswith(".") or part.endswith(".lock") for part in self.branch.split("/")
        ) or ".." in self.branch or self.branch.endswith("."):
            raise GitCaseError("Git 分支名无效")
        if not self.url:
            return self
        url = urlsplit(self.url)
        if (self.url.startswith("https://") and url.hostname and "@" not in url.netloc
                and re.fullmatch(r"/[A-Za-z0-9_./-]+", url.path)
                and all(part not in {"", ".", ".."} for part in url.path[1:].split("/"))
                and not (url.query or url.fragment) and not any(ch.isspace() for ch in self.url)):
            return self
        # A deployment may explicitly opt into a directory of local repositories.
        if root := os.getenv("MGV_GIT_LOCAL_ROOT"):
            path = Path(self.url)
            if path.is_absolute() and Path(root).resolve() in path.resolve().parents:
                return self
        raise GitCaseError("请填写不含账号或令牌的 HTTPS Git 仓库地址")

    @property
    def prefix(self):
        return "projects/" + self.project


class CaseDefinition(BaseModel):
    model_config = ConfigDict(extra="forbid")
    case_id: str = Field(pattern=rf"^{CASE_ID}$")
    name: str = Field(min_length=1, max_length=400)
    intent: str = Field(min_length=1, max_length=65536)
    rebuild_prompt: str = Field(min_length=1, max_length=200000)
    task: str = Field(default="", max_length=400)
    scenario: str = Field(default="", max_length=400)
    seq: int = Field(ge=0)
    seed: int | None = Field(default=None, ge=0, le=2**32 - 1)
    contract: CaseContract | None = None
    execution: dict | None = None
    dsl_sha256: str | None = Field(default=None, pattern=r"^[a-f0-9]{64}$")
    failure_files: list[str] = Field(default_factory=list, max_length=len(FAILURE_FILES))


class ProjectDefinition(BaseModel):
    model_config = ConfigDict(extra="forbid")
    schema_version: Literal[1, 2]
    job_id: str = Field(pattern=rf"^{JOB_ID}$")
    prompt: str = Field(min_length=1, max_length=200000)
    created_ts: float = Field(ge=0, le=253402300799)
    soc: str | None = Field(default=None, max_length=100)
    exact_model: bool = False
    environment: ExecutionEnvironment | None = None


def repository_settings():
    settings = RepositorySettings.model_validate(load_settings()["git_cases"]).checked()
    if not settings.url:
        raise GitCaseError("请先在设置中配置用例 Git 仓库")
    return settings


def _json_bytes(model: BaseModel) -> bytes:
    return (json.dumps(model.model_dump(mode="json"), ensure_ascii=False, indent=2) + "\n").encode()


class Repository:
    def __init__(self, path: Path, settings: RepositorySettings):
        self.path, self.settings = path, settings
        self.ref = "refs/heads/" + settings.branch
        self.tip = ""

    def git(self, *args, data=None, allowed=(0,), error="Git 操作失败"):
        env = {**os.environ, "GIT_TERMINAL_PROMPT": "0", "GCM_INTERACTIVE": "never"}
        protocol = "https" if self.settings.url.startswith("https://") else "file"
        try:
            result = subprocess.run(
                ["git", "-c", "core.hooksPath=" + os.devnull, "-c", "protocol.allow=never",
                 "-c", "protocol." + protocol + ".allow=always", *args],
                cwd=self.path, env=env, input=data, capture_output=True, timeout=90, check=False,
            )
        except subprocess.TimeoutExpired as exc:
            raise GitCaseError("Git 操作超时，请检查网络后重试") from exc
        except OSError as exc:
            raise GitCaseError("服务端无法启动 Git") from exc
        if result.returncode not in allowed:
            raise GitCaseError(error)
        return result

    def fetch(self):
        self.git("init", "--quiet")
        remote = self.git("ls-remote", "--exit-code", "--refs", "--", self.settings.url, self.ref,
                          allowed=(0, 2), error="无法访问 Git 仓库，请检查地址和服务端 Git 凭据")
        if remote.returncode == 0:
            self.git("fetch", "--quiet", "--no-tags", "--depth=1", "--", self.settings.url, self.ref,
                     error="无法读取指定分支，请刷新重试")
            self.tip = self.git("rev-parse", "FETCH_HEAD").stdout.decode().strip()

    def objects(self, path: str):
        if not self.tip:
            return {}
        output = self.git("ls-tree", "-r", "-l", "-z", self.tip, "--", path + "/").stdout
        items = {}
        for line in output.split(b"\0"):
            if not line:
                continue
            info, filename = line.split(b"\t", 1)
            mode, kind, oid, size = info.split()
            if mode != b"100644" or kind != b"blob":
                continue
            items[filename.decode("utf-8", errors="surrogateescape")] = (oid.decode(), int(size))
        return items

    def read(self, oid, *, limit=MAX_FILE):
        size = int(self.git("cat-file", "-s", oid).stdout)
        if size > limit:
            raise GitCaseError("仓库中的文件超过用例归档大小限制")
        return self.git("cat-file", "blob", oid).stdout

    def update(self, files, *, remove=(), message):
        if self.tip:
            self.git("read-tree", self.tip)
        if remove:
            self.git("update-index", "--force-remove", "--", *remove)
        for path, content in files.items():
            blob = self.git("hash-object", "-w", "--stdin", data=content).stdout.decode().strip()
            self.git("update-index", "--add", "--cacheinfo", f"100644,{blob},{path}",
                     error="工程路径与仓库现有文件冲突")
        tree = self.git("write-tree").stdout.decode().strip()
        if self.tip and tree == self.git("rev-parse", self.tip + "^{tree}").stdout.decode().strip():
            return self.tip, False
        parent = ["-p", self.tip] if self.tip else []
        commit = self.git("-c", "user.name=mgv", "-c", "user.email=mgv@localhost",
                          "commit-tree", tree, *parent, "-m", message).stdout.decode().strip()
        self.git("push", "--quiet", "--", self.settings.url, f"{commit}:{self.ref}",
                 error="推送失败，请检查写权限、分支保护或远端是否刚更新，然后重试")
        return commit, True


@contextmanager
def open_repository(settings):
    with TemporaryDirectory(prefix="mgv-git-") as directory:
        repository = Repository(Path(directory), settings)
        repository.fetch()
        yield repository


def export_project(settings, job, cases, root, *, preview=False, preview_token=None, include_failure_evidence=False):
    prefix = f"{settings.prefix}/{job.job_id}"
    exact = bool(job.options.get("model_source"))
    project = ProjectDefinition(schema_version=2, job_id=job.job_id, prompt=job.prompt,
                                created_ts=job.created_ts, soc=job.options.get("soc"), exact_model=exact,
                                environment=execution_environment(job.options))
    files = {f"{prefix}/project.json": _json_bytes(project)}
    remove = []
    records = {}
    for case in cases:
        folder = f"{prefix}/cases/{case.case_id}"
        attempt_dir = root / "cases" / case.case_id / f"attempt_{case.attempt}"
        ir = attempt_dir / "generate" / "ir.json"
        compiled = case.stages.get("onnx_build", {})
        seed = case.archive_seed
        if not exact and compiled.get("status") == "passed":
            seed = (compiled.get("summary") or {}).get("seed")
        if seed is not None and not ir.is_file():
            ir = root / "archive" / case.case_id / "ir.json"
        if seed is not None and ir.is_file():
            files[f"{folder}/ir.json"] = _read_local(ir)
        else:
            seed = None
            remove.append(f"{folder}/ir.json")
        execution = execution_record(job, case, attempt_dir)
        records[case.case_id] = execution
        attached = []
        if include_failure_evidence and case.status == "failed":
            for relative, _, content in failure_materials(attempt_dir):
                files[f"{folder}/failure/attempt_{case.attempt}/{relative}"] = content
                attached.append(relative)
        execution["failure_file_count"] = len(attached)
        definition = CaseDefinition(
            case_id=case.case_id, name=case.name, intent=case.intent or case.name, seq=case.seq,
            rebuild_prompt=case.rebuild_prompt or case.intent, task=case.task, scenario=case.scenario, seed=seed,
            contract=case.contract, execution=execution,
            dsl_sha256=sha256(files[f"{folder}/ir.json"]).hexdigest() if seed is not None else None,
            failure_files=attached,
        )
        files[f"{folder}/case.json"] = _json_bytes(definition)
    if exact:
        source = root / "model-source"
        files[f"{prefix}/model-source/model.onnx"] = _read_local(source / "model.onnx")
        for path in (source / "input").iterdir():
            if path.suffix not in {".npy", ".bin"} or not re.fullmatch(r"[A-Za-z0-9_.-]+", path.name):
                raise GitCaseError("原样模型的输入文件名不受支持")
            files[f"{prefix}/model-source/input/{path.name}"] = _read_local(path)
    if sum(map(len, files.values())) > MAX_PROJECT:
        raise GitCaseError("单次上传用例产物超过 256 MiB，请缩小选择范围")
    with open_repository(settings) as repo:
        current = repo.objects(prefix)
        contents = {path: size for path, (_, size) in current.items()
                    if path not in remove}
        contents.update({path: len(content) for path, content in files.items()})
        if sum(path.endswith("/case.json") for path in contents) > MAX_CASES:
            raise GitCaseError("单个工程最多归档 1000 条用例")
        if sum(contents.values()) > MAX_PROJECT:
            raise GitCaseError("更新后的工程产物超过 256 MiB")
        # Git SHA-1 object identifiers include a header with the byte length.
        from hashlib import sha1
        objects = {path: sha1(f"blob {len(content)}\0".encode() + content).hexdigest()
                   for path, content in files.items()}
        changes = {path for path, oid in objects.items() if current.get(path, (None,))[0] != oid}
        changes.update(path for path in remove if path in current)
        token = sha256(json.dumps([settings.model_dump(), repo.tip, objects, sorted(remove)],
                                  sort_keys=True).encode()).hexdigest()
        if preview:
            return {"path": prefix, "url": settings.url, "branch": settings.branch, "preview_token": token,
                    "cases": [{"case_id": case.case_id, "name": case.name,
                               "change": _case_change(prefix, case.case_id, current, changes),
                               "execution": records[case.case_id]} for case in cases]}
        if preview_token is not None and preview_token != token:
            raise GitCaseError("仓库或所选用例已更新，请重新预览上传")
        commit, changed = repo.update(files, remove=remove, message=f"Archive test cases: {settings.project}/{job.job_id}")
    return {"path": prefix, "commit": commit, "changed": changed, "case_count": len(cases),
            "url": settings.url, "branch": settings.branch}


def _case_change(prefix, case_id, current, changes):
    folder = f"{prefix}/cases/{case_id}/"
    if folder + "case.json" not in current:
        return "added"
    return "updated" if any(path.startswith(folder) or path.startswith(f"{prefix}/model-source/")
                            for path in changes) else "unchanged"


def _read_local(path):
    if not path.is_file() or path.is_symlink() or path.stat().st_size > MAX_FILE:
        raise GitCaseError("用例源文件不可用或超过 64 MiB")
    return path.read_bytes()


def list_projects(settings):
    with open_repository(settings) as repo:
        entries = repo.objects(settings.prefix)
        summaries = []
        case_path = re.compile(rf"{re.escape(settings.prefix)}/({JOB_ID})/cases/{CASE_ID}/case\.json")
        counts = Counter(match[1] for path in entries if (match := case_path.fullmatch(path)))
        for path, (oid, _) in entries.items():
            match = re.fullmatch(rf"{re.escape(settings.prefix)}/({JOB_ID})/project\.json", path)
            if not match:
                continue
            try:
                project = ProjectDefinition.model_validate_json(repo.read(oid, limit=1024**2))
                if project.job_id != match[1]:
                    continue
            except ValueError:
                continue
            summaries.append({**project.model_dump(), "prompt": project.prompt[:160], "case_count": counts[project.job_id]})
        return sorted(summaries, key=lambda entry: entry["created_ts"], reverse=True)


def fetch_project(settings, job_id, destination):
    prefix = f"{settings.prefix}/{job_id}"
    with open_repository(settings) as repo:
        entries = repo.objects(prefix)
        manifest = entries.get(f"{prefix}/project.json")
        if not manifest:
            raise KeyError(job_id)
        project = ProjectDefinition.model_validate_json(repo.read(manifest[0], limit=1024**2))
        if project.job_id != job_id:
            raise GitCaseError("工程标识与文件夹不一致")
        definitions = []
        total_size = 0

        def copy(oid, path):
            nonlocal total_size
            raw = repo.read(oid)
            total_size += len(raw)
            if total_size > MAX_PROJECT:
                raise GitCaseError("工程产物超过 256 MiB")
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(raw)

        for path, (oid, _) in entries.items():
            match = re.fullmatch(rf"{re.escape(prefix)}/cases/({re.escape(job_id)}{CASE_SUFFIX})/case\.json", path)
            if not match:
                continue
            item = CaseDefinition.model_validate_json(repo.read(oid, limit=1024**2))
            if item.case_id != match[1]:
                raise GitCaseError("用例标识与文件夹不一致")
            definitions.append(item)
            if len(definitions) > MAX_CASES:
                raise GitCaseError("单个工程最多恢复 1000 条用例")
            if item.seed is not None:
                ir = entries.get(path.removesuffix("case.json") + "ir.json")
                if not ir or project.exact_model:
                    raise GitCaseError("归档用例缺少正确的 DSL 文件")
                copy(ir[0], destination / "cases" / item.case_id / "ir.json")
            for relative in item.failure_files:
                attempt = (item.execution or {}).get("attempt")
                if type(attempt) is not int or attempt < 0 or relative not in FAILURE_FILES:
                    raise GitCaseError("归档的失败证据路径无效")
                folder = path.removesuffix("case.json")
                source = entries.get(f"{folder}failure/attempt_{attempt}/{relative}")
                if not source or source[1] > 256 * 1024:
                    raise GitCaseError("归档的失败证据缺失或超过大小限制")
                copy(source[0], destination / "cases" / item.case_id / "prior-evidence" / relative)
        if not definitions or len({item.name.casefold() for item in definitions}) != len(definitions):
            raise GitCaseError("归档没有用例或存在重名用例")
        if project.exact_model:
            if len(definitions) != 1:
                raise GitCaseError("原样验证工程需要且只能包含一个用例")
            model = entries.get(f"{prefix}/model-source/model.onnx")
            if not model:
                raise GitCaseError("原样验证工程缺少 ONNX 文件")
            copy(model[0], destination / "model-source" / "model.onnx")
            for path, (oid, _) in entries.items():
                match = re.fullmatch(rf"{re.escape(prefix)}/model-source/input/([A-Za-z0-9_.-]+\.(?:npy|bin))", path)
                if match:
                    copy(oid, destination / "model-source" / "input" / match[1])
        revision = repo.git("rev-parse", repo.tip + ":" + prefix).stdout.decode().strip()
    return project, sorted(definitions, key=lambda item: (item.seq, item.case_id)), revision


def validate_sources(project, definitions, directory):
    from .dsl.schema import validate_ir

    for item in definitions:
        if item.seed is None:
            continue
        path = directory / "cases" / item.case_id / "ir.json"
        try:
            if item.dsl_sha256 and sha256(path.read_bytes()).hexdigest() != item.dsl_sha256:
                raise ValueError("DSL 指纹与归档记录不一致")
            ir = validate_ir(json.loads(path.read_text("utf-8")))
            for value in ir["Model_Inputs"] + ir["Model_Outputs"]:
                name = value["Name"]
                if not name or name in {".", ".."} or any(ch in name for ch in "/\\\0"):
                    raise ValueError("模型输入或输出名包含路径字符")
        except Exception as exc:
            raise GitCaseError(f"{item.name} 的 DSL 校验失败：{str(exc)[:180]}") from exc
    if not project.exact_model:
        return None

    import numpy as np
    from .harness.seeds import inspect_seed, input_hashes

    root = directory / "model-source"
    model = (root / "model.onnx").read_bytes()
    summary = inspect_seed(model)
    if not summary["runnable"]:
        raise GitCaseError("；".join(summary["limitations"]))
    expected = {item["name"] + suffix for item in summary["inputs"] for suffix in (".npy", ".bin")}
    inputs = root / "input"
    if not inputs.is_dir() or expected != {path.name for path in inputs.iterdir()}:
        raise GitCaseError("原样验证工程中的参考输入不完整")
    for item in summary["inputs"]:
        array = np.load(inputs / (item["name"] + ".npy"), mmap_mode="r", allow_pickle=False)
        if array.dtype != np.float32 or list(array.shape) != item["shape"]:
            raise GitCaseError("原样验证工程中参考输入的形状或类型与模型不匹配")
        if array.tobytes() != (inputs / (item["name"] + ".bin")).read_bytes():
            raise GitCaseError("原样验证工程中的 NPY 和 BIN 输入不一致")
    identity = {"kind": "git", "model_sha256": sha256(model).hexdigest(), "input_sha256": input_hashes(inputs)}
    expected = definitions[0].execution or {}
    if expected.get("model_sha256") and expected["model_sha256"] != identity["model_sha256"]:
        raise GitCaseError("ONNX 指纹与归档记录不一致")
    if expected.get("inputs_sha256") and expected["inputs_sha256"] != identity["input_sha256"]:
        raise GitCaseError("模型输入指纹与归档记录不一致")
    return identity
