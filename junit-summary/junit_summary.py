#!/usr/bin/env python3
"""把 JUnit XML 渲染成 markdown，写进 GitHub Actions 的 job summary。

**不需要任何 token，不调任何 API**：
- 只读 JUnit XML、只写 $GITHUB_STEP_SUMMARY（Actions 提供的临时文件）；
- 权限最低只需要 `permissions: contents: read`；
- fork PR 也能正常出结果（因为完全不涉及仓库写权限）。

产物位置：Actions 运行页 → 该 job 底部「Summary」区块；
在 PR 上则是 check「单元测试」→ Details → 页面底部 Summary。

环境变量：
  JUNIT_FILES         JUnit XML 路径，可多行、可用 glob；默认 reports/junit.xml
  JUNIT_FILE          兼容旧写法（单个路径）
  SUMMARY_TITLE       标题，默认「单元测试结果」
  GITHUB_STEP_SUMMARY Actions 自动提供；本地跑时缺失则只打印到 stdout

退出码：找不到任何 XML 时返回 3（便于把"没产出报告"当成失败来卡 PR）。
"""

from __future__ import annotations

import glob
import os
import sys
from xml.etree import ElementTree

DEFAULT_PATTERN = "reports/junit.xml"
TITLE = os.environ.get("SUMMARY_TITLE", "单元测试结果")


def patterns() -> list[str]:
    raw = os.environ.get("JUNIT_FILES") or os.environ.get("JUNIT_FILE") or DEFAULT_PATTERN
    return [line.strip() for line in raw.replace(",", "\n").splitlines() if line.strip()]


def resolve_files() -> list[str]:
    found: list[str] = []
    for pattern in patterns():
        matches = sorted(glob.glob(pattern, recursive=True))
        if not matches and os.path.exists(pattern):
            matches = [pattern]
        if not matches:
            print(f"::warning::没有匹配到测试报告：{pattern}")
        for match in matches:
            if match not in found:
                found.append(match)
    return found


def collect(paths: list[str]) -> list[dict]:
    cases: list[dict] = []
    for path in paths:
        root = ElementTree.parse(path).getroot()
        for case in root.iter("testcase"):
            status = "passed"
            message = ""
            for tag in ("failure", "error"):
                node = case.find(tag)
                if node is not None:
                    status = "failed" if tag == "failure" else "error"
                    message = (node.get("message") or (node.text or "").strip()).strip()
                    break
            else:
                if case.find("skipped") is not None:
                    status = "skipped"
            try:
                duration = float(case.get("time") or 0)
            except ValueError:
                duration = 0.0
            classname = case.get("classname", "")
            name = case.get("name", "?")
            cases.append(
                {
                    "id": f"{classname}.{name}" if classname else name,
                    "status": status,
                    "message": " ".join(message.split()),
                    "duration": duration,
                    "file": path,
                }
            )
    return cases


def icon(status: str) -> str:
    return {"passed": "✅", "failed": "❌", "error": "💥", "skipped": "⏭️"}[status]


def fmt_duration(seconds: float) -> str:
    if seconds < 0.0005:
        return "<1ms"
    return f"{seconds * 1000:.0f}ms" if seconds < 1 else f"{seconds:.2f}s"


def short(text: str, limit: int = 200) -> str:
    return text if len(text) <= limit else text[: limit - 1] + "…"


def render(cases: list[dict]) -> str:
    counts = {key: sum(1 for c in cases if c["status"] == key)
              for key in ("passed", "failed", "error", "skipped")}
    total = len(cases) or 1
    rate = 100.0 * counts["passed"] / total
    total_time = fmt_duration(sum(c["duration"] for c in cases))

    lines = [
        f"## {TITLE}",
        "",
        f"**{len(cases)} 个用例**：✅ {counts['passed']} 通过 · ❌ {counts['failed']} 失败 · "
        f"💥 {counts['error']} 报错 · ⏭️ {counts['skipped']} 跳过"
        f"（通过率 {rate:.0f}%，耗时 {total_time}）",
        "",
    ]

    bad = [c for c in cases if c["status"] in ("failed", "error")]
    if bad:
        lines += [f"### ❌ 失败 / 报错（{len(bad)}）", "",
                  "| 用例 | 结果 | 信息 |", "| --- | --- | --- |"]
        for case in bad:
            message = short(case["message"]).replace("|", chr(92) + "|")
            lines.append(f"| `{case['id']}` | {icon(case['status'])} {case['status']} | {message} |")
        lines.append("")

    lines += ["<details><summary>全部用例（" + str(len(cases)) + "）</summary>", "",
              "| 用例 | 结果 | 耗时 |", "| --- | --- | --- |"]
    for case in cases:
        lines.append(
            f"| `{case['id']}` | {icon(case['status'])} {case['status']} | {fmt_duration(case['duration'])} |"
        )
    lines += ["", "</details>", ""]
    return "\n".join(lines)


def main() -> int:
    # Windows 控制台默认 GBK，打印 emoji 会炸；统一切到 UTF-8
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    files = resolve_files()
    if not files:
        print(
            "::error::没有找到任何 JUnit XML，请检查测试步骤是否用 --junitxml 输出了报告"
            f"（匹配规则：{', '.join(patterns())}）",
            file=sys.stderr,
        )
        return 3

    print("读取报告：" + ", ".join(files))
    markdown = render(collect(files))
    print(markdown)

    summary_path = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary_path:
        with open(summary_path, "a", encoding="utf-8") as fh:
            fh.write(markdown + "\n")
        print(f"已写入 job summary：{summary_path}")
    else:
        print("未设置 GITHUB_STEP_SUMMARY（本地运行），仅打印")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
