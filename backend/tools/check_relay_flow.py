"""耕耘中断续办场景回归：直接通过 HTTP 驱动真实服务，逐条断言业务口径。

用法：
    WORKBENCH_DB=/tmp/relay-check.sqlite3 \
        .venv/bin/uvicorn app.main:app --port 8020 &
    .venv/bin/python tools/check_relay_flow.py http://127.0.0.1:8020
"""
from __future__ import annotations

import sys
import urllib.request
import json

BASE = sys.argv[1].rstrip("/") if len(sys.argv) > 1 else "http://127.0.0.1:8000"
FAILS: list[str] = []


def call(method: str, path: str, body: dict | None = None) -> dict:
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(
        f"{BASE}{path}", data=data, method=method,
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req) as response:
        return json.loads(response.read())


def action(module: str, entry_id: int, name: str, values: dict | None = None) -> dict:
    return call("POST", f"/api/{module}/{entry_id}/actions",
                {"action": name, "values": values or {}})


def ledger(field_code: str) -> dict:
    return call("GET", f"/api/business/tillage-ledger?field_code={field_code}")


def pending(field_code: str) -> dict:
    return call("GET", f"/api/business/relay-pending?field_code={field_code}")


def check(label: str, condition: bool, detail: object = "") -> None:
    print(("PASS " if condition else "FAIL ") + label + (f"  -> {detail}" if detail else ""))
    if not condition:
        FAILS.append(label)


def ranges(result: dict) -> list[tuple[float, float]]:
    return [(float(item["起亩"]), float(item["止亩"])) for item in result["segments"]]


def main() -> int:
    field = "FIEL-0001"

    # 0. 初始：原机已查实 6 亩，接续联已签出 6-10。
    first = ledger(field)
    check("初始完成量 6 亩", first["total"] == 6, first["total"])
    todo = pending(field)
    check("待办可开工范围 6-10", todo["count"] == 1 and todo["items"][0]["可开工范围"] == "6-10亩",
          todo["items"] and todo["items"][0]["可开工范围"])

    # 1. 备机凭联确认可开工 6-10。
    result = action("relay", 1, "凭联开工", {"实际地段": ["6-10"]})
    check("备机凭联开工", result["ok"], result["message"])

    # 2. 原司机迟到补报越过旧边界的 1 亩（6-7）。
    result = action("relay", 1, "登记迟报完工", {"实际地段": ["6-7"]})
    check("原机迟到补报 6-7", result["ok"], result["message"])
    todo = pending(field)
    check("迟报后备机可开工 7-10", todo["items"] and todo["items"][0]["可开工范围"] == "7-10亩",
          todo["items"] and todo["items"][0]["可开工范围"])

    # 3. 备机核销余下 3 亩（未传范围时默认取空着的地段）。
    result = action("relay", 1, "核销接续完工")
    check("备机核销", result["ok"], result["message"])
    final = ledger(field)
    check("合计 10 亩", final["total"] == 10, final["total"])
    check("无范围冲突", final["conflict_count"] == 0, final["conflict_count"])
    segments = {item["作业范围"]: item for item in final["segments"]}
    check("原机 0-6 仍关联张师傅", segments.get("0-6亩", {}).get("实际驾驶员") == "张师傅")
    check("补报 6-7 关联张师傅", segments.get("6-7亩", {}).get("实际驾驶员") == "张师傅")
    check("接续 7-10 关联李师傅", segments.get("7-10亩", {}).get("实际驾驶员") == "李师傅")
    check("每段可核对农机", all(item["农机编号"] for item in final["segments"]))
    check("待办清空", pending(field)["count"] == 0)

    # 4. 回执丢失，双方重复提交：合计仍是 10，记录数不增。
    action("relay", 1, "核销接续完工", {"实际地段": ["6-10"]})
    action("relay", 1, "登记迟报完工", {"实际地段": ["6-7"]})
    action("tillage", 2, "补报原机完工", {"起亩": 6, "止亩": 7, "实际驾驶员": "张师傅"})
    repeat = ledger(field)
    check("重复提交后合计仍 10", repeat["total"] == 10, repeat["total"])
    check("重复提交不新增地段", len(repeat["segments"]) == 3, len(repeat["segments"]))

    # 5. 从原现场记录重新打开收工，再确认后口径不变。
    action("tillage", 1, "重新打开收工")
    reopened = ledger(field)
    check("重开收工时原机 6 亩退出完成量", reopened["total"] == 4, reopened["total"])
    action("tillage", 1, "确认耕耘")
    restored = ledger(field)
    check("再确认后恢复 10 亩", restored["total"] == 10, restored["total"])

    # 6. 两笔业务未同时确认时，也能从待办找出可开工范围。
    new_field = "FIEL-0002"
    created = call("POST", "/api/tillage", {"values": {
        "作业日期": "2026-09-08", "耕地深度": "20厘米", "旋耕次数": "2遍",
        "田块编号": new_field, "实际驾驶员": "赵师傅", "农机编号": "MACH-0003",
        "起亩": 0, "止亩": 4, "记录类型": "原始作业",
    }})
    check("新田块原作业登记", created["ok"], created["message"])
    new_id = created["entry"]["id"]
    check("新田块原作业需确认后才算查实", action("tillage", new_id, "确认耕耘")["ok"])
    chit = call("POST", "/api/relay", {"values": {
        "田块编号": new_field, "原作业编号": f"TILL-{new_id:04d}",
        "备机编号": "MACH-0001", "备机驾驶员": "钱师傅",
        "约定起亩": 4, "约定止亩": 8,
    }})
    check("机务员签出前登记接续联", chit["ok"], chit["message"])
    chit_id = chit["entry"]["id"]
    todo = pending(new_field)
    check("未签出也能在待办看到可开工范围", todo["count"] == 1 and todo["items"][0]["可开工范围"] == "4-8亩",
          todo["items"] and todo["items"][0]["可开工范围"])
    action("relay", chit_id, "签出接续联")
    todo = pending(new_field)
    check("签出后可开工范围仍为 4-8", todo["items"][0]["可开工范围"] == "4-8亩")
    action("relay", chit_id, "凭联开工", {"实际地段": ["4-8"]})
    # 原机迟报 6-7 后，备机尚未核销 —— 待办必须立刻反映 4-6、7-8 两段。
    action("relay", chit_id, "登记迟报完工", {"实际地段": ["6-7"]})
    todo = pending(new_field)
    check("一边迟报后另一边仍看到可开工范围", todo["items"] and todo["items"][0]["可开工范围"] == "4-6亩、7-8亩",
          todo["items"] and todo["items"][0]["可开工范围"])
    action("relay", chit_id, "核销接续完工")
    done = ledger(new_field)
    check("新田块合计 8 亩", done["total"] == 8, done["total"])
    check("新田块每段可核对实际农机", all(item["农机编号"] for item in done["segments"]))
    check("新田块迟报 1 亩归属原机", any(
        item["作业范围"] == "6-7亩" and item["实际驾驶员"] == "赵师傅" for item in done["segments"]))

    print()
    if FAILS:
        print(f"{len(FAILS)} 项未通过：" + "、".join(FAILS))
        return 1
    print("全部通过")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
