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
