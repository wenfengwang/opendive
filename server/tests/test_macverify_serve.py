import aiohttp
import pytest
from aiohttp.test_utils import TestServer

from macverify.serve import need_token, session_log
from sd_server.app import create_app

from conftest import TOKEN


@pytest.mark.parametrize("token, cases", [
    (TOKEN, [({}, 401), ({"Authorization": "Bearer wrong"}, 401), ({"Authorization": f"Bearer {TOKEN}"}, 409)]),
    (None, [({}, 409)]),
])
async def test_test_routes_need_the_configured_token(token, cases):
    app = create_app(token=token, script=lambda: [])
    app.middlewares.append(need_token)
    app.router.add_get("/macverify/log", session_log)
    server = TestServer(app)
    await server.start_server()
    try:
        async with aiohttp.ClientSession() as http:
            for headers, status in cases:
                async with http.get(server.make_url("/macverify/log"), headers=headers) as response:
                    assert response.status == status
    finally:
        await server.close()
