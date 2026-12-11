from backend.pack_source import read_rows


def load_pack(path):
    """兼容验收脚本：仍直接从数据包构建 actors。"""
    actors = {}
    for stay in read_rows(path, "data/stays.jsonl"):
        if stay["stay_status"] == "active":
            for guest in stay["guest_ids"]:
                actors[guest] = dict(
                    role="guest",
                    name=guest + " · " + stay["room_number"] + " 房",
                    stay=stay["stay_id"],
                    room=stay["room_number"],
                    stay_room=stay["room_number"],
                )
    for person in read_rows(path, "data/staff_accounts.jsonl"):
        if person["active"]:
            actor = dict(role=person["role"], name=person["display_name"])
            if person.get("department_code"):
                actor["dept"] = person["department_code"]
            actors[person["staff_id"]] = actor
    return actors, {r["card_id"]: r for r in read_rows(path, "knowledge/cards.jsonl")}


def load_cards(path):
    return {r["card_id"]: r for r in read_rows(path, "knowledge/cards.jsonl")}