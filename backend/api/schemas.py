"""Request/response models for the FastAPI surface."""

from pydantic import BaseModel


class SearchBody(BaseModel):
    query: str = ""
    resource_type: str | None = None
    date_from: str | None = None
    date_to: str | None = None
