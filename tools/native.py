"""在隔离目录编译通信模块，原仓库始终保留可读源码。"""
import os
import shutil
import subprocess
import sys
from pathlib import Path


def stage(root, work):
    if sys.version_info[:3] != (3, 12, 10):
        raise SystemExit("正式打包使用 CPython 3.12.10")
    source = work / "source"
    source.mkdir()
    package = source / "anna"
    shutil.copytree(root / "anna", package, ignore=shutil.ignore_patterns("__pycache__", "*.pyc", "*.pyd"))
    subprocess.run([sys.executable, str(Path(__file__).resolve())], cwd=source, check=True)
    for name in ("wire", "cloud"):
        if not list(package.glob(name + "*.pyd")):
            raise SystemExit("未生成原生扩展：" + name)
        (package / (name + ".py")).unlink()
    subprocess.run([sys.executable, "-B", "-c",
                    "from anna import cloud,wire; assert all(m.__file__.endswith('.pyd') for m in (cloud,wire)); assert not cloud.from_source()"],
                   check=True, cwd=source)
    return source


if __name__ == "__main__":
    from Cython.Build import cythonize
    from setuptools import Extension, setup
    extensions = [Extension("anna." + name, ["anna/" + name + ".py"]) for name in ("cloud", "wire")]
    modules = cythonize(extensions, compiler_directives={"language_level": 3, "annotation_typing": False,
                                                        "emit_code_comments": False}, build_dir="generated")
    gcc = os.environ.get("ANNA_BUILD_GCC")
    if gcc:
        # 本机可复用已有的 Win64 工具链；CI 走 MSVC。
        for module in modules:
            subprocess.run([gcc, "-O2", "-shared", "-s", "-I"+sys.base_prefix+"/include", module.sources[0],
                            sys.base_prefix+"/libs/python312.lib", "-o", module.name.replace(".", "/")+".pyd"], check=True)
    else:
        setup(name="anna-native", packages=[], ext_modules=modules, script_args=["build_ext", "--inplace"])
