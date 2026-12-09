import json
import shutil
from pathlib import Path

# Cho sẵn trong harness/proposals.py: schema Proposal, bộ đọc JSON nghiêm ngặt và
# hàm ghi diff cùng metadata. Nên đọc trước khi viết hai hàm bên dưới.
from harness.proposals import Proposal, parse_proposal, write_candidate_record


def build_reflection_prompt(clusters: list[dict], config_dir: Path, max_cards: int = 3) -> list[dict]:
    """Nhận các cụm dev và snapshot v0, trả messages chứa role và content.

    Message cuối có content là chuỗi JSON với 3 khóa split ("dev"), cards và
    config. Card lấy từ các cụm đầu danh sách theo đúng thứ tự nhận vào, tối
    đa min(3, max_cards) và không âm. Mỗi card có key, count (len task_ids) và
    events tóm tắt từ dev (chỉ giữ suite, passed, attempt, failed_tags).
    config ánh xạ đường dẫn tương đối (system_prompt.md, skills/*.md,
    memory.jsonl) sang nội dung của snapshot. Không gửi nội dung test hoặc
    metadata riêng của evaluator. Từ chối cụm ngoài dev
    bằng ValueError. Ví dụ 5 cụm dev với max_cards=9 cho tối đa 3 card.

    Xem docs/GUIDE.md § CP3, docs/CONTRACTS.md § Proposer.
    """
    if max_cards < 0:
        raise ValueError(f"max_cards must be >= 0, got {max_cards}")

    for cluster in clusters:
        if cluster.get("split") != "dev":
            raise ValueError(f"Cluster split must be 'dev', got {cluster.get('split')!r}")

    limit = min(3, max_cards)
    cards: list[dict] = []
    for cluster in clusters[:limit]:
        summarized_events: list[dict] = []
        for ev_entry in cluster.get("evidence", []):
            ev = ev_entry.get("event", ev_entry) if isinstance(ev_entry, dict) else {}
            if not isinstance(ev, dict):
                continue
            summarized_events.append({
                "suite": ev.get("suite"),
                "passed": ev.get("passed"),
                "attempt": ev.get("attempt"),
                "failed_tags": ev.get("failed_tags", []),
            })
        cards.append({
            "key": cluster["key"],
            "count": len(cluster.get("task_ids", [])),
            "events": summarized_events,
        })

    config_dir = Path(config_dir)
    config: dict[str, str] = {}
    prompt_path = config_dir / "system_prompt.md"
    if prompt_path.is_file():
        config["system_prompt.md"] = prompt_path.read_text(encoding="utf-8")
    skills_dir = config_dir / "skills"
    if skills_dir.is_dir():
        for sp in sorted(skills_dir.glob("*.md")):
            if sp.is_file():
                config[f"skills/{sp.name}"] = sp.read_text(encoding="utf-8")
    mem_path = config_dir / "memory.jsonl"
    if mem_path.is_file():
        config["memory.jsonl"] = mem_path.read_text(encoding="utf-8")

    payload = {
        "split": "dev",
        "cards": cards,
        "config": config,
    }
    return [
        {
            "role": "system",
            "content": (
                "Propose one targeted improvement to the agent configuration based only on "
                "the dev failure cards. Respond with a single JSON object matching Proposal."
            ),
        },
        {
            "role": "user",
            "content": json.dumps(payload, ensure_ascii=False),
        },
    ]


def make_candidate(proposal: Proposal, base_dir: Path, out_dir: Path) -> Path:
    """Áp Proposal lên bản sao snapshot base_dir và trả đường dẫn out_dir.

    Tạo đúng 1 thay đổi cấu hình, rồi gọi write_candidate_record(out_dir,
    proposal, before, after) với nội dung trước và sau của target_file để ghi
    diff cạnh out_dir và results/candidate.json. edit_prompt và add_skill thay
    hoặc tạo cả tệp, add_memory nối vào cuối memory.jsonl. Không sửa
    state.json: checksum memory do bước release tính lại, sửa ở đây sẽ thành
    tệp đổi thứ hai và bị guard từ chối. Giữ nguyên các tệp khác. Từ chối ghi đè thư mục
    ứng viên, skill trùng và thay đổi rỗng bằng ValueError. Lỗi đọc hoặc ghi
    có thể gây OSError. Ví dụ nối 3 dòng memory chỉ đổi 1 tệp và sinh 1 diff.

    Xem docs/GUIDE.md § CP3, docs/CONTRACTS.md § Proposer.
    """
    base_dir = Path(base_dir)
    out_dir = Path(out_dir)

    if out_dir.exists():
        raise ValueError(f"Candidate directory already exists: {out_dir}")
    if not isinstance(proposal.content, str) or not proposal.content.strip():
        raise ValueError("Proposal content must be non-empty")

    shutil.copytree(base_dir, out_dir)
    target_path = out_dir / proposal.target_file

    if proposal.change_type == "edit_prompt":
        before = target_path.read_text(encoding="utf-8") if target_path.is_file() else ""
        after = proposal.content
        if before == after:
            raise ValueError("edit_prompt produced an empty change")
        target_path.write_text(after, encoding="utf-8")
    elif proposal.change_type == "add_skill":
        if target_path.exists():
            raise ValueError(f"Skill already exists: {proposal.target_file}")
        before = ""
        after = proposal.content
        target_path.parent.mkdir(parents=True, exist_ok=True)
        target_path.write_text(after, encoding="utf-8")
    elif proposal.change_type == "add_memory":
        before = target_path.read_text(encoding="utf-8") if target_path.is_file() else ""
        addition = proposal.content.strip() + "\n"
        if before and not before.endswith("\n"):
            after = before + "\n" + addition
        else:
            after = before + addition
        if before == after:
            raise ValueError("add_memory produced an empty change")
        target_path.write_text(after, encoding="utf-8")
    else:
        raise ValueError(f"Unsupported change_type: {proposal.change_type!r}")

    write_candidate_record(out_dir, proposal, before, after)
    return out_dir
