"""耕耘记录领域服务：字段、状态和动作来自业务配置，数据处理骨架由基类复用。"""
from __future__ import annotations

from datetime import date
from typing import Any

from app.services import tillage_ledger as ledger
from app.services.base import BaseModuleService
from app.store import store

SEGMENT_FIELDS = [
    "田块编号", "实际驾驶员", "农机编号", "记录类型", "原作业编号", "接续联编号",
    "地段编号", "起亩", "止亩", "完成亩数", "核定亩数", "冲突亩数", "范围冲突",
    "计亩说明", "查实状态", "收工状态",
]


def _today() -> str:
    return date.today().isoformat()


def _next_code(rows: list[dict[str, Any]], prefix: str = "TILL") -> str:
    numbers = []
    for row in rows:
        text = str(row.get("登记编号") or "")
        if text.startswith(prefix + "-"):
            tail = text[len(prefix) + 1:]
            if tail.isdigit():
                numbers.append(int(tail))
    return f"{prefix}-{max(numbers, default=0) + 1:04d}"


class TillageService(BaseModuleService):
    MODULE = "tillage"
    ENTITY = "耕耘记录"
    OPERATION_TERM = "确认耕耘"
    ACTION_HOLD = None
    LIST_FIELDS = [
        "作业日期", "耕地深度", "旋耕次数", "作业质量", "田块编号", "实际驾驶员",
        "农机编号", "记录类型", "起亩", "止亩", "核定亩数", "冲突亩数",
        "登记编号", "负责人", "生效版本", "备注说明",
    ]
    REQUIRED_FIELDS = ["作业日期", "耕地深度", "旋耕次数"]
    STATUS_ORDER = ["草稿", "待确认", "已确认", "已撤回"]
    ACTION_RULES = {
        "确认耕耘": "已确认",
        "提交确认": "待确认",
        "补报原机完工": "已确认",
        "重新打开收工": "待确认",
        "撤回记录": "已撤回",
    }
    NEGATIVE_ACTIONS = ["撤回记录"]

    # ---- 登记 ----
    def create_entry(self, values: dict[str, Any]):
        with store.edit(self.MODULE):
            return self._create_entry(values)

    def _create_entry(self, values: dict[str, Any]):
        entry, missing = super()._create_entry(values)
        if entry is None:
            return entry, missing
        entry.update(self._segment_values(values, entry))
        entry["登记编号"] = values.get("登记编号") or _next_code(store.rows(self.MODULE))
        self._refresh_fields(entry.get("田块编号"))
        return entry, []

    def _segment_values(self, values: dict[str, Any], entry: dict[str, Any]) -> dict[str, Any]:
        span = ledger.normalize_span(values.get("起亩"), values.get("止亩"))
        return {
            "田块编号": values.get("田块编号") or "",
            "实际驾驶员": values.get("实际驾驶员") or values.get("驾驶员") or "",
            "农机编号": values.get("农机编号") or "",
            "记录类型": values.get("记录类型") or ledger.DEFAULT_TYPE,
            "原作业编号": values.get("原作业编号") or "",
            "接续联编号": values.get("接续联编号") or "",
            "地段编号": values.get("地段编号") or (
                f"{values.get('田块编号')}-{ledger.span_text(span)}" if span and values.get("田块编号") else ""
            ),
            "起亩": ledger.measure(span[0]) if span else "",
            "止亩": ledger.measure(span[1]) if span else "",
            "完成亩数": ledger.measure(span[1] - span[0]) if span else 0,
            "核定亩数": 0,
            "冲突亩数": 0,
            "范围冲突": False,
            "计亩说明": "缺少田块或亩数范围，暂不计入完成量" if not span else "",
            "查实状态": "待查实",
            "收工状态": "已收工",
            "_id": entry["id"],
        }

    # ---- 台账 ----
    def _refresh_fields(self, field_code: str | None) -> None:
        if not field_code:
            return
        ledger.recompute_field(store.rows(self.MODULE), field_code)

    def refresh_all(self) -> None:
        with store.edit(self.MODULE):
            rows = store.rows(self.MODULE)
            for field_code in {str(row.get("田块编号") or "") for row in rows if row.get("田块编号")}:
                ledger.recompute_field(rows, field_code)

    def drop_draft_records(self, chit_no: str) -> list[int]:
        """核销前清掉该接续联的草稿记录：待确认的草稿不是完成事实，不能留在台账里。"""
        with store.edit(self.MODULE):
            rows = store.rows(self.MODULE)
            dropped = [
                int(row["id"]) for row in rows
                if str(row.get("接续联编号") or "") == str(chit_no)
                and row.get("status") == "待确认"
            ]
            kept = [row for row in rows if int(row.get("id", 0)) not in set(dropped)]
            rows[:] = kept
            return dropped

    def contract_record(
        self,
        payload: dict[str, Any],
        status: str,
        existing: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """接续联落账：同一接续联同一地段只保留一条作业记录。"""
        with store.edit(self.MODULE):
            if existing is None and payload.get("接续联编号"):
                span = ledger.normalize_span(payload.get("起亩"), payload.get("止亩"))
                existing = next(
                    (row for row in store.rows(self.MODULE)
                     if str(row.get("接续联编号") or "") == str(payload["接续联编号"])
                     and ledger.span_of(row) == span),
                    None,
                )
            return self.sync_record(existing, payload, status)

    def sync_record(
        self, existing: dict[str, Any] | None, payload: dict[str, Any], status: str
    ) -> dict[str, Any]:
        """更新或新建一条作业记录，并把状态、查实与收工标记一起落好。"""
        with store.edit(self.MODULE):
            rows = store.rows(self.MODULE)
            if existing is None:
                record = {
                    "id": max((int(row.get("id", 0)) for row in rows), default=0) + 1,
                    "作业日期": payload.get("作业日期") or _today(),
                    "耕地深度": payload.get("耕地深度") or "接续作业",
                    "旋耕次数": payload.get("旋耕次数") or "接续作业",
                    "作业质量": "接续作业",
                    "登记编号": _next_code(rows),
                    "负责人": payload.get("负责人") or payload.get("备机驾驶员") or "",
                    "生效版本": payload.get("生效版本") or "",
                    "备注说明": payload.get("备注说明") or "",
                }
                rows.append(record)
            else:
                record = existing
            for field in SEGMENT_FIELDS:
                if field in payload and payload[field] not in (None, ""):
                    record[field] = payload[field]
            span = ledger.normalize_span(record.get("起亩"), record.get("止亩"))
            if span:
                record["起亩"] = ledger.measure(span[0])
                record["止亩"] = ledger.measure(span[1])
                record["完成亩数"] = ledger.measure(span[1] - span[0])
            record["实际驾驶员"] = payload.get("实际驾驶员") or record.get("实际驾驶员") or ""
            record["status"] = status
            record["查实状态"] = "已查实" if status == "已确认" else (
                "已撤回" if status == "已撤回" else "待查实"
            )
            record["收工状态"] = "已收工" if status == "已确认" else (
                "已撤回" if status == "已撤回" else "未收工"
            )
            record["pending"] = status != "已确认"
            record["abnormal"] = status == "已撤回"
            self._refresh_fields(record.get("田块编号"))
            return record

    # ---- 动作 ----
    def _run_action(self, entry_id: int, action: str, values: dict[str, Any] | None = None):
        entry = store.find(self.MODULE, entry_id)
        if entry is None:
            return None, f"{self.ENTITY} {entry_id} 不存在或已归档"
        if action not in self.ACTION_RULES:
            return None, f"动作「{action}」不属于{self.MODULE}可执行范围"
        values = values or {}
        if action == "补报原机完工":
            return self._late_report(entry, values)
        if action == "重新打开收工":
            return self._reopen(entry)
        if action in ("确认耕耘", "提交确认") and entry.get("查实状态") != "已查实":
            return self._confirm_with_ledger(entry, values, action)
        result, message = super()._run_action(entry_id, action, values)
        if result is not None:
            self._refresh_fields(result.get("田块编号"))
        return result, message

    def _confirm_with_ledger(self, entry, values, action):
        target = self.ACTION_RULES[action]
        record = self.sync_record(entry, values, target)
        span = ledger.span_of(record)
        if not span or not record.get("田块编号"):
            return record, f"{self.ENTITY}已{action}"
        conflicts = [
            segment for segment in ledger.summarize_field(
                store.rows(self.MODULE), record["田块编号"]
            )["segments"]
            if segment["记录id"] == record["id"] and segment["是否冲突"]
        ]
        message = f"{self.ENTITY}已{action}"
        if conflicts:
            message += f"；{conflicts[0]['计亩说明']}"
        return record, message

    @staticmethod
    def _original_code(row: dict[str, Any]) -> str:
        """补报链的根：补报记录继续指向它所属的原作业，避免重复补报层层嵌套。"""
        if row.get("记录类型") == "补报" and row.get("原作业编号"):
            return str(row["原作业编号"])
        return str(row.get("登记编号") or row.get("id") or "")

    def report_late_completion(
        self, original: dict[str, Any], values: dict[str, Any]
    ) -> tuple[dict[str, Any] | None, str]:
        """原机断线后补报：在已查实的原作业之外另立一条补报记录。

        原记录的驾驶员和地段保持不变，补报只占用尚未被别段覆盖的亩数；
        重复提交时复用已有补报记录，不会把同一地段再计一次。
        """
        span = ledger.normalize_span(values.get("起亩"), values.get("止亩"))
        if span is None:
            return None, "补报需要实际作业的起亩、止亩"
        field_code = values.get("田块编号") or original.get("田块编号")
        if not field_code:
            return None, "补报需要田块编号"
        with store.edit(self.MODULE):
            rows = store.rows(self.MODULE)
            root = self._original_code(original)
            existing = next(
                (row for row in rows
                 if row.get("记录类型") == "补报"
                 and self._original_code(row) == root
                 and ledger.span_of(row) == span),
                None,
            )
            payload = {
                "作业日期": original.get("作业日期") or _today(),
                "耕地深度": original.get("耕地深度") or "补报",
                "旋耕次数": original.get("旋耕次数") or "补报",
                "作业质量": "补报",
                "田块编号": field_code,
                "实际驾驶员": values.get("实际驾驶员") or original.get("实际驾驶员"),
                "农机编号": values.get("农机编号") or original.get("农机编号"),
                "记录类型": "补报",
                "原作业编号": root,
                "起亩": span[0],
                "止亩": span[1],
            }
            record = self.sync_record(existing, payload, "已确认")
            summary = ledger.summarize_field(rows, field_code)
            own = next(
                (item for item in summary["segments"] if item["记录id"] == record["id"]),
                None,
            )
            note = own["计亩说明"] if own else ""
            verb = "已补报" if existing is None else "补报已存在，未重复计量"
            return record, (
                f"{verb}：{field_code} {ledger.span_text(span)} 的原机完工 "
                f"{original.get('实际驾驶员') or ''}，核定 {record.get('核定亩数')} 亩；{note}"
            )

    def _late_report(self, entry, values):
        """对已有记录补报：按原作业编号另立补报记录，不改写原记录。"""
        values = values or {}
        return self.report_late_completion(
            entry,
            {
                "田块编号": values.get("田块编号") or entry.get("田块编号"),
                "实际驾驶员": values.get("实际驾驶员") or entry.get("实际驾驶员"),
                "农机编号": values.get("农机编号") or entry.get("农机编号"),
                "起亩": values.get("起亩", values.get("实际起亩", entry.get("起亩"))),
                "止亩": values.get("止亩", values.get("实际止亩", entry.get("止亩"))),
            },
        )

    def _reopen(self, entry):
        if entry.get("status") == "待确认":
            return entry, f"{self.ENTITY}已回到收工待确认，可直接核对待办范围"
        entry["status"] = "待确认"
        entry["查实状态"] = "待查实"
        entry["收工状态"] = "未收工"
        entry["pending"] = True
        entry["abnormal"] = False
        self._refresh_fields(entry.get("田块编号"))
        return entry, f"{self.ENTITY}已从原现场记录重新打开收工，待再次确认"

    # ---- 跨模块查询 ----
    def field_summary(self, field_code: str) -> dict:
        rows = store.rows(self.MODULE)
        summary = ledger.summarize_field(rows, field_code)
        return {
            "ok": True,
            "field_code": field_code,
            "total": summary["total"],
            "segments": summary["segments"],
            "conflict_count": len(summary["conflicts"]),
            "pending_relay": sum(
                1 for row in store.rows("relay")
                if str(row.get("田块编号") or "").casefold() == field_code.casefold()
                and row.get("status") not in ("已核销", "已撤销")
            ),
        }
