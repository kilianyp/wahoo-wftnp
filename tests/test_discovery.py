"""Tests for asynchronous trainer discovery on a shared Zeroconf instance."""

from __future__ import annotations

import asyncio
import unittest
from unittest.mock import AsyncMock, Mock, patch

from zeroconf import ServiceStateChange

from custom_components.wahoo_wftnp.wftnp import DiscoveredDevice, WFTNPClient


class TestDiscovery(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        self.aio_zc = Mock(async_close=AsyncMock())
        self.browser = Mock(async_cancel=AsyncMock())
        self.services = ["KICKR CORE._wahoo-fitness-tnp._tcp.local."]

        def start_browser(zc, service_type, *, handlers):
            self.assertIs(zc, self.aio_zc.zeroconf)
            self.assertEqual(service_type, "_wahoo-fitness-tnp._tcp.local.")
            for name in self.services:
                handlers[0](
                    zeroconf=zc,
                    service_type=service_type,
                    name=name,
                    state_change=ServiceStateChange.Added,
                )
            return self.browser

        self.enterContext(
            patch(
                "custom_components.wahoo_wftnp.wftnp.AsyncServiceBrowser",
                side_effect=start_browser,
            )
        )
        self.info = Mock(
            async_request=AsyncMock(return_value=True),
            server="kickr.local.",
            port=36866,
            properties={b"serial": b"4337", b"flag": None},
        )
        self.enterContext(
            patch(
                "custom_components.wahoo_wftnp.wftnp.AsyncServiceInfo",
                return_value=self.info,
            )
        )

    def tearDown(self) -> None:
        self.browser.async_cancel.assert_awaited_once()
        self.aio_zc.async_close.assert_not_called()
        self.aio_zc.zeroconf.close.assert_not_called()
        self.aio_zc.zeroconf.get_service_info.assert_not_called()

    async def test_resolves_trainers_using_supplied_zeroconf(self) -> None:
        devices = await WFTNPClient.discover(self.aio_zc, timeout=0.01)

        self.assertEqual(
            devices,
            {
                self.services[0]: DiscoveredDevice(
                    name=self.services[0],
                    host="kickr.local",
                    port=36866,
                    properties={"serial": "4337", "flag": "None"},
                )
            },
        )
        self.info.async_request.assert_awaited_once_with(self.aio_zc.zeroconf, 10)

    async def test_unresolved_service_is_not_offered(self) -> None:
        self.info.async_request.return_value = False
        self.assertEqual(await WFTNPClient.discover(self.aio_zc, timeout=0.01), {})

    async def test_timeout_cancels_pending_resolution(self) -> None:
        cancelled = asyncio.Event()

        async def resolve(*args):
            try:
                await asyncio.Future()
            finally:
                cancelled.set()

        self.info.async_request.side_effect = resolve
        self.assertEqual(await WFTNPClient.discover(self.aio_zc, timeout=0.01), {})
        self.assertTrue(cancelled.is_set())

    async def test_cancellation_stops_browser_and_pending_resolution(self) -> None:
        started = asyncio.Event()
        cancelled = asyncio.Event()

        async def resolve(*args):
            started.set()
            try:
                await asyncio.Future()
            finally:
                cancelled.set()

        self.info.async_request.side_effect = resolve
        task = asyncio.create_task(WFTNPClient.discover(self.aio_zc, timeout=10))
        await asyncio.wait_for(started.wait(), timeout=1)
        task.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await task
        self.assertTrue(cancelled.is_set())
