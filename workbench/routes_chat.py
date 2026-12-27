"""Review submission and hosted conversation warm-up routes."""


from chat_reviews import ChatReviews
from fastapi import APIRouter


def chat_router(chat: ChatReviews) -> APIRouter:
    router = APIRouter()
    router.add_api_route("/api/reviews", chat.admit, methods=["POST"])
    router.add_api_route("/api/warm", chat.warm, methods=["POST"])
    return router
