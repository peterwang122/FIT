"""Report identity and evidence boundaries, independent of HTTP and the database."""

from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[3]
RUNTIME = ROOT / "runtime/reports"
SHANGHAI = ZoneInfo("Asia/Shanghai")


@dataclass(frozen=True)
class Report:
    name: str
    title: str
    path: Path
    rows: str


ASHARE = Report("ashare", "A股市场展望研究", ROOT / "docs/research/ashare_outlook_2026-10-04.json", "indexes")
VIX = Report("vix", "VIX期权研究报告", RUNTIME / "vix_option_analysis/report.json", "index_summaries")
FUTURES = Report("futures", "中证1000股指期货研究报告", RUNTIME / "csi1000_futures_analysis/report.json", "waves")
REGIME = Report("regime", "市场环境研究", RUNTIME / "market_regime/lightweight.json", "daily_points")
CATALOG = (ASHARE, VIX, FUTURES, REGIME)


def local_time(value: str | None) -> datetime | None:
    if value is None:
        return None
    dt = datetime.fromisoformat(value)
    return dt.astimezone(SHANGHAI) if dt.tzinfo else dt.replace(tzinfo=SHANGHAI)


@dataclass(frozen=True)
class Evidence:
    data_end: date | None
    as_of_at: datetime | None
    generated_at: datetime | None
    version: str | None

    def order(self) -> tuple:
        earliest = datetime.min.replace(tzinfo=SHANGHAI)
        # The dated outlook uses -vN editorial revisions with the same evidence cutoff.
        revision = (self.version or "").rpartition("-v")[2]
        return (self.data_end or date.min, self.as_of_at or earliest, self.generated_at or earliest,
                int(revision) if revision.isdecimal() else 0)


def evidence(spec: Report, payload: dict) -> Evidence:
    if spec == VIX:
        # The legacy VIX report records the last signal, not the vendor's coverage date.
        end = max((local_time(row["data_end"]).date() for row in payload[spec.rows]
                   if row.get("data_end")), default=None)
    else:
        raw = (payload.get("data_range", {}).get("end") if spec == FUTURES else
               payload.get("market_date" if spec == ASHARE else "target_date"))
        end = date.fromisoformat(raw) if raw is not None else None
    return Evidence(end, local_time(payload.get("as_of_at")), local_time(payload.get("generated_at")),
                    payload.get("version") or payload.get("schema_version"))
