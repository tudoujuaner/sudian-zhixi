"""生成“演示数据库”，仅用于界面自检与演示。

重要：这里的数据 100% 是合成的，绝不能当作研究样本或实验结论。
脚本默认写入 data/demo.db，不会触碰正式库 data/sudian.db。
"""

from __future__ import annotations

import argparse
import os
import random
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

DEMO_ALIASES = [
    "演示-朝南宿舍", "演示-靠楼梯宿舍", "演示-顶楼宿舍", "演示-四人间A",
    "演示-四人间B", "演示-夜猫子宿舍", "演示-安静宿舍", "演示-设备很多宿舍",
    "演示-热水房隔壁", "演示-杂物较多宿舍", "演示-学习型宿舍", "演示-游戏宿舍",
]


def build_answers(rng: random.Random, style: dict) -> dict:
    from tests.factories import M21_ROWS, M33_ROWS, member_answers

    bands = ["0", "1", "2", "34", "56", "7"]
    m = member_answers(
        M08={"choice": style.get("night", str(rng.randint(1, 5)))},
        M09={"choice": style.get("night", str(rng.randint(1, 5)))},
        M11={"choice": style.get("overnight", str(rng.randint(1, 5)))},
        M12={"choice": str(rng.randint(1, 5))},
        M13={"choice": str(rng.randint(1, 5))},
        M17={"choice": str(rng.randint(1, 5))},
        M06={"choice": style.get("heat", str(rng.randint(1, 5)))},
        M19={"choice": style.get("willing", str(rng.randint(1, 5)))},
        M23={"choice": style.get("duty", str(rng.randint(1, 5)))},
        M27={"choice": style.get("social", str(rng.randint(1, 5)))},
        M28={"choice": style.get("solo", str(rng.randint(1, 5)))},
        M29={"choice": rng.choice(["rare", "2h", "1h", "30m", "often"])},
        M31={"choice": str(rng.randint(1, 5))},
        M32={"choice": rng.choice(["lt15", "15to30", "31to60", "1to2h", "gt2h"])},
        M33={"rows": {r: {"code": style.get(
            "coop", str(rng.randint(1, 5)))} for r in M33_ROWS}},
        M21={"rows": {r: {"code": rng.choice(bands)} for r in M21_ROWS}},
        M39={"choice": style.get("sleep", rng.choice(
            ["21to22", "22to23", "23to24", "00to01", "after01"]))},
    )
    return m


def build_public(rng: random.Random, style: dict) -> dict:
    from tests.factories import public_answers

    devices = style.get("devices", ["ac", "router", "lamp"])
    p = public_answers(
        P01={"value": style.get("beds", 4)},
        P02={"value": style.get("residents", 4)},
        P11={"choices": devices, "quantities": {d: 1 for d in devices}},
        P12={"rows": {d: {"code": rng.choice(["in_use", "standby"])} for d in devices}},
        P21={"rows": {d: {"code": rng.choice(["daily", "several_week", "rare"])}
                      for d in devices}},
        P13={"choice": style.get("agreement", rng.choice(
            ["yes_enforced", "yes_unstable", "no"]))},
        P14={"choices": style.get("functions", ["rest", "study", "storage"])},
        P15={"choice": style.get("mess", rng.choice(["tidy", "some", "many"]))},
        P16={"choice": style.get("garbage", rng.choice(["daily", "batch", "varies"]))},
        P17={"choice": style.get("quiet", rng.choice(["quiet", "some", "loud"]))},
        P18={"choice": style.get("layout", rng.choice(["zoning", "multi_zone", "mixed"]))},
        P19={"choice": style.get("ac_hours", rng.choice(["lt2", "2to4", "4to6", "6to8"]))},
        P20={"choice": rng.choice(["good", "mid", "weak"])},
        P22={"choice": rng.choice(["0", "1", "2", "3"])},
    )
    if style.get("electricity", True):
        p["P08"] = {"value": round(rng.uniform(45, 210), 1)}
        p["P09"] = {"choice": "meter"}
        p["P10"] = {"value": 30}
    else:
        p["P08"] = {"na": "NA_DONT_KNOW"}
        p.pop("P09", None)
        p.pop("P10", None)
    return p


STYLES = [
    {"night": "5", "overnight": "4", "sleep": "after01", "social": "4", "solo": "2",
     "heat": "4", "devices": ["ac", "router", "computer", "water", "fridge"],
     "functions": ["rest", "study", "fun"], "layout": "multi_zone", "quiet": "loud"},
    {"night": "1", "overnight": "1", "sleep": "22to23", "social": "2", "solo": "4",
     "heat": "1", "willing": "5", "duty": "4", "quiet": "quiet",
     "functions": ["rest", "study"], "layout": "zoning", "ac_hours": "lt2"},
    {"night": "4", "sleep": "00to01", "devices": ["ac", "router", "computer", "printer"],
     "functions": ["fun", "rest"], "layout": "mixed", "mess": "many", "garbage": "batch"},
    {"heat": "5", "devices": ["water", "fridge", "ac", "router"],
     "functions": ["dining", "rest"], "ac_hours": "4to6"},
    {"mess": "messy", "garbage": "pile", "quiet": "loud", "layout": "mixed",
     "devices": ["ac", "router", "computer"]},
    {"social": "5", "coop": "5", "duty": "5", "functions": ["rest", "fun", "study"],
     "agreement": "yes_enforced", "layout": "multi_zone"},
    {"electricity": False, "devices": ["ac", "router"], "quiet": "quiet"},
    {"solo": "5", "social": "1", "functions": ["rest"], "layout": "single_use",
     "quiet": "quiet", "sleep": "23to24"},
]


def seed(db_path: Path, n_dorms: int = 8, seed_value: int = 20260101) -> dict:
    os.environ["SUDIAN_DB"] = str(db_path)
    os.environ.setdefault("SUDIAN_ADMIN_KEY", "demo-admin-key")
    from app import config, db, store
    from app import pipeline

    config.DB_PATH = db_path
    if db_path.exists():
        db_path.unlink()
    conn = db.connect(db_path)
    db.apply_migrations(conn)
    rng = random.Random(seed_value)
    created = []

    for i, alias in enumerate(DEMO_ALIASES[:n_dorms]):
        style = STYLES[i % len(STYLES)]
        multi = i % 3 != 1
        dorm = store.create_dorm(conn, "multi" if multi else "single", alias)
        dorm_id = dorm["dorm_id"]
        creator = dorm["member"]
        store.audit(conn, "system", "seed", "demo.seed", dorm_id,
                    {"note": "合成演示数据，非研究样本"})
        # 创建者填写公共信息
        store.save_public_answers(conn, dorm_id, creator["member_id"],
                                  build_public(rng, style), is_creator=True)
        store.save_answers(conn, creator["member_id"], build_answers(rng, style))
        store.submit_member(conn, conn.execute(
            "SELECT * FROM member WHERE member_id = ?", (creator["member_id"],)).fetchone())

        members = [creator]
        n_extra = 1 + (i % 2)
        if multi:
            code = dorm["join_code"]
            for k in range(n_extra):
                joined = store.join_dorm(conn, code)
                m = joined["member"]
                sub_style = dict(style)
                sub_style["night"] = str(rng.randint(1, 5))
                store.save_answers(conn, m["member_id"], build_answers(rng, sub_style))
                store.submit_member(conn, conn.execute(
                    "SELECT * FROM member WHERE member_id = ?", (m["member_id"],)).fetchone())
                members.append(m)
                if k == 0 and i % 4 == 0:
                    # 一处公共信息分歧，用于演示待核对状态
                    store.confirm_public_field(conn, dorm_id, m["member_id"], "P15",
                                               "disputed", {"choice": "tidy"})
        pipeline.recompute_dorm(conn, dorm_id)
        created.append({"dorm_id": dorm_id, "alias": alias, "members": len(members),
                        "mode": "multi" if multi else "single",
                        "creator_token": creator["token"]})

    conn.close()
    return {"db": str(db_path), "dorms": created,
            "note": "合成演示数据，仅用于界面自检，不得作为研究样本"}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default=str(ROOT / "data" / "demo.db"))
    ap.add_argument("--dorms", type=int, default=8)
    ap.add_argument("--print-tokens", action="store_true",
                    help="打印每个演示宿舍创建者令牌（仅本地演示库）")
    args = ap.parse_args()
    info = seed(Path(args.db), args.dorms)
    print(f"演示数据库：{info['db']}")
    for d in info["dorms"]:
        extra = f"  token={d['creator_token']}" if args.print_tokens else ""
        print(f"  {d['alias']:<16} {d['mode']:<6} {d['members']} 人  {d['dorm_id']}{extra}")
    print(info["note"])
    return 0


if __name__ == "__main__":
    sys.exit(main())
