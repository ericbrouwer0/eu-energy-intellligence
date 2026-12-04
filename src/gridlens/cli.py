import argparse
import json
import logging
from datetime import date, timedelta

from gridlens.config import Settings


def main():
    parser = argparse.ArgumentParser(prog="gridlens")
    sub = parser.add_subparsers(dest="command", required=True)
    for name in ["seed", "sync", "status", "serve", "schedule"]:
        sub.add_parser(name)
    back = sub.add_parser("backfill")
    back.add_argument("--start", type=date.fromisoformat)
    back.add_argument("--end", type=date.fromisoformat)
    mcp = sub.add_parser("mcp")
    mcp.add_argument("--transport", choices=["stdio", "streamable-http"], default="stdio")
    args = parser.parse_args()
    settings = Settings()
    logging.basicConfig(level=settings.log_level, format="%(message)s")
    if args.command == "seed":
        from gridlens.demo.seed import seed

        seed(settings)
    elif args.command == "backfill":
        from gridlens.ingestion.pipeline import backfill

        end = args.end or date.today() - timedelta(days=1)
        backfill(settings, args.start or end - timedelta(days=settings.backfill_days - 1), end)
    elif args.command == "sync":
        from gridlens.ingestion.pipeline import sync

        sync(settings)
    elif args.command == "schedule":
        import time

        from gridlens.ingestion.pipeline import sync

        if settings.data_mode != "live":
            parser.error("Scheduled ingestion requires live mode")
        while True:
            try:
                sync(settings)
            except Exception as error:
                logging.error(
                    json.dumps(
                        {"event": "scheduled_sync_failed", "error_type": type(error).__name__}
                    )
                )
            time.sleep(settings.sync_frequency_seconds)
    elif args.command == "status":
        from gridlens.analytics.queries import Analytics

        print(json.dumps(Analytics(settings).freshness(), default=str, indent=2))
    elif args.command == "mcp" and args.transport == "stdio":
        from gridlens.mcp.server import create_mcp

        create_mcp(settings).run(transport="stdio")
    else:
        import uvicorn

        from gridlens.web.app import create_app

        if settings.data_mode == "synthetic" and not (settings.data_dir / "manifest.json").exists():
            from gridlens.demo.seed import seed

            seed(settings)
        uvicorn.run(create_app(settings), host=settings.host, port=settings.port)
