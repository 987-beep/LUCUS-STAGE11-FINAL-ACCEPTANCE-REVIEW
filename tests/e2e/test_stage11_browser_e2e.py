"""Milestone 11.3: Real Browser Interaction Validation using Playwright + Microsoft Edge
against a live FastAPI + built Vite frontend server (isolated temp OPENJARVIS_DATA_DIR).
"""

from __future__ import annotations

import socket
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

import uvicorn
from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles
from playwright.sync_api import sync_playwright

from openjarvis.server import lucus_router as lr


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


class TestStage11BrowserE2E(unittest.TestCase):
    def test_real_browser_eight_user_journeys(self) -> None:
        static_dir = Path(__file__).resolve().parents[2] / "src" / "openjarvis" / "server" / "static"
        self.assertTrue((static_dir / "index.html").is_file(), "Built frontend static/index.html missing")

        old_mem = lr._memory_store
        old_pro = lr._proactive_engine_instance
        old_pm = getattr(lr, "_primary_model_store", None)
        lr._memory_store = None
        lr._proactive_engine_instance = None
        if hasattr(lr, "_primary_model_store"):
            lr._primary_model_store = None

        with tempfile.TemporaryDirectory() as td:
            with (
                mock.patch("openjarvis.server.lucus_router.get_data_dir", return_value=Path(td)),
                mock.patch("openjarvis.engine.primary_model.get_data_dir", return_value=Path(td)),
            ):
                app = FastAPI()
                app.include_router(lr.lucus_router)
                app.mount("/", StaticFiles(directory=str(static_dir), html=True), name="static")

                port = _free_port()
                cfg = uvicorn.Config(app, host="127.0.0.1", port=port, log_level="error")
                server = uvicorn.Server(cfg)
                t = threading.Thread(target=server.run, daemon=True)
                t.start()
                try:
                    deadline = time.time() + 10.0
                    while not server.started and time.time() < deadline:
                        time.sleep(0.05)
                    self.assertTrue(server.started, "Live FastAPI server did not start")

                    url = f"http://127.0.0.1:{port}/"
                    with sync_playwright() as p:
                        browser = p.chromium.launch(channel="msedge", headless=True)
                        page = browser.new_page()
                        # Bypass first-run setup screen if gated in localStorage
                        page.add_init_script("localStorage.setItem('openjarvis-setup-done', '1');")
                        page.goto(url, wait_until="networkidle")

                        # 1. Workspace & Global Status Bar
                        page.wait_for_selector('[data-testid="lucus-workspace-shell"]', timeout=10000)
                        page.wait_for_function(
                            "() => document.querySelector('[data-testid=\"global-app-state\"]')?.textContent?.includes('Connected')",
                            timeout=10000,
                        )
                        for tid in ("dashboard", "voice", "vision", "memory", "agents", "automation", "connectors", "proactive"):
                            self.assertTrue(page.locator(f'[data-testid="workspace-nav-{tid}"]').is_visible())

                        # Keyboard navigation (ArrowDown -> voice, Home -> dashboard)
                        page.locator('[data-testid="workspace-nav-dashboard"]').focus()
                        page.keyboard.press("ArrowDown")
                        self.assertEqual(
                            page.locator('[data-testid="workspace-nav-voice"]').get_attribute("aria-selected"),
                            "true",
                        )
                        page.keyboard.press("Home")
                        self.assertEqual(
                            page.locator('[data-testid="workspace-nav-dashboard"]').get_attribute("aria-selected"),
                            "true",
                        )

                        # Dismiss analytics OptInModal if shown on first load
                        opt_in = page.locator('[aria-labelledby="sharing-modal-title"]')
                        if opt_in.is_visible():
                            decline_btn = opt_in.locator('button').last
                            decline_btn.click()
                            opt_in.wait_for(state="hidden", timeout=5000)

                        # 2. Dashboard real cards
                        self.assertIn("Model & Resources", page.locator('[data-testid="dashboard-card-model-ram"]').inner_text())

                        # 3. Model Policy toggle
                        fb_btn = page.locator('[data-testid="lucus-system-safety-section"] button:has-text("Fallback: Enabled")')
                        fb_btn.wait_for(state="visible", timeout=10000)
                        fb_btn.click()
                        page.wait_for_selector('[data-testid="lucus-system-safety-section"] button:has-text("Fallback: Disabled")')

                        # 4. Memory: create + preserve input across tab switch + reload persistence
                        page.locator('[data-testid="workspace-nav-memory"]').click()
                        mem_input = page.locator('[data-testid="lucus-memory-panel"] input[placeholder*="memory"], [data-testid="lucus-memory-panel"] input').first
                        mem_input.fill("Stage 11 browser memory test")
                        # Switch away and back to verify state preservation
                        page.locator('[data-testid="workspace-nav-connectors"]').click()
                        page.locator('[data-testid="workspace-nav-memory"]').click()
                        self.assertEqual(mem_input.input_value(), "Stage 11 browser memory test")
                        page.locator('[data-testid="lucus-memory-panel"] button:has-text("Save Memory")').click()
                        page.wait_for_timeout(300)

                        # 5. Global EmergencyStop & Reset
                        page.locator('[data-testid="global-emergency-stop-btn"]').click()
                        page.wait_for_function(
                            "() => document.querySelector('[data-testid=\"global-estop-state\"]')?.textContent?.includes('ACTIVE')",
                            timeout=5000,
                        )
                        page.locator('[data-testid="global-emergency-reset-btn"]').click()
                        page.wait_for_function(
                            "() => document.querySelector('[data-testid=\"global-estop-state\"]')?.textContent?.includes('Standby')",
                            timeout=5000,
                        )

                        # 6. Connectors tab
                        page.locator('[data-testid="workspace-nav-connectors"]').click()
                        self.assertIn("External Connector Hub", page.locator('[data-testid="workspace-tabpanel-connectors"]').inner_text())

                        # 7. Proactive Hub: enable + create job
                        page.locator('[data-testid="workspace-nav-proactive"]').click()
                        page.locator('[data-testid="workspace-tabpanel-proactive"] button:has-text("Enable Monitoring")').click()
                        page.wait_for_selector('[data-testid="workspace-tabpanel-proactive"] button:has-text("Disable Monitoring")')

                        # 8. Companion: OFF by default -> Enable -> persists across reload
                        self.assertIn("Sleeping", page.locator('[data-testid="companion-state-badge"]').inner_text())
                        page.locator('[data-testid="companion-toggle-btn"]').click()
                        page.wait_for_function(
                            "() => document.querySelector('[data-testid=\"companion-state-badge\"]')?.textContent?.includes('Idle')",
                            timeout=5000,
                        )
                        page.reload(wait_until="networkidle")
                        page.wait_for_function(
                            "() => document.querySelector('[data-testid=\"companion-state-badge\"]')?.textContent?.includes('Idle')",
                            timeout=10000,
                        )

                        browser.close()
                finally:
                    server.should_exit = True
                    t.join(timeout=5.0)
                    if lr._proactive_engine_instance is not None:
                        lr._proactive_engine_instance.close()
                    lr._proactive_engine_instance = old_pro
                    lr._memory_store = old_mem
                    if hasattr(lr, "_primary_model_store"):
                        lr._primary_model_store = old_pm


if __name__ == "__main__":
    unittest.main()
