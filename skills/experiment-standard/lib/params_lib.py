#!/usr/bin/env python3
"""D1组件 C1：PARAMS.md参数解析器（params_lib）。

功能：
- parse()：解析 PARAMS.md 的"参数表"（六列：参数|值|域|自检|责任脚本|状态）
  与"轮次表"（三列：轮次|说明|override）。解析失败写 toollog 并抛带行号的异常。
- expand_rounds()：defaults 与每轮 overrides 合并，产出完整配置。
- config_fingerprint()：稳定 sha256 前12位，作为轮次配置幂等标记。
- to_manifest()/from_manifest()：每轮配置快照写/读 manifest.json。
- verify_runtime()：用可注入的 runner 逐项核对自检参数（探针 probe）。

无第三方依赖，仅标准库。所有配置值一律归一为字符串，保证"表↔现实"比较可预期。
契约细节见 docs/contracts/D1_params_contract.md。
"""

import hashlib
import json
import os
import sys
from datetime import datetime, timezone

MODULE = "params_lib"
DEFAULT_TOOLLOG = os.path.join("event_layer", "toollog", "params_lib.log")
PARAM_HEADER = ("参数", "值", "域", "自检", "责任脚本", "状态")
ROUND_HEADER = ("轮次", "说明", "override")

_toollog_path = None


def set_toollog_path(path):
    """显式指定 toollog 路径（模块无法确定 workspace 时使用）。"""
    global _toollog_path
    _toollog_path = path


def toollog_path():
    """toollog 解析顺序：set_toollog_path > 环境变量 EXPERIMENT_TOOLLOG > 默认相对路径。"""
    if _toollog_path:
        return _toollog_path
    env = os.environ.get("EXPERIMENT_TOOLLOG")
    return env if env else DEFAULT_TOOLLOG


def _log(level, msg):
    """眼（工具日志）：追加一行到 toollog。失败必带文件路径与段落（行号）信息。"""
    path = toollog_path()
    try:
        os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
        with open(path, "a", encoding="utf-8") as f:
            f.write("%s [%s] %s\n" % (
                datetime.now(timezone.utc).isoformat(timespec="seconds"), level, msg))
    except OSError as exc:
        print("[toollog-error] %s: %s" % (path, exc), file=sys.stderr)


class ParamsParseError(ValueError):
    """解析失败异常：带文件路径与行号，便于 gate 拒启动与人工定位。"""

    def __init__(self, message, path=None, lineno=None):
        super().__init__(message)
        self.path = path
        self.lineno = lineno


def _norm_value(v):
    """把 override JSON 中的值归一为表格式字符串（true->'true'，null->''，数字->str）。"""
    if v is None:
        return ""
    if v is True:
        return "true"
    if v is False:
        return "false"
    return str(v)


def _split_row(line):
    """按 markdown 竖线拆表格行，去首尾空单元。"""
    line = line.strip()
    if line.startswith("|"):
        line = line[1:]
    if line.endswith("|"):
        line = line[:-1]
    cells = [c.strip() for c in line.split("|")]
    while cells and cells[-1] == "":
        cells.pop()
    return cells


def _is_separator(cells):
    """分隔行（如 |---|---|）判定。"""
    if not cells:
        return False
    for c in cells:
        if not c or set(c) - set("-:"):
            return False
    return True


def _parse_overrides(raw, path, lineno):
    """轮次 override 解析：规范为 JSON 对象；回退为逗号分隔 key=value（值保持字符串）。"""
    raw = raw.strip()
    if not raw:
        return {}
    try:
        obj = json.loads(raw)
        if isinstance(obj, dict):
            return {k: _norm_value(v) for k, v in obj.items()}
    except ValueError:
        pass
    result = {}
    for part in raw.split(","):
        part = part.strip()
        if not part:
            continue
        if "=" not in part:
            raise ParamsParseError(
                "轮次表第%d行 override 无法解析：%r（期望 JSON 对象或 key=value 逗号分隔）"
                % (lineno, raw), path=path, lineno=lineno)
        k, v = part.split("=", 1)
        k, v = k.strip(), v.strip()
        if not k:
            raise ParamsParseError(
                "轮次表第%d行 override 键为空：%r" % (lineno, raw), path=path, lineno=lineno)
        result[k] = v
    return result


def parse(params_md_path):
    """解析 PARAMS.md，返回 {"defaults": {k:v}, "rounds": [{"name","overrides"}], "probes": [{"param","domain","check","owner"}]}。

    defaults 的值全部为字符串；rounds 的 overrides 为参数字典（值已归一为字符串）。
    解析失败写 toollog 并抛 ParamsParseError（带文件路径与行号）。
    """
    try:
        with open(params_md_path, encoding="utf-8") as f:
            lines = f.read().splitlines()
    except OSError as exc:
        _log("ERROR", "parse 打不开文件 %s：%s" % (params_md_path, exc))
        raise ParamsParseError("无法读取 PARAMS.md：%s" % exc, path=params_md_path)

    defaults, rounds, probes = {}, [], []
    table = None
    param_found = False
    for lineno, raw in enumerate(lines, start=1):
        if not raw.strip():
            table = None
            continue
        cells = _split_row(raw)
        if table is None:
            if cells == list(PARAM_HEADER):
                table, param_found = "params", True
                continue
            if cells == list(ROUND_HEADER):
                table = "rounds"
                continue
            continue
        if _is_separator(cells):
            continue
        if table == "params":
            if len(cells) != len(PARAM_HEADER):
                _log("ERROR", "parse %s 第%d行参数表列数错误（期望6列，实际%d列）"
                     % (params_md_path, lineno, len(cells)))
                raise ParamsParseError(
                    "参数表第%d行列数错误（期望6列，实际 %d列）" % (lineno, len(cells)),
                    path=params_md_path, lineno=lineno)
            param, value, domain, check, owner = cells[0], cells[1], cells[2], cells[3], cells[4]
            if not param:
                _log("ERROR", "parse %s 第%d行参数名为空" % (params_md_path, lineno))
                raise ParamsParseError("参数表第%d行参数名为空" % lineno,
                                       path=params_md_path, lineno=lineno)
            defaults[param] = value
            probes.append({"param": param, "domain": domain, "check": check, "owner": owner})
        else:
            if len(cells) != len(ROUND_HEADER):
                _log("ERROR", "parse %s 第%d行轮次表列数错误（期望3列，实际%d列）"
                     % (params_md_path, lineno, len(cells)))
                raise ParamsParseError(
                    "轮次表第%d行列数错误（期望3列，实际 %d列）" % (lineno, len(cells)),
                    path=params_md_path, lineno=lineno)
            name, _, override_raw = cells[0], cells[1], cells[2]
            if not name:
                raise ParamsParseError("轮次表第%d行轮次名为空" % lineno,
                                       path=params_md_path, lineno=lineno)
            rounds.append({"name": name, "overrides": _parse_overrides(override_raw, params_md_path, lineno)})

    if not param_found:
        _log("ERROR", "parse %s 未找到参数表（六列：参数|值|域|自检|责任脚本|状态）" % params_md_path)
        raise ParamsParseError("未找到参数表（六列：参数|值|域|自检|责任脚本|状态）", path=params_md_path)

    _log("INFO", "parse %s 成功：defaults=%d项，rounds=%d轮，probes=%d项"
         % (params_md_path, len(defaults), len(rounds), len(probes)))
    return {"defaults": defaults, "rounds": rounds, "probes": probes}


def expand_rounds(parsed):
    """每轮 = defaults 合并该轮 overrides（override 优先），返回 [{"round_name","full_config"}]。"""
    defaults = parsed["defaults"]
    out = []
    for r in parsed["rounds"]:
        full = dict(defaults)
        full.update(r["overrides"])
        out.append({"round_name": r["name"], "full_config": full})
    _log("INFO", "expand_rounds：产出 %d轮完整配置" % len(out))
    return out


def config_fingerprint(full_config):
    """稳定 sha256 前12位：key 排序后 JSON 序列化再哈希，与插入顺序无关。"""
    canonical = json.dumps(full_config, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:12]


def to_manifest(round_name, full_config, out_dir, device=None):
    """写 <out_dir>/manifest.json 配置快照，返回文件路径。

    device 可选：{"domain", "serial"}，非空时写入 manifest["device"]
    （薄壳登记"在哪台设备跑的"，复现/溯源用）。
    """
    os.makedirs(out_dir, exist_ok=True)
    manifest = {
        "schema_version": 1,
        "round_name": round_name,
        "config": full_config,
        "fingerprint": config_fingerprint(full_config),
        "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }
    if device and device.get("serial"):
        manifest["device"] = {"domain": device.get("domain", ""),
                              "serial": device["serial"]}
    path = os.path.join(out_dir, "manifest.json")
    with open(path, "w", encoding="utf-8") as f:
        json.dump(manifest, f, ensure_ascii=False, indent=2, sort_keys=True)
    _log("INFO", "to_manifest 写入 %s（fingerprint=%s）" % (path, manifest["fingerprint"]))
    return path


def from_manifest(manifest_path):
    """读回 manifest.json 的 config（即该轮 full_config）。指纹不一致时写警告但不阻断。"""
    with open(manifest_path, encoding="utf-8") as f:
        manifest = json.load(f)
    config = manifest["config"]
    fp = config_fingerprint(config)
    if manifest.get("fingerprint") != fp:
        _log("WARN", "from_manifest %s 指纹不一致：文件=%s，重算=%s"
             % (manifest_path, manifest.get("fingerprint"), fp))
    else:
        _log("INFO", "from_manifest 读取 %s：round=%s fingerprint=%s"
             % (manifest_path, manifest.get("round_name"), fp))
    return config


def semanticize(full_config, backend, probes=None):
    """把前端提取的 {参数:字符串} 交给后端语义化，返回完整 manifest dict。

    backend：已注册的后端模块（含 parse()）。无后端时原样返回（向前兼容）。
    probes：前端提取的自检行（含 domain），后端 parse 用它做 sysctl/boot 分流。
    """
    if backend is not None and hasattr(backend, "parse"):
        return backend.parse(full_config, probes)
    return full_config


def verify_runtime(full_config, probes, runner, backend=None, device_ctx=None):
    """对每个 probe 用 runner 取 actual，返回 [(param, expected, actual, ok)]。

    backend 提供时：语义化 + 校验整体分发后端（runner 参数被忽略）——
      config = backend.parse(full_config)
      rows   = backend.verify(config, probes, device_ctx)
    backend 为 None 时走现有通用路径：
      runner 契约：runner(probe) -> actual（真实环境为 adb 读取，单测用 mock）。
      expected = full_config[probe["param"]]（配置中缺失该参数时 expected=None 且 ok=False）。
      runner 抛异常时 actual="RUNNER_ERROR: <异常>" 且 ok=False。
    """
    if backend is not None:
        config = semanticize(full_config, backend, probes)
        config["_ctx"] = dict(device_ctx or {})
        config["_probes"] = list(probes or [])
        rows = backend.verify(config)
        out = []
        for r in rows:
            out.append((r.get("param"), r.get("expected"), r.get("actual"),
                        bool(r.get("ok"))))
            _log("INFO", "verify_runtime(backend) %s：期望=%r 实际=%r ok=%s 详情=%s"
                 % (r.get("param"), r.get("expected"), r.get("actual"),
                    r.get("ok"), r.get("detail", "")))
        return out
    results = []
    for probe in probes:
        param = probe["param"]
        expected = full_config.get(param)
        try:
            actual = runner(probe)
        except Exception as exc:
            actual = "RUNNER_ERROR: %s" % exc
            _log("ERROR", "verify_runtime %s 的 runner 抛异常：%s" % (param, exc))
        ok = expected == actual
        _log("INFO", "verify_runtime %s：期望=%r 实际=%r ok=%s（自检：%s）"
             % (param, expected, actual, ok, probe.get("check", "")))
        results.append((param, expected, actual, ok))
    return results
