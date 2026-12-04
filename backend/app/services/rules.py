"""The base of the rule errors a client may have to say in the user's
Language (issue #138).

A service refuses a write by raising its own exception with an English
message, which the HTTP layer answers as a 422 with the message as
`detail`. That is enough for a developer and for a client that shows it as
it is; the screens of Groups and Shared Expenses must say it in English or
Italian, so their rules also carry a stable `code` — the name of the rule,
never shown — and the names the sentence needs (`params`: a Member's name).
The client looks the code up in its catalog. A rule raised without a code
is still a 422 with its message; the client then says something generic.
"""


class RuleError(Exception):
    """A rule refused the write. `str()` is the English message; `code`,
    when the rule has one, names it for clients, with `params` for the
    names its sentence needs."""

    def __init__(self, message: str, *, code: str | None = None, **params: str) -> None:
        super().__init__(message)
        self.code = code
        self.params = params
