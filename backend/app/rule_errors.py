"""How a broken rule is answered (issue #152): 422 with the service's
English message as `detail`, as everywhere, plus — when the rule names
itself (`app.services.rules.RuleError`) — its stable `code` and `params`,
which the app turns into a sentence in the user's Language.

    except shared_expense_service.SharedExpenseRuleError as error:
        raise rule_violation(error) from None
"""

from fastapi import HTTPException, Request
from fastapi.responses import JSONResponse

from app.services.rules import RuleError


class RuleViolation(HTTPException):
    """A 422 that also says which rule: see `rule_violation`."""

    def __init__(self, detail: str, code: str, params: dict[str, str]) -> None:
        super().__init__(status_code=422, detail=detail)
        self.code = code
        self.params = params


def rule_violation(error: Exception) -> HTTPException:
    """The 422 for a rule error: with its code when it has one, the plain
    `detail`-only answer otherwise."""
    if isinstance(error, RuleError) and error.code is not None:
        return RuleViolation(str(error), error.code, dict(error.params))
    return HTTPException(status_code=422, detail=str(error))


async def rule_violation_handler(request: Request, exc: Exception) -> JSONResponse:
    """`{"detail", "code", "params"}`: `detail` stays where every other
    error has it, so a client that knows no codes reads it as before."""
    assert isinstance(exc, RuleViolation)
    return JSONResponse(
        status_code=exc.status_code,
        content={"detail": exc.detail, "code": exc.code, "params": exc.params},
    )
