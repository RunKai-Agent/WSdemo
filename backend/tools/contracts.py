from typing import Any, Literal
from pydantic import BaseModel, Field

class ToolResult(BaseModel):
 status: Literal['ok','partial','needs_input','error']
 tool: str
 version: str='1.0.0'
 inputs: dict[str,Any]=Field(default_factory=dict)
 material_revision: int=0
 metrics: dict[str,Any]=Field(default_factory=dict)
 evidence_ids: list[str]=Field(default_factory=list)
 findings_candidates: list[dict[str,Any]]=Field(default_factory=list)
 exclusions: list[dict[str,Any]]=Field(default_factory=list)
 coverage: dict[str,Any]=Field(default_factory=dict)
 warnings: list[str]=Field(default_factory=list)

 contract: dict[str,Any]=Field(default_factory=dict)
