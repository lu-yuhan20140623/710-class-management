"""补丁应用工具。

实现已迁至 C++ 核心（native/src/update.cpp 的 apply_patch），此处只做转发：
动作名 "update.apply_patch"，解压、备份、替换、sha256 校验与回滚全在 C++ 里。

用法：
    ClassSchedule.exe --apply-patch 补丁.zip
"""
from core import native


def apply_patch(patch_path) -> tuple:
    # 与旧 Python 实现的差异：C++ 不再检查 sys.frozen，开发态也能应用补丁
    return tuple(native.call("update.apply_patch", {"patch_path": str(patch_path)}))
