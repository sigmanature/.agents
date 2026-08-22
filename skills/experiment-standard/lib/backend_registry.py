"""实验后端注册表：前端（experiment-standard）查找"后端是谁、实现模块在哪"的唯一入口。

每个实验后端 = 一个可执行模块（如 memstress/scripts/backend.py），模块内自描述：
  BACKEND = {"name": "...", "domains": ["pixel", ...]}
  def parse(extracted) -> manifest dict
  def verify(config, probes, device_ctx) -> [results]
  RUNNER  = 后端实验入口的绝对路径（薄壳最后一步调用）

薄壳启动时调用 register(name, module_path) 完成注册；之后前端任何分发
（parse/verify/gate）都经 get() / get_for_domain() 取后端。
"""
from __future__ import annotations

import importlib.util
from typing import Any, Dict, List, Optional

BACKENDS: Dict[str, Any] = {}


def register(name: str, module_path: str):
    """按文件路径导入后端模块、校验模块自描述与注册名一致、登记。

    name: 注册键（= 后端名，由薄壳从 EXP_BACKEND 环境变量传入）。
    module_path: 后端 backend.py 的绝对路径。
    """
    spec = importlib.util.spec_from_file_location(name, module_path)
    if spec is None or spec.loader is None:
        raise ImportError(f"register: 无法从 {module_path} 创建加载计划")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    declared = getattr(mod, "BACKEND", None)
    if not declared or declared.get("name") != name:
        raise ValueError(
            f"register: 模块 {module_path} 自描述 BACKEND.name={declared and declared.get('name')} "
            f"与注册名 {name} 不一致")
    BACKENDS[name] = mod
    return mod


def get(name: str):
    """按名取后端模块。未注册抛 KeyError。"""
    return BACKENDS[name]


def get_for_domain(domain: str) -> List[Any]:
    """按实验域取后端（多后端时用于路由）。"""
    return [m for m in BACKENDS.values()
            if domain in m.BACKEND.get("domains", [])]


def is_registered(name: str) -> bool:
    return name in BACKENDS
