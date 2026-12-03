"""Groups endpoints (issue #139, ADR-0037/0038): the Groups an Account has a
claim in, a Group's page, and its Members — add by picking a Contact Wallet
or by typing a name, rename, remove.

Group data is authorised by claim, not by ownership: an Account that claims
no Member of the Group gets 403 on every endpoint, the same as for a Group
that does not exist (ADR-0037, the Group-side twin of ADR-0003). No response
carries another Account's email or id. A broken rule answers 422 with the
message as `detail`, a taken name 409, like every other resource."""

from fastapi import APIRouter, Depends, HTTPException, Response
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.auth import get_current_account
from app.deps import get_session
from app.models import Account, Group, GroupMember
from app.schemas import (
    GroupCreate,
    GroupOut,
    GroupSummaryOut,
    MemberAdd,
    MemberOut,
    MemberUpdate,
)
from app.services import groups as group_service
from app.services import scoping

router = APIRouter(prefix="/groups", tags=["groups"])

_MEMBER_NAME_TAKEN = "A Member with this name already exists in the Group"


def _claimed_group_or_403(session: Session, account: Account, group_id: int) -> Group:
    """The Group, when the Account claims one of its Members; 403 otherwise —
    including for Groups that don't exist, so a Group is invisible from
    outside (ADR-0037)."""
    try:
        return group_service.claimed_group_or_raise(session, account.id, group_id)
    except group_service.NotInGroup:
        raise HTTPException(status_code=403, detail="Group not found") from None


def _member_or_403(session: Session, group: Group, member_id: int) -> GroupMember:
    try:
        return group_service.member_or_raise(session, group, member_id)
    except group_service.NotInGroup:
        raise HTTPException(status_code=403, detail="Member not found") from None


def _group_out(session: Session, account: Account, group: Group) -> GroupOut:
    """The Group as the caller sees it. `claimed` and `is_me` are all that
    is said about who claimed a Member: the claimer's id never leaves."""
    return GroupOut(
        id=group.id,
        name=group.name,
        members=[
            MemberOut(
                id=view.member.id,
                name=view.member.name,
                position=view.member.position,
                claimed=view.member.account_id is not None,
                is_me=view.member.account_id == account.id,
                wallet_id=view.wallet_id,
            )
            for view in group_service.members_for(session, account.id, group)
        ],
    )


def _conflict(session: Session, detail: str, cause: Exception) -> None:
    """Map a taken name to 409 — from the pre-check or a unique index under
    a race — after rolling back the aborted transaction."""
    session.rollback()
    raise HTTPException(status_code=409, detail=detail) from cause


@router.get("", response_model=list[GroupSummaryOut])
def list_groups(
    account: Account = Depends(get_current_account),
    session: Session = Depends(get_session),
) -> list[GroupSummaryOut]:
    """The Groups the Account has a claim in, for the Groups section of the
    Wallets screen."""
    return [
        GroupSummaryOut(id=group.id, name=group.name, member_count=count)
        for group, count in group_service.list_groups(session, account.id)
    ]


@router.post("", response_model=GroupOut, status_code=201)
def create_group(
    payload: GroupCreate,
    account: Account = Depends(get_current_account),
    session: Session = Depends(get_session),
) -> GroupOut:
    group = group_service.create_group(
        session, account.id, name=payload.name, member_name=payload.member_name
    )
    return _group_out(session, account, group)


@router.get("/{group_id}", response_model=GroupOut)
def read_group(
    group_id: int,
    account: Account = Depends(get_current_account),
    session: Session = Depends(get_session),
) -> GroupOut:
    group = _claimed_group_or_403(session, account, group_id)
    return _group_out(session, account, group)


@router.post("/{group_id}/members", response_model=GroupOut, status_code=201)
def add_member(
    group_id: int,
    payload: MemberAdd,
    account: Account = Depends(get_current_account),
    session: Session = Depends(get_session),
) -> GroupOut:
    """Add a Member by picking a Contact Wallet or by typing a name. A typed
    name that is already one of the caller's Contact Wallets is a 409 whose
    message points at picking it: nothing is linked silently (ADR-0038).
    Answers the whole Group, as every Member write does."""
    group = _claimed_group_or_403(session, account, group_id)
    try:
        if payload.wallet_id is not None:
            group_service.add_member_from_wallet(
                session, account.id, group, payload.wallet_id
            )
        else:
            assert payload.name is not None
            group_service.add_member_by_name(session, account.id, group, payload.name)
    except scoping.NotOwned:
        raise HTTPException(status_code=403, detail="Wallet not found") from None
    except group_service.GroupRuleError as error:
        session.rollback()
        raise HTTPException(status_code=422, detail=str(error))
    except group_service.ContactWalletExists as cause:
        _conflict(
            session,
            f"You already have a Contact Wallet named {cause.args[0]}: "
            "pick it from your Contact Wallets instead",
            cause,
        )
    except group_service.WalletNameTaken as cause:
        _conflict(session, "A Wallet with this name already exists", cause)
    except (group_service.MemberNameTaken, IntegrityError) as cause:
        _conflict(session, _MEMBER_NAME_TAKEN, cause)
    return _group_out(session, account, group)


@router.patch("/{group_id}/members/{member_id}", response_model=GroupOut)
def rename_member(
    group_id: int,
    member_id: int,
    payload: MemberUpdate,
    account: Account = Depends(get_current_account),
    session: Session = Depends(get_session),
) -> GroupOut:
    group = _claimed_group_or_403(session, account, group_id)
    member = _member_or_403(session, group, member_id)
    try:
        group_service.rename_member(session, group, member, payload.name)
    except (group_service.MemberNameTaken, IntegrityError) as cause:
        _conflict(session, _MEMBER_NAME_TAKEN, cause)
    return _group_out(session, account, group)


@router.delete("/{group_id}/members/{member_id}", status_code=204)
def remove_member(
    group_id: int,
    member_id: int,
    account: Account = Depends(get_current_account),
    session: Session = Depends(get_session),
) -> Response:
    """Remove a Member. The Contact Wallets that stood for it stay."""
    group = _claimed_group_or_403(session, account, group_id)
    member = _member_or_403(session, group, member_id)
    try:
        group_service.remove_member(session, group, member)
    except group_service.GroupRuleError as error:
        session.rollback()
        raise HTTPException(status_code=422, detail=str(error))
    return Response(status_code=204)
