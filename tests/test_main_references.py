#!/usr/bin/env python3
"""routers/ 与 main.py 的引用契约回归测试（纯 AST，不导入 main）。

P1-3 拆分过程中反复踩到的坑：搬运脚本会把 helper 一起搬走，而其它 router
仍通过 `_main.NAME` 引用它 —— 函数签名上的注解在**模块加载时**求值，于是
`import main` 直接 AttributeError；运行期调用的则会变成 500。

本测试在拆模块后立刻能发现这类断裂：
1. routers/*.py 里出现的每个 `_main.NAME`，main.py 顶层必须绑定该名字
2. main.py 里 `from routers import x` 的变量名，必须与 routers/x.py 的文件名一致
   （test_route_inventory.py 的多重集统计依赖这个约定）
3. routers/ 下每个 .py（除 __init__）都必须被 main.py 显式接入，防止漏 include

运行：pytest tests/test_main_references.py -v
"""

import ast
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MAIN = ROOT / "main.py"
ROUTERS = ROOT / "routers"


def _main_top_level_names(src: str) -> set:
    """main.py 顶层（含 if/try 块内）定义、赋值、导入得到的名字。"""
    names: set = set()

    def collect(nodes):
        for node in nodes:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                names.add(node.name)
            elif isinstance(node, ast.Assign):
                for t in node.targets:
                    if isinstance(t, ast.Name):
                        names.add(t.id)
            elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
                names.add(node.target.id)
            elif isinstance(node, (ast.Import, ast.ImportFrom)):
                for a in node.names:
                    names.add(a.asname or a.name.split(".")[0])
            elif isinstance(node, ast.If):
                collect(node.body)
                collect(node.orelse)
            elif isinstance(node, ast.Try):
                collect(node.body)
                collect(node.orelse)
                collect(node.finalbody)
                for h in node.handlers:
                    collect(h.body)
            elif isinstance(node, (ast.With, ast.AsyncWith)):
                collect(node.body)

    collect(ast.parse(src).body)
    return names


def _router_files():
    return sorted(p for p in ROUTERS.glob("*.py") if p.name != "__init__.py")


def _router_module_files():
    """只包含真正导出 `router` 的模块。

    工厂模块（无 `router` 属性，如 content_pack_routes）由调用方把路由
    注册进别的 router，不参与「main.py 必须 include」的契约。
    """
    result = []
    for path in _router_files():
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in tree.body:
            if isinstance(node, ast.Assign) and any(
                isinstance(t, ast.Name) and t.id == "router" for t in node.targets
            ):
                result.append(path)
                break
    return result


def test_main_reference_targets_exist():
    """routers 里所有 `_main.X` 都必须在 main.py 顶层存在。"""
    have = _main_top_level_names(MAIN.read_text(encoding="utf-8"))
    missing = {}
    for f in _router_files():
        refs = set(re.findall(r"_main\.([A-Za-z_][A-Za-z0-9_]*)", f.read_text(encoding="utf-8")))
        bad = sorted(refs - have)
        if bad:
            missing[f.name] = bad
    assert not missing, (
        "以下 router 引用了 main.py 不存在的符号（搬迁时被带走或改名）：%s" % missing
    )


def test_import_variable_matches_file_stem():
    """main.py 的 `from routers import x [as y]` 里的模块名必须与 routers/x.py 同名。

    别名（`channels as channels_router`）只影响局部变量名，被允许；
    但要保证别名的 router 真的挂上了，见 test_every_router_is_wired。
    """
    src = MAIN.read_text(encoding="utf-8")
    imported = set()
    for node in ast.parse(src).body:
        if isinstance(node, ast.ImportFrom) and node.module == "routers":
            for a in node.names:
                imported.add(a.name)
    stems = {p.stem for p in _router_files()}
    assert imported <= stems, "main.py 导入了不存在的 router 模块：%s" % sorted(imported - stems)


def test_every_router_is_wired():
    """routers/ 下每个导出 router 的模块都必须被 main.py 导入并 include_router。

    例外：工厂模块（content_pack_routes）不导出 router，路由由调用方注册到
    别的 router 上，因此不参与本契约。
    """
    src = MAIN.read_text(encoding="utf-8")
    imported, aliases, included = set(), {}, set()
    for node in ast.walk(ast.parse(src)):
        if isinstance(node, ast.ImportFrom) and node.module == "routers":
            for a in node.names:
                imported.add(a.name)
                aliases[a.asname or a.name] = a.name
        elif isinstance(node, ast.ImportFrom) and (node.module or "").startswith("routers."):
            stem = node.module.split(".")[1]
            imported.add(stem)
            for a in node.names:
                aliases[a.asname or a.name] = stem
        elif isinstance(node, ast.Import):
            for a in node.names:
                if a.name.startswith("routers."):
                    stem = a.name.split(".")[1]
                    imported.add(stem)
                    aliases[a.asname or stem] = stem
        elif (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
              and node.func.attr == "include_router" and node.args):
            target = node.args[0]
            if isinstance(target, ast.Attribute) and target.attr == "router":
                target = target.value
            if isinstance(target, ast.Name):
                included.add(aliases.get(target.id, target.id))
    stems = {p.stem for p in _router_module_files()}
    assert stems - imported == set(), "未被 main.py 导入的 router：%s" % sorted(stems - imported)
    assert stems - included == set(), "未被 include_router 的 router：%s" % sorted(stems - included)


def test_lazy_router_package_exports():
    """routers/__init__.py 的 _SUBROUTERS 必须覆盖全部导出 router 的子模块。

    工厂模块（content_pack_routes）不导出 router，放进 _SUBROUTERS 会让
    PEP 562 的 __getattr__ 在 getattr(mod, "router") 上抛 AttributeError。

    双用模块（既导出 router，又被 main 当模块用：`from routers import party_chat;
    party_chat.recover_runs()`）按模块语义延迟导入，进 _SUBROUTERS 会被
    __getattr__ 换成 router 对象，反而打断这些调用，因此豁免。
    """
    src = (ROUTERS / "__init__.py").read_text(encoding="utf-8")
    declared = set(re.findall(r'^\s+"([a-z_][a-z0-9_]*)",\s*$', src, re.MULTILINE))
    dual_use = {"capabilities", "channels", "desktop_overlay", "devices", "model_availability",
                "image_models", "party_chat", "persona_system", "persona_visual", "sprite_forge", "webai2api"}
    stems = {p.stem for p in _router_module_files()} - dual_use
    assert stems - declared == set(), "routers/__init__.py 缺少：%s" % sorted(stems - declared)
