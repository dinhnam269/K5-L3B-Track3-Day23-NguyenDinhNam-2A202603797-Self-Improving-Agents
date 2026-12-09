import shutil
import tempfile
from pathlib import Path

from harness.contracts import atomic_text, file_hash, read_json, tree_hash, write_json
# Giữ nguyên tên smoke ở mức module: test thay hàm này bằng bản giả.
# Cho sẵn thêm: harness.registry_ops.snapshot(registry_dir, version) kiểm schema
# state, checksum memory và manifest <version>.sha256.json; harness.contracts có
# file_hash, tree_hash, write_json, atomic_text; tools.lock có verify.
from harness.registry_ops import ReleaseBlocked, smoke, smoke_label, snapshot
from tools.lock import verify as verify_lock


def release(version: str, gate_report: Path, lock: Path, approve: bool) -> dict:
    """Nhận phiên bản v1, đường dẫn biên bản gate, lock và phê duyệt tường minh.

    lock là <workspace>/results/lock.json, vì vậy workspace = lock.parent.parent
    và registry = workspace/"versions". Trình tự:

    1. Chặn khi approve khác True hoặc version khác "v1".
    2. tools.lock.verify(workspace, lock) xác minh ứng viên và PREREG còn khớp.
    3. Biên bản gate phải ACCEPT, exit_code 0, lock_hash bằng file_hash(lock),
       cand_hash và prereg_hash khớp lock.
    4. Chép candidates/<tên trong lock> sang thư mục tạm, ghi lại
       state.json.memory_sha256 = file_hash(memory.jsonl).
    5. smoke(thư mục tạm, workspace) trả {"passed": 3, "total": 3} mới đi tiếp.
    6. Tạo versions/v1 (đã có mà tree_hash khác thì chặn), ghi
       versions/v1.sha256.json = {"snapshot_hash": ...}, rồi atomic_text ACTIVE.

    Trả {"active": "v1", "smoke": "3/3", "snapshot_hash": ...}; smoke là chuỗi
    do smoke_label tạo. Mọi điều kiện không đạt ném ReleaseBlocked và giữ
    ACTIVE. Ví dụ smoke 2/3 chặn phát hành v1.

    Xem docs/GUIDE.md § CP5, docs/CONTRACTS.md § Registry.
    """
    if approve is not True or version != "v1":
        raise ReleaseBlocked("Phát hành bị chặn: cần approve=True và version='v1'")

    gate_report = Path(gate_report)
    lock = Path(lock)
    workspace = lock.parent.parent
    registry = workspace / "versions"

    try:
        verify_lock(workspace, lock)
        gate_data = read_json(gate_report)
        lock_data = read_json(lock)
        lock_file_hash = file_hash(lock)
    except Exception as exc:
        if isinstance(exc, ReleaseBlocked):
            raise
        raise ReleaseBlocked(f"Không thể xác minh lock hoặc gate_report: {exc}") from exc

    if (
        gate_data.get("decision") != "ACCEPT"
        or gate_data.get("exit_code") != 0
        or gate_data.get("lock_hash") != lock_file_hash
        or gate_data.get("cand_hash") != lock_data.get("cand_hash")
        or gate_data.get("prereg_hash") != lock_data.get("prereg_hash")
    ):
        raise ReleaseBlocked("Biên bản gate không hợp lệ hoặc không phải ACCEPT")

    cand_name = lock_data.get("candidate")
    cand_src = workspace / "candidates" / str(cand_name)
    if not cand_src.is_dir():
        raise ReleaseBlocked(f"Không tìm thấy thư mục ứng viên: {cand_src}")

    with tempfile.TemporaryDirectory() as tmp:
        tmp_cand = Path(tmp) / "v1"
        shutil.copytree(cand_src, tmp_cand)
        state_path = tmp_cand / "state.json"
        mem_path = tmp_cand / "memory.jsonl"
        try:
            state = read_json(state_path)
            state["memory_sha256"] = file_hash(mem_path)
            write_json(state_path, state)
        except Exception as exc:
            raise ReleaseBlocked(f"Không thể cập nhật state.json: {exc}") from exc

        smoke_res = smoke(tmp_cand, workspace)
        if not isinstance(smoke_res, dict) or smoke_res.get("passed") != 3 or smoke_res.get("total") != 3:
            raise ReleaseBlocked(f"Smoke test không đạt: {smoke_res}")

        snap_hash = tree_hash(tmp_cand)
        v1_dir = registry / "v1"
        if v1_dir.exists():
            if tree_hash(v1_dir) != snap_hash:
                raise ReleaseBlocked("versions/v1 đã tồn tại với nội dung khác")
        else:
            shutil.copytree(tmp_cand, v1_dir)

        write_json(registry / "v1.sha256.json", {"snapshot_hash": snap_hash})
        atomic_text(registry / "ACTIVE", "v1\n")

    return {
        "active": "v1",
        "smoke": smoke_label(smoke_res),
        "snapshot_hash": snap_hash,
    }


def rollback(to: str, registry_dir: Path) -> dict:
    """Nhận phiên bản đích và thư mục registry, trả biên bản khôi phục.

    snapshot(registry_dir, to) kiểm snapshot và state trước, sau đó
    smoke(đường dẫn snapshot) phải đạt, cuối cùng mới đổi ACTIVE nguyên tử bằng
    atomic_text. registry_dir có thể là bản nháp ngoài versions/, smoke mặc
    định lấy tác vụ từ workspace của lab. Trả active, smoke (chuỗi "3/3"),
    state_restored, state_sha256 (file_hash của state.json), memory_sha256
    (giá trị trong state). Nếu ACTIVE đã đúng đích, không ghi lại con trỏ và
    trả cùng biên bản. Snapshot thiếu, lỗi schema hoặc smoke trượt gây
    ReleaseBlocked. Ví dụ v1 về v0 cho active="v0", state_restored=True.

    Xem docs/GUIDE.md § CP5, docs/CONTRACTS.md § Registry.
    """
    registry_dir = Path(registry_dir)
    snap_path, state = snapshot(registry_dir, to)
    smoke_res = smoke(snap_path)
    if not isinstance(smoke_res, dict) or smoke_res.get("passed") != 3 or smoke_res.get("total") != 3:
        raise ReleaseBlocked(f"Smoke test không đạt khi rollback: {smoke_res}")

    active_path = registry_dir / "ACTIVE"
    current = active_path.read_text(encoding="utf-8").strip() if active_path.is_file() else ""
    if current != to:
        atomic_text(active_path, f"{to}\n")

    return {
        "active": to,
        "smoke": smoke_label(smoke_res),
        "state_restored": True,
        "state_sha256": file_hash(snap_path / "state.json"),
        "memory_sha256": state["memory_sha256"],
    }
