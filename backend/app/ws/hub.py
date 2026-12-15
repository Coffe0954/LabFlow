"""Рассылка обновлений очереди всем подписчикам по WebSocket."""

import logging
from collections import defaultdict
from typing import Any

from fastapi import WebSocket, status

logger = logging.getLogger(__name__)


class QueueHub:
    def __init__(self) -> None:
        self._subs: dict[int, dict[WebSocket, int]] = defaultdict(dict)

    def add(self, queue_id: int, ws: WebSocket, user_id: int) -> None:
        self._subs[queue_id][ws] = user_id

    def remove(self, queue_id: int, ws: WebSocket) -> None:
        subs = self._subs.get(queue_id)
        if subs is not None:
            subs.pop(ws, None)
            if not subs:
                del self._subs[queue_id]

    def active_queue_ids(self) -> list[int]:
        return list(self._subs)

    def subscribers(self, queue_id: int) -> int:
        return len(self._subs.get(queue_id, ()))

    async def disconnect_deleted(self, user_id: int, queue_ids: set[int]) -> None:
        disconnected = [
            (queue_id, ws)
            for queue_id, subscriptions in self._subs.items()
            for ws, subscriber_id in subscriptions.items()
            if queue_id in queue_ids or subscriber_id == user_id
        ]
        for queue_id, ws in disconnected:
            self.remove(queue_id, ws)
        for _, ws in disconnected:
            try:
                await ws.close(code=status.WS_1008_POLICY_VIOLATION)
            except Exception:
                logger.debug("WebSocket уже отключён", exc_info=True)

    async def broadcast(self, queue_id: int, message: dict[str, Any]) -> None:
        for ws in list(self._subs.get(queue_id, ())):
            if ws not in self._subs.get(queue_id, ()):
                continue
            try:
                await ws.send_json(message)
            except Exception:  # клиент отвалился — просто убираем его
                logger.debug("WebSocket отключён при рассылке", exc_info=True)
                self.remove(queue_id, ws)


hub = QueueHub()
