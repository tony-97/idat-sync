"""Pure-Python WebView push transport via run_js and CustomEvent."""

from __future__ import annotations

import json
import logging
import threading
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    import asyncio
    from collections.abc import Callable

LOGGER = logging.getLogger(__name__)
_EVENT_STATE = "idat:state"
_EVENT_PROGRESS = "idat:progress"


def _format_event_script(event_name: str, payload_json: str) -> str:
    return (
        f"window.dispatchEvent(new CustomEvent({event_name!r},"
        f"{{detail:{payload_json}}}));void 0"
    )


@dataclass
class _BridgeState:
    state_dirty: bool = False
    pending_state: str | None = None
    pending_progress: dict[str, dict[str, Any]] = field(default_factory=dict)
    deferred: bool = False
    loaded: bool = False
    closed: bool = False


class WebViewBridge:
    """Push UI state and progress snapshots to a WebView window via CustomEvents."""

    def __init__(
        self,
        loop: asyncio.AbstractEventLoop,
        state_provider: Callable[[], dict[str, Any]],
        window: Any | None = None,  # noqa: ANN401
    ) -> None:
        """Bind the bridge to an asyncio loop, state provider, and optional window."""
        self._loop = loop
        self._state_provider = state_provider
        self.window = window
        self._cond = threading.Condition()
        self._state = _BridgeState()
        self._worker: threading.Thread | None = None

    def _ensure_worker_locked(self) -> None:
        if self._worker is None:
            self._worker = threading.Thread(
                target=self._worker_loop,
                name="webview-bridge",
                daemon=True,
            )
            self._worker.start()

    def start(self, *, defer_until_loaded: bool = False) -> None:
        """Start the background push worker and optionally gate on events.loaded."""
        with self._cond:
            if self._state.closed:
                return
            self._state.deferred = defer_until_loaded
            self._ensure_worker_locked()
            self._cond.notify_all()

    def mark_loaded(self) -> None:
        """Release any pre-loaded buffered pushes once the WebView DOM is ready."""
        with self._cond:
            self._state.loaded = True
            self._cond.notify_all()

    def close(self) -> None:
        """Drop pending pushes, ignore future pushes, and join the push worker."""
        with self._cond:
            self._state.closed = True
            self._state.state_dirty = False
            self._state.pending_state = None
            self._state.pending_progress.clear()
            worker = self._worker
            self._cond.notify_all()
        if worker is not None and worker is not threading.current_thread():
            worker.join(timeout=5)

    def _dispatch_sync(
        self,
        window: Any,  # noqa: ANN401
        event_name: str,
        payload_factory: Callable[[], dict[str, Any]],
    ) -> None:
        with self._cond:
            if self._state.closed:
                return
        self._run_js_safe(
            window, _format_event_script(event_name, json.dumps(payload_factory()))
        )

    def push_state(self) -> None:
        """Dispatch or coalesce a state snapshot on the ``idat:state`` CustomEvent."""
        window = self.window
        if window is None:
            return
        if not self._loop.is_running():
            self._dispatch_sync(window, _EVENT_STATE, self._state_provider)
            return
        with self._cond:
            if self._state.closed or self._state.state_dirty:
                return
            self._state.state_dirty = True
            self._ensure_worker_locked()
        try:
            self._loop.call_soon_threadsafe(self._flush_state_on_loop)
        except RuntimeError:
            with self._cond:
                self._state.state_dirty = False

    def _flush_state_on_loop(self) -> None:
        with self._cond:
            self._state.state_dirty = False
            if self._state.closed or self.window is None:
                return
        payload_json = json.dumps(self._state_provider())
        with self._cond:
            if self._state.closed:
                return
            self._state.pending_state = payload_json
            self._cond.notify_all()

    def push_progress(self, payload: dict[str, Any]) -> None:
        """Dispatch or batch a per-file progress map on ``idat:progress``."""
        window = self.window
        file_id = payload.get("id")
        if window is None or not isinstance(file_id, str) or not file_id:
            return
        if not self._loop.is_running():
            self._dispatch_sync(window, _EVENT_PROGRESS, lambda: {file_id: payload})
            return
        with self._cond:
            if self._state.closed:
                return
            self._state.pending_progress[file_id] = dict(payload)
            self._ensure_worker_locked()
            self._cond.notify_all()

    def _worker_ready(self) -> bool:
        if self._state.closed:
            return True
        if self._state.deferred and not self._state.loaded:
            return False
        return (
            bool(self._state.pending_progress) or self._state.pending_state is not None
        )

    def _worker_loop(self) -> None:
        while True:
            with self._cond:
                self._cond.wait_for(self._worker_ready)
                if self._state.closed:
                    return
                progress = dict(self._state.pending_progress)
                self._state.pending_progress.clear()
                state_json = self._state.pending_state
                self._state.pending_state = None
                window = self.window
            if window is None:
                continue
            if progress:
                self._run_js_safe(
                    window,
                    _format_event_script(_EVENT_PROGRESS, json.dumps(progress)),
                )
            if state_json is not None:
                self._run_js_safe(
                    window, _format_event_script(_EVENT_STATE, state_json)
                )

    def _run_js_safe(self, window: Any, script: str) -> None:  # noqa: ANN401
        try:
            window.run_js(script)
        except Exception:
            with self._cond:
                closing = self._state.closed
            if closing:
                LOGGER.debug("WebView run_js failed during shutdown", exc_info=True)
            else:
                LOGGER.warning("WebView run_js failed", exc_info=True)
