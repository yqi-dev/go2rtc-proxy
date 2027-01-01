"""go2rtc same-origin proxy for Home Assistant.

When Home Assistant is reached through a reverse proxy (or another origin),
an iframe / script talking to go2rtc on a LAN address such as
``http://192.168.1.50:1984`` may be blocked by the browser's Private Network
Access (PNA) rules.  This component re-exports go2rtc's WebSocket, snapshot
and PTZ endpoints under Home Assistant's own origin, so front-end code only
needs relative URLs and the browser always sees the HA host.

Configuration (configuration.yaml):

    go2rtc_proxy:
      secret: "replace-with-a-long-random-string"
      upstream: "http://127.0.0.1:1984"

Endpoints (``{secret}`` is the path token configured above):

    WS       /api/go2rtc_proxy/{secret}/ws?src=<stream>
    Snapshot /api/go2rtc_proxy/{secret}/frame.jpeg?src=<stream>
    PTZ      /api/go2rtc_proxy/{secret}/ptz?src=<stream>&dir=left|right|up|down
"""
from __future__ import annotations

import asyncio
import logging

from aiohttp import ClientSession, ClientTimeout, WSMsgType, web

from homeassistant.components.http import HomeAssistantView
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession

_LOGGER = logging.getLogger(__name__)

DOMAIN = "go2rtc_proxy"
CONF_SECRET = "secret"
CONF_UPSTREAM = "upstream"
DEFAULT_UPSTREAM = "http://127.0.0.1:1984"
PTZ_DIRECTIONS = ("left", "right", "up", "down")


async def async_setup(hass: HomeAssistant, config: dict) -> bool:
    """Register the go2rtc proxy views from configuration.yaml."""
    conf = config.get(DOMAIN) or {}
    secret = str(conf.get(CONF_SECRET, "")).strip()
    upstream = str(conf.get(CONF_UPSTREAM, DEFAULT_UPSTREAM)).rstrip("/")

    if not secret:
        _LOGGER.error(
            "go2rtc_proxy: 'secret' is required in configuration.yaml, "
            "e.g. go2rtc_proxy: {secret: ..., upstream: http://127.0.0.1:1984}"
        )
        return False
    if not upstream.startswith(("http://", "https://")):
        _LOGGER.error("go2rtc_proxy: 'upstream' must start with http:// or https://")
        return False

    ws_base = upstream.replace("https://", "wss://", 1).replace("http://", "ws://", 1)
    hass.http.register_view(Go2rtcWsProxy(hass, secret, ws_base))
    hass.http.register_view(Go2rtcSnapshot(hass, secret, upstream))
    hass.http.register_view(Go2rtcPtz(hass, secret, upstream))
    return True


class Go2rtcSnapshot(HomeAssistantView):
    """Return the current JPEG frame of a go2rtc stream."""

    url = "/api/go2rtc_proxy/{secret}/frame.jpeg"
    name = "api:go2rtc_proxy:frame"
    requires_auth = False

    def __init__(self, hass: HomeAssistant, secret: str, upstream: str) -> None:
        self.hass = hass
        self._secret = secret
        self._upstream = upstream

    async def get(self, request, secret: str):
        if secret != self._secret:
            raise web.HTTPForbidden()
        src = request.query.get("src", "").strip()
        if not src:
            return web.Response(status=400, text="missing src")
        url = f"{self._upstream}/api/frame.jpeg?src={src}"
        try:
            session: ClientSession = async_get_clientsession(self.hass)
            async with session.get(url, timeout=ClientTimeout(total=15)) as resp:
                body = await resp.read()
        except Exception as exc:  # noqa: BLE001
            _LOGGER.warning("go2rtc snapshot failed: %s", exc)
            return web.Response(status=502, text="snapshot failed")
        return web.Response(
            body=body,
            content_type="image/jpeg",
            headers={"Cache-Control": "no-store"},
        )


class Go2rtcWsProxy(HomeAssistantView):
    """Bidirectional WebSocket passthrough to go2rtc's /api/ws."""

    url = "/api/go2rtc_proxy/{secret}/ws"
    name = "api:go2rtc_proxy:ws"
    requires_auth = False

    def __init__(self, hass: HomeAssistant, secret: str, ws_base: str) -> None:
        self.hass = hass
        self._secret = secret
        self._ws_base = ws_base

    async def get(self, request, secret: str):
        if secret != self._secret:
            raise web.HTTPForbidden()
        src = request.query.get("src", "").strip()
        if not src:
            return web.Response(status=400, text="missing src")
        upstream_url = f"{self._ws_base}/api/ws?src={src}"

        client_ws = web.WebSocketResponse(heartbeat=30)
        await client_ws.prepare(request)

        session: ClientSession = async_get_clientsession(self.hass)
        try:
            async with session.ws_connect(upstream_url, heartbeat=30) as upstream_ws:

                async def client_to_upstream():
                    async for msg in client_ws:
                        if msg.type == WSMsgType.TEXT:
                            await upstream_ws.send_str(msg.data)
                        elif msg.type == WSMsgType.BINARY:
                            await upstream_ws.send_bytes(msg.data)
                        elif msg.type in (
                            WSMsgType.CLOSE,
                            WSMsgType.CLOSING,
                            WSMsgType.CLOSED,
                        ):
                            break

                async def upstream_to_client():
                    async for msg in upstream_ws:
                        if msg.type == WSMsgType.TEXT:
                            await client_ws.send_str(msg.data)
                        elif msg.type == WSMsgType.BINARY:
                            await client_ws.send_bytes(msg.data)
                        elif msg.type in (
                            WSMsgType.CLOSE,
                            WSMsgType.CLOSING,
                            WSMsgType.CLOSED,
                        ):
                            break

                done, pending = await asyncio.wait(
                    [
                        asyncio.create_task(client_to_upstream()),
                        asyncio.create_task(upstream_to_client()),
                    ],
                    return_when=asyncio.FIRST_COMPLETED,
                )
                for task in pending:
                    task.cancel()
                if pending:
                    await asyncio.gather(*pending, return_exceptions=True)
        except Exception as exc:  # noqa: BLE001
            _LOGGER.warning("go2rtc ws proxy closed: %s", exc)
        return client_ws


class Go2rtcPtz(HomeAssistantView):
    """Forward a PTZ command to go2rtc's /api/ptz (camera must support PTZ)."""

    url = "/api/go2rtc_proxy/{secret}/ptz"
    name = "api:go2rtc_proxy:ptz"
    requires_auth = False

    def __init__(self, hass: HomeAssistant, secret: str, upstream: str) -> None:
        self.hass = hass
        self._secret = secret
        self._upstream = upstream

    async def get(self, request, secret: str):
        if secret != self._secret:
            raise web.HTTPForbidden()
        src = request.query.get("src", "").strip()
        if not src:
            return web.Response(status=400, text="missing src")
        direction = request.query.get("dir", "").strip()
        if direction not in PTZ_DIRECTIONS:
            return web.Response(
                status=400, text="dir must be left|right|up|down"
            )
        url = f"{self._upstream}/api/ptz?src={src}&dir={direction}"
        try:
            session: ClientSession = async_get_clientsession(self.hass)
            async with session.get(url, timeout=ClientTimeout(total=10)) as resp:
                body = await resp.text()
                status = resp.status
        except Exception as exc:  # noqa: BLE001
            _LOGGER.warning("go2rtc ptz failed: %s", exc)
            return web.Response(status=502, text=str(exc))
        return web.Response(
            status=status, text=body, content_type="application/json"
        )
