import argparse
import plistlib
import subprocess
import sys
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[1]
BACKEND_ROOT = REPO_ROOT / "backend"
FRONTEND_ROOT = REPO_ROOT / "frontend"
PYTHON = Path(sys.executable)
CONDA = Path("/Users/wanghequan/miniconda3/bin/conda")
NODE = Path("/Users/wanghequan/miniconda3/envs/FIT/bin/node")
NPM = Path("/Users/wanghequan/miniconda3/envs/FIT/bin/npm")
NPM_CLI = Path("/Users/wanghequan/miniconda3/envs/FIT/lib/node_modules/npm/bin/npm-cli.js")
WAIT_FOR_TCP = REPO_ROOT / "scripts" / "wait_for_tcp.py"
LAUNCH_AGENTS = Path.home() / "Library" / "LaunchAgents"

sys.path.insert(0, str(BACKEND_ROOT))
from app.workers.queues import WORKERS, worker_command  # noqa: E402


def wait_for_tcp(endpoints: list[str], command: list[str]) -> list[str]:
    return [
        str(PYTHON),
        str(WAIT_FOR_TCP),
        "--timeout",
        "900",
        *endpoints,
        "--",
        *command,
    ]


SERVICES = {
    "api": {
        "label": "com.fit.api",
        "args": wait_for_tcp(
            ["127.0.0.1:3306", "127.0.0.1:6379"],
            [str(PYTHON), "-m", "uvicorn", "app.main:app", "--port", "8000"],
        ),
        "cwd": BACKEND_ROOT,
    },
    **{
        name: {
            "label": f"com.fit.{name.replace('_', '-')}",
            "args": wait_for_tcp(
                ["127.0.0.1:3306", "127.0.0.1:6379"],
                worker_command(str(PYTHON), name),
            ),
            "cwd": BACKEND_ROOT,
        }
        for name in WORKERS
    },
    "beat": {
        "label": "com.fit.beat",
        "args": wait_for_tcp(
            ["127.0.0.1:3306", "127.0.0.1:6379"],
            [
                str(PYTHON),
                "-m",
                "celery",
                "-A",
                "app.workers.celery_app",
                "beat",
                "--loglevel=info",
            ],
        ),
        "cwd": BACKEND_ROOT,
    },
    "frontend": {
        "label": "com.fit.frontend",
        "args": wait_for_tcp(
            ["127.0.0.1:8000"],
            [str(NODE), str(NPM_CLI), "run", "dev", "--", "--host", "0.0.0.0", "--port", "5173"],
        ),
        "cwd": FRONTEND_ROOT,
    },
}


def plist_payload(name: str, service: dict) -> dict:
    log_dir = REPO_ROOT / "runtime" / "logs"
    log_dir.mkdir(parents=True, exist_ok=True)
    return {
        "Label": service["label"],
        "ProgramArguments": service["args"],
        "WorkingDirectory": str(service["cwd"]),
        "RunAtLoad": True,
        "KeepAlive": True,
        "StandardOutPath": str(log_dir / f"{name}.out.log"),
        "StandardErrorPath": str(log_dir / f"{name}.err.log"),
        "EnvironmentVariables": {
            "PYTHONUNBUFFERED": "1",
            "PATH": "/Users/wanghequan/miniconda3/envs/FIT/bin:/Users/wanghequan/miniconda3/bin:"
            "/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin",
        },
    }


def install(service_name: str, *, write_only: bool = False) -> Path:
    service = SERVICES[service_name]
    LAUNCH_AGENTS.mkdir(parents=True, exist_ok=True)
    plist_path = LAUNCH_AGENTS / f"{service['label']}.plist"
    with plist_path.open("wb") as file:
        plistlib.dump(plist_payload(service_name, service), file)
    if not write_only:
        subprocess.run(["launchctl", "unload", str(plist_path)], check=False)
        subprocess.run(["launchctl", "load", str(plist_path)], check=True)
    return plist_path


def main() -> int:
    parser = argparse.ArgumentParser(description="Install macOS launchd services for FIT.")
    parser.add_argument(
        "--write-only",
        action="store_true",
        help="Write plist files without reloading services.",
    )
    parser.add_argument(
        "services", nargs="*", metavar="SERVICE",
        help="Services to install. With --write-only, omit for all. Choices: " + ", ".join(SERVICES),
    )
    args = parser.parse_args()
    if not args.services and not args.write_only:
        parser.error("Select services to reload, or use --write-only to generate all plists.")
    unknown = set(args.services).difference(SERVICES)
    if unknown:
        parser.error("Unknown services: " + ", ".join(sorted(unknown)))
    for service_name in dict.fromkeys(args.services or SERVICES):
        plist_path = install(service_name, write_only=args.write_only)
        action = "wrote" if args.write_only else "installed"
        print(f"{action} {service_name}: {plist_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
