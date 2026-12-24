"""在演示库中创建一个“展示用”宿舍，并打印访问令牌（仅用于界面自检）。

合成数据，不是研究样本。输出令牌只属于本地演示库。
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default=str(ROOT / "data" / "demo.db"))
    args = ap.parse_args()
    db_path = Path(args.db)
    os.environ["SUDIAN_DB"] = str(db_path)
    from app import config, db, pipeline, store
    from tests.factories import member_answers, public_answers

    config.DB_PATH = db_path
    conn = db.connect(db_path)
    db.apply_migrations(conn)

    pub = public_answers(
        P13={"choice": "yes_enforced"},
        P14={"choices": ["rest", "study", "fun", "storage"]},
        P17={"choice": "quiet"},
        P18={"choice": "zoning"},
        P19={"choice": "4to6"},
        P11={"choices": ["ac", "router", "computer", "water"],
             "quantities": {"ac": 1, "router": 1}},
        P12={"rows": {"ac": {"code": "in_use"}, "router": {"code": "in_use"},
                      "computer": {"code": "standby"}, "water": {"code": "in_use"}}},
        P21={"rows": {"ac": {"code": "daily"}, "router": {"code": "daily"},
                      "computer": {"code": "weekly"}, "water": {"code": "several_week"}}},
    )

    def act(overrides: dict) -> dict:
        base = member_answers()
        base["M21"] = {"rows": {r: {"code": "2"} for r in base["M21"]["rows"]}}
        for row, code in overrides.items():
            base["M21"]["rows"][row] = {"code": code}
        return base

    dorm = store.create_dorm(conn, "multi", "展示-云杉宿舍")
    creator = dorm["member"]
    store.save_public_answers(conn, dorm["dorm_id"], creator["member_id"], pub, is_creator=True)

    p1 = act({"study": "34", "pc_game": "34", "wash": "34", "cleaning": "34",
              "social": "34", "rest_alone": "34"})
    p1.update({
        "M08": {"choice": "5"}, "M09": {"choice": "5"}, "M11": {"choice": "4"},
        "M39": {"choice": "after01"},
        "M32": {"choice": "gt2h"},
        "M33": {"rows": {"initiate": {"code": "5"}, "coordinate": {"code": "5"},
                         "task": {"code": "5"}, "help": {"code": "4"},
                         "followup": {"code": "5"}, "join_invited": {"code": "3"}}},
        "M23": {"choice": "5"}, "M25": {"choice": "4"},
    })
    store.save_answers(conn, creator["member_id"], p1)
    store.submit_member(conn, conn.execute(
        "SELECT * FROM member WHERE member_id = ?", (creator["member_id"],)).fetchone())

    tokens = [{"anon": creator["anon_code"], "token": creator["token"],
               "member_id": creator["member_id"]}]
    joined = store.join_dorm(conn, dorm["join_code"])
    m2 = joined["member"]
    p2 = act({"heating": "56", "wash": "56", "cleaning": "56", "social": "56"})
    p2.update({"M06": {"choice": "5"}})
    store.save_answers(conn, m2["member_id"], p2)
    store.submit_member(conn, conn.execute(
        "SELECT * FROM member WHERE member_id = ?", (m2["member_id"],)).fetchone())
    tokens.append({"anon": m2["anon_code"], "token": m2["token"],
                   "member_id": m2["member_id"]})
    store.confirm_public_field(conn, dorm["dorm_id"], m2["member_id"], "P15",
                               "disputed", {"choice": "tidy"})

    joined3 = store.join_dorm(conn, dorm["join_code"])
    m3 = joined3["member"]
    p3 = act({})
    p3.update({"M34": {"choice": "scattered"}, "M35": {"choice": "4"},
               "M26": {"choice": "4to7"}, "M37": {"choice": "many_cables"}})
    store.save_answers(conn, m3["member_id"], p3)
    store.submit_member(conn, conn.execute(
        "SELECT * FROM member WHERE member_id = ?", (m3["member_id"],)).fetchone())
    tokens.append({"anon": m3["anon_code"], "token": m3["token"],
                   "member_id": m3["member_id"]})

    pipeline.recompute_dorm(conn, dorm["dorm_id"])

    # 第二间展示宿舍：安静、少共同活动 -> 用于演示“冷宫”地点
    quiet_pub = public_answers(
        P11={"choices": ["ac", "router"], "quantities": {"ac": 1}},
        P12={"rows": {"ac": {"code": "in_use"}, "router": {"code": "in_use"}}},
        P21={"rows": {"ac": {"code": "rare"}, "router": {"code": "daily"}}},
        P13={"choice": "no"},
        P14={"choices": ["rest"]},
        P17={"choice": "quiet"},
        P18={"choice": "single_use"},
    )
    quiet = store.create_dorm(conn, "multi", "展示-空谷宿舍")
    qcreator = quiet["member"]
    store.save_public_answers(conn, quiet["dorm_id"], qcreator["member_id"], quiet_pub,
                              is_creator=True)
    q1 = act({})
    q1.update({"M27": {"choice": "1"}, "M28": {"choice": "5"},
               "M29": {"choice": "2h"}, "M32": {"choice": "1to2h"}})
    store.save_answers(conn, qcreator["member_id"], q1)
    store.submit_member(conn, conn.execute(
        "SELECT * FROM member WHERE member_id = ?", (qcreator["member_id"],)).fetchone())
    q_join = store.join_dorm(conn, quiet["join_code"])
    q2 = act({})
    q2.update({"M27": {"choice": "1"}, "M28": {"choice": "4"}})
    store.save_answers(conn, q_join["member"]["member_id"], q2)
    store.submit_member(conn, conn.execute(
        "SELECT * FROM member WHERE member_id = ?",
        (q_join["member"]["member_id"],)).fetchone())
    pipeline.recompute_dorm(conn, quiet["dorm_id"])

    conn.close()
    print(json.dumps({"dorm_id": dorm["dorm_id"], "alias": dorm["dorm_alias"],
                      "members": tokens,
                      "quiet_dorm": {"dorm_id": quiet["dorm_id"],
                                     "alias": quiet["dorm_alias"],
                                     "members": [
                                         {"anon": qcreator["anon_code"],
                                          "token": qcreator["token"]},
                                         {"anon": q_join["member"]["anon_code"],
                                          "token": q_join["member"]["token"]}]}},
                     ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
