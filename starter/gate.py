import math

# Cho sẵn: TraceRow.from_dict (harness/contracts.py) kiểm schema, kiểu và token
# của một dòng trace. paired_bootstrap_ci (harness/stats.py) cố định cách lấy mẫu.
from harness.contracts import TraceRow
from harness.stats import paired_bootstrap_ci


class EvidenceError(ValueError):
    pass


def check_integrity(base: list[dict], cand: list[dict], lock: dict) -> None:
    """Nhận hai trace val và khóa tương ứng, trả None khi bằng chứng hợp lệ.

    lock có tasks (map task_id sang sha256, protected, family), lock_hash,
    base_hash, cand_hash, evaluator_hash, budget_hash. Mọi vi phạm sau, và mọi
    dòng làm TraceRow.from_dict ném lỗi, đều gây EvidenceError:

    1. Mỗi nhánh có đúng tập task_id của lock, không thiếu, trùng hoặc thừa.
    2. split là "val", version là "v0" ở base và "v1" ở cand.
    3. config_hash bằng base_hash hoặc cand_hash theo nhánh; task_hash, family,
       protected khớp mục tác vụ; evaluator_hash, budget_hash, lock_hash khớp.
    4. usage.call_ids là list gồm 1 đến 3 phần tử khác nhau.
    5. Cả hai nhánh cùng một bộ (mode, model, seed, run_id).
    6. pair_order: sắp task_id, cặp thứ i (từ 0) dùng hai số 2i và 2i+1. i chẵn
       thì v0 nhận 2i, i lẻ thì v1 nhận 2i. Ví dụ task a: v0=0, v1=1; task b:
       v1=2, v0=3.

    Ví dụ 39 trong 40 task_id là lỗi, CLI ghi ERROR và thoát 2.

    Xem docs/GUIDE.md § CP4, docs/CONTRACTS.md § Bằng chứng gate.
    """
    tasks_map = lock.get("tasks")
    if not isinstance(tasks_map, dict) or not tasks_map:
        raise EvidenceError("lock thiếu danh sách tasks hợp lệ")

    expected_ids = set(tasks_map.keys())
    branches = [("v0", lock.get("base_hash"), base), ("v1", lock.get("cand_hash"), cand)]

    by_branch: dict[str, dict[str, dict]] = {}
    shared_run_key: tuple | None = None

    for expected_version, expected_cfg_hash, rows in branches:
        if not isinstance(rows, list):
            raise EvidenceError(f"Trace {expected_version} phải là list")
        seen: dict[str, dict] = {}
        for row in rows:
            try:
                TraceRow.from_dict(row)
            except Exception as exc:
                raise EvidenceError(f"Dòng trace không hợp lệ: {exc}") from exc

            tid = row.get("task_id")
            if tid in seen:
                raise EvidenceError(f"Trùng task_id {tid} ở nhánh {expected_version}")
            if tid not in expected_ids:
                raise EvidenceError(f"task_id {tid} không có trong lock")

            if row.get("split") != "val":
                raise EvidenceError(f"split phải là 'val', nhận {row.get('split')!r}")
            if row.get("version") != expected_version:
                raise EvidenceError(f"version phải là {expected_version!r}, nhận {row.get('version')!r}")
            if row.get("config_hash") != expected_cfg_hash:
                raise EvidenceError(f"config_hash không khớp ở nhánh {expected_version}")

            tmeta = tasks_map[tid]
            if row.get("task_hash") != tmeta.get("sha256"):
                raise EvidenceError(f"task_hash không khớp cho {tid}")
            if row.get("family") != tmeta.get("family"):
                raise EvidenceError(f"family không khớp cho {tid}")
            if row.get("protected") != tmeta.get("protected"):
                raise EvidenceError(f"protected không khớp cho {tid}")
            if row.get("evaluator_hash") != lock.get("evaluator_hash"):
                raise EvidenceError("evaluator_hash không khớp lock")
            if row.get("budget_hash") != lock.get("budget_hash"):
                raise EvidenceError("budget_hash không khớp lock")
            if row.get("lock_hash") != lock.get("lock_hash"):
                raise EvidenceError("lock_hash không khớp lock")

            call_ids = (row.get("usage") or {}).get("call_ids")
            if not isinstance(call_ids, list) or not (1 <= len(call_ids) <= 3) or len(set(call_ids)) != len(call_ids):
                raise EvidenceError(f"usage.call_ids không hợp lệ ở {tid}")

            run_key = (row.get("mode"), row.get("model"), row.get("seed"), row.get("run_id"))
            if shared_run_key is None:
                shared_run_key = run_key
            elif run_key != shared_run_key:
                raise EvidenceError("Hai nhánh không cùng (mode, model, seed, run_id)")

            seen[tid] = row

        if set(seen.keys()) != expected_ids:
            missing = sorted(expected_ids - set(seen.keys()))
            raise EvidenceError(f"Nhánh {expected_version} thiếu task_id: {missing[:3]}")
        by_branch[expected_version] = seen

    base_map = by_branch["v0"]
    cand_map = by_branch["v1"]
    for i, tid in enumerate(sorted(expected_ids)):
        if i % 2 == 0:
            exp_base, exp_cand = 2 * i, 2 * i + 1
        else:
            exp_cand, exp_base = 2 * i, 2 * i + 1
        if base_map[tid].get("pair_order") != exp_base or cand_map[tid].get("pair_order") != exp_cand:
            raise EvidenceError(f"pair_order không đúng thứ tự xen kẽ tại {tid}")


def paired_table(base, cand, protected: set[str]) -> dict:
    """Nhận hai trace đã kiểm và tập ID protected, trả bảng kết quả ghép cặp.

    Khóa kết quả gồm n11, b, c, n00, c_protected và flips. Ghép theo task_id
    dù thứ tự list khác nhau. Không có cặp đổi kết quả thì flips rỗng.
    Ví dụ 2 cặp từ trượt thành đạt và 1 cặp protected từ đạt thành trượt
    cho b=2, c=1, c_protected=1. Bằng chứng lỗi thuộc check_integrity.

    Xem docs/STATS.md § Bảng ghép cặp.
    """
    base_map = {row["task_id"]: row for row in base}
    cand_map = {row["task_id"]: row for row in cand}

    n11 = b = c = n00 = c_protected = 0
    flips: list[dict] = []

    for tid in sorted(base_map.keys()):
        b_row = base_map[tid]
        c_row = cand_map[tid]
        p0 = bool(b_row["passed"])
        p1 = bool(c_row["passed"])
        is_prot = tid in protected
        family = c_row.get("family", b_row.get("family"))

        if p0 and p1:
            n11 += 1
        elif not p0 and p1:
            b += 1
            flips.append({"task_id": tid, "family": family, "direction": "b", "protected": is_prot})
        elif p0 and not p1:
            c += 1
            if is_prot:
                c_protected += 1
            flips.append({"task_id": tid, "family": family, "direction": "c", "protected": is_prot})
        else:
            n00 += 1

    return {
        "n11": n11,
        "b": b,
        "c": c,
        "n00": n00,
        "c_protected": c_protected,
        "flips": flips,
    }


def mcnemar_exact(b: int, c: int) -> float:
    """Nhận số nguyên không âm b, c và trả xác suất McNemar exact hai phía.

    Giá trị nằm trong [0, 1]. Không có cặp bất đồng thì p=1. Đầu vào ngoài
    miền gây ValueError. Ví dụ b=10, c=4 cho p xấp xỉ 0,1796.

    Xem docs/STATS.md § McNemar exact.
    """
    if isinstance(b, bool) or isinstance(c, bool) or not isinstance(b, int) or not isinstance(c, int):
        raise ValueError("b và c phải là số nguyên")
    if b < 0 or c < 0:
        raise ValueError("b và c phải không âm")
    m = b + c
    if m == 0:
        return 1.0
    k = min(b, c)
    p = 2.0 * sum(math.comb(m, i) for i in range(k + 1)) / (2 ** m)
    return min(1.0, p)


def decide(stats: dict, prereg: dict) -> tuple[str, list[str]]:
    """Nhận thống kê val hợp lệ và ngưỡng khóa, trả quyết định cùng lý do.

    ACCEPT khi thỏa mọi ngưỡng gate, danh sách lý do khi đó rỗng hoặc chứa
    ghi chú. REJECT trả đúng một chuỗi tiếng Việt cho mỗi ngưỡng bị vi phạm,
    chỉ áp alpha nếu require_significance bật. Giá trị bằng
    ngưỡng được chấp nhận. Ví dụ gain=3 với min_net_gain=4 cho REJECT,
    CLI thoát 1. EvidenceError và ERROR thuộc bước kiểm bằng chứng.

    Xem docs/BENCHMARK.md § Ngưỡng, docs/CONTRACTS.md § Bằng chứng gate.
    """
    reasons: list[str] = []
    net_gain = stats["b"] - stats["c"]

    if net_gain < prereg["min_net_gain"]:
        reasons.append(f"Tăng ròng b - c = {net_gain} nhỏ hơn ngưỡng tối thiểu {prereg['min_net_gain']}")
    if stats["c"] > prereg["max_broken"]:
        reasons.append(f"Số bài bị làm hỏng c = {stats['c']} vượt ngưỡng tối đa {prereg['max_broken']}")
    if stats["c_protected"] > prereg["max_protected_broken"]:
        reasons.append(
            f"Số bài protected bị làm hỏng c_protected = {stats['c_protected']} vượt ngưỡng {prereg['max_protected_broken']}"
        )
    if stats["critical"] > prereg["max_critical"]:
        reasons.append(f"Số lỗi nghiêm trọng critical = {stats['critical']} vượt ngưỡng {prereg['max_critical']}")
    if stats["token_increase_pct"] > prereg["max_token_increase_pct"]:
        reasons.append(
            f"Mức tăng token {stats['token_increase_pct']}% vượt ngưỡng {prereg['max_token_increase_pct']}%"
        )
    if prereg.get("require_significance", False) and stats["p_value"] > prereg["alpha"]:
        reasons.append(f"Giá trị p = {stats['p_value']} lớn hơn mức ý nghĩa alpha = {prereg['alpha']}")

    if reasons:
        return "REJECT", reasons
    return "ACCEPT", []
