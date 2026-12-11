"""用户表：从数据包同步，字段与 stays / staff_accounts 对齐。"""
from backend.pack_source import read_rows


def import_users(db, path):
    """每次启动按数据包快照全量刷新 users（在住 + 在职账号）。"""
    with db:
        db.execute("BEGIN IMMEDIATE")
        db.execute("DELETE FROM users")
        for stay in read_rows(path, "data/stays.jsonl"):
            if stay["stay_status"] != "active":
                continue
            for guest_id in stay["guest_ids"]:
                display = f"{guest_id} · {stay['room_number']} 房"
                db.execute(
                    """INSERT INTO users(
                        id, role, display_name, department_code, stay_id, room_number,
                        stay_status, active, check_in_at, check_out_at)
                    VALUES (?,?,?,?,?,?,?,1,?,?)""",
                    (
                        guest_id,
                        "guest",
                        display,
                        None,
                        stay["stay_id"],
                        stay["room_number"],
                        stay["stay_status"],
                        stay.get("check_in_at"),
                        stay.get("check_out_at"),
                    ),
                )
        for person in read_rows(path, "data/staff_accounts.jsonl"):
            if not person["active"]:
                continue
            db.execute(
                """INSERT INTO users(
                    id, role, display_name, department_code, stay_id, room_number,
                    stay_status, active, check_in_at, check_out_at)
                VALUES (?,?,?,?,?,?,?,?,?,?)""",
                (
                    person["staff_id"],
                    person["role"],
                    person["display_name"],
                    person.get("department_code"),
                    None,
                    None,
                    None,
                    1,
                    None,
                    None,
                ),
            )


def actors_from_db(db):
    """转为业务层沿用的 actors 字典（与 load_pack 结构一致）。"""
    actors = {}
    for row in db.execute("SELECT * FROM users WHERE active=1 ORDER BY id"):
        person = {"role": row["role"], "name": row["display_name"]}
        if row["department_code"]:
            person["dept"] = row["department_code"]
        if row["role"] == "guest":
            person["stay"] = row["stay_id"]
            person["room"] = row["room_number"]
            person["stay_room"] = row["room_number"]
        actors[row["id"]] = person
    return actors