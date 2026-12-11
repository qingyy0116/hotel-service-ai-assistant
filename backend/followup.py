"""澄清续办：保存上一轮缺口，把本轮补充合并进原诉求。"""
import json
import re
from dataclasses import dataclass
from datetime import datetime

from backend.request_parser import Action

QUANTITY = re.compile(r"(\d+|[一二两三四五六七八九十])\s*(瓶|双|条|份|个|杯|床|碗)")
VERB_TAIL = re.compile(r"(?:送|拿|要|取|补|换|打扫|清洁|修|维修|处理|安排)$")
CLEAN_VERB = re.compile(r"打扫|清洁|收|拿|丢|扔|清理|换|拖|擦|整理|处理|倒")
UNITS = {"拖鞋": "双", "被子": "床", "浴巾": "条", "毛巾": "条"}


@dataclass(frozen=True)
class Pending:
    text: str
    room: str
    drafts: tuple[dict, ...]
    missing: str


def load(db, guest, stay):
    row = db.execute(
        "SELECT text,room,drafts,missing FROM clarifications WHERE guest=? AND stay=?",
        (guest, stay)).fetchone()
    if not row:
        return None
    return Pending(row[0], row[1], tuple(json.loads(row[2] or "[]")), row[3])


def save(db, guest, stay, *, text, room, drafts, missing):
    db.execute("""INSERT INTO clarifications(guest,stay,text,room,drafts,missing,at)
        VALUES(?,?,?,?,?,?,?)
        ON CONFLICT(guest,stay) DO UPDATE SET text=excluded.text,room=excluded.room,
        drafts=excluded.drafts,missing=excluded.missing,at=excluded.at""",
               (guest, stay, text, room, json.dumps(list(drafts), ensure_ascii=False), missing,
                datetime.now().astimezone().isoformat(timespec="seconds")))


def clear(db, guest, stay):
    db.execute("DELETE FROM clarifications WHERE guest=? AND stay=?", (guest, stay))


def drafts_from(actions):
    """把被拦下的建单动作转成草稿。"""
    return tuple(dict(text=a.text, category=a.category, params=a.params, priority=a.priority)
                 for a in actions if a.kind == "create_ticket")


def quantity_of(text):
    """返回 (数量, 单位, 原短语)；未写明数量时返回 None。"""
    match = QUANTITY.search(text)
    if not match:
        return None
    number, unit = match.groups()
    value = int(number) if number.isdigit() else "零一二三四五六七八九十".index(number.replace("两", "二"))
    return value, unit, match.group(0)


def missing_detail(action):
    """维修缺故障、用品缺数量、保洁缺动作时返回追问。"""
    if action.kind != "create_ticket":
        return ""
    if action.category == "repair":
        if action.params.get("fault") == "没电" and not action.params.get("equipment"):
            return "请问是房间里的哪个设备没电？"
        if action.params.get("fault"):
            return ""
        equipment = action.params.get("equipment")
        if equipment:
            return f"请问{equipment}具体是什么问题？请补充故障现象，例如不制冷、漏水或无法开机。"
        return "请补充报修设备和故障现象，例如空调不制冷或水龙头漏水。"
    if action.category == "room_cleaning" and not CLEAN_VERB.search(action.text):
        return "请问需要怎么处理？例如收走垃圾、打扫房间或更换床品。"
    if action.category in ("amenity_supply", "special_pillow") and action.params.get("quantity") is None:
        item = action.params.get("item") or "用品"
        unit = UNITS.get(item, "个")
        return f"请问需要几{unit}{item}？"
    return ""


def detail_prompt(drafts):
    """对仍未补齐的草稿生成追问，避免第二轮只回“送”时丢失提示。"""
    prompts = []
    for draft in drafts:
        action = Action("create_ticket", draft.get("text", ""), draft.get("category", ""),
                        draft.get("params", {}), draft.get("priority", "normal"))
        prompt = missing_detail(action)
        if prompt:
            prompts.append(prompt)
    return prompts


def distinct(left, right):
    """设备或物品不同，视为两个诉求，不能合并成一张单。"""
    for key in ("equipment", "item"):
        if left.get(key) and right.get(key) and left[key] != right[key]:
            return True
    return False


def merge_drafts(old, new):
    """同样的设备或物品合并参数，其余保留，避免缺房号期间丢诉求。"""
    merged = [dict(draft) for draft in old]
    for draft in new:
        for i, existing in enumerate(merged):
            if (existing.get("category") == draft.get("category")
                    and not distinct(existing.get("params", {}), draft.get("params", {}))):
                merged[i] = {**existing, "text": draft["text"],
                             "params": {**existing.get("params", {}), **draft.get("params", {})}}
                break
        else:
            merged.append(dict(draft))
    return tuple(merged)


def is_complete(draft):
    action = Action("create_ticket", draft.get("text", ""), draft.get("category", ""),
                    draft.get("params", {}), draft.get("priority", "normal"))
    return not missing_detail(action)


def prepend_fragment(prefix, action):
    """上一轮只说了“送”这类动词时，直接拼到本轮文本前，不加符号。"""
    prefix = re.split(r"[；;，,。\s]+", prefix.strip())[-1]
    if (action.kind == "create_ticket" and prefix and prefix not in action.text
            and VERB_TAIL.search(prefix)):
        return Action(action.kind, prefix + action.text, action.category,
                      action.params, action.priority)
    return action


def complete_details(drafts, text):
    """住客只补数量或保洁动作时，把它并入上一轮草稿。"""
    quantity = quantity_of(text)
    verb = CLEAN_VERB.search(text)
    if quantity is None and verb is None:
        return ()
    actions = []
    for draft in drafts:
        category = draft.get("category")
        label = draft.get("text", "").strip()
        if quantity is not None and category in ("amenity_supply", "special_pillow"):
            value, unit, phrase = quantity
            params = {**draft.get("params", {}), "quantity": value, "unit": unit}
            item = params.get("item")
            combined = phrase + label if item and label == item else label + phrase
            actions.append(Action("create_ticket", combined, category, params,
                                  draft.get("priority", "normal")))
        elif verb is not None and category == "room_cleaning":
            actions.append(Action("create_ticket", label + text.strip(), category,
                                  draft.get("params", {}), draft.get("priority", "normal")))
    return tuple(actions)


def merge(pending, actions, *, room, text):
    """返回动作序列和是否沿用了上一轮。

    - 本轮识别出服务：同类别草稿只补齐缺失参数，不重复建单。
    - 本轮只补数量：把数量并入上一轮用品草稿。
    - 本轮只补了房号：按上一轮草稿补建，原诉求不漏项。
    """
    if pending is None:
        return actions, False
    creates = [(i, a) for i, a in enumerate(actions) if a.kind == "create_ticket"]
    if creates:
        drafts = list(pending.drafts)
        used = set()
        merged = list(actions)
        for i, action in creates:
            for j, draft in enumerate(drafts):
                if (j in used or draft.get("category") != action.category
                        or distinct(draft.get("params", {}), action.params)):
                    continue
                used.add(j)
                merged_text = action.text
                if (action.category == "repair" and draft.get("text")
                        and draft["text"] not in action.text and action.text not in draft["text"]):
                    merged_text = draft["text"] + action.text
                merged[i] = Action(action.kind, merged_text, action.category,
                                   {**draft.get("params", {}), **action.params}, action.priority)
                break
        matched = bool(used) or (not pending.drafts and pending.missing == "details")
        if not used and not pending.drafts and len(creates) == 1:
            merged = [prepend_fragment(pending.text, a) for a in merged]
        return tuple(merged), matched
    if pending.drafts and pending.missing == "details":
        completed = complete_details(pending.drafts, text)
        if completed:
            return completed, True
    if pending.room == "" and room and pending.drafts and not any(
            a.kind in ("answer_question", "cancel_ticket") for a in actions):
        if all(is_complete(d) for d in pending.drafts):
            return tuple(Action("create_ticket", d["text"], d["category"],
                                d.get("params", {}), d.get("priority", "normal"))
                         for d in pending.drafts), True
        return actions, False
    return actions, False
