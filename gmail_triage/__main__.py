"""Command line: login, scan, serve, demo."""
import argparse
import logging
import re
import sys
import tempfile
import threading
import webbrowser
from logging.handlers import RotatingFileHandler
from pathlib import Path

from . import demo, gmail
from .agent import Agent
from .config import Config
from .errors import SetupError
from .server import DashboardServer
from .store import Store


def _set_up_logging(config: Config) -> None:
    config.data_dir.mkdir(parents=True, exist_ok=True)
    handlers: list[logging.Handler] = [
        RotatingFileHandler(config.log_file, maxBytes=1_000_000, backupCount=2, encoding="utf-8")
    ]
    if sys.stderr is not None:  # None under pythonw
        handlers.append(logging.StreamHandler())
    logging.basicConfig(format="%(asctime)s %(levelname)s %(message)s", handlers=handlers)
    logging.getLogger("gmail_triage").setLevel(logging.INFO)


def _serve(agent: Agent, port: int, open_browser: bool, is_demo: bool = False) -> int:
    try:
        server = DashboardServer(agent, port, demo=is_demo)
    except OSError as error:
        logging.getLogger("gmail_triage").error(
            "Port %d is not available; the agent may already be running (%s)", port, error)
        return 1
    if not is_demo:
        threading.Thread(target=agent.run_forever, daemon=True).start()
    url = f"http://127.0.0.1:{port}/"
    logging.getLogger("gmail_triage").info("Dashboard: %s", url)
    if open_browser:
        webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0


def _address(value: str) -> str:
    if not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", value):
        raise argparse.ArgumentTypeError(f"not an email address: {value!r}")
    return value


def _add_account(command: argparse.ArgumentParser) -> None:
    command.add_argument("--account", required=True, type=_address, metavar="ADDRESS",
                         help="the Gmail address to watch")


def main() -> int:
    parser = argparse.ArgumentParser(prog="python -m gmail_triage")
    commands = parser.add_subparsers(dest="command", required=True)
    login = commands.add_parser("login", help="connect Gmail (opens the browser)")
    login.add_argument("--credentials", type=Path, metavar="FILE",
                       help="Google client file (default: credentials.json in the data folder)")
    scan = commands.add_parser("scan", help="check the inbox once and exit")
    for command in (login, scan):
        _add_account(command)
    for name, text in (("serve", "run the dashboard and check on a schedule"),
                       ("demo", "show the dashboard with made-up emails")):
        command = commands.add_parser(name, help=text)
        command.add_argument("--no-browser", action="store_true")
        if name == "serve":
            _add_account(command)
    args = parser.parse_args()

    config = Config()
    if args.command == "demo":
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
            config.data_dir = Path(folder)
            store = Store(config.db_file)
            demo.fill(store)
            logging.basicConfig(level=logging.INFO, format="%(message)s")
            return _serve(Agent(config, store), config.port + 1, not args.no_browser, is_demo=True)

    config.account = args.account
    _set_up_logging(config)
    if args.command == "login":
        config.credentials = args.credentials
        try:
            print(f"Connected {gmail.login(config)}")
        except SetupError as error:
            print(error, file=sys.stderr)
            return 1
        return 0

    agent = Agent(config, Store(config.db_file))
    if args.command == "scan":
        return 0 if agent.scan() else 1
    return _serve(agent, config.port, not args.no_browser)


if __name__ == "__main__":
    sys.exit(main())
