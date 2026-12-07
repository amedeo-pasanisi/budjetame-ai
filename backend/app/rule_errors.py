"""How a broken rule is answered (issue #152): 422 with the service's
English message as `detail`, as everywhere, plus — when the rule names
itself (`app.services.rules.RuleError`) — its stable `code` and `params`,
which the app turns into a sentence in the user's Language.

    except contact_link_service.ContactLinkRuleError as error:
        raise rule_violation(error) from None

A foreign or missing row stays a 403 (ADR-0003). When the refusal is also
a rule the app must say — the definition a Recurring link names (ADR-0041)
— the 403 carries the same `code` and `params`:

    except scoping.NotOwned as error:
        raise not_owned(error, "Wallet or Category not found") from None
"""

from fastapi import HTTPException, Request
from fastapi.responses import JSONResponse

from app.services.rules import RuleError


class RuleViolation(HTTPException):
    """A refusal that also says which rule: see `rule_violation` (422) and
    `not_owned` (403)."""

    def __init__(
        self, detail: str, code: str, params: dict[str, str], *, status_code: int = 422
    ) -> None:
        super().__init__(status_code=status_code, detail=detail)
        self.code = code
        self.params = params


def rule_violation(error: Exception) -> HTTPException:
    """The 422 for a rule error: with its code when it has one, the plain
    `detail`-only answer otherwise."""
    if isinstance(error, RuleError) and error.code is not None:
        return RuleViolation(str(error), error.code, dict(error.params))
    return HTTPException(status_code=422, detail=str(error))


def not_owned(error: Exception, detail: str) -> HTTPException:
    """The 403 for a foreign or missing row (ADR-0003): `detail` as every
    handler words it, and — when the refusal names itself as a rule — its
    code and params beside it, so the app can say it where it belongs."""
    if isinstance(error, RuleError) and error.code is not None:
        return RuleViolation(detail, error.code, dict(error.params), status_code=403)
    return HTTPException(status_code=403, detail=detail)


async def rule_violation_handler(request: Request, exc: Exception) -> JSONResponse:
    """`{"detail", "code", "params"}`: `detail` stays where every other
    error has it, so a client that knows no codes reads it as before."""
    assert isinstance(exc, RuleViolation)
    return JSONResponse(
        status_code=exc.status_code,
        content={"detail": exc.detail, "code": exc.code, "params": exc.params},
    )
