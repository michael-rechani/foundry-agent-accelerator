"""Voice configuration and live WebSocket routes."""


from fastapi import APIRouter, WebSocket
from lab_settings import Settings
from voice_live import VoiceLiveService


def voice_router(settings: Settings, voice_live: VoiceLiveService) -> APIRouter:
    router = APIRouter()

    @router.get("/api/voice/config")
    async def voice_config():
        return voice_live.config()

    @router.websocket("/api/voice/session")
    async def voice_session(websocket: WebSocket):
        if settings.paused:
            await websocket.close(code=1013)
            return
        await voice_live.handle_websocket(websocket)

    return router
