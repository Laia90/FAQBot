import logging

import httpx

logger = logging.getLogger(__name__)


class ReplySendError(Exception):
    """The reply Activity could not be delivered via the Bot Connector."""


class BotConnectorSender:
    """Deliver reply Activities through the Bot Connector REST API.

    The Bot Framework protocol expects the messaging endpoint to answer
    HTTP 200 and deliver activities asynchronously against the serviceUrl
    of the incoming activity (the same pattern Azure Bot Service uses in
    production; the Playground/Emulator hosts a local connector there).
    """

    def __init__(
        self,
        timeout_seconds: float = 10.0,
    ):
        self._timeout_seconds = timeout_seconds

    async def send_reply(
        self,
        service_url: str,
        conversation_id: str,
        reply: dict,
    ) -> None:
        """POST the reply as a response to the source activity."""

        if not service_url:
            raise ReplySendError("Keine serviceUrl in der Incoming-Activity.")

        url = (
            f"{service_url.rstrip('/')}"
            f"/v3/conversations/{conversation_id}/activities"
        )
        reply_to_id = reply.get("replyToId")
        if reply_to_id:
            url = f"{url}/{reply_to_id}"

        try:
            async with httpx.AsyncClient(timeout=self._timeout_seconds) as client:
                response = await client.post(url, json=reply)
                response.raise_for_status()
        except httpx.HTTPError as exc:
            raise ReplySendError(
                f"Reply-Activity nicht sendbar an {url}: {exc}"
            ) from exc
        # Bot Connector quittiert mit {"id": "<neue Activity-ID>"} — die
        # brauchen wir, um die Karte später per PUT zu aktualisieren.
        try:
            return response.json().get("id")
        except Exception:
            return None

    async def update_reply(
        self,
        service_url: str,
        conversation_id: str,
        activity_id: str,
        reply: dict,
    ) -> None:
        """Replace a previously sent activity (Bot Connector REST: PUT).

        Genutzt für den Loading-Card-Flow: der Platzhalter wird durch die
        fertige Antwort-Karte ersetzt, ohne eine zweite Nachricht zu
        erzeugen. Scheitert das (Kanal unterstützt kein Update), wirft die
        Methode ReplySendError — der Aufrufer fällt dann auf POST zurück.
        """

        if not (service_url and activity_id):
            raise ReplySendError("update_reply braucht serviceUrl und Activity-ID.")

        url = (
            f"{service_url.rstrip('/')}"
            f"/v3/conversations/{conversation_id}/activities/{activity_id}"
        )
        try:
            async with httpx.AsyncClient(timeout=self._timeout_seconds) as client:
                response = await client.put(url, json=reply)
                response.raise_for_status()
        except httpx.HTTPError as exc:
            raise ReplySendError(
                f"Activity-Update nicht sendbar an {url}: {exc}"
            ) from exc
