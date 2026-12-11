from pydantic import BaseModel

from app.core.models.faq import FAQEntry


class Document(BaseModel):
    id: str
    source: str


class TextDocument(Document):
    content: str


class DocumentChunk(BaseModel):
    id: str
    source: str
    chunk_index: int
    content: str


class FAQDocument(Document):
    entries: list[FAQEntry]
