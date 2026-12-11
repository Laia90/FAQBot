from abc import ABC, abstractmethod
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from app.adapters.providers.decision_model.models import DecisionResult


class DecisionProvider(ABC):

    @abstractmethod
    async def decide(
        self,
        query: str,
        questions: dict[str, str],
        choices: dict[str, list[str]],
    ) -> dict[str, "DecisionResult"]:
        """
        Evaluates a state (query) against a set of questions in ONE request.
        Each question carries its own instruction (question text) and its own
        choice set (keyed by question name). Returns per question a result
        mapping that question's choices to their probability score (0.0-1.0).
        """
        pass