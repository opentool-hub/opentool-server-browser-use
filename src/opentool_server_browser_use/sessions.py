import asyncio
import logging
from dataclasses import dataclass, field
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic
from uuid import uuid4

from browser_use.browser.session import BrowserSession

from .browser_adapter import BrowserAdapter

OPERATIONS = {
    "navigate": BrowserAdapter.navigate,
    "getState": BrowserAdapter.get_state,
    "click": BrowserAdapter.click,
    "type": BrowserAdapter.type,
    "scroll": BrowserAdapter.scroll,
    "screenshot": BrowserAdapter.screenshot,
    "evaluate": BrowserAdapter.evaluate,
}
IDLE_SECONDS = 900
OPERATION_SECONDS = 90
DEFAULT_SESSION_ID = "default"
logger = logging.getLogger(__name__)


@dataclass
class Session:
    adapter: BrowserAdapter
    profile: Path | None
    temporary_profile: TemporaryDirectory | None = None
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    last_used: float = field(default_factory=monotonic)
    closing: bool = False


class Sessions:
    def __init__(self, profile_root: Path | None):
        self.profile_root = profile_root
        self.active: dict[str, Session] = {}
        self.closed: dict[str, float] = {}
        self.shutting_down = False

    async def call(self, name, params):
        if self.shutting_down:
            raise ValueError("SERVER_STOPPING")
        if name == "start":
            return await self.start(**params)
        session_id = params.get("sessionId", DEFAULT_SESSION_ID)
        if name == "stop" and session_id in self.closed:
            return {"closed": True}
        session = self.active.get(session_id)
        if session is None and name == "navigate":
            await self.start(session_id=session_id)
            session = self.active[session_id]
        if session is None:
            raise ValueError("SESSION_NOT_FOUND")
        async with session.lock:
            if name == "stop":
                if self.active.get(session_id) is session:
                    await self.stop(session_id, session)
                return {"closed": True}
            if session.closing or self.active.get(session_id) is not session:
                raise ValueError("SESSION_NOT_FOUND")
            try:
                async with asyncio.timeout(OPERATION_SECONDS):
                    result = await OPERATIONS[name](
                        session.adapter, **{k: v for k, v in params.items() if k != "sessionId"}
                    )
                    if name == "navigate":
                        return {**result, "sessionId": session_id}
                    return result
            except TimeoutError:
                # An upstream event may still be running. Retire the session.
                session.closing = True
                raise
            finally:
                session.last_used = monotonic()

    async def start(self, headless=True, profile=None, *, session_id=None):
        path = None
        if profile is not None:
            if self.profile_root is None or not profile or Path(profile).name != profile:
                raise ValueError("PROFILE_NOT_FOUND")
            path = (self.profile_root / profile).resolve()
            if path.parent != self.profile_root or not path.is_dir():
                raise ValueError("PROFILE_NOT_FOUND")
            if any(session.profile == path for session in self.active.values()):
                raise ValueError("PROFILE_IN_USE")
        session_id = uuid4().hex if session_id is None else session_id
        temporary = TemporaryDirectory(prefix="opentool-browser-") if path is None else None
        try:
            browser = BrowserSession(
                headless=headless,
                user_data_dir=temporary.name if temporary else path,
            )
        except Exception:
            if temporary:
                temporary.cleanup()
            raise
        session = Session(BrowserAdapter(browser), path, temporary)
        async with session.lock:
            # Publish before awaiting startup so concurrent navigation to the
            # same ID waits on this session instead of launching another browser.
            self.active[session_id] = session
            self.closed.pop(session_id, None)
            try:
                async with asyncio.timeout(OPERATION_SECONDS):
                    await browser.start()
            except (Exception, asyncio.CancelledError):
                try:
                    await self.stop(session_id, session)
                except Exception:
                    logger.exception("Could not clean up failed browser startup")
                raise
            session.last_used = monotonic()
        return {"sessionId": session_id}

    async def stop(self, session_id, session):
        session.closing = True
        async with asyncio.timeout(OPERATION_SECONDS):
            await session.adapter.browser.kill()
        if session.temporary_profile is not None:
            session.temporary_profile.cleanup()
        self.active.pop(session_id, None)
        self.closed[session_id] = monotonic()

    async def reap(self):
        while True:
            await asyncio.sleep(30)
            cutoff = monotonic() - IDLE_SECONDS
            self.closed = {key: when for key, when in self.closed.items() if when > cutoff}
            for key, session in list(self.active.items()):
                if session.lock.locked() or (not session.closing and session.last_used > cutoff):
                    continue
                await self._close(key, session)

    async def _close(self, key, session):
        async with session.lock:
            if self.active.get(key) is session:
                try:
                    await self.stop(key, session)
                except Exception:
                    logger.exception("Could not close browser session %s", key)

    async def shutdown(self):
        self.shutting_down = True
        await asyncio.gather(*(self._close(key, session) for key, session in self.active.items()))
