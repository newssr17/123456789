"""校验 .github/workflows/*.yml 里最容易踩的两点（不依赖 pyyaml）：

  1. YAML 不允许 tab 作缩进
  2. `run: |` 块标量里，所有内容行必须比块标记缩进更深；
     而且内嵌的 `python - <<'PY' ... PY` 摘出来之后必须是合法 Python
     （块标量会把公共缩进剥掉，缩进写错就会 SyntaxError）

    python tools/check_workflow.py
"""
from __future__ import annotations

import pathlib
import re
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
WF = ROOT / ".github" / "workflows"

fails: list[str] = []


def check(cond: bool, msg: str) -> None:
    if not cond:
        fails.append(msg)


def blocks(lines: list[str], start: int, indent: int) -> list[str]:
    """取缩进 > indent 的连续行。"""
    out = []
    for line in lines[start:]:
        if line.strip() and (len(line) - len(line.lstrip(" "))) <= indent:
            break
        out.append(line)
    return out


def main() -> int:
    files = sorted(WF.glob("*.yml")) + sorted(WF.glob("*.yaml"))
    check(bool(files), f"{WF} 下没有 workflow 文件")

    for path in files:
        text = path.read_text(encoding="utf-8")
        name = path.name

        check("\t" not in text, f"{name}: 含有 tab，YAML 不允许 tab 作缩进")
        check(text.startswith("name:"), f"{name}: 第一行应当是 name:")

        lines = text.splitlines()
        for i, line in enumerate(lines):
            m = re.match(r"^(\s*)run:\s*\|\s*$", line)
            if not m:
                continue
            indent = len(m.group(1))
            body = [ln for ln in blocks(lines, i + 1, indent) if ln.strip()]
            check(bool(body), f"{name}:{i + 1} run: | 是空的")
            if not body:
                continue
            common = min(len(ln) - len(ln.lstrip(" ")) for ln in body)
            check(common > indent,
                  f"{name}:{i + 1} run: | 的内容没有比块标记缩进更深")

            # 把公共缩进剥掉，还原成真正会被执行的脚本
            script = "\n".join(ln[common:] if ln.strip() else "" for ln in body)

            # 内嵌的 python heredoc 要能编译
            for hm in re.finditer(
                r"python\s+-\s*<<\s*'?(\w+)'?\s*\n(.*?)\n\1\b", script, re.S
            ):
                tag, code = hm.group(1), hm.group(2)
                check("\t" not in code, f"{name}:{i + 1} heredoc {tag} 里有 tab")
                try:
                    compile(code, f"{name}:heredoc", "exec")
                except SyntaxError as e:
                    fails.append(
                        f"{name}:{i + 1} heredoc {tag} 不是合法 Python："
                        f"第 {e.lineno} 行 {e.msg}"
                    )

        # 关键字段的存在性
        for need in ("on:", "jobs:"):
            check(re.search(rf"^{need}", text, re.M) is not None,
                  f"{name}: 缺少顶层 {need}")

    if fails:
        print(f"FAIL {len(fails)} 项")
        for f in fails:
            print("  -", f)
        return 1
    print(f"PASS {len(files)} 个 workflow 文件检查通过")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
