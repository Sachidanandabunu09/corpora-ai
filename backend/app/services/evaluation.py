import json
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from app.domain.ports import SearchHit

ROLE_SETS = {
    "employee": ["employee"],
    "manager": ["employee", "manager"],
    "hr_staff": ["employee", "hr_staff"],
    "it_support": ["employee", "it_support"],
}


@dataclass
class RetrievalScores:
    questions: int = 0
    found_in_top_k: int = 0
    reciprocal_rank_sum: float = 0.0
    misses: list[str] = field(default_factory=list)

    @property
    def recall(self) -> float:
        return self.found_in_top_k / self.questions if self.questions else 0.0

    @property
    def mrr(self) -> float:
        return self.reciprocal_rank_sum / self.questions if self.questions else 0.0


def load_questions(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line]


def evaluate_retrieval(
    questions: list[dict], search: Callable[[str, list[str]], list[SearchHit]]
) -> RetrievalScores:
    """Recall@k and mean reciprocal rank over questions that have a source document."""
    scores = RetrievalScores()
    for item in questions:
        if item["source"] is None:
            continue
        scores.questions += 1
        hits = search(item["question"], ROLE_SETS[item["role"]])
        paths = [hit.metadata["source_path"] for hit in hits]
        rank = next(
            (i + 1 for i, p in enumerate(paths) if p.endswith(f"/{item['source']}.md")), None
        )
        if rank:
            scores.found_in_top_k += 1
            scores.reciprocal_rank_sum += 1 / rank
        else:
            scores.misses.append(f"{item['id']} ({item['role']}): {item['question']}")
    return scores
