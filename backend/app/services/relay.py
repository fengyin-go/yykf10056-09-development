"""耕耘中断续办：机务员签出接续作业联，备机凭联确认实际可开工地段并核销。"""
from __future__ import annotations

from typing import Any

from app.services import tillage_ledger as ledger
from app.services.base import BaseModuleService
from app.store import store

OPEN_STATUSES = ("待签出", "已签出", "执行中")


def _next_code(rows: list[dict[str, Any]], prefix: str) -> str:
    numbers = []
    for row in rows:
        text = str(row.get("登记编号") or "")
        if text.startswith(prefix + "-"):
            tail = text[len(prefix) + 1:]
            if tail.isdigit():
                numbers.append(int(tail))
    return f"{prefix}-{max(numbers, default=0) + 1:04d}"


def _original(field_code: str | None, original_id: Any) -> dict[str, Any] | None:
    """按 id 或登记编号找原作业；只认已查实、带田块和亩数范围的记录。"""
    rows = store.rows("tillage")

    def eligible(row: dict[str, Any]) -> bool:
        return bool(
            row.get("田块编号")
            and ledger.span_of(row)
            and ledger.is_counted(row)
        )

    if original_id not in (None, ""):
        found = None
        if str(original_id).isdigit():
            found = store.find("tillage", int(original_id))
        if found is None:
            found = next(
                (row for row in rows if str(row.get("登记编号") or "") == str(original_id)),
                None,
            )
        if found is None or not eligible(found):
            return None
        if field_code and str(found.get("田块编号") or "").casefold() != str(field_code).casefold():
            return None
        return found
    candidates = [row for row in ledger.active_rows(rows, field_code or "") if eligible(row)]
    candidates.sort(key=lambda row: int(row.get("id", 0)))
    return candidates[-1] if candidates else None


def _available(field_code: str, requested: tuple[float, float], exclude_ids=()) -> tuple[list[tuple[float, float]], float]:
    rows = store.rows("tillage")
    free = ledger.free_spans(rows, field_code, requested, exclude_ids)
    return free, ledger.length(free)


def _range_text(spans: list[tuple[float, float]]) -> str:
    return "、".join(ledger.span_text(span) for span in spans) if spans else "无"


class RelayService(BaseModuleService):
    MODULE = "relay"
    ENTITY = "接续作业联"
    OPERATION_TERM = "签出接续联"
    ACTION_HOLD = None
    LIST_FIELDS = [
        "田块编号", "原作业编号", "原驾驶员", "备机编号", "备机驾驶员", "接续原因",
        "约定起亩", "约定止亩", "可开工范围", "实际范围",
        "接续联编号", "作业记录id", "登记编号", "负责人", "生效版本", "备注说明",
    ]
    REQUIRED_FIELDS = ["原作业编号", "备机驾驶员"]
    STATUS_ORDER = ["待签出", "已签出", "执行中", "已核销", "已撤销"]
    ACTION_RULES = {
        "签出接续联": "已签出",
        "凭联开工": "执行中",
        "登记迟报完工": "执行中",
        "核销接续完工": "已核销",
        "撤销接续联": "已撤销",
    }
    NEGATIVE_ACTIONS = ["撤销接续联"]

    # ---- 登记 ----
    def create_entry(self, values: dict[str, Any]):
        with store.edit(self.MODULE, "tillage"):
            return self._create_entry(values)

    def _create_entry(self, values: dict[str, Any]):
        original_id = values.get("原作业编号")
        original = _original(values.get("田块编号"), original_id)
        if original is None:
            return None, ["原作业编号（须为已查实、带田块与亩数范围的耕耘记录）"]
        field_code = str(values.get("田块编号") or original.get("田块编号") or "").strip()
        if not field_code:
            return None, ["田块编号"]
        span = ledger.normalize_span(values.get("约定起亩"), values.get("约定止亩"))
        if span is None:
            original_span = ledger.span_of(original)
            if original_span is None:
                return None, ["约定起亩、约定止亩"]
            span = original_span
        if not str(values.get("备机驾驶员") or "").strip():
            return None, ["备机驾驶员"]
        rows = store.rows(self.MODULE)
        entry = {
            "id": max((int(row.get("id", 0)) for row in rows), default=0) + 1,
            "status": self.STATUS_ORDER[0],
            "pending": True,
            "abnormal": False,
            "田块编号": field_code,
            "原作业编号": original.get("登记编号") or original.get("id"),
            "原驾驶员": values.get("原驾驶员") or original.get("实际驾驶员") or original.get("驾驶员") or "",
            "备机编号": values.get("备机编号") or "",
            "备机驾驶员": values.get("备机驾驶员") or "",
            "接续原因": values.get("接续原因") or "原机故障停机",
            "约定起亩": ledger.measure(span[0]),
            "约定止亩": ledger.measure(span[1]),
            "可开工范围": "",
            "实际范围": "",
            "实际起亩": "",
            "实际止亩": "",
            "作业记录id": "",
            "作业记录ids": [],
            "登记编号": values.get("登记编号") or _next_code(rows, "RELY"),
            "负责人": values.get("负责人") or "",
            "生效版本": values.get("生效版本") or "",
            "备注说明": values.get("备注说明") or "",
        }
        entry["接续联编号"] = entry["登记编号"]
        rows.append(entry)
        return entry, []

    # ---- 动作 ----
    def run_action(self, entry_id: int, action: str, values: dict[str, Any] | None = None):
        with store.edit(self.MODULE, "tillage"):
            return self._run_action(entry_id, action, values or {})

    def _run_action(self, entry_id: int, action: str, values: dict[str, Any]):
        entry = store.find(self.MODULE, entry_id)
        if entry is None:
            return None, f"{self.ENTITY} {entry_id} 不存在或已归档"
        if action not in self.ACTION_RULES:
            return None, f"动作「{action}」不属于{self.MODULE}可执行范围"
        handler = {
            "签出接续联": self._sign_out,
            "凭联开工": self._start,
            "登记迟报完工": self._late,
            "核销接续完工": self._settle,
            "撤销接续联": self._revoke,
        }[action]
        return handler(entry, values)

    def _sign_out(self, entry, values):
        if entry["status"] != "待签出":
            return None, f"接续联当前为「{entry['status']}」，不能重复签出"
        field_code = entry["田块编号"]
        requested = ledger.normalize_span(entry["约定起亩"], entry["约定止亩"])
        if requested is None:
            return None, "接续联缺少有效的约定亩数范围"
        free, amount = _available(field_code, requested)
        if amount <= 1e-9:
            return None, f"{field_code} 的 {ledger.span_text(requested)} 已有完成记录，无可签出范围"
        start, end = free[0]
        entry["可开工起亩"] = ledger.measure(start)
        entry["可开工止亩"] = ledger.measure(end)
        entry["可开工范围"] = _range_text(free)
        entry["status"] = "已签出"
        entry["pending"] = True
        return entry, (
            f"接续联已签出，{field_code} 现在可开工范围 {_range_text(free)}"
            f"（约定 {ledger.span_text(requested)} 中 {ledger.measure(amount)} 亩未完成）"
        )

    def _signed_span(self, entry, values):
        """本次实际作业范围：可直接给起止亩，也可给多段“起亩/止亩”。"""
        values = values or {}
        segments = values.get("实际地段") or []
        if isinstance(segments, str):
            segments = [segments]
        spans = []
        for item in segments:
            if isinstance(item, str):
                parts = item.replace("亩", "").replace("，", ",").split(",")
                chunks = [part for part in parts if part.strip()]
                if len(chunks) == 1 and "-" in chunks[0]:
                    left, right = chunks[0].split("-", 1)
                    span = ledger.normalize_span(left, right)
                elif len(chunks) == 2:
                    span = ledger.normalize_span(chunks[0], chunks[1])
                else:
                    span = None
            elif isinstance(item, dict):
                span = ledger.normalize_span(item.get("起亩"), item.get("止亩"))
            else:
                span = None
            if span:
                spans.append(span)
        if not spans:
            single = ledger.normalize_span(
                values.get("实际起亩", values.get("起亩")),
                values.get("实际止亩", values.get("止亩")),
            )
            if single:
                spans = [single]
        if not spans:
            # 已凭联登记过实际范围时沿用该范围，核销时不擅自扩大到整段约定范围。
            single = ledger.normalize_span(entry.get("实际起亩"), entry.get("实际止亩"))
            spans = [single] if single else []
        if not spans:
            # 未登记实际范围时，默认取约定范围内当前真正空着的地段。
            requested = ledger.normalize_span(entry.get("约定起亩"), entry.get("约定止亩"))
            if requested:
                exclude = [
                    int(value) for value in entry.get("作业记录ids") or []
                    if str(value).isdigit()
                ]
                spans = ledger.free_spans(
                    store.rows("tillage"), entry["田块编号"], requested, exclude
                )
        if not spans:
            single = ledger.normalize_span(entry.get("约定起亩"), entry.get("约定止亩"))
            spans = [single] if single else []
        if not spans:
            return None, "缺少实际作业亩数范围（实际起亩、实际止亩）"
        return ledger.union(spans), ""

    def _ensure_record(self, entry, span, status: str, index: int = 0):
        """一条接续联可对应多个不连续地段，每个地段单独落一条耕耘记录。"""
        from app.services import service_for
        tillage = service_for("tillage")
        assert tillage is not None
        ids = [str(value) for value in entry.get("作业记录ids") or []]
        existing = None
        if index < len(ids) and ids[index].isdigit():
            existing = store.find("tillage", int(ids[index]))
        if existing is None:
            existing = next(
                (
                    row for row in store.rows("tillage")
                    if str(row.get("接续联编号") or "") == str(entry.get("接续联编号") or "")
                    and ledger.span_of(row) == span
                ),
                None,
            )
        payload = {
            "作业日期": entry.get("作业日期") or "",
            "耕地深度": entry.get("耕地深度") or "接续作业",
            "旋耕次数": entry.get("旋耕次数") or "接续作业",
            "田块编号": entry["田块编号"],
            "实际驾驶员": entry["备机驾驶员"],
            "农机编号": entry["备机编号"],
            "记录类型": "接续作业",
            "原作业编号": entry.get("原作业编号"),
            "接续联编号": entry.get("接续联编号"),
            "起亩": span[0],
            "止亩": span[1],
        }
        record = tillage.contract_record(payload, status, existing=existing)
        while len(ids) <= index:
            ids.append("")
        ids[index] = str(record["id"])
        entry["作业记录ids"] = ids
        entry["作业记录id"] = ids[0]
        return record

    def _record_for(self, entry, values) -> dict[str, Any] | None:
        """迟到补报落到哪条记录：始终取已查实的原始作业（补报只挂在原作业下）。"""
        original = str(entry.get("原作业编号") or "")
        if not original:
            return None
        found = next(
            (
                row for row in store.rows("tillage")
                if str(row.get("记录类型") or ledger.DEFAULT_TYPE) == ledger.DEFAULT_TYPE
                and (
                    str(row.get("登记编号") or "") == original
                    or str(row.get("id")) == original
                )
            ),
            None,
        )
        return found

    def _late_completion(self, entry, values, span):
        """原机迟报：单独落一条补报记录，绝不改写已查实的原机作业。

        补报与备机接续联共用同一份地段台账，谁先确认谁占用亩数，重复提交不再加量。
        """
        from app.services import service_for
        tillage = service_for("tillage")
        assert tillage is not None
        original = self._record_for(entry, values)
        if original is None:
            return None, f"找不到接续联 {entry['接续联编号']} 对应的原作业记录"
        updated, message = tillage.report_late_completion(
            original,
            {
                "田块编号": entry["田块编号"],
                "实际驾驶员": values.get("实际驾驶员") or entry.get("原驾驶员"),
                "农机编号": values.get("农机编号") or original.get("农机编号"),
                "起亩": span[0],
                "止亩": span[1],
            },
        )
        return updated, message

    def _start(self, entry, values):
        if entry["status"] not in ("已签出", "执行中"):
            return None, f"接续联当前为「{entry['status']}」，需先签出才能凭联开工"
        spans, error = self._signed_span(entry, values)
        if error:
            return None, error
        codes = []
        for index, span in enumerate(spans):
            record = self._ensure_record(entry, span, "待确认", index)
            codes.append(record["登记编号"])
        entry["status"] = "执行中"
        entry["实际起亩"] = ledger.measure(spans[0][0])
        entry["实际止亩"] = ledger.measure(spans[-1][1])
        entry["实际范围"] = _range_text(spans)
        entry["pending"] = True
        return entry, (
            f"备机已凭 {entry['接续联编号']} 确认可开工范围 {_range_text(spans)}，"
            f"对应耕耘记录 {'、'.join(codes)}（待核销）"
        )

    def _settle(self, entry, values):
        if entry["status"] == "已核销":
            ids = [str(value) for value in entry.get("作业记录ids") or [] if str(value).isdigit()]
            codes = [
                record.get("登记编号") or record.get("id")
                for record in (store.find("tillage", int(value)) for value in ids)
                if record
            ]
            return entry, (
                f"接续联已核销（{'、'.join(codes) or entry['接续联编号']}），"
                "重复提交不改动完成量"
            )
        if entry["status"] not in ("已签出", "执行中"):
            return None, f"接续联当前为「{entry['status']}」，不能核销"
        spans, error = self._signed_span(entry, values)
        if error:
            return None, error
        # 草稿记录不是完成事实，先清掉；核销时按实际地段重新落账。
        from app.services import service_for
        tillage = service_for("tillage")
        assert tillage is not None
        tillage.drop_draft_records(entry["接续联编号"])
        entry["作业记录ids"] = []
        taken = ledger.credited_spans(store.rows("tillage"), entry["田块编号"])
        settled: list[tuple[float, float]] = []
        for span in spans:
            settled.extend(ledger.subtract([span], taken))
        settled = ledger.union(settled)
        if not settled:
            return None, (
                f"{entry['田块编号']} 的 {_range_text(spans)} 已由其他记录完成，"
                "不能再核销同一地段"
            )
        # 核销后同联已确认的记录可能不止一条，按本次地段逐条落账。
        codes = []
        for index, span in enumerate(settled):
            record = self._ensure_record(entry, span, "已确认", index)
            codes.append(record["登记编号"])
        entry["status"] = "已核销"
        entry["pending"] = False
        entry["实际起亩"] = ledger.measure(settled[0][0])
        entry["实际止亩"] = ledger.measure(settled[-1][1])
        entry["实际范围"] = _range_text(settled)
        summary = ledger.summarize_field(store.rows("tillage"), entry["田块编号"])
        return entry, (
            f"接续作业已核销：{entry['备机驾驶员']} 在 {entry['田块编号']} "
            f"{_range_text(settled)} 完工，记入 {'、'.join(codes)}；"
            f"该田块累计完成 {summary['total']} 亩"
        )

    def _late(self, entry, values):
        """迟到补报：原司机联网补交越过旧边界做完的地段。

        即使接续联已经核销也接受补报：重复提交会复用原补报记录，
        已由备机核销的地段只标注冲突、不再重复计量。
        """
        if entry["status"] not in ("已签出", "执行中", "已核销"):
            return None, f"接续联当前为「{entry['status']}」，不能登记迟报"
        span, error = self._signed_span(entry, values)
        if error:
            return None, error
        records, messages = [], []
        for single in span:
            record, message = self._late_completion(entry, values, single)
            if record is None:
                return None, message
            records.append(record)
            messages.append(message)
        if entry["status"] == "已核销":
            return entry, "；".join(messages)
        free, _ = _available(
            entry["田块编号"],
            ledger.normalize_span(entry["约定起亩"], entry["约定止亩"]) or (0, 0),
            exclude_ids=entry.get("作业记录ids") or [],
        )
        entry["pending"] = True
        entry["迟报记录id"] = records[-1]["id"]
        return entry, f"{'；'.join(messages)}；备机现在可开工范围 {_range_text(free)}"

    def _revoke(self, entry, values):
        if entry["status"] == "已核销":
            return None, "接续联已核销，不能撤销"
        entry["status"] = "已撤销"
        entry["pending"] = False
        entry["abnormal"] = True
        return entry, f"接续联 {entry['接续联编号']} 已撤销"

    # ---- 待办 ----
    def pending_work(self, field_code: str | None = None) -> dict[str, Any]:
        """列出尚未核销的接续联，并按当前完成记录实时计算可开工范围。"""
        items = []
        for entry in store.rows(self.MODULE):
            if entry.get("status") not in OPEN_STATUSES:
                continue
            if field_code and str(entry.get("田块编号") or "").casefold() != field_code.casefold():
                continue
            requested = ledger.normalize_span(entry.get("约定起亩"), entry.get("约定止亩")) or (0, 0)
            exclude = [int(value) for value in entry.get("作业记录ids") or [] if str(value).isdigit()]
            free, amount = _available(entry["田块编号"], requested, exclude)
            items.append({
                "id": entry["id"],
                "接续联编号": entry["接续联编号"],
                "田块编号": entry["田块编号"],
                "原作业编号": entry.get("原作业编号"),
                "原驾驶员": entry.get("原驾驶员"),
                "备机驾驶员": entry.get("备机驾驶员"),
                "备机编号": entry.get("备机编号"),
                "状态": entry.get("status"),
                "约定范围": ledger.span_text(requested),
                "可开工范围": _range_text(free),
                "可开工亩数": ledger.measure(amount),
                "可开工起亩": ledger.measure(free[0][0]) if free else "",
                "可开工止亩": ledger.measure(free[-1][1]) if free else "",
                "作业记录id": entry.get("作业记录id"),
            })
        return {
            "ok": True,
            "count": len(items),
            "items": items,
            "message": "存在待核销的接续作业联，可按可开工范围安排备机。" if items else "没有待办的接续作业联",
        }
