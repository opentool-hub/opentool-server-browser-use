import base64
import json
from dataclasses import dataclass, field
from uuid import uuid4

from browser_use.browser.events import ClickElementEvent, ScrollEvent, TypeTextEvent
from browser_use.browser.session import BrowserSession
from browser_use.dom.views import EnhancedDOMTreeNode


@dataclass
class BrowserAdapter:
    browser: BrowserSession
    nodes: dict[str, EnhancedDOMTreeNode] = field(default_factory=dict)

    async def get_state(self):
        self.nodes.clear()
        state = await self.browser.get_browser_state_summary(include_screenshot=False)
        elements = []
        snapshot = uuid4().hex
        for index, node in state.dom_state.selector_map.items():
            element_id = f"{snapshot}:{index}"
            self.nodes[element_id] = node
            elements.append({
                "elementId": element_id,
                "index": index,
                "tag": node.tag_name,
                "text": node.get_meaningful_text_for_llm(),
            })
        return {
            "url": state.url,
            "title": state.title,
            "dom": state.dom_state.llm_representation(),
            "elements": elements,
        }

    async def navigate(self, url):
        self.nodes.clear()
        await self.browser.navigate_to(url)
        return await self.get_state()

    def _node(self, element_id):
        node = self.nodes.get(element_id)
        if node is None:
            raise ValueError("STALE_ELEMENT")
        return node

    async def _dispatch(self, event):
        self.nodes.clear()
        pending = self.browser.event_bus.dispatch(event)
        await pending
        await pending.event_result(raise_if_any=True, raise_if_none=False)
        return {"ok": True}

    async def click(self, elementId):
        return await self._dispatch(ClickElementEvent(node=self._node(elementId)))

    async def type(self, elementId, text):
        return await self._dispatch(TypeTextEvent(node=self._node(elementId), text=text))

    async def scroll(self, direction, amount):
        return await self._dispatch(ScrollEvent(direction=direction, amount=amount))

    async def screenshot(self):
        data = await self.browser.take_screenshot()
        return {"mimeType": "image/png", "data": base64.b64encode(data).decode("ascii")}

    async def evaluate(self, script):
        self.nodes.clear()
        page = await self.browser.get_current_page()
        if page is None:
            raise ValueError("PAGE_NOT_FOUND")
        result = await page.evaluate(
            "() => Promise.resolve((" + script + ")()).then(value => JSON.stringify(value ?? null))"
        )
        json.loads(result)
        return {"valueJson": result}
