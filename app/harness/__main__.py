"""Command-line entrypoint for the mgv ATC campaign API."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys
from urllib.error import URLError, HTTPError
from urllib.request import Request, urlopen


def request(base: str, path: str, payload=None):
    data = None if payload is None else json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req = Request(base.rstrip("/") + path, data=data, headers={"Content-Type": "application/json"})
    try:
        with urlopen(req, timeout=130) as result:
            return json.load(result)
    except HTTPError as exc:
        body = exc.read().decode("utf-8", "replace")
        try:
            detail = json.loads(body)["detail"]
        except (ValueError, KeyError, TypeError):
            detail = body[:300]
        raise ValueError(f"HTTP {exc.code}: {detail}") from exc
    except URLError as exc:
        raise ValueError(f"无法连接 mgv 服务：{exc.reason}") from exc


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", default="http://127.0.0.1:8600")
    sub = parser.add_subparsers(dest="action", required=True)
    plan = sub.add_parser("plan", help="用 LLM 生成待审查的 Conv 参数范围")
    plan.add_argument("description")
    run = sub.add_parser("run", help="执行已经确认的参数范围")
    run.add_argument("file", type=Path, help="plan 输出的 JSON 文件或 ConvSweep JSON")
    run.add_argument("--description")
    run.add_argument("--cases-per-round", type=int, default=4)
    rounds = run.add_mutually_exclusive_group()
    rounds.add_argument("--rounds", type=int, default=2)
    rounds.add_argument("--continuous", action="store_true", help="执行到测试空间耗尽、用例上限或用户停止")
    run.add_argument("--max-cases", type=int, default=24)
    run.add_argument("--target", choices=["Hi3519DV500", "Hi3516CV610"],
                     help="指定目标后运行真实 ATC 和仿真，否则只运行 ONNX/GT 校验")
    run.add_argument("--image", help="覆盖当前设置中的 Docker 镜像引用")
    run.add_argument("--retain", choices=["all", "failures"], default="all")
    for action in ("status", "resume"):
        sub.add_parser(action).add_argument("job_id")

    args = parser.parse_args()
    try:
        if args.action == "plan":
            result = request(args.url, "/api/harness/plan", {"description": args.description})
        elif args.action == "run":
            plan = json.loads(args.file.read_text(encoding="utf-8"))
            if not isinstance(plan, dict):
                raise ValueError("参数文件必须是 JSON 对象")
            sweep = plan.get("sweep", plan)
            if not sweep or plan.get("clarifications"):
                raise ValueError("规划仍有待澄清项，请确认测试范围后再执行")
            result = request(args.url, "/api/harness/run", {
                "description": args.description or plan.get("description") or "Conv 泛化验证",
                "campaign": {
                    "sweep": sweep, "target": args.target, "max_rounds": None if args.continuous else args.rounds,
                    "max_cases": args.max_cases, "cases_per_round": args.cases_per_round,
                    "retention": args.retain,
                },
                "options": {
                    "do_atc": bool(args.target), "do_funcsim": bool(args.target),
                    "do_analyze": False, "retry_budget": 0,
                },
                "image": args.image,
            })
            result["overview"] = args.url.rstrip("/") + result["overview"]
        elif args.action == "status":
            result = request(args.url, f"/api/jobs/{args.job_id}")
        else:
            result = request(args.url, f"/api/harness/{args.job_id}/resume", {})
        print(json.dumps(result, ensure_ascii=False, indent=2))
    except (OSError, ValueError) as exc:
        print(str(exc), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
