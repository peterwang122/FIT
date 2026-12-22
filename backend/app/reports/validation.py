from datetime import datetime

from .catalog import ASHARE, REGIME, Evidence, Report, evidence


def validate(spec: Report, payload: dict, *, publishing: bool = False) -> Evidence:
    try:
        if (not isinstance(payload, dict) or not isinstance(payload.get(spec.rows), list)
                or any(not isinstance(row, dict) for row in payload[spec.rows])
                or payload.get("research_only", True) is not True
                or payload.get("live", False) is not False
                or payload.get("model_approved", False) is not False):
            raise ValueError("Invalid structure or purpose")
        if spec == ASHARE:
            _validate_outlook(payload)
        info = evidence(spec, payload)
        if info.version is not None and not isinstance(info.version, str):
            raise ValueError("Invalid version")
        if info.as_of_at and info.data_end and info.data_end > info.as_of_at.date():
            raise ValueError("Data exceeds cutoff")
        if publishing:
            if not info.data_end or not (info.generated_at or info.as_of_at):
                raise ValueError("Undated report")
            if spec == REGIME and (
                not info.as_of_at or not payload[spec.rows]
                or payload[spec.rows][-1]["date"] != payload["target_date"]
                or any(row["date"] > payload["target_date"] for row in payload[spec.rows])
                or payload["research_only"] is not True or payload["model_approved"] is not False
            ):
                raise ValueError("Invalid daily evidence")
        return info
    except (KeyError, TypeError, ValueError, AttributeError, OverflowError) as exc:
        raise RuntimeError(f"{spec.title}格式无效") from exc


def _validate_outlook(payload: dict) -> None:
    if (not isinstance(payload, dict) or payload.get("research_only") is not True
            or payload.get("live") is not False):
        raise ValueError("Invalid report purpose")
    cutoff = datetime.fromisoformat(payload["as_of_at"])
    if cutoff.tzinfo is None or not payload["indexes"] or not payload["sections"]:
        raise ValueError("Missing dated evidence")
    if payload["market_date"] > cutoff.date().isoformat():
        raise ValueError("Future market date")
    financing = payload.get("financing")
    if financing and financing.get("availability_policy") == "previous_cn_trade_date":
        if financing["reference_trade_date"] != payload["market_date"]:
            raise ValueError("Financing reference date mismatch")
        if financing["source_date"] and financing["source_date"] >= financing["reference_trade_date"]:
            raise ValueError("Financing must use T-1 or earlier")
        if financing["available_at"] and datetime.fromisoformat(financing["available_at"]) > cutoff.replace(tzinfo=None):
            raise ValueError("Unreleased financing evidence")
    source_ids = {source["id"] for source in payload["sources"]}
    for section in payload["sections"]:
        for paragraph in section["paragraphs"]:
            if not set(paragraph["sources"]).issubset(source_ids):
                raise ValueError("Unknown source reference")
        for table in section.get("tables", []):
            if not table["columns"] or not all(isinstance(c, str) for c in table["columns"]):
                raise ValueError("Invalid evidence columns")
            if any(len(row) != len(table["columns"]) or not all(isinstance(cell, str) for cell in row)
                   for row in table["rows"]):
                raise ValueError("Invalid evidence cells")
    for index in payload["indexes"]:
        if index["source_date"] > payload["market_date"]:
            raise ValueError("Future index date")
        if any(c["date"] > index["source_date"] for c in index["candles"]):
            raise ValueError("Future chart data")
    history = payload.get("history_comparison")
    if history:
        if history["as_of_at"] != payload["as_of_at"].removesuffix("+08:00"):
            raise ValueError("Historical evidence cutoff mismatch")
        if any(p["date"] > payload["market_date"] for path in history["spring_2021"]["paths"] for p in path["points"]):
            raise ValueError("Future historical chart data")
        if any(c["end"] > payload["market_date"] for c in history["cases"]):
            raise ValueError("Future case endpoint")
    extensions = payload.get("extensions")
    if extensions:
        if extensions["as_of_at"] != payload["as_of_at"].removesuffix("+08:00"):
            raise ValueError("Extension evidence cutoff mismatch")
        if extensions["market_date"] != payload["market_date"]:
            raise ValueError("Extension market date mismatch")
        if any(r["date"] > payload["market_date"] for r in extensions["proxy_metrics"]):
            raise ValueError("Future proxy evidence")
        if any(r["available_at"] > extensions["as_of_at"] for r in extensions["monthly"]):
            raise ValueError("Unreleased monthly evidence")
    supplement = payload.get("supplement")
    if supplement:
        if (supplement["as_of_at"] != payload["as_of_at"].removesuffix("+08:00")
                or supplement["market_date"] != payload["market_date"]
                or supplement["research_only"] is not True):
            raise ValueError("Supplement cutoff mismatch")
        if any(r["date"] > payload["market_date"] for r in supplement["etf"]):
            raise ValueError("Future ETF evidence")
        if (supplement["ah"]["market_day"]["date"] > payload["market_date"]
                or supplement["ah"]["latest"]["date"] > cutoff.date().isoformat()):
            raise ValueError("Future AH evidence")
        if supplement["worldbank"]["published_date"] >= cutoff.date().isoformat():
            raise ValueError("Unreleased date-only commodity evidence")
        if any(r["published_at"] > supplement["as_of_at"] for r in supplement["policy_monthly"]):
            raise ValueError("Unreleased policy evidence")
        if any(r["retrieved_at"] > supplement["as_of_at"]
               or r["available_at"] > supplement["as_of_at"]
               or r["source_date"] > cutoff.date().isoformat()
               for r in supplement.get("global_refresh", [])):
            raise ValueError("Future global refresh evidence")
