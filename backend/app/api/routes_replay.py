from fastapi import APIRouter, HTTPException, Request

from app.api.ws_live import Subscription, viewport
from app.ingestion.replay import Replay, ReplayControl

router = APIRouter(prefix="/api/replay")
world = Subscription(action="subscribe", bbox=(-180, -90, 180, 90))


def _status(replay: Replay) -> dict:
    return {
        "configured": replay.path is not None,
        "active": replay.active,
        "playing": replay.playing,
        "speed": replay.speed,
        "start": replay.times[0] if replay.times else None,
        "end": replay.times[-1] if replay.times else None,
        "timestamp": replay.timestamp,
        "error": replay.error,
        "vessels": list(viewport(replay.store, world).values()) if replay.active else [],
    }


@router.get("")
async def status(request: Request) -> dict:
    return _status(request.app.state.replay)


@router.post("")
async def control(request: Request, command: ReplayControl) -> dict:
    replay = request.app.state.replay
    if not replay.path:
        raise HTTPException(409, "Replay has no configured source")
    try:
        replay.control(command)
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from None
    return _status(replay)
