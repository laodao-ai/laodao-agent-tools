"""问题查询、关联与处理。正式引用用 UUID，显示前缀按当前台账动态计算。"""
from copy import deepcopy
from difflib import SequenceMatcher
import re
import unicodedata
import uuid

from . import format
from .storage import Storage


def short_ids(records):
    # 按排序后的相邻两项计算共同前缀。已关闭和继承的问题也参加消歧。
    names = sorted((format.PREFIX[r.data["kind"]], uid.replace("-", "")) for uid, r in records.items())
    result = {}
    for index, (prefix, name) in enumerate(names):
        end = 8
        for other, neighbor in names[max(0, index - 1):index + 2]:
            if other == prefix and neighbor != name:
                while neighbor[:end] == name[:end]:
                    end += 1
        result[str(uuid.UUID(name))] = f"{prefix}-{name[:end]}"
    return result


def resolve(records, ref):
    if ref in records:
        return records[ref]
    short = re.fullmatch(r"([BT])-?([a-f0-9]{8,32})", ref, re.I)
    if short:
        matches = [r for uid, r in records.items() if format.PREFIX[r.data["kind"]] == short[1].upper()
                   and uid.replace("-", "").startswith(short[2].lower())]
        if len(matches) > 1:
            names = short_ids(records)
            choices = "、".join(names[r.data["id"]] for r in matches)
            raise ValueError(f"{ref} 匹配多条问题，请使用 {choices} 或完整 UUID")
        if matches:
            return matches[0]
    filename = ref if ref.endswith(".md") else ref + ".md"
    for record in records.values():
        if filename in format.accepted_filenames(record.data):
            return record
    raise ValueError(f"没有找到问题 {ref}，请用完整 UUID 或 B-、T- 后接至少八位十六进制前缀")


def verify_links(entries):
    """本仓能确认的引用必须一致。外部引用不联网，保留为未核验。"""
    duplicates, legacy, external = {}, {}, []
    for uid, data in entries.items():
        if "legacy_id" in data:
            key = data["origin"], data["legacy_id"]
            if key in legacy:
                raise ValueError(f"同一来源的旧编号重复 {key}")
            legacy[key] = uid
        for link in data.get("relations", []):
            target, origin = link["issue"], link["project"]
            if target in entries:
                if entries[target]["origin"] != origin:
                    raise ValueError(f"{uid} 引用的 {target} 与登记的来源不一致")
            elif origin == data["origin"]:
                raise ValueError(f"{uid} 引用的同项目问题 {target} 不存在")
            else:
                external.append(dict(source=uid, **link))
            if link["type"] == "duplicate-of":
                if uid in duplicates:
                    raise ValueError(f"{uid} 只能指定一个重复来源")
                duplicates[uid] = target
    for start in duplicates:
        seen = set()
        current = start
        while current in duplicates:
            if current in seen:
                raise ValueError(f"duplicate-of 存在循环引用 {current}")
            seen.add(current)
            current = duplicates[current]
    return external


def normalized(title):
    return " ".join(unicodedata.normalize("NFKC", title).casefold().split())


def note(data, action, text):
    data.setdefault("history", []).append(dict(at=format.utc_now(), action=action, note=text))


def remember_closure(data):
    # 文件可由人维护。重开前也要保存文件头中最新的证据，即使从未生成过历史记录。
    detail = " / ".join(data[k] for k in ("resolution", "evidence", "reason") if k in data)
    entry = dict(at=data["closed_at"], action="close", note=detail)
    history = data.setdefault("history", [])
    if not history or history[-1] != entry:
        history.append(entry)


class Ledger:
    def __init__(self, root="."):
        self.storage = Storage(root)

    def init(self, project=None, fork=False, from_project=None):
        return dict(project=self.storage.bind(project, fork, from_project), root=str(self.storage.root))

    def _render(self, record, names, *, detail=True):
        result = dict(record.data, short_id=names[record.data["id"]], revision=record.revision,
                      path=record.path.relative_to(self.storage.root).as_posix())
        if detail:
            result["body"] = record.body
        else:
            result.pop("history", None)
        return result

    def check(self):
        self.storage.guard_local()
        project = self.storage.project()
        records = self.storage.scan()
        external = verify_links({uid: r.data for uid, r in records.items()})
        closed = sum(r.data["status"] == "closed" for r in records.values())
        return dict(project=project, open=len(records) - closed, closed=closed, external=external)

    def show(self, ref):
        records = self.storage.scan()
        return self._render(resolve(records, ref), short_ids(records))

    def list(self, *, include_closed=False, search=None, similar=None, rule=None, task=None, **filters):
        records = self.storage.scan()
        names = short_ids(records)
        items = []
        for record in records.values():
            data = record.data
            if not include_closed and "status" not in filters and data["status"] == "closed":
                continue
            if any(data.get(k) != v for k, v in filters.items()):
                continue
            if rule and rule not in data.get("rules", []):
                continue
            if task and task not in data.get("tasks", []):
                continue
            if search and search.casefold() not in (data["title"] + "\n" + record.body).casefold():
                continue
            item = self._render(record, names, detail=False)
            if similar:
                ratio = SequenceMatcher(None, normalized(similar), normalized(data["title"])).ratio()
                if ratio < 0.6:
                    continue
                item["similarity"] = round(ratio, 3)
            items.append(item)
        items.sort(key=lambda row: (-row.get("similarity", 0), row["created_at"], row["id"]))
        return dict(project=self.storage.project(), items=items)

    def _save(self, records, data, body, previous=None):
        format.validate(data)
        entries = {uid: r.data for uid, r in records.items()}
        entries[data["id"]] = data
        verify_links(entries)
        record = self.storage.save(data, body, previous)
        records[data["id"]] = record
        return self._render(record, short_ids(records))

    def add(self, kind, title, *, body="", allow_duplicate=False, **fields):
        allowed = set(format.OPTIONAL_TEXT + format.DATES + ("rules", "created_at"))
        if fields.keys() - allowed:
            raise ValueError("不能指定身份、状态或关联，新增问题从 pending 开始")
        if "created_at" in fields and "legacy_id" not in fields:
            raise ValueError("只有迁移旧编号时可以保留原登记时间")
        with self.storage.writing() as project:
            records = self.storage.scan()
            fields.setdefault("created_at", format.utc_now())
            data = dict(fields, kind=kind, title=title, status="pending", origin=project, id=str(uuid.uuid4()))
            format.validate(data)
            if data["id"] in records:
                raise ValueError("UUID 冲突，请重新登记")
            if not allow_duplicate:
                for old in records.values():
                    if (old.data["origin"] == project and old.data.get("component") == data.get("component")
                            and normalized(old.data["title"]) == normalized(title)):
                        raise ValueError(f"已存在同来源、同组件和同标题的问题 {old.data['id']}，请先核实")
            return self._save(records, data, body)

    def _change(self, ref, edit, *, if_match=None, reopen=False, body=None):
        with self.storage.writing() as project:
            records = self.storage.scan()
            record = resolve(records, ref)
            if record.data["origin"] != project:
                raise ValueError("其他来源的问题只读，请在本项目登记影响并关联原问题")
            if if_match is not None and record.revision != if_match:
                raise ValueError("问题已变化，请重新读取并核对 revision")
            if (record.data["status"] == "closed") != reopen:
                raise ValueError("已关闭的问题只能重开，未关闭的问题不能重开")
            data = deepcopy(record.data)
            edit(data, records)
            return self._save(records, data, record.body if body is None else body, record)

    def update(self, ref, *, body=None, comment=None, if_match=None, **fields):
        allowed = {"title", "kind", "status", "rules", *format.DATES, *format.OPTIONAL_TEXT} - {"legacy_id"}
        if not fields and body is None and comment is None:
            raise ValueError("没有指定修改内容")
        if fields.keys() - allowed or fields.get("status", "pending") not in ("pending", "confirmed"):
            raise ValueError("不允许修改身份、登记时间或关闭字段，请按操作选择 link、close 或 reopen")

        def edit(data, records):
            for field in ("kind", "status"):
                if field in fields and fields[field] != data[field]:
                    note(data, "update", f"{field} {data[field]} → {fields[field]}")
            data.update(fields)
            if comment is not None:
                note(data, "note", comment)

        return self._change(ref, edit, if_match=if_match, body=body)

    def link(self, ref, *, target=None, relation=None, project=None, task=None, commit=None, if_match=None):
        if sum(value is not None for value in (target, task, commit)) != 1:
            raise ValueError("请指定一个关联问题、任务或提交")
        if target is None and (relation is not None or project is not None):
            raise ValueError("只有关联问题时才能指定关系和来源")

        def edit(data, records):
            if target is None:
                field, value = ("tasks", task) if task is not None else ("commits", commit)
            else:
                field = "relations"
                if format.valid_uuid(target) and target not in records and project is not None:
                    uid, origin = target, project
                else:
                    other = resolve(records, target).data
                    uid, origin = other["id"], other["origin"]
                    if project is not None and origin != project:
                        raise ValueError("目标的实际来源与指定项目不同")
                value = dict(type=relation or "related", issue=uid, project=origin)
            values = data.setdefault(field, [])
            if value not in values:
                values.append(value)

        return self._change(ref, edit, if_match=if_match)

    def close(self, ref, *, resolution, reason=None, evidence=None, if_match=None):
        def edit(data, records):
            if resolution in ("fixed", "done") and data["status"] != "confirmed":
                raise ValueError("请先核实并确认问题，再登记修复或完成证据")
            data.update(status="closed", resolution=resolution, closed_at=format.utc_now())
            if reason is not None:
                data["reason"] = reason
            if evidence is not None:
                data["evidence"] = evidence
            format.validate(data)
            remember_closure(data)

        return self._change(ref, edit, if_match=if_match)

    def reopen(self, ref, *, reason, if_match=None):
        def edit(data, records):
            remember_closure(data)
            for field in format.CLOSURE:
                data.pop(field, None)
            data["status"] = "pending"
            note(data, "reopen", reason)

        return self._change(ref, edit, if_match=if_match, reopen=True)
