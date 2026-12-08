import pytest
from starlette.requests import Request
from starlette.responses import Response

from app.config.settings import Settings
from app.middleware.profiling.profiler import Profiler


@pytest.mark.asyncio
async def test_profiler_does_not_record_requests_by_default(
    monkeypatch,
    tmp_path,
) -> None:
    monkeypatch.delenv("ENABLE_PROFILER", raising=False)

    settings = Settings(
        _env_file=None,
        PROFILER_OUTPUT_PATH=str(tmp_path / "profile.html"),
    )
    monkeypatch.setattr(
        "app.middleware.profiling.profiler.get_settings",
        lambda: settings,
    )
    profiler = Profiler({"/chat"})
    request = Request(
        {
            "type": "http",
            "asgi": {"version": "3.0"},
            "http_version": "1.1",
            "method": "POST",
            "scheme": "http",
            "path": "/chat",
            "raw_path": b"/chat",
            "query_string": b"",
            "headers": [],
            "client": ("test", 123),
            "server": ("test", 80),
        }
    )

    async def call_next(_request: Request) -> Response:
        return Response(status_code=200)

    response = await profiler.profile(request, call_next)

    assert response.status_code == 200
    assert list(tmp_path.iterdir()) == []
