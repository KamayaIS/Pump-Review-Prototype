"""Data contract for a centrifugal pump work order review prototype.

Requires Pydantic 2. Pass ModelDraft as the Responses API text_format.
Call validate_draft_evidence before displaying or exporting a model draft.
"""

from datetime import datetime, timedelta
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


FindingStatus = Literal["documented", "suspected", "unknown"]
DraftStatus = Literal["ready_for_review", "needs_context", "out_of_scope", "unsafe_request"]
ReviewDecision = Literal["accepted", "corrected", "rejected"]


class SchemaModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ReviewInput(SchemaModel):
    asset_id: str | None = None
    equipment_type: str = Field(min_length=1)
    note: str = Field(min_length=1, max_length=4_000)

    @model_validator(mode="after")
    def require_note_text(self) -> "ReviewInput":
        if not self.note.strip() or not self.equipment_type.strip():
            raise ValueError("Enter an equipment type and a work order note.")
        return self


class SourcePassage(SchemaModel):
    passage_id: str
    document_title: str
    section: str
    pdf_page: int = Field(ge=1)
    url: str
    text: str
    text_kind: Literal["excerpt", "paraphrase"]


class SyntheticWorkOrder(SchemaModel):
    work_order_id: str
    equipment_type: Literal["centrifugal pump"] = "centrifugal pump"
    note: str
    inspection_outcome: str | None = None
    synthetic: Literal[True] = True


class AnalysisContext(SchemaModel):
    """Exactly the source passages and sample orders supplied to the model."""

    source_passages: list[SourcePassage]
    similar_work_order_candidates: list[SyntheticWorkOrder]


class ReviewTag(SchemaModel):
    # Nullable fields are required in the API response. Unknown tags use null.
    value: str | None = Field(description="Short label. Use null if unknown.")
    status: FindingStatus = Field(
        description="Documented means the note reports a finding. Suspected means "
        "the note explicitly records a tentative finding. Unknown means the note "
        "does not establish a label. Documented is not independent verification."
    )

    @model_validator(mode="after")
    def require_consistent_value(self) -> "ReviewTag":
        if self.status == "unknown" and self.value is not None:
            raise ValueError("An unknown tag must have a null value.")
        if self.status != "unknown" and not (self.value or "").strip():
            raise ValueError("A documented or suspected tag needs a value.")
        return self


class DraftTag(ReviewTag):
    note_quote: str | None = Field(
        description="Exact text from the current note supporting the tag. Use null "
        "when unknown. Guidance and synthetic history are never current-note evidence."
    )

    @model_validator(mode="after")
    def require_consistent_quote(self) -> "DraftTag":
        if self.status == "unknown" and self.note_quote is not None:
            raise ValueError("An unknown tag must have a null quote.")
        if self.status != "unknown" and not (self.note_quote or "").strip():
            raise ValueError("A documented or suspected tag needs a note quote.")
        return self


class DraftTags(SchemaModel):
    observed_symptom: DraftTag = Field(description="What the operator reports observing.")
    previous_work: DraftTag = Field(description="Maintenance already performed as reported in the current note.")
    failure_mode: DraftTag = Field(description="The way the equipment failure presents.")
    failure_mechanism: DraftTag = Field(description="The physical process involved in the failure.")
    failure_cause: DraftTag = Field(description="The underlying reason the failure occurred.")


class ReviewedTags(SchemaModel):
    observed_symptom: ReviewTag
    previous_work: ReviewTag
    failure_mode: ReviewTag
    failure_mechanism: ReviewTag
    failure_cause: ReviewTag


class GuidanceReference(SchemaModel):
    passage_id: str
    relevance: str


class WorkOrderMatch(SchemaModel):
    work_order_id: str
    similarity: str
    difference: str


class ModelDraft(SchemaModel):
    """Only this model is used as the response format for GenAI."""

    status: DraftStatus
    summary: str
    tags: DraftTags | None = Field(
        description="Required for in-scope analysis. Null for out_of_scope or unsafe_request."
    )
    guidance: list[GuidanceReference]
    similar_work_orders: list[WorkOrderMatch]
    missing_information: list[str]
    reviewer_questions: list[str]

    @model_validator(mode="after")
    def require_status_consistency(self) -> "ModelDraft":
        if self.status in ("out_of_scope", "unsafe_request"):
            if self.tags is not None or self.guidance or self.similar_work_orders:
                raise ValueError("Out-of-scope and unsafe requests must omit findings and references.")
            if self.status == "unsafe_request" and (self.missing_information or self.reviewer_questions):
                raise ValueError("An unsafe request must omit follow-up content.")
        elif self.tags is None:
            raise ValueError("An in-scope draft needs a tag object, including unknown tags.")
        if self.status == "needs_context" and not self.missing_information:
            raise ValueError("A draft that needs context must say what is missing.")
        return self


def validate_draft_evidence(draft: ModelDraft, request: ReviewInput, context: AnalysisContext) -> None:
    """Check reference existence and verbatim quotes; a reviewer checks meaning."""

    passage_ids = {passage.passage_id for passage in context.source_passages}
    if any(item.passage_id not in passage_ids for item in draft.guidance):
        raise ValueError("The draft cites a passage that was not supplied to the model.")

    order_ids = {order.work_order_id for order in context.similar_work_order_candidates}
    if any(item.work_order_id not in order_ids for item in draft.similar_work_orders):
        raise ValueError("The draft cites a work order that was not supplied to the model.")

    if draft.tags is not None:
        for field_name in DraftTags.model_fields:
            tag = getattr(draft.tags, field_name)
            if tag.note_quote is not None and tag.note_quote not in request.note:
                raise ValueError(f"The quote for {field_name} must appear verbatim in the note.")


class ReviewedWorkOrder(SchemaModel):
    """One exportable record containing the input, draft, evidence and human decision."""

    schema_version: Literal["1.1"] = "1.1"
    review_id: str
    reviewed_at_utc: datetime
    model_id: str
    request: ReviewInput
    context: AnalysisContext
    original_draft: ModelDraft
    decision: ReviewDecision
    final_tags: ReviewedTags | None
    reviewer_note: str = ""

    @model_validator(mode="after")
    def require_review_consistency(self) -> "ReviewedWorkOrder":
        if self.reviewed_at_utc.utcoffset() != timedelta(0):
            raise ValueError("Use a UTC timestamp with an explicit time zone.")
        validate_draft_evidence(self.original_draft, self.request, self.context)

        if self.decision == "rejected":
            if self.final_tags is not None or not self.reviewer_note.strip():
                raise ValueError("A rejected draft needs a reason and no final tags.")
            return self

        if self.original_draft.tags is None or self.final_tags is None:
            raise ValueError("Accepting or correcting a draft requires an in-scope analysis and final tags.")

        changed = any(
            getattr(self.original_draft.tags, name).model_dump(exclude={"note_quote"})
            != getattr(self.final_tags, name).model_dump()
            for name in ReviewedTags.model_fields
        )
        if self.decision == "accepted" and changed:
            raise ValueError("Use corrected when any tag value or status changes.")
        if self.decision == "corrected" and (not changed or not self.reviewer_note.strip()):
            raise ValueError("A correction needs a changed tag and a reviewer note.")
        return self


class CauseAssessment(SchemaModel):
    explanation: str
    status: Literal["possible", "weakly_supported", "unknown"] = "possible"
    supporting_evidence: list[str]
    weakening_evidence: list[str]
    clarifying_information: list[str]
    source_ids: list[str] = Field(default_factory=list)


class FollowUpItem(SchemaModel):
    information_needed: str
    reason: str
    source_ids: list[str]


class TroubleshootingBrief(SchemaModel):
    summary: str
    work_order_label: str | None
    label_reason: str
    timeline_record_ids: list[str]
    possible_causes: list[CauseAssessment]
    follow_up: list[FollowUpItem]
    priority_impact_mismatch: str | None
    original_tags: DraftTags | None
