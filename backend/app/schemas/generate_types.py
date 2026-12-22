"""Generate the migrated subset of the public OpenAPI schemas for Vue."""

import argparse
import json
from pathlib import Path

OUTPUT = Path(__file__).resolve().parents[3] / "frontend/src/types/api.generated.ts"
ROOTS = {
    "CollectionOption", "DeletedResult", "ManualDouyinEmotionPayload", "ManualDouyinEmotionResult",
    "QualityHistory", "TaskSubmitResult", "TaskStatusResult", "ForexCollectResult",
    "VixOptionContractKline", "AshareOutlookReport", "VixOptionAnalysisReport", "Csi1000FuturesReport",
    "MacroEvidenceResponse", "MacroDashboard", "BankLiquidityDashboard",
}


def generate(document: dict) -> str:
    schemas = document["components"]["schemas"]
    pending = set(ROOTS)
    declarations = {}

    def render(schema):
        if "$ref" in schema:
            name = schema["$ref"].removeprefix("#/components/schemas/")
            pending.add(name)
            return name
        if "const" in schema:
            return json.dumps(schema["const"])
        if "enum" in schema:
            return " | ".join(map(json.dumps, schema["enum"]))
        if "anyOf" in schema:
            return " | ".join(render(part) for part in schema["anyOf"])
        kind = schema.get("type")
        if kind == "array":
            return f'Array<{render(schema["items"])}>'
        if kind == "object":
            extra = schema.get("additionalProperties")
            if not schema.get("properties"):
                value = render(extra) if isinstance(extra, dict) else "unknown"
                return f"Record<string, {value}>"
            lines = []
            for key, prop in schema["properties"].items():
                optional = "" if key in schema.get("required", []) else "?"
                lines.append(f"  {json.dumps(key)}{optional}: {render(prop)}")
            if extra is True:
                lines.append("  [key: string]: unknown")
            return "{\n" + "\n".join(lines) + "\n}"
        if kind in ("integer", "number"):
            return "number"
        if kind in ("boolean", "string", "null"):
            return kind
        if set(schema) <= {"title", "description"}:
            return "unknown"
        raise ValueError(f"Unsupported OpenAPI type {schema!r}")

    while pending:
        name = pending.pop()
        if name not in declarations:
            declarations[name] = f"export type {name} = {render(schemas[name])}"
    header = "// Generated from FIT OpenAPI. Run python -m app.schemas.generate_types in backend."
    return "\n\n".join([header, *(declarations[name] for name in sorted(declarations))]) + "\n"


def main():
    from app.main import app

    parser = argparse.ArgumentParser()
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    content = generate(app.openapi())
    if args.check:
        if not OUTPUT.exists() or content != OUTPUT.read_text(encoding="utf-8"):
            raise SystemExit("Run python -m app.schemas.generate_types to refresh frontend types")
    else:
        OUTPUT.write_text(content, encoding="utf-8")


if __name__ == "__main__":
    main()
