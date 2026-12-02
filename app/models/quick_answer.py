from pydantic import BaseModel


class QuickAnswer(BaseModel):
    """Structured result of the quick path for channel formatting.

    ``accepted=False`` bedeutet: der Gate-Fallback (Standardtext) wurde
    zurückgegeben; alle Quellen-Felder sind dann leer.
    """

    answer: str
    accepted: bool = False
    entry_id: str = ""
    question: str = ""
    source: str = ""
    confidence: float = 0.0
