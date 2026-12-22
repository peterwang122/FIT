"""Stable report fields plus version-specific evidence, kept verbatim in responses."""

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict
from typing_extensions import NotRequired, TypedDict


class AshareOutlookReport(BaseModel):
    model_config = ConfigDict(extra="allow")
    version: str
    title: str
    as_of_at: str
    market_date: str
    research_only: Literal[True]
    live: Literal[False]
    indexes: list[dict[str, Any]]
    sections: list[dict[str, Any]]
    summary: list[dict[str, Any]]
    sources: list[dict[str, Any]]
    provenance: dict[str, Any]


class VixOptionAnalysisReport(TypedDict):
    # Older offline reports have only the summary. Do not inject absent fields as null.
    __pydantic_config__ = ConfigDict(extra="allow")
    generated_at: NotRequired[str]
    methodology: NotRequired[dict[str, Any]]
    index_summaries: list[dict[str, Any]]
    events: NotRequired[list[dict[str, Any]]]
    top_combinations: NotRequired[list[dict[str, Any]]]


class FuturesRange(BaseModel):
    model_config = ConfigDict(extra="allow")
    start: str
    end: str


class Csi1000FuturesReport(TypedDict):
    __pydantic_config__ = ConfigDict(extra="allow")
    waves: list[dict[str, Any]]
    generated_at: NotRequired[str]
    title: NotRequired[str]
    data_range: NotRequired[FuturesRange]
    methodology: NotRequired[dict[str, Any]]
    sample: NotRequired[dict[str, Any]]
    index_candles: NotRequired[list[dict[str, Any]]]


class VixOptionContractCandle(BaseModel):
    trade_date: str
    open: float
    high: float
    low: float
    close: float
    volume: float | None
    turnover: float | None
    open_interest: float | None


class VixOptionContractKline(BaseModel):
    exchange: str
    contract_code: str
    underlying_code: str | None
    candles: list[VixOptionContractCandle]
