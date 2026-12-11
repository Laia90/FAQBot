from app.core.exceptions.base import FaqBotError


class EvalRunsDbNotFoundError(FaqBotError):
    """The configured evaluation run database does not exist."""


class EvalRunsDbReadError(FaqBotError):
    """The configured evaluation run database could not be read."""
