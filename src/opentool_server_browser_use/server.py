import asyncio
import json
import logging
import os
import sys
from pathlib import Path
from threading import Lock, Thread
from urllib.parse import urlsplit

from jsonschema import Draft202012Validator
from opentool_python.json_loader import OpenToolJsonLoader
from opentool_python.opentool_server import (
    CLI_ARGUMENT_HOST,
    CLI_ARGUMENT_TAG,
    CliArguments,
    CliTool,
    OpenToolServer,
)

from .sessions import Sessions

logger = logging.getLogger(__name__)

ERROR_MESSAGES = {
    "FUNCTION_NOT_SUPPORTED": "Use a function listed by /opentool/load.",
    "INVALID_ARGUMENTS": "Check the function parameters in /opentool/load.",
    "SERVER_STOPPING": "The browser service is stopping. Reconnect after it restarts.",
    "SESSION_NOT_FOUND": "Call navigate with the same sessionId to create a session, or call start and use its returned sessionId.",
    "STALE_ELEMENT": "Call getState, then use an elementId from that response.",
    "PROFILE_NOT_FOUND": "Choose a profile directory under BROWSER_PROFILE_ROOT, or omit profile.",
    "PROFILE_IN_USE": "Stop the session using this profile, or choose another profile.",
    "PAGE_NOT_FOUND": "Call navigate to open a page before this operation.",
    "TIMEOUT": "Call stop to release this session, then navigate to create a new session.",
}


class BrowserTool(CliTool):
    def __init__(self):
        description = Path(__file__).with_name("opentool.json").read_text(encoding="utf-8")
        self.description = OpenToolJsonLoader().load(description)
        self.validators = {}
        for function in json.loads(description)["functions"]:
            parameters = function["parameters"]
            self.validators[function["name"]] = Draft202012Validator({
                "type": "object",
                "properties": {p["name"]: p["schema"] for p in parameters},
                "required": [p["name"] for p in parameters if p["required"]],
                "additionalProperties": False,
            })
        root = os.environ.get("BROWSER_PROFILE_ROOT")
        self.sessions = Sessions(Path(root).resolve() if root else None)
        self.lifecycle = Lock()
        self.loop = None

    def init(self):
        self.loop = asyncio.new_event_loop()
        self.thread = Thread(target=self.loop.run_forever, name="browser-loop")
        self.thread.start()
        asyncio.run_coroutine_threadsafe(self._start_reaper(), self.loop).result()

    async def _start_reaper(self):
        self.reaper = asyncio.create_task(self.sessions.reap())

    def init_args(self, args):
        args.setdefault(CLI_ARGUMENT_HOST, "127.0.0.1")
        args.setdefault(CLI_ARGUMENT_TAG, "0.1.2")
        return args

    def load(self):
        return self.description

    def call(self, name, arguments):
        try:
            return self._call(name, arguments)
        except ValueError as exc:
            code = str(exc).split(":", 1)[0]
            if code not in ERROR_MESSAGES:
                raise
            return {"error": {
                "code": code,
                "message": str(exc),
                "retryable": False,
                "recovery": ERROR_MESSAGES[code],
            }}

    def _call(self, name, arguments):
        validator = self.validators.get(name)
        if validator is None:
            raise ValueError("FUNCTION_NOT_SUPPORTED")
        params = {} if arguments is None else arguments
        if not validator.is_valid(params):
            raise ValueError("INVALID_ARGUMENTS")
        if name == "navigate":
            try:
                url = urlsplit(params["url"])
                if url.scheme not in {"http", "https"} or not url.hostname:
                    raise ValueError
            except ValueError:
                raise ValueError("INVALID_ARGUMENTS: url must be HTTP or HTTPS") from None

        with self.lifecycle:
            if self.loop is None:
                raise ValueError("SERVER_STOPPING")
            future = asyncio.run_coroutine_threadsafe(self.sessions.call(name, params), self.loop)
        try:
            return future.result()
        except TimeoutError:
            raise ValueError("TIMEOUT") from None
        except ValueError as exc:
            if str(exc) in {
                "SERVER_STOPPING", "SESSION_NOT_FOUND", "STALE_ELEMENT",
                "PROFILE_NOT_FOUND", "PROFILE_IN_USE", "PAGE_NOT_FOUND",
            }:
                raise
            logger.warning("Browser operation %s failed: %s", name, type(exc).__name__)
            raise RuntimeError("BROWSER_OPERATION_FAILED") from None
        except Exception as exc:
            logger.warning("Browser operation %s failed: %s", name, type(exc).__name__)
            raise RuntimeError("BROWSER_OPERATION_FAILED") from None

    def dispose(self):
        with self.lifecycle:
            loop = self.loop
            if loop is None:
                return
            self.loop = None
            try:
                asyncio.run_coroutine_threadsafe(self._shutdown(), loop).result()
            finally:
                loop.call_soon_threadsafe(loop.stop)
                self.thread.join()
                loop.run_until_complete(loop.shutdown_asyncgens())
                loop.close()

    async def _shutdown(self):
        self.reaper.cancel()
        await asyncio.gather(self.reaper, return_exceptions=True)
        await self.sessions.shutdown()


def main():
    args = sys.argv[1:]
    tool = BrowserTool()
    server = OpenToolServer(cli_tool=tool, cli_arguments=CliArguments(args))
    try:
        server.start()
    except KeyboardInterrupt:
        pass
    finally:
        tool.dispose()
