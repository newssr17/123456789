"""把 src/ 加进 sys.path，让模块里可以直接 `import config` / `from utils import ...`。

在包内（src.utils）和脚本内（python src/build_outputs.py）两种运行方式都成立：
src/ 一旦在 sys.path 里，config、utils、stageN_* 都按顶层模块名解析，
路径常量只展开一次，sys.modules 里不会出现两份副本。
"""
import sys
from pathlib import Path

_SRC = Path(__file__).resolve().parent

if str(_SRC) not in sys.path:
    sys.path.insert(0, str(_SRC))