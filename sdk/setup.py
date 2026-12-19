from __future__ import annotations

import shutil
from pathlib import Path

from setuptools import setup
from setuptools.command.build_py import build_py as _build_py


class BuildPyWithNative(_build_py):
    """Bundle native SDK library and QNN 2.48 runtime into the installed Python package."""

    def run(self) -> None:
        super().run()
        sdk_root = Path(__file__).resolve().parent
        src_lib = sdk_root / "lib"
        if not src_lib.is_dir():
            return
        dst_lib = Path(self.build_lib) / "pandora_hmr2_pose3d" / "_lib"
        if dst_lib.exists():
            shutil.rmtree(dst_lib)
        shutil.copytree(src_lib, dst_lib, symlinks=True)


setup(cmdclass={"build_py": BuildPyWithNative})
