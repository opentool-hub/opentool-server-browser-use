import asyncio
import json
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

from jsonschema import Draft202012Validator

from opentool_server_browser_use import sessions
from opentool_server_browser_use.server import BrowserTool


class SessionTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.browser_patch = patch.object(sessions, "BrowserSession")
        self.browser_factory = self.browser_patch.start()
        self.browser = self.browser_factory.return_value
        self.browser.start = AsyncMock()
        self.browser.kill = AsyncMock()
        self.navigate = AsyncMock(return_value={
            "url": "http://localhost/", "title": "Test", "dom": "Test", "elements": [],
        })
        self.operation_patch = patch.dict(sessions.OPERATIONS, {"navigate": self.navigate})
        self.operation_patch.start()
        self.manager = sessions.Sessions(None)

    async def asyncTearDown(self):
        await self.manager.shutdown()
        self.operation_patch.stop()
        self.browser_patch.stop()

    async def test_default_session_is_created_and_reused(self):
        first = await self.manager.call("navigate", {"url": "http://localhost/"})
        second = await self.manager.call("navigate", {"url": "http://localhost/next"})
        self.assertEqual(first["sessionId"], "default")
        self.assertEqual(second["sessionId"], first["sessionId"])
        self.browser.start.assert_awaited_once()
        self.assertEqual(await self.manager.call("stop", {}), {"closed": True})
        self.assertEqual(await self.manager.call("stop", {}), {"closed": True})

    async def test_custom_session_can_be_recreated_after_stop(self):
        params = {"sessionId": "agentos2", "url": "http://localhost/"}
        self.assertEqual((await self.manager.call("navigate", params))["sessionId"], "agentos2")
        await self.manager.call("stop", {"sessionId": "agentos2"})
        await self.manager.call("navigate", params)
        self.assertEqual(self.browser.start.await_count, 2)
        self.assertNotIn("agentos2", self.manager.closed)

    async def test_concurrent_navigation_starts_only_one_browser(self):
        entered, release = asyncio.Event(), asyncio.Event()

        async def slow_start():
            entered.set()
            await release.wait()

        self.browser.start.side_effect = slow_start
        params = {"sessionId": "agentos2", "url": "http://localhost/"}
        first = asyncio.create_task(self.manager.call("navigate", params))
        await entered.wait()
        second = asyncio.create_task(self.manager.call("navigate", params))
        await asyncio.sleep(0)
        self.assertEqual(self.browser_factory.call_count, 1)
        self.navigate.assert_not_awaited()
        release.set()
        await asyncio.gather(first, second)
        self.assertEqual(self.navigate.await_count, 2)

    async def test_other_operations_do_not_create_missing_sessions(self):
        for name in ("click", "getState", "stop", "screenshot", "evaluate"):
            with self.subTest(name=name):
                with self.assertRaisesRegex(ValueError, "SESSION_NOT_FOUND"):
                    await self.manager.call(name, {})
        self.browser_factory.assert_not_called()

    async def test_explicit_start_remains_isolated(self):
        explicit = await self.manager.call("start", {"headless": False})
        default = await self.manager.call("navigate", {"url": "http://localhost/"})
        self.assertNotEqual(explicit["sessionId"], default["sessionId"])
        await self.manager.call("navigate", {
            "sessionId": explicit["sessionId"], "url": "http://localhost/",
        })
        self.assertEqual(self.browser_factory.call_count, 2)
        self.assertFalse(self.browser_factory.call_args_list[0].kwargs["headless"])

    async def test_failed_start_is_cleaned_up_and_can_be_retried(self):
        self.browser.start.side_effect = RuntimeError("startup failed")
        with self.assertRaisesRegex(RuntimeError, "startup failed"):
            await self.manager.call("navigate", {"url": "http://localhost/"})
        self.assertFalse(self.manager.active)
        self.browser.kill.assert_awaited_once()
        self.browser.start.side_effect = None
        await self.manager.call("navigate", {"url": "http://localhost/"})
        self.assertIn("default", self.manager.active)


class ToolTests(unittest.TestCase):
    def setUp(self):
        self.tool = BrowserTool()
        self.tool.init()
        self.description = json.loads(Path(sessions.__file__).with_name("opentool.json").read_text())

    def tearDown(self):
        self.tool.dispose()

    def assert_result_schema(self, name, result):
        function = next(f for f in self.description["functions"] if f["name"] == name)
        Draft202012Validator(function["return"]["schema"]).validate(result)

    def test_missing_session_returns_recoverable_result(self):
        result = self.tool.call("getState", {})
        self.assertEqual(result["error"]["code"], "SESSION_NOT_FOUND")
        self.assertIn("navigate", result["error"]["recovery"])
        self.assert_result_schema("getState", result)

    def test_invalid_navigation_does_not_start_browser(self):
        for params in ({"url": "file:///tmp/test"}, {"url": "http://localhost/", "sessionId": ""}):
            result = self.tool.call("navigate", params)
            self.assertEqual(result["error"]["code"], "INVALID_ARGUMENTS")
            self.assert_result_schema("navigate", result)
        self.assertFalse(self.tool.sessions.active)

    def test_navigation_schema_and_default_followup(self):
        async def fake_call(name, params):
            return {"sessionId": "default", "url": params["url"], "title": "Test", "dom": "", "elements": []}

        with patch.object(self.tool.sessions, "call", side_effect=fake_call):
            result = self.tool.call("navigate", {"url": "http://localhost/"})
        self.assert_result_schema("navigate", result)
        for validator in self.tool.validators.values():
            self.assertNotIn("sessionId", validator.schema["required"])


if __name__ == "__main__":
    unittest.main()
