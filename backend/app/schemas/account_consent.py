from pydantic import BaseModel, ConfigDict, Field, StrictBool

class DocumentDecision(BaseModel):
    model_config = ConfigDict(extra="forbid")
    version: str = Field(min_length=1, max_length=64)
    document_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    confirmed: StrictBool

class RegistrationConsents(BaseModel):
    model_config = ConfigDict(extra="forbid")
    generation: int = Field(gt=0)
    terms: DocumentDecision
    privacy: DocumentDecision
    research: DocumentDecision | None = None
