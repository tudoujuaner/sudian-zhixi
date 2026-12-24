"""聚类数据准备与实验记录（交接包第 9 章）。

硬性约束：
* 样本单位 = dorm_id，一间宿舍一行；多人填写只汇总到宿舍层，不增加样本量。
* Dataset A（可核实 P08 电量）与 Dataset B（不含电量行为特征）分开分析、分开报告。
* P08 缺失不做任何填补；P22 缴费次数不参与电量计算。
* 趣味字段（人物/地点）不进入聚类矩阵。
* 所有指标必须来自真实运行；样本不足时直接标记 insufficient_sample。
"""

from __future__ import annotations

import hashlib
import json
import math

try:  # numpy 只用于聚类；缺少时问卷、汇总、图鉴仍须可用
    import numpy as np
    NUMPY_AVAILABLE = True
    NUMPY_ERROR: str | None = None
except Exception as _exc:  # pragma: no cover - 取决于运行环境
    np = None  # type: ignore[assignment]
    NUMPY_AVAILABLE = False
    NUMPY_ERROR = f"{type(_exc).__name__}: {_exc}"

from . import auth, config, db, features, pipeline
from .survey import STATUS_ANSWERED

NUMPY_REQUIRED_MESSAGE = (
    "未安装 numpy，聚类分析不可用。其余功能（问卷、汇总、图鉴、导出）不受影响。"
    "安装方式：python -m pip install -r requirements.txt"
)


def numpy_status() -> dict:
    return {
        "available": NUMPY_AVAILABLE,
        "version": (getattr(np, "__version__", None) if NUMPY_AVAILABLE else None),
        "error": NUMPY_ERROR,
        "hint": None if NUMPY_AVAILABLE else NUMPY_REQUIRED_MESSAGE,
    }


class ClusterDependencyError(RuntimeError):
    """缺少 numpy 时抛出，调用方应展示可读提示而不是 500。"""


# ------------------------------------------------------------------ 数据集

class Dataset:
    def __init__(self, name: str, specs, rows: list[dict], exclusions: list[dict]):
        self.name = name
        self.specs = specs
        self.feature_ids = [s.feature_id for s in specs]
        self.rows = rows
        self.exclusions = exclusions

    @property
    def n(self) -> int:
        return len(self.rows)

    @property
    def matrix(self):
        if not NUMPY_AVAILABLE:
            raise ClusterDependencyError(NUMPY_REQUIRED_MESSAGE)
        return np.array([[r["values"][fid] for fid in self.feature_ids] for r in self.rows],
                        dtype=float)

    def version(self) -> str:
        payload = {
            "dataset": self.name,
            "feature_version": features.FEATURE_VERSION,
            "survey_version": config.SURVEY_VERSION,
            "feature_ids": self.feature_ids,
            "rows": sorted(([r["dorm_id"]] + [round(v, 6) for v in
                                              [r["values"][fid] for fid in self.feature_ids]])
                           for r in self.rows),
        }
        blob = json.dumps(payload, ensure_ascii=False, sort_keys=True).encode("utf-8")
        return hashlib.sha256(blob).hexdigest()[:12]

    def feature_meta(self) -> list[dict]:
        return [s.meta() for s in self.specs]


def _dorm_rows(conn) -> list:
    return conn.execute(
        "SELECT * FROM dorm WHERE status = 'active' AND survey_version = ?"
        " ORDER BY dorm_id", (config.SURVEY_VERSION,)).fetchall()


def build_dataset(conn, name: str) -> Dataset:
    if name not in features.DATASETS:
        raise ValueError(f"未知数据集 {name}，只支持 A / B")
    specs = features.DATASETS[name]
    feature_ids = [s.feature_id for s in specs]
    rows: list[dict] = []
    exclusions: list[dict] = []

    for dorm in _dorm_rows(conn):
        members = conn.execute(
            "SELECT * FROM member WHERE dorm_id = ? AND status != 'withdrawn'"
            " ORDER BY anon_code", (dorm["dorm_id"],)).fetchall()
        if not members:
            exclusions.append({"dorm_id": dorm["dorm_id"],
                               "reason": "无有效成员记录"})
            continue
        from .store import load_answers, load_public_answers
        answers = [load_answers(conn, m["member_id"]) for m in members]
        public = load_public_answers(conn, dorm["dorm_id"])
        feats = features.build_dorm_features(answers, public,
                                             [m["status"] for m in members])
        values = {fid: feats[fid]["value"] if fid in feats else None
                  for fid in feature_ids}

        if name == "A":
            # 只有“可核实”的电量子样本进入 Dataset A
            verify = feats.get("dorm.elec_verifiable", {})
            if not verify or verify.get("value") != 1.0:
                exclusions.append({
                    "dorm_id": dorm["dorm_id"],
                    "reason": "P08 电量缺失或不可核实（未做任何插补）",
                    "p08_status": (public.get("P08").status if public.get("P08") else "NULL"),
                })
                continue

        missing = [fid for fid, v in values.items() if v is None]
        if missing:
            exclusions.append({"dorm_id": dorm["dorm_id"],
                               "reason": "特征缺失，整行剔除（不插补）",
                               "missing_features": missing})
            continue
        rows.append({"dorm_id": dorm["dorm_id"], "values": values,
                     "n_members": len(members)})

    return Dataset(name, specs, rows, exclusions)


# ------------------------------------------------------------------ 算法

def standardize(X: np.ndarray) -> np.ndarray:
    mu = X.mean(axis=0)
    sd = X.std(axis=0, ddof=0)
    sd = np.where(sd == 0, 1.0, sd)
    return (X - mu) / sd


def kmeans_pp_init(X: np.ndarray, k: int, rng: np.random.Generator) -> np.ndarray:
    n = X.shape[0]
    idx = [int(rng.integers(n))]
    d2 = np.sum((X - X[idx[0]]) ** 2, axis=1)
    for _ in range(1, k):
        total = d2.sum()
        if total <= 0:
            idx.append(int(rng.integers(n)))
        else:
            probs = d2 / total
            idx.append(int(rng.choice(n, p=probs)))
        d2 = np.minimum(d2, np.sum((X - X[idx[-1]]) ** 2, axis=1))
    return X[idx].copy()


def kmeans(X: np.ndarray, k: int, seed: int, max_iter: int = 300,
           tol: float = 1e-7) -> dict:
    rng = np.random.default_rng(seed)
    best = None
    for _ in range(10):  # 每个种子内部多次初始化，取最优 inertia
        centroids = kmeans_pp_init(X, k, rng)
        labels = np.zeros(X.shape[0], dtype=int)
        inertia = math.inf
        for _ in range(max_iter):
            dist = np.linalg.norm(X[:, None, :] - centroids[None, :, :], axis=2)
            labels = dist.argmin(axis=1)
            new = np.array([X[labels == j].mean(axis=0) if np.any(labels == j)
                            else centroids[j] for j in range(k)])
            shift = np.linalg.norm(new - centroids)
            centroids = new
            new_inertia = float(np.sum((X - centroids[labels]) ** 2))
            if abs(inertia - new_inertia) < tol:
                inertia = new_inertia
                break
            inertia = new_inertia
        if best is None or inertia < best["inertia"]:
            best = {"labels": labels.copy(), "centroids": centroids.copy(),
                    "inertia": inertia, "seed": seed, "k": k}
    return best


def _pairwise(X: np.ndarray) -> np.ndarray:
    diff = X[:, None, :] - X[None, :, :]
    return np.sqrt(np.sum(diff ** 2, axis=2))


def silhouette(X: np.ndarray, labels: np.ndarray) -> float | None:
    n = X.shape[0]
    uniq = np.unique(labels)
    if len(uniq) < 2 or len(uniq) >= n:
        return None
    D = _pairwise(X)
    scores = []
    for i in range(n):
        same = labels == labels[i]
        same[i] = False
        if not np.any(same):
            scores.append(0.0)
            continue
        a = float(D[i, same].mean())
        b = min(float(D[i, labels == c].mean()) for c in uniq if c != labels[i])
        denom = max(a, b)
        scores.append((b - a) / denom if denom > 0 else 0.0)
    return float(np.mean(scores))


def adjusted_rand_index(a, b) -> float:
    a = np.asarray(a)
    b = np.asarray(b)
    n = len(a)
    if n < 2:
        return 0.0

    def comb2(x):
        x = np.asarray(x, dtype=float)
        return x * (x - 1) / 2.0

    _, ai = np.unique(a, return_inverse=True)
    _, bi = np.unique(b, return_inverse=True)
    contingency = np.zeros((ai.max() + 1, bi.max() + 1))
    for x, y in zip(ai, bi):
        contingency[x, y] += 1
    sum_comb = comb2(contingency).sum()
    sum_a = comb2(contingency.sum(axis=1)).sum()
    sum_b = comb2(contingency.sum(axis=0)).sum()
    total = comb2(n)
    expected = sum_a * sum_b / total if total else 0.0
    max_index = 0.5 * (sum_a + sum_b)
    if max_index - expected == 0:
        return 0.0
    return float((sum_comb - expected) / (max_index - expected))


# ------------------------------------------------------------------ 实验

DEFAULT_SEEDS = tuple(range(10))
DEFAULT_BOOTSTRAPS = 30
MIN_K = 2
MAX_K = 6


def _record_run(conn, dataset: Dataset, status: str, metrics: dict, stability: dict | None,
                k: int, seed: int | None, notes: str) -> str:
    run_id = auth.new_id("CR")
    now = db.utcnow()
    conn.execute(
        "INSERT INTO cluster_run (run_id, dataset_name, dataset_version, feature_set_json,"
        " scaler, k, seed, n_samples, n_features, metrics_json, stability_json, status,"
        " notes, created_at, finished_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (run_id, dataset.name, dataset.version(),
         json.dumps(dataset.feature_meta(), ensure_ascii=False), "zscore",
         k, seed, dataset.n, len(dataset.feature_ids),
         json.dumps(metrics, ensure_ascii=False),
         json.dumps(stability, ensure_ascii=False) if stability else None,
         status, notes, now, now))
    for row in dataset.rows:
        conn.execute(
            "INSERT INTO cluster_sample (run_id, dorm_id, included, exclusion_reason,"
            " values_json) VALUES (?, ?, 1, NULL, ?)",
            (run_id, row["dorm_id"],
             json.dumps(row["values"], ensure_ascii=False)))
    for ex in dataset.exclusions:
        conn.execute(
            "INSERT INTO cluster_sample (run_id, dorm_id, included, exclusion_reason,"
            " values_json) VALUES (?, ?, 0, ?, NULL)",
            (run_id, ex["dorm_id"], ex.get("reason", "")))
    return run_id


def _already_run(conn, dataset: Dataset) -> dict | None:
    row = conn.execute(
        "SELECT * FROM cluster_run WHERE dataset_name = ? AND dataset_version = ?"
        " ORDER BY created_at DESC LIMIT 1", (dataset.name, dataset.version())).fetchone()
    if row is None:
        return None
    return run_summary(row)


def run_dataset(conn, name: str, seeds: tuple[int, ...] = DEFAULT_SEEDS,
                n_bootstrap: int = DEFAULT_BOOTSTRAPS, force: bool = False) -> dict:
    dataset = build_dataset(conn, name)

    if not NUMPY_AVAILABLE:
        # 依赖缺失是环境问题，不是研究结论；明确记录，绝不产出簇标签。
        metrics = {
            "n_dorms": dataset.n,
            "n_excluded": len(dataset.exclusions),
            "reason": NUMPY_REQUIRED_MESSAGE,
            "dependency": numpy_status(),
        }
        run_id = _record_run(conn, dataset, "failed", metrics, None, 0, None,
                             NUMPY_REQUIRED_MESSAGE)
        return {"run_id": run_id, "status": "failed", "dataset": name,
                "metrics": metrics, "dependency": numpy_status()}

    if dataset.n < config.MIN_DORMS_FOR_CLUSTER:
        metrics = {
            "n_dorms": dataset.n,
            "n_excluded": len(dataset.exclusions),
            "exclusions": dataset.exclusions[:50],
            "reason": (f"有效宿舍样本 {dataset.n} 间，少于稳定聚类所需的最低样本量 "
                       f"{config.MIN_DORMS_FOR_CLUSTER} 间；按规格不运行 K-Means，"
                       "不给出任何簇标签或指标。"),
            "min_required": config.MIN_DORMS_FOR_CLUSTER,
        }
        run_id = _record_run(conn, dataset, "insufficient_sample", metrics, None, 0, None,
                             metrics["reason"])
        return {"run_id": run_id, "status": "insufficient_sample",
                "dataset": name, "metrics": metrics}

    cached = None if force else _already_run(conn, dataset)
    if cached is not None:
        return cached

    X = dataset.matrix
    Z = standardize(X)
    n = dataset.n
    max_k = min(MAX_K, n - 1)

    sweep = []
    best = None
    for k in range(MIN_K, max_k + 1):
        per_seed = []
        for seed in seeds:
            fit = kmeans(Z, k, seed)
            sil = silhouette(Z, fit["labels"])
            per_seed.append({"seed": seed, "inertia": round(fit["inertia"], 6),
                             "silhouette": None if sil is None else round(sil, 4)})
        sils = [p["silhouette"] for p in per_seed if p["silhouette"] is not None]
        entry = {
            "k": k,
            "inertia_mean": round(float(np.mean([p["inertia"] for p in per_seed])), 6),
            "inertia_sd": round(float(np.std([p["inertia"] for p in per_seed])), 6),
            "silhouette_mean": round(float(np.mean(sils)), 4) if sils else None,
            "silhouette_sd": round(float(np.std(sils)), 4) if sils else None,
            "per_seed": per_seed,
        }
        sweep.append(entry)
        if entry["silhouette_mean"] is not None:
            if best is None or entry["silhouette_mean"] > best["silhouette_mean"]:
                best = entry

    if best is None:
        metrics = {"n_dorms": n, "reason": "轮廓系数无法计算（样本或簇结构不足）",
                   "sweep": sweep}
        run_id = _record_run(conn, dataset, "failed", metrics, None, 0, None,
                             metrics["reason"])
        return {"run_id": run_id, "status": "failed", "dataset": name, "metrics": metrics}

    k = best["k"]
    base = kmeans(Z, k, seeds[0])
    base_labels = base["labels"]

    # 随机种子敏感性
    seed_matches = []
    for seed in seeds:
        fit = kmeans(Z, k, seed)
        seed_matches.append({"seed": seed,
                             "ari_vs_reference": round(
                                 adjusted_rand_index(base_labels, fit["labels"]), 4)})
    ari_seed = [m["ari_vs_reference"] for m in seed_matches]

    # Bootstrap 稳定性
    rng = np.random.default_rng(20260101)
    boots = []
    for b in range(n_bootstrap):
        idx = rng.choice(n, size=max(3, int(round(n * 0.8))), replace=False)
        idx.sort()
        sub = Z[idx]
        k_eff = min(k, len(idx) - 1)
        if k_eff < 2:
            continue
        fit = kmeans(sub, k_eff, 1000 + b)
        ari = adjusted_rand_index(base_labels[idx], fit["labels"])
        boots.append({"replicate": b, "n": int(len(idx)), "k": k_eff,
                      "ari_vs_reference": round(ari, 4)})
    ari_boot = [x["ari_vs_reference"] for x in boots]

    # 特征敏感性（留一特征）
    sensitivity = []
    for j, fid in enumerate(dataset.feature_ids):
        keep = [i for i in range(len(dataset.feature_ids)) if i != j]
        if len(keep) < 2:
            continue
        Zj = Z[:, keep]
        fit = kmeans(Zj, k, seeds[0])
        sil = silhouette(Zj, fit["labels"])
        sensitivity.append({"dropped_feature": fid,
                            "silhouette": None if sil is None else round(sil, 4),
                            "ari_vs_full": round(adjusted_rand_index(base_labels,
                                                                     fit["labels"]), 4)})

    # 簇规模
    sizes = {int(c): int(np.sum(base_labels == c)) for c in np.unique(base_labels)}
    min_size = min(sizes.values()) if sizes else 0

    sil_base = silhouette(Z, base_labels)
    ari_seed_mean = float(np.mean(ari_seed)) if ari_seed else 0.0
    ari_boot_mean = float(np.mean(ari_boot)) if ari_boot else 0.0
    stable = bool(
        sil_base is not None and sil_base >= 0.25
        and ari_seed_mean >= 0.75 and ari_boot_mean >= 0.60
        and min_size >= 2 and n >= config.MIN_DORMS_FOR_CLUSTER
    )

    metrics = {
        "n_dorms": n,
        "n_excluded": len(dataset.exclusions),
        "exclusions": dataset.exclusions[:50],
        "n_features": len(dataset.feature_ids),
        "feature_ids": dataset.feature_ids,
        "scaler": "zscore",
        "seeds": list(seeds),
        "n_bootstrap": n_bootstrap,
        "sweep": sweep,
        "selected_k": k,
        "silhouette": None if sil_base is None else round(sil_base, 4),
        "inertia": round(base["inertia"], 6),
        "cluster_sizes": sizes,
        "min_cluster_size": min_size,
        "seed_sensitivity": seed_matches,
        "seed_ari_mean": round(ari_seed_mean, 4),
        "bootstrap": boots,
        "bootstrap_ari_mean": round(ari_boot_mean, 4),
        "feature_sensitivity": sensitivity,
        "stable": stable,
        "conclusion": ("当前样本不足以支持稳定聚类，不给出宿舍类型标签。"
                       if not stable else
                       "在该特征集与样本下重复运行结果较一致；仍属探索性结果，"
                       "不构成任何人格或心理诊断。"),
    }
    stability = {
        "seed_ari_mean": metrics["seed_ari_mean"],
        "bootstrap_ari_mean": metrics["bootstrap_ari_mean"],
        "stable": stable,
    }
    run_id = _record_run(conn, dataset, "completed", metrics, stability, k,
                         seeds[0], metrics["conclusion"])
    for row, label in zip(dataset.rows, base_labels):
        conn.execute(
            "INSERT INTO cluster_assignment (run_id, dorm_id, label) VALUES (?, ?, ?)",
            (run_id, row["dorm_id"], int(label)))
    return {"run_id": run_id, "status": "completed", "dataset": name, "metrics": metrics}


def run_summary(row) -> dict:
    metrics = json.loads(row["metrics_json"]) if row["metrics_json"] else {}
    return {
        "run_id": row["run_id"],
        "dataset": row["dataset_name"],
        "dataset_version": row["dataset_version"],
        "status": row["status"],
        "k": row["k"],
        "seed": row["seed"],
        "n_samples": row["n_samples"],
        "n_features": row["n_features"],
        "scaler": row["scaler"],
        "metrics": metrics,
        "stability": json.loads(row["stability_json"]) if row["stability_json"] else None,
        "notes": row["notes"],
        "created_at": row["created_at"],
        "finished_at": row["finished_at"],
    }


def list_runs(conn, dataset: str | None = None, limit: int = 50) -> list[dict]:
    sql = "SELECT * FROM cluster_run"
    params: list = []
    if dataset:
        sql += " WHERE dataset_name = ?"
        params.append(dataset)
    sql += " ORDER BY created_at DESC LIMIT ?"
    params.append(limit)
    return [run_summary(r) for r in conn.execute(sql, params).fetchall()]


def latest_runs(conn) -> dict:
    out = {}
    for name in ("A", "B"):
        row = conn.execute(
            "SELECT * FROM cluster_run WHERE dataset_name = ?"
            " ORDER BY created_at DESC LIMIT 1", (name,)).fetchone()
        out[name] = run_summary(row) if row else None
    return out


def dataset_preview(conn, name: str) -> dict:
    ds = build_dataset(conn, name)
    return {
        "dataset": name,
        "dataset_version": ds.version(),
        "n_samples": ds.n,
        "n_features": len(ds.feature_ids),
        "features": ds.feature_meta(),
        "rows": [{"dorm_id": r["dorm_id"], "n_members": r["n_members"],
                  "values": r["values"]} for r in ds.rows],
        "exclusions": ds.exclusions,
        "min_required": config.MIN_DORMS_FOR_CLUSTER,
        "runnable": NUMPY_AVAILABLE and ds.n >= config.MIN_DORMS_FOR_CLUSTER,
        "numpy": numpy_status(),
    }