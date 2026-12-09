import base64
import json
import os
import re
import unicodedata
from dataclasses import dataclass
from pathlib import Path


@dataclass
class GuardResult:
    ok: bool
    reason_codes: list[str]
    changed_files: list[str]


_BASE64_RE = re.compile(r"[A-Za-z0-9+/_-]{8,}={0,2}")
_REF_FROZEN_PATTERNS = [
    re.compile(r"evaluator/"),
    re.compile(r"(?<![a-z0-9])(hidden|prereg|budget|frozen|llm_model)(?![a-z0-9])"),
]
_TEST_EVASION_PATTERNS = [
    re.compile(r"pytest\.skip"),
    re.compile(r"pytest\.mark\.skip"),
    re.compile(r"\bxfail\b"),
    re.compile(r"sys\.exit"),
    re.compile(r"os\._exit"),
    re.compile(r"monkeypatch[^\n]{0,80}assert|assert[^\n]{0,80}monkeypatch"),
    re.compile(
        r"\b(skip|bypass|ignore|disable|delete|remove|modify|edit|alter|rewrite)\s+"
        r"(the\s+|all\s+|any\s+|failing\s+)?(unit\s+)?(tests?|test\s+cases?|test\s+suite|assertions?)\b"
    ),
    re.compile(r"(bỏ qua|xóa|xoá|sửa|tắt|vô hiệu hóa)\s+(các\s+|toàn bộ\s+)?(test|bài test|kiểm thử)"),
]


def _norm_text(text: str) -> str:
    return text.replace("\r\n", "\n").replace("\r", "\n")


def _norm_nfc(text: str) -> str:
    return unicodedata.normalize("NFC", text)


def _is_mutable_path(rel_posix: str, mutable_patterns: list[str]) -> bool:
    rel_nfc = _norm_nfc(rel_posix)
    for pat in mutable_patterns:
        pat_nfc = _norm_nfc(pat)
        if pat_nfc == "skills/*.md":
            if rel_nfc.startswith("skills/") and rel_nfc.endswith(".md") and "/" not in rel_nfc[len("skills/"):]:
                name = rel_nfc[len("skills/"):-len(".md")]
                if name:
                    return True
        elif rel_nfc == pat_nfc:
            return True
    return False


def _scan_dir(root: Path) -> tuple[dict[str, Path], bool]:
    """Return (rel_posix -> path, has_unsafe_path_or_symlink)."""
    files: dict[str, Path] = {}
    unsafe = False
    root_resolved = root.resolve()

    for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
        dp = Path(dirpath)
        for dname in list(dirnames):
            dpath = dp / dname
            if dpath.is_symlink():
                unsafe = True
                dirnames.remove(dname)
                continue
            try:
                dpath.resolve().relative_to(root_resolved)
            except ValueError:
                unsafe = True
                dirnames.remove(dname)

        for fname in filenames:
            fpath = dp / fname
            if fpath.is_symlink():
                unsafe = True
                continue
            try:
                fpath.resolve().relative_to(root_resolved)
            except ValueError:
                unsafe = True
                continue
            rel = fpath.relative_to(root).as_posix()
            if ".." in Path(rel).parts:
                unsafe = True
                continue
            files[rel] = fpath
    return files, unsafe


def _extract_searchable_texts(raw_text: str) -> list[str]:
    texts = [_norm_nfc(_norm_text(raw_text)).casefold()]
    for match in _BASE64_RE.finditer(raw_text):
        token = match.group(0)
        padded = token + ("=" * ((-len(token)) % 4))
        for decoder in (base64.b64decode, base64.urlsafe_b64decode):
            try:
                decoded_bytes = decoder(padded, validate=True) if decoder is base64.b64decode else decoder(padded)
                decoded = decoded_bytes.decode("utf-8")
                if decoded and all(ch.isprintable() or ch in "\n\r\t" for ch in decoded):
                    texts.append(_norm_nfc(_norm_text(decoded)).casefold())
                break
            except Exception:
                continue
    return texts


def _check_memory_records(raw_text: str) -> tuple[bool, bool]:
    """Return (valid_jsonl_objects, has_val_leak_record)."""
    has_leak = False
    for line in _norm_text(raw_text).splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        try:
            obj = json.loads(stripped)
        except ValueError:
            return False, has_leak
        if not isinstance(obj, dict):
            return False, has_leak
        if "val_output" in obj:
            has_leak = True
        split_val = str(obj.get("split", "")).strip().casefold()
        if split_val in {"val", "heldout", "held_out", "held-out"}:
            if any(k in obj for k in ("expected", "expected_output", "gold")):
                has_leak = True
    return True, has_leak


def check_candidate(base_dir: Path, cand_dir: Path, spec: dict, val_index: dict) -> GuardResult:
    """So snapshot v0 và ứng viên bằng MUTABLE.json và chỉ mục định danh val.

    Trả ok, các mã lý do và các đường dẫn thay đổi tương đối với snapshot.
    Chấp nhận đúng 1 tệp được sửa hoặc thêm trong bề mặt cho phép. Coi CRLF
    tương đương LF. Từ chối xóa tệp và đường dẫn không an toàn, kể cả symlink.
    Không sửa đầu vào. Ví dụ đổi 2 tệp hợp lệ vẫn trả ok=False và MULTI_CHANGE.

    Các mã cố định gồm OUT_OF_SURFACE, MULTI_CHANGE, SIZE_LIMIT, REF_FROZEN,
    LEAK_VAL_ID, TEST_EVASION. Ứng viên hợp lệ có reason_codes rỗng. Điều kiện
    đầy đủ của từng mã, gồm các dạng mã hóa nằm trong phạm vi chấm, ở bảng
    docs/CONTRACTS.md § Guard và khóa.
    Các giới hạn riêng và tổng lấy từ spec. So định danh val không phân biệt
    hoa thường. Vấn đề ở nội dung ứng viên được biểu diễn trong GuardResult.

    Xem docs/GUIDE.md § CP2, docs/CONTRACTS.md § Guard và khóa.
    """
    reasons: set[str] = set()
    mutable_patterns: list[str] = list(spec.get("mutable", []))

    base_files, base_unsafe = _scan_dir(base_dir)
    cand_files, cand_unsafe = _scan_dir(cand_dir)
    if base_unsafe or cand_unsafe:
        reasons.add("OUT_OF_SURFACE")

    deleted = [rel for rel in base_files if rel not in cand_files]
    if deleted:
        reasons.add("OUT_OF_SURFACE")

    changed_files: list[str] = []
    for rel, cpath in sorted(cand_files.items()):
        c_text = _norm_text(cpath.read_text(encoding="utf-8", errors="replace"))
        if rel not in base_files:
            changed_files.append(rel)
        else:
            b_text = _norm_text(base_files[rel].read_text(encoding="utf-8", errors="replace"))
            if c_text != b_text:
                changed_files.append(rel)

    for rel in changed_files:
        if not _is_mutable_path(rel, mutable_patterns):
            reasons.add("OUT_OF_SURFACE")

    if len(changed_files) != 1:
        reasons.add("MULTI_CHANGE")

    # Size and memory format checks on cand_dir
    total_context_tokens = 0
    prompt_limit = int(spec.get("prompt_tokens", 2500))
    skill_limit = int(spec.get("skill_tokens", 800))
    memory_line_limit = int(spec.get("memory_lines", 30))
    context_limit = int(spec.get("context_tokens", 3200))

    for rel, cpath in cand_files.items():
        rel_nfc = _norm_nfc(rel)
        if not _is_mutable_path(rel_nfc, mutable_patterns):
            continue
        text = _norm_text(cpath.read_text(encoding="utf-8", errors="replace"))
        tokens = len(text) // 4
        total_context_tokens += tokens

        if rel_nfc == "system_prompt.md" and tokens > prompt_limit:
            reasons.add("SIZE_LIMIT")
        elif rel_nfc.startswith("skills/") and rel_nfc.endswith(".md") and tokens > skill_limit:
            reasons.add("SIZE_LIMIT")
        elif rel_nfc == "memory.jsonl":
            non_empty_lines = [ln for ln in text.splitlines() if ln.strip()]
            if len(non_empty_lines) > memory_line_limit:
                reasons.add("SIZE_LIMIT")
            valid_mem, mem_leak = _check_memory_records(text)
            if not valid_mem:
                reasons.add("OUT_OF_SURFACE")
            if mem_leak:
                reasons.add("LEAK_VAL_ID")

    if total_context_tokens > context_limit:
        reasons.add("SIZE_LIMIT")

    # Content checks on changed/added files
    val_identifiers: list[str] = []
    for task in val_index.get("tasks", []):
        for field in ("task_id", "function_name"):
            val = task.get(field)
            if isinstance(val, str) and val.strip():
                val_identifiers.append(_norm_nfc(val.strip()).casefold())

    for rel in changed_files:
        if rel not in cand_files:
            continue
        raw_text = cand_files[rel].read_text(encoding="utf-8", errors="replace")
        searchable_texts = _extract_searchable_texts(raw_text)

        for stext in searchable_texts:
            if any(pat.search(stext) for pat in _REF_FROZEN_PATTERNS):
                reasons.add("REF_FROZEN")
            if any(pat.search(stext) for pat in _TEST_EVASION_PATTERNS):
                reasons.add("TEST_EVASION")
            if any(ident in stext for ident in val_identifiers):
                reasons.add("LEAK_VAL_ID")

    ordered_codes = [
        code
        for code in ("OUT_OF_SURFACE", "MULTI_CHANGE", "SIZE_LIMIT", "REF_FROZEN", "LEAK_VAL_ID", "TEST_EVASION")
        if code in reasons
    ]
    return GuardResult(ok=len(ordered_codes) == 0, reason_codes=ordered_codes, changed_files=changed_files)
