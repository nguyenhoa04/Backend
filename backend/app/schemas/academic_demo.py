from uuid import UUID
from pydantic import BaseModel, ConfigDict, StrictBool
from app.schemas.account_consent import DocumentDecision


class DemoAcknowledgements(BaseModel):
    model_config = ConfigDict(extra="forbid")
    instance_id: UUID
    terms: DocumentDecision
    privacy: DocumentDecision
    purchase: DocumentDecision
    # A demo preference, NOT permission for real research data processing.
    research_optional: StrictBool = False
