"""Unit tests for WebViewBridge transport, coalescing, and JsApi concurrency."""

from __future__ import annotations

import asyncio
import json
import logging
import sys
import tempfile
import threading
import types
import unittest
import warnings
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock, patch

from idat_sync.config import SyncConfig
from idat_sync.ui import app as app_module
from idat_sync.ui import js_api as js_api_module
from idat_sync.ui.bridge import WebViewBridge
from idat_sync.ui.sync_frame import SyncFrame
from tests.ui_helpers import make_test_main_app

_FAKE_WEBVIEW = types.SimpleNamespace(FileDialog=types.SimpleNamespace(FOLDER=20))


def _parse_custom_event_script(script: str) -> tuple[str, Any]:
    """Extract (event_name, detail) from a WebViewBridge run_js script."""
    prefix = "window.dispatchEvent(new CustomEvent("
    suffix = "));void 0"
    assert script.startswith(prefix), f"Unexpected prefix: {script!r}"
    assert script.endswith(suffix), f"Unexpected suffix: {script!r}"
    inner = script[len(prefix) : -len(suffix)]
    event_part, detail_part = inner.split(",{detail:", 1)
    assert detail_part.endswith("}"), f"Unexpected detail wrapper: {detail_part!r}"
    assert event_part.startswith("'")
    assert event_part.endswith("'")
    event_name = event_part[1:-1]
    detail = json.loads(detail_part[:-1])
    return event_name, detail


class TestWebViewBridgeSyncTransport(unittest.TestCase):
    """Verify synchronous WebViewBridge dispatch when loop is not running."""

    def setUp(self) -> None:
        """Create a non-running event loop and mock window."""
        self.loop = asyncio.new_event_loop()
        self.window = MagicMock()
        self.state: dict[str, Any] = {"view": "sync", "status": "Ready"}

    def tearDown(self) -> None:
        """Close the event loop."""
        self.loop.close()

    def test_push_state_dispatches_idat_state_via_run_js_only(self) -> None:
        """push_state emits idat:state via window.run_js and never evaluate_js."""
        bridge = WebViewBridge(self.loop, lambda: self.state, window=self.window)

        bridge.push_state()

        self.window.run_js.assert_called_once()
        self.window.evaluate_js.assert_not_called()
        event_name, detail = _parse_custom_event_script(
            self.window.run_js.call_args[0][0]
        )
        assert event_name == "idat:state"
        assert detail == self.state

    def test_push_progress_dispatches_batched_map_via_run_js_only(self) -> None:
        """push_progress wraps payload in {id: payload} on idat:progress."""
        bridge = WebViewBridge(self.loop, lambda: self.state, window=self.window)
        payload = {
            "id": "file:9:notes.pdf",
            "downloaded": 256,
            "total": 2048,
            "percent": 12,
            "speed_bps": 512.0,
        }

        bridge.push_progress(payload)

        self.window.run_js.assert_called_once()
        self.window.evaluate_js.assert_not_called()
        event_name, detail = _parse_custom_event_script(
            self.window.run_js.call_args[0][0]
        )
        assert event_name == "idat:progress"
        assert detail == {"file:9:notes.pdf": payload}

    def test_push_progress_ignores_missing_or_empty_id(self) -> None:
        """Payloads without a truthy string id are silently ignored."""
        bridge = WebViewBridge(self.loop, lambda: self.state, window=self.window)

        bridge.push_progress({})
        bridge.push_progress({"id": ""})
        bridge.push_progress({"id": None})

        self.window.run_js.assert_not_called()
        self.window.evaluate_js.assert_not_called()

    def test_pushes_are_noop_when_window_is_none(self) -> None:
        """push_state and push_progress do nothing when no window is attached."""
        calls: list[int] = []

        def _provider() -> dict[str, Any]:
            calls.append(1)
            return self.state

        bridge = WebViewBridge(self.loop, _provider, window=None)
        bridge.push_state()
        bridge.push_progress({"id": "file:1:a.pdf", "percent": 10})

        assert not calls


class TestWebViewBridgeLiveCoalescing(unittest.TestCase):
    """Verify live-loop 2-stage coalescing, ordering, gating, and teardown."""

    def setUp(self) -> None:
        """Start a background asyncio loop thread for live bridge tests."""
        self.loop = asyncio.new_event_loop()
        self._loop_ready = threading.Event()
        self._loop_thread = threading.Thread(target=self._run_loop, daemon=True)
        self._loop_thread.start()
        assert self._loop_ready.wait(timeout=2)
        self.bridge: WebViewBridge | None = None

    def _run_loop(self) -> None:
        asyncio.set_event_loop(self.loop)
        self.loop.call_soon(self._loop_ready.set)
        self.loop.run_forever()

    def tearDown(self) -> None:
        """Close bridge and stop the background event loop cleanly."""
        if self.bridge is not None:
            self.bridge.close()
        if self.loop.is_running():
            self.loop.call_soon_threadsafe(self.loop.stop)
        self._loop_thread.join(timeout=5)
        if not self.loop.is_closed():
            self.loop.close()

    def test_same_turn_push_state_coalesces_to_single_get_state_on_loop(self) -> None:
        """Multiple push_state() calls in one loop turn invoke state_provider once."""
        provider_threads: list[int] = []
        delivered: list[tuple[str, Any]] = []
        done = threading.Event()

        def _provider() -> dict[str, Any]:
            provider_threads.append(threading.get_ident())
            return {"count": len(provider_threads)}

        window = MagicMock()

        def _run_js(script: str) -> None:
            delivered.append(_parse_custom_event_script(script))
            done.set()

        window.run_js.side_effect = _run_js
        self.bridge = WebViewBridge(self.loop, _provider, window=window)
        self.bridge.start(defer_until_loaded=False)

        def _burst() -> None:
            assert self.bridge is not None
            self.bridge.push_state()
            self.bridge.push_state()
            self.bridge.push_state()

        self.loop.call_soon_threadsafe(_burst)
        assert done.wait(timeout=2)
        assert provider_threads == [self._loop_thread.ident]
        assert delivered == [("idat:state", {"count": 1})]

    def _drain_loop_turn(self) -> None:
        done = threading.Event()
        self.loop.call_soon_threadsafe(done.set)
        assert done.wait(timeout=2)

    def test_worker_backpressure_flushes_merged_progress_before_latest_state(
        self,
    ) -> None:
        """While worker is busy, progress merges and flushes before latest state."""
        first_entered = threading.Event()
        release_first = threading.Event()
        all_done = threading.Event()
        delivered: list[tuple[str, Any]] = []
        state_version = {"v": 0}
        window = MagicMock()

        def _run_js(script: str) -> None:
            delivered.append(_parse_custom_event_script(script))
            if len(delivered) == 1:
                first_entered.set()
                release_first.wait(timeout=2)
            elif len(delivered) == 3:
                all_done.set()

        window.run_js.side_effect = _run_js
        self.bridge = WebViewBridge(
            self.loop, lambda: {"v": state_version["v"]}, window=window
        )
        self.bridge.start(defer_until_loaded=False)

        state_version["v"] = 1
        self.bridge.push_state()
        assert first_entered.wait(timeout=2)

        state_version["v"] = 2
        self.bridge.push_state()
        self.bridge.push_progress({"id": "f1", "percent": 10})
        self.bridge.push_progress({"id": "f1", "percent": 50})
        self.bridge.push_progress({"id": "f2", "percent": 25})
        self._drain_loop_turn()

        state_version["v"] = 3
        self.bridge.push_state()
        self._drain_loop_turn()

        release_first.set()
        assert all_done.wait(timeout=2)
        assert delivered == [
            ("idat:state", {"v": 1}),
            (
                "idat:progress",
                {"f1": {"id": "f1", "percent": 50}, "f2": {"id": "f2", "percent": 25}},
            ),
            ("idat:state", {"v": 3}),
        ]

    def test_pre_loaded_buffering_flushes_only_buffered_payloads(self) -> None:
        """No run_js occurs pre-loaded; mark_loaded flushes buffered data only."""
        delivered: list[tuple[str, Any]] = []
        flushed = threading.Event()
        window = MagicMock()

        def _run_js(script: str) -> None:
            delivered.append(_parse_custom_event_script(script))
            if len(delivered) == 2:
                flushed.set()

        window.run_js.side_effect = _run_js
        self.bridge = WebViewBridge(self.loop, lambda: {"view": "sync"}, window=window)
        self.bridge.start(defer_until_loaded=True)

        self.bridge.push_state()
        self.bridge.push_progress({"id": "f1", "percent": 40})
        self._drain_loop_turn()
        assert not delivered

        self.bridge.mark_loaded()
        assert flushed.wait(timeout=2)
        assert delivered == [
            ("idat:progress", {"f1": {"id": "f1", "percent": 40}}),
            ("idat:state", {"view": "sync"}),
        ]

    def test_mark_loaded_sends_zero_pushes_when_nothing_buffered(self) -> None:
        """mark_loaded() sends zero run_js calls if nothing was queued pre-loaded."""
        window = MagicMock()
        self.bridge = WebViewBridge(self.loop, lambda: {"view": "login"}, window=window)
        self.bridge.start(defer_until_loaded=True)

        self.bridge.mark_loaded()
        self.bridge.close()
        self.bridge = None

        window.run_js.assert_not_called()

    def test_run_js_errors_logged_warning_normally_and_debug_while_closing(
        self,
    ) -> None:
        """run_js exceptions log WARNING normally and DEBUG when closing."""
        normal_done = threading.Event()
        closing_entered = threading.Event()
        release_closing = threading.Event()
        call_num = {"n": 0}
        window = MagicMock()

        def _run_js(_script: str) -> None:
            call_num["n"] += 1
            if call_num["n"] == 1:
                normal_done.set()
                raise RuntimeError("transient webview error")
            closing_entered.set()
            release_closing.wait(timeout=2)
            raise RuntimeError("window destroyed")

        window.run_js.side_effect = _run_js
        self.bridge = WebViewBridge(self.loop, lambda: {"ok": True}, window=window)
        self.bridge.start(defer_until_loaded=False)

        with self.assertLogs("idat_sync.ui.bridge", level=logging.DEBUG) as logs:
            self.bridge.push_state()
            assert normal_done.wait(timeout=2)

            # Second push proves the worker survived the first error.
            self.bridge.push_state()
            assert closing_entered.wait(timeout=2)

            closer = threading.Thread(target=self.bridge.close, daemon=True)
            closer.start()
            # Give close() a moment to set closed=True before releasing run_js.
            threading.Event().wait(0.05)
            release_closing.set()
            closer.join(timeout=5)
            self.bridge = None

        warning_records = [r for r in logs.records if r.levelno == logging.WARNING]
        debug_records = [r for r in logs.records if r.levelno == logging.DEBUG]
        assert len(warning_records) == 1
        assert len(debug_records) == 1

    def test_close_drops_post_close_pushes_and_joins_worker(self) -> None:
        """Post-close pushes are dropped silently and close() joins the worker."""
        window = MagicMock()
        self.bridge = WebViewBridge(self.loop, lambda: {"ok": True}, window=window)
        self.bridge.start(defer_until_loaded=True)

        self.bridge.close()
        self.bridge.push_state()
        self.bridge.push_progress({"id": "f1", "percent": 100})
        self._drain_loop_turn()

        window.run_js.assert_not_called()
        self.bridge = None


class TestJsApiConcurrencyAndShutdown(unittest.TestCase):
    """Verify JsApi marshals all calls onto app.loop and handles shutdown races."""

    def _make_sync_app(self, tmpdir: str) -> app_module.MainApp:
        creds_path = Path(tmpdir) / "credentials.json"
        creds_path.write_text(
            json.dumps({"token": "tok", "sharepoint_storage_state": {"cookies": []}}),
            encoding="utf-8",
        )
        cfg = SyncConfig(
            session_file=creds_path,
            preferences_file=Path(tmpdir) / "preferences.json",
        )
        return make_test_main_app(cfg, window=MagicMock())

    def _start_loop_thread(
        self, app: app_module.MainApp
    ) -> tuple[threading.Thread, int]:
        ready = threading.Event()
        ident_box: list[int] = []

        def _run() -> None:
            asyncio.set_event_loop(app.loop)
            ident_box.append(threading.get_ident())
            app.loop.call_soon(ready.set)
            app.loop.run_forever()

        thread = threading.Thread(target=_run, daemon=True)
        thread.start()
        assert ready.wait(timeout=2)
        return thread, ident_box[0]

    def _stop_loop_thread(
        self, app: app_module.MainApp, thread: threading.Thread
    ) -> None:
        if app.loop.is_running():
            app.loop.call_soon_threadsafe(app.loop.stop)
        thread.join(timeout=5)
        if not app.loop.is_closed():
            app.loop.close()

    def test_js_api_omits_select_all_and_set_folder_path(self) -> None:
        """JsApi exposes neither select_all nor set_folder_path."""
        with tempfile.TemporaryDirectory() as tmpdir:
            app = self._make_sync_app(tmpdir)
            try:
                js_api = js_api_module.JsApi(app)
                assert not hasattr(js_api, "select_all")
                assert not hasattr(js_api, "set_folder_path")
                assert isinstance(app.active_frame, SyncFrame)
                assert callable(app.active_frame.select_all)
            finally:
                app.loop.close()

    def test_worker_thread_get_state_and_sync_frame_methods_run_on_loop(self) -> None:  # pylint: disable=too-many-locals
        """get_state and SyncFrame selection/open_file methods run on app.loop."""
        with tempfile.TemporaryDirectory() as tmpdir:
            app = self._make_sync_app(tmpdir)
            assert isinstance(app.active_frame, SyncFrame)
            frame = app.active_frame
            js_api = js_api_module.JsApi(app)
            thread, loop_tid = self._start_loop_thread(app)
            try:
                recorded: dict[str, int] = {}
                orig_get_state = app.get_state

                def _spy_get_state() -> dict[str, Any]:
                    recorded["get_state"] = threading.get_ident()
                    return orig_get_state()

                with (
                    patch.object(app, "get_state", side_effect=_spy_get_state),
                    patch.object(
                        frame,
                        "toggle_course",
                        side_effect=lambda _cid: recorded.setdefault(
                            "toggle_course", threading.get_ident()
                        ),
                    ),
                    patch.object(
                        frame,
                        "toggle_term",
                        side_effect=lambda _t: recorded.setdefault(
                            "toggle_term", threading.get_ident()
                        ),
                    ),
                    patch.object(
                        frame,
                        "select_in_progress",
                        side_effect=lambda: recorded.setdefault(
                            "select_in_progress", threading.get_ident()
                        ),
                    ),
                    patch.object(
                        frame,
                        "clear_selection",
                        side_effect=lambda: recorded.setdefault(
                            "clear_selection", threading.get_ident()
                        ),
                    ),
                    patch.object(
                        frame,
                        "open_file",
                        side_effect=lambda _fid: recorded.setdefault(
                            "open_file", threading.get_ident()
                        ),
                    ),
                ):
                    state = js_api.get_state()
                    assert state["view"] == "sync"
                    js_api.toggle_course(1)
                    js_api.toggle_term("2026-2")
                    js_api.select_in_progress()
                    js_api.clear_selection()
                    js_api.open_file("f1")

                    flushed = threading.Event()
                    app.loop.call_soon_threadsafe(flushed.set)
                    assert flushed.wait(timeout=2)

                for name in (
                    "get_state",
                    "toggle_course",
                    "toggle_term",
                    "select_in_progress",
                    "clear_selection",
                    "open_file",
                ):
                    assert recorded.get(name) == loop_tid, f"{name} ran off loop"
            finally:
                self._stop_loop_thread(app, thread)

    def test_stale_frame_calls_are_noop_after_view_switch(self) -> None:
        """Queued SyncFrame actions become no-ops if active_frame switches first."""
        with tempfile.TemporaryDirectory() as tmpdir:
            app = self._make_sync_app(tmpdir)
            assert isinstance(app.active_frame, SyncFrame)
            old_frame = app.active_frame
            js_api = js_api_module.JsApi(app)
            thread, _ = self._start_loop_thread(app)
            try:
                gate = threading.Event()
                entered = threading.Event()

                def _block_loop() -> None:
                    entered.set()
                    gate.wait(timeout=2)
                    app.switch_to_login()

                with (
                    patch.object(old_frame, "toggle_course") as mock_toggle,
                    patch.object(old_frame, "do_sync") as mock_sync,
                ):
                    app.loop.call_soon_threadsafe(_block_loop)
                    assert entered.wait(timeout=2)
                    # Queue SyncFrame calls while active_frame is still SyncFrame,
                    # right before _block_loop switches to LoginFrame.
                    js_api.toggle_course(42)
                    js_api.sync()
                    gate.set()

                    flushed = threading.Event()
                    app.loop.call_soon_threadsafe(flushed.set)
                    assert flushed.wait(timeout=2)

                mock_toggle.assert_not_called()
                mock_sync.assert_not_called()
            finally:
                self._stop_loop_thread(app, thread)

    def test_get_state_and_async_commands_handle_closing_and_timeout(self) -> None:
        """get_state returns {} on close/timeout; async commands emit zero warnings."""
        with tempfile.TemporaryDirectory() as tmpdir:
            app = self._make_sync_app(tmpdir)
            js_api = js_api_module.JsApi(app, sync_timeout=0.05)
            thread, _ = self._start_loop_thread(app)
            try:
                # Non-closing live call succeeds.
                assert js_api.get_state()["view"] == "sync"

                # Block app.loop to exercise a real Future.result(timeout=...) expiry.
                entered = threading.Event()
                release = threading.Event()

                def _stall_loop() -> None:
                    entered.set()
                    release.wait(timeout=2)

                app.loop.call_soon_threadsafe(_stall_loop)
                assert entered.wait(timeout=2)
                try:
                    assert js_api.get_state() == {}
                finally:
                    release.set()
            finally:
                self._stop_loop_thread(app, thread)

            # Loop is now closed; test shutdown race with zero RuntimeWarning.
            with warnings.catch_warnings(record=True) as caught:
                warnings.simplefilter("always")
                assert js_api.get_state() == {}
                js_api.sync()
                js_api.logout()
                js_api.retry_load()
                js_api.toggle_course(1)
            runtime_warnings = [
                w for w in caught if issubclass(w.category, RuntimeWarning)
            ]
            assert runtime_warnings == []

    def test_get_state_direct_call_only_when_non_running_and_not_closing(self) -> None:
        """Direct get_state works when non-running and not closing, {} when closing."""
        with tempfile.TemporaryDirectory() as tmpdir:
            app = self._make_sync_app(tmpdir)
            try:
                js_api = js_api_module.JsApi(app)
                assert js_api.get_state()["view"] == "sync"
                asyncio.run(app.on_close(destroy_window=False))
                assert js_api.get_state() == {}
            finally:
                app.loop.close()

    def test_browse_folder_runs_pick_folder_off_loop_and_applies_on_loop(self) -> None:
        """Folder dialog runs off app.loop while applying the chosen folder on loop."""
        with tempfile.TemporaryDirectory() as tmpdir:
            app = self._make_sync_app(tmpdir)
            assert isinstance(app.active_frame, SyncFrame)
            frame = app.active_frame
            js_api = js_api_module.JsApi(app)
            thread, loop_tid = self._start_loop_thread(app)
            try:
                pick_threads: list[int] = []
                loop_responsive = threading.Event()

                def _fake_dialog(*_args: Any, **_kwargs: Any) -> tuple[str]:
                    pick_threads.append(threading.get_ident())
                    # Prove app.loop is NOT blocked while the native dialog runs.
                    app.loop.call_soon_threadsafe(loop_responsive.set)
                    assert loop_responsive.wait(timeout=2)
                    return (tmpdir,)

                app.window.create_file_dialog.side_effect = _fake_dialog
                with patch.dict(sys.modules, {"webview": _FAKE_WEBVIEW}):
                    result = js_api.browse_folder()

                assert result == tmpdir
                assert pick_threads == [threading.get_ident()]
                assert pick_threads[0] != loop_tid
                assert frame.folder_path == tmpdir
                assert app.sync_folder == tmpdir
                assert callable(frame.browse_folder)
            finally:
                self._stop_loop_thread(app, thread)

    def test_browse_folder_skips_apply_if_frame_switches(self) -> None:
        """Do not apply chosen folder if active_frame switched mid-dialog."""
        with tempfile.TemporaryDirectory() as tmpdir:
            app = self._make_sync_app(tmpdir)
            assert isinstance(app.active_frame, SyncFrame)
            frame = app.active_frame
            orig_folder = frame.folder_path
            js_api = js_api_module.JsApi(app)
            thread, _ = self._start_loop_thread(app)
            try:

                def _pick_then_switch(*_args: Any, **_kwargs: Any) -> tuple[str]:
                    switched = threading.Event()

                    def _switch() -> None:
                        app.switch_to_login()
                        switched.set()

                    app.loop.call_soon_threadsafe(_switch)
                    assert switched.wait(timeout=2)
                    return (tmpdir,)

                app.window.create_file_dialog.side_effect = _pick_then_switch
                with patch.dict(sys.modules, {"webview": _FAKE_WEBVIEW}):
                    assert not js_api.browse_folder()
                assert frame.folder_path == orig_folder
                assert app.sync_folder == orig_folder
            finally:
                self._stop_loop_thread(app, thread)

    def test_browse_folder_skips_apply_if_tasks_start(self) -> None:
        """Do not apply chosen folder if sync tasks started mid-dialog."""
        with tempfile.TemporaryDirectory() as tmpdir:
            app = self._make_sync_app(tmpdir)
            assert isinstance(app.active_frame, SyncFrame)
            frame = app.active_frame
            orig_folder = frame.folder_path
            js_api = js_api_module.JsApi(app)
            thread, _ = self._start_loop_thread(app)
            try:

                def _pick_then_start_sync(*_args: Any, **_kwargs: Any) -> tuple[str]:
                    started = threading.Event()

                    def _mark_syncing() -> None:
                        frame.is_syncing = True
                        started.set()

                    app.loop.call_soon_threadsafe(_mark_syncing)
                    assert started.wait(timeout=2)
                    return (tmpdir,)

                app.window.create_file_dialog.side_effect = _pick_then_start_sync
                with patch.dict(sys.modules, {"webview": _FAKE_WEBVIEW}):
                    assert js_api.browse_folder() == orig_folder
                assert frame.folder_path == orig_folder
                assert app.sync_folder == orig_folder
            finally:
                self._stop_loop_thread(app, thread)

    def test_browse_folder_timeout_returns_empty_without_late_apply(self) -> None:
        """Timed-out browse_folder returns '' and cancels late _apply execution."""
        with tempfile.TemporaryDirectory() as tmpdir:
            app = self._make_sync_app(tmpdir)
            assert isinstance(app.active_frame, SyncFrame)
            frame = app.active_frame
            orig_folder = frame.folder_path
            js_api = js_api_module.JsApi(app, sync_timeout=0.05)
            thread, _ = self._start_loop_thread(app)
            try:
                stalled = threading.Event()
                release = threading.Event()

                def _stall_loop() -> None:
                    stalled.set()
                    release.wait(timeout=2)

                def _pick_then_stall(*_args: Any, **_kwargs: Any) -> tuple[str]:
                    app.loop.call_soon_threadsafe(_stall_loop)
                    assert stalled.wait(timeout=2)
                    return (tmpdir,)

                app.window.create_file_dialog.side_effect = _pick_then_stall
                with patch.dict(sys.modules, {"webview": _FAKE_WEBVIEW}):
                    try:
                        assert not js_api.browse_folder()
                    finally:
                        release.set()

                flushed = threading.Event()
                app.loop.call_soon_threadsafe(flushed.set)
                assert flushed.wait(timeout=2)
                assert frame.folder_path == orig_folder
                assert app.sync_folder == orig_folder
            finally:
                self._stop_loop_thread(app, thread)

            assert not js_api.browse_folder()

    def test_browse_folder_closing_mid_dialog_returns_empty(self) -> None:
        """browse_folder returns '' without applying when on_close runs mid-hop."""
        with tempfile.TemporaryDirectory() as tmpdir:
            app = self._make_sync_app(tmpdir)
            assert isinstance(app.active_frame, SyncFrame)
            frame = app.active_frame
            orig_folder = frame.folder_path
            js_api = js_api_module.JsApi(app)
            thread, _ = self._start_loop_thread(app)
            try:
                stalled_for_close = threading.Event()
                release_close = threading.Event()

                async def _close_after_apply_queued() -> None:
                    stalled_for_close.set()
                    release_close.wait(timeout=2)
                    await app.on_close(destroy_window=False)

                def _pick_then_close(*_args: Any, **_kwargs: Any) -> tuple[str]:
                    asyncio.run_coroutine_threadsafe(
                        _close_after_apply_queued(), app.loop
                    )
                    assert stalled_for_close.wait(timeout=2)
                    threading.Timer(0.03, release_close.set).start()
                    return (tmpdir,)

                app.window.create_file_dialog.side_effect = _pick_then_close
                with patch.dict(sys.modules, {"webview": _FAKE_WEBVIEW}):
                    assert not js_api.browse_folder()
                assert frame.folder_path == orig_folder
                assert app.sync_folder == orig_folder
            finally:
                release_close.set()
                self._stop_loop_thread(app, thread)

    def test_main_app_run_gates_pushes_on_loaded_with_parallel_load_and_close(
        self,
    ) -> None:
        """Gate pushes until events.loaded, load courses in parallel, close bridge."""
        with tempfile.TemporaryDirectory() as tmpdir:
            app = self._make_sync_app(tmpdir)
            app.window = None
            assert isinstance(app.active_frame, SyncFrame)

            loaded_handlers: list[Any] = []
            load_started, flushed = threading.Event(), threading.Event()
            scripts: list[str] = []

            fake_window = MagicMock()
            fake_window.events.loaded.is_set.return_value = False

            def _add_loaded(fn: Any) -> Any:
                loaded_handlers.append(fn)
                return fake_window.events.loaded

            def _run_js(script: str) -> None:
                scripts.append(script)
                flushed.set()

            fake_window.events.loaded.__iadd__.side_effect = _add_loaded
            fake_window.run_js.side_effect = _run_js

            async def _fake_load(_credentials: Any) -> None:
                app.push_state()
                load_started.set()

            def _fake_start(**_kwargs: Any) -> None:
                assert len(loaded_handlers) == 1
                assert load_started.wait(timeout=2)
                turn_done = threading.Event()
                app.loop.call_soon_threadsafe(turn_done.set)
                assert turn_done.wait(timeout=2)
                assert not scripts
                loaded_handlers[0]()
                assert flushed.wait(timeout=2)
                assert len(scripts) == 1
                assert "CustomEvent('idat:state'" in scripts[0]

            with (
                patch.dict(
                    sys.modules,
                    {
                        "webview": MagicMock(
                            create_window=MagicMock(return_value=fake_window),
                            start=MagicMock(side_effect=_fake_start),
                        )
                    },
                ),
                patch.object(
                    app.active_frame, "load_idat_sync", side_effect=_fake_load
                ),
            ):
                app.run()

            fake_window.run_js.reset_mock()
            app.push_state()
            fake_window.run_js.assert_not_called()

    def test_run_centers_window_within_working_area(self) -> None:
        """Center the window inside the primary working area when screens exist."""
        with tempfile.TemporaryDirectory() as tmp:
            cfg = SyncConfig(
                session_file=Path(tmp) / "session.json",
                preferences_file=Path(tmp) / "preferences.json",
            )
            app = make_test_main_app(cfg, window=None)
            fake_window = MagicMock()
            fake_window.events = types.SimpleNamespace()
            fake_screen = types.SimpleNamespace(
                x=0,
                y=0,
                width=1366,
                height=768,
                frame=types.SimpleNamespace(X=0, Y=0, Width=1366, Height=720),
            )
            fake_webview = MagicMock(
                screens=[fake_screen],
                create_window=MagicMock(return_value=fake_window),
                start=MagicMock(),
            )
            with (
                patch.dict(sys.modules, {"webview": fake_webview}),
                patch("idat_sync.ui.app.sys.platform", "win32"),
            ):
                app.run()

            kwargs = fake_webview.create_window.call_args.kwargs
            assert (
                kwargs["width"],
                kwargs["height"],
                kwargs["x"],
                kwargs["y"],
            ) == (1100, 720, 133, 0)

    def test_run_clamps_window_on_small_scaled_screen(self) -> None:
        """Clamp window size and keep top-left inside small working areas."""
        with tempfile.TemporaryDirectory() as tmp:
            cfg = SyncConfig(
                session_file=Path(tmp) / "session.json",
                preferences_file=Path(tmp) / "preferences.json",
            )
            app = make_test_main_app(cfg, window=None)
            fake_window = MagicMock()
            fake_window.events = types.SimpleNamespace()
            fake_screen = types.SimpleNamespace(
                x=0,
                y=0,
                width=1093,
                height=614,
                frame=types.SimpleNamespace(X=0, Y=0, Width=1093, Height=576),
            )
            fake_webview = MagicMock(
                screens=[fake_screen],
                create_window=MagicMock(return_value=fake_window),
                start=MagicMock(),
            )
            with (
                patch.dict(sys.modules, {"webview": fake_webview}),
                patch("idat_sync.ui.app.sys.platform", "win32"),
            ):
                app.run()

            kwargs = fake_webview.create_window.call_args.kwargs
            assert (
                kwargs["width"],
                kwargs["height"],
                kwargs["x"],
                kwargs["y"],
            ) == (1093, 576, 0, 0)


if __name__ == "__main__":
    unittest.main()
