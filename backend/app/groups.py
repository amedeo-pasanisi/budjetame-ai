"""Groups endpoints (issue #139, ADR-0037/0038): the Groups an Account has a
claim in, a Group's page and its name, and its Members — add by picking a Contact Wallet
or by typing a name, rename, remove. Since issue #140 also the Group's
invitation link (revoke here, preview and join under `/invitations`) and
the answer to an unresolved Member.

Group data is authorised by claim, not by ownership: an Account that claims
no Member of the Group gets 403 on every endpoint, the same as for a Group
that does not exist (ADR-0037, the Group-side twin of ADR-0003). No response
carries another Account's email or id. A broken rule answers 422 with the
message as `detail`, a taken name 409, like every other resource.

Every write here that the Group's other Accounts can see ends with
`signal.group(group)` (issue #148, `app/change_signal.py`): their open apps
are told that something changed and re-read. Creating a Group, answering
"same person?" and opening a Group touch only the caller's own data and
signal nobody."""

from collections.abc import Iterator
from contextlib import contextmanager
from decimal import Decimal
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Response
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.auth import get_current_account
from app.change_signal import ChangeSignal
from app.deps import get_session
from app.models import Account, Group, GroupMember, SharedExpense
from app.rule_errors import rule_violation
from app.schemas import (
    GroupCreate,
    GroupOut,
    GroupSummaryOut,
    GroupUpdate,
    InvitationJoin,
    InvitationMemberOut,
    InvitationOut,
    MemberAdd,
    MemberLinkResolve,
    MemberOut,
    MemberUpdate,
    SharedExpenseCreate,
    SharedExpenseOut,
    ShareOut,
    SideOut,
    TallyOut,
)
from app.services import groups as group_service
from app.services import scoping
from app.services import shared_expenses as shared_expense_service
from app.services import wallets as wallet_service
from app.services.rules import RuleError
from app.services.transactions import TransactionRuleError

router = APIRouter(prefix="/groups", tags=["groups"])
# The invitation link's own endpoints (issue #140): the one door into a
# Group for an Account that claims nothing in it, authorised by the token
# instead of by claim. They still need a signed-in Account — the link sends
# a visitor through sign in or register first.
invitations_router = APIRouter(prefix="/invitations", tags=["groups"])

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


def group_out(session: Session, account: Account, group: Group) -> GroupOut:
    """The Group as the caller sees it. `claimed` and `is_me` are all that
    is said about who claimed a Member: the claimer's id never leaves.
    Beside each other Member goes the Balance of the caller's own Contact
    Wallet for it, and on each Shared Expense every Member's side in one
    word (issue #144)."""
    balances = wallet_service.wallet_balances(session, account.id)
    shared_expenses = shared_expense_service.shared_expenses_of(session, group)
    sides = shared_expense_service.side_states(session, group, shared_expenses)
    return GroupOut(
        id=group.id,
        name=group.name,
        invitation_token=group.invitation_token,
        members=[
            MemberOut(
                id=view.member.id,
                name=view.member.name,
                position=view.member.position,
                claimed=view.member.account_id is not None,
                is_me=view.member.account_id == account.id,
                wallet_id=view.wallet_id,
                match_wallet_id=view.match_wallet_id,
                wallet_balance=(
                    None
                    if view.wallet_id is None
                    else balances.get(view.wallet_id, Decimal("0.00"))
                ),
            )
            for view in group_service.members_for(session, account.id, group)
        ],
        shared_expenses=[
            SharedExpenseOut(
                id=view.shared_expense.id,
                date=view.shared_expense.date.isoformat(),
                amount=view.shared_expense.amount,
                description=view.shared_expense.description,
                payer_member_id=view.payer_member_id,
                entered_by_member_id=view.shared_expense.entered_by_member_id,
                changed_by_member_id=view.shared_expense.changed_by_member_id,
                shares=[
                    ShareOut(member_id=share.member_id, amount=share.amount)
                    for share in view.shares
                ],
                sides=[
                    SideOut(member_id=member_id, state=state.value)
                    for member_id, state in sides[view.shared_expense.id].items()
                ],
            )
            for view in shared_expenses
        ],
        tally=[
            TallyOut(
                member_id=row.member_id,
                other_member_id=row.other_member_id,
                amount=row.amount,
            )
            for row in shared_expense_service.group_tally(session, group, shared_expenses)
        ],
    )


def shared_expense_fields(payload: SharedExpenseCreate) -> dict[str, Any]:
    """What the Shared Expense form sent, as the keyword arguments of the
    service that enters or corrects one: typed Shares become `typed_shares`,
    Member id to Share."""
    fields = payload.model_dump(exclude={"shares"})
    fields["typed_shares"] = (
        {share.member_id: share.amount for share in payload.shares}
        if payload.shares is not None
        else None
    )
    return fields


@contextmanager
def shared_expense_errors(
    *,
    member_not_found: str = "Member not found",
    reference_not_found: str = "Wallet or Category not found",
) -> Iterator[None]:
    """The answers to what entering or correcting a Shared Expense may
    raise, in one place for every handler that does (the Group's own, and
    the Approve of a Draft Shared Expense): 403 for a Member of another
    Group and for a foreign Wallet or Category, 422 for a broken rule —
    with its code, when the rule names itself (issue #138)."""
    try:
        yield
    except group_service.NotInGroup:
        raise HTTPException(status_code=403, detail=member_not_found) from None
    except scoping.NotOwned:
        raise HTTPException(status_code=403, detail=reference_not_found) from None
    except RuleError as error:
        raise rule_violation(error) from None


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
    return group_out(session, account, group)


@router.get("/{group_id}", response_model=GroupOut)
def read_group(
    group_id: int,
    account: Account = Depends(get_current_account),
    session: Session = Depends(get_session),
) -> GroupOut:
    """A Group's page. Opening it is also when the caller catches up with
    Members others added since (issue #140): a free name gets its Contact
    Wallet at once, a name the caller already uses comes back unresolved,
    with the question to answer."""
    group = _claimed_group_or_403(session, account, group_id)
    try:
        group_service.link_new_members(session, account.id, group)
    except IntegrityError:
        # A Wallet took one of the names in the same instant: that Member
        # simply stays unresolved until the next read.
        session.rollback()
    return group_out(session, account, group)


@router.patch("/{group_id}", response_model=GroupOut)
def rename_group(
    group_id: int,
    payload: GroupUpdate,
    account: Account = Depends(get_current_account),
    session: Session = Depends(get_session),
    signal: ChangeSignal = Depends(),
) -> GroupOut:
    """Rename the Group (issue #138). Any Account in it may, and everyone
    in it reads the new name."""
    group = _claimed_group_or_403(session, account, group_id)
    group_service.rename_group(session, group, payload.name)
    signal.group(group)
    return group_out(session, account, group)


@router.post("/{group_id}/members", response_model=GroupOut, status_code=201)
def add_member(
    group_id: int,
    payload: MemberAdd,
    account: Account = Depends(get_current_account),
    session: Session = Depends(get_session),
    signal: ChangeSignal = Depends(),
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
        raise rule_violation(error) from None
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
    signal.group(group)
    return group_out(session, account, group)


@router.patch("/{group_id}/members/{member_id}", response_model=GroupOut)
def rename_member(
    group_id: int,
    member_id: int,
    payload: MemberUpdate,
    account: Account = Depends(get_current_account),
    session: Session = Depends(get_session),
    signal: ChangeSignal = Depends(),
) -> GroupOut:
    group = _claimed_group_or_403(session, account, group_id)
    member = _member_or_403(session, group, member_id)
    try:
        group_service.rename_member(session, group, member, payload.name)
    except (group_service.MemberNameTaken, IntegrityError) as cause:
        _conflict(session, _MEMBER_NAME_TAKEN, cause)
    signal.group(group)
    return group_out(session, account, group)


@router.delete("/{group_id}/members/{member_id}", status_code=204)
def remove_member(
    group_id: int,
    member_id: int,
    account: Account = Depends(get_current_account),
    session: Session = Depends(get_session),
    signal: ChangeSignal = Depends(),
) -> Response:
    """Remove a Member. The Contact Wallets that stood for it stay."""
    group = _claimed_group_or_403(session, account, group_id)
    member = _member_or_403(session, group, member_id)
    try:
        group_service.remove_member(session, group, member)
    except group_service.GroupRuleError as error:
        session.rollback()
        raise rule_violation(error) from None
    signal.group(group)
    return Response(status_code=204)


@router.post("/{group_id}/members/{member_id}/link", response_model=GroupOut)
def resolve_member_link(
    group_id: int,
    member_id: int,
    payload: MemberLinkResolve,
    account: Account = Depends(get_current_account),
    session: Session = Depends(get_session),
) -> GroupOut:
    """Answer "same person?" for a Member the caller has no Contact Wallet
    for (ADR-0038): link the existing Wallet, or name a new one for someone
    else. A Wallet name already in use is the name-conflict 409."""
    group = _claimed_group_or_403(session, account, group_id)
    member = _member_or_403(session, group, member_id)
    try:
        group_service.resolve_member_link(
            session,
            account.id,
            group,
            member,
            wallet_id=payload.wallet_id,
            name=payload.name,
        )
    except scoping.NotOwned:
        raise HTTPException(status_code=403, detail="Wallet not found") from None
    except group_service.GroupRuleError as error:
        session.rollback()
        raise rule_violation(error) from None
    except (group_service.WalletNameTaken, IntegrityError) as cause:
        _conflict(session, "A Wallet with this name already exists", cause)
    return group_out(session, account, group)


@router.post("/{group_id}/invitation/revoke", response_model=GroupOut)
def revoke_invitation(
    group_id: int,
    account: Account = Depends(get_current_account),
    session: Session = Depends(get_session),
    signal: ChangeSignal = Depends(),
) -> GroupOut:
    """Replace the Group's invitation link (issue #140): the old one stops
    working. Any Account in the Group may do it."""
    group = _claimed_group_or_403(session, account, group_id)
    group_service.revoke_invitation(session, group)
    signal.group(group)
    return group_out(session, account, group)


@router.post("/{group_id}/leave", status_code=204)
def leave_group(
    group_id: int,
    account: Account = Depends(get_current_account),
    session: Session = Depends(get_session),
    signal: ChangeSignal = Depends(),
) -> Response:
    """Leave the Group by releasing one's claim (issue #145, ADR-0037). The
    Member stays as a name with its Shares and payments; the caller keeps
    its Wallets and Transactions, loses its pending Drafts from this Group
    and gets 403 for it from now on. The last Account to leave ends the
    Group — there is no other way to delete one. The others see a claim
    go: they are collected before the write, since afterwards the caller
    is no longer in the Group, and signalled after it (issue #148)."""
    group = _claimed_group_or_403(session, account, group_id)
    others = group_service.others_in_group(session, group.id, account.id)
    group_service.leave_group(session, account.id, group)
    signal.accounts(others)
    return Response(status_code=204)


@router.post("/{group_id}/shared-expenses", response_model=GroupOut, status_code=201)
def create_shared_expense(
    group_id: int,
    payload: SharedExpenseCreate,
    account: Account = Depends(get_current_account),
    session: Session = Depends(get_session),
    signal: ChangeSignal = Depends(),
) -> GroupOut:
    """Enter a Shared Expense any Member paid, split equally or with typed
    Shares (issues #141, #142). When the caller paid, their own
    Transactions exist on Save — an Expense for their own Share, a Transfer
    to each other Member's Contact Wallet. Every other Account it concerns
    has Draft Transactions, which only its own Approve turns into
    Transactions (ADR-0039); entered on someone's behalf, that goes for the
    caller too and nothing is written to any ledger. One database
    transaction: a broken rule (422), a Member of another Group or a
    foreign Wallet or Category (403) writes nothing. Answers the whole
    Group."""
    group = _claimed_group_or_403(session, account, group_id)
    with shared_expense_errors():
        shared_expense_service.create_shared_expense(
            session, account.id, group, **shared_expense_fields(payload)
        )
    signal.group(group)
    return group_out(session, account, group)


def _shared_expense_or_403(
    session: Session, group: Group, shared_expense_id: int
) -> SharedExpense:
    """A Shared Expense of the Group; 403 for one of another Group, a
    missing one and a deleted one alike."""
    try:
        return shared_expense_service.shared_expense_or_raise(
            session, group, shared_expense_id
        )
    except group_service.NotInGroup:
        raise HTTPException(
            status_code=403, detail="Shared Expense not found"
        ) from None


@router.patch(
    "/{group_id}/shared-expenses/{shared_expense_id}", response_model=GroupOut
)
def correct_shared_expense(
    group_id: int,
    shared_expense_id: int,
    payload: SharedExpenseCreate,
    account: Account = Depends(get_current_account),
    session: Session = Depends(get_session),
    signal: ChangeSignal = Depends(),
) -> GroupOut:
    """Correct a Shared Expense, one's own or anyone's (issue #143): the
    whole of it is sent, as on entering it. The caller's own Transactions
    for it change at once; a side still pending changes by itself; an
    Account that already Approved is proposed a replacement — or a removal
    when it is left with no Share — and nothing in its ledger moves before
    its own Approve (ADR-0039). `wallet_id` and `category_id` are the
    caller's own side: the Wallet is needed when the correction makes the
    caller the payer and there is none to keep. One database transaction;
    status codes as on entering one. Answers the whole Group."""
    group = _claimed_group_or_403(session, account, group_id)
    shared_expense = _shared_expense_or_403(session, group, shared_expense_id)
    with shared_expense_errors():
        shared_expense_service.correct_shared_expense(
            session, account.id, group, shared_expense, **shared_expense_fields(payload)
        )
    signal.group(group)
    return group_out(session, account, group)


@router.delete("/{group_id}/shared-expenses/{shared_expense_id}", status_code=204)
def delete_shared_expense(
    group_id: int,
    shared_expense_id: int,
    account: Account = Depends(get_current_account),
    session: Session = Depends(get_session),
    signal: ChangeSignal = Depends(),
) -> Response:
    """Delete a Shared Expense, one's own or anyone's (issue #143). It is
    listed for nobody from then on. The caller's own Transactions for it
    are removed at once, pending Drafts go by themselves, and an Account
    that already Approved is proposed a removal it Approves (ADR-0039).
    A frozen Wallet under the caller's own Transactions is a 422 and
    nothing is deleted."""
    group = _claimed_group_or_403(session, account, group_id)
    shared_expense = _shared_expense_or_403(session, group, shared_expense_id)
    try:
        shared_expense_service.delete_shared_expense(
            session, account.id, group, shared_expense
        )
    except group_service.NotInGroup:
        raise HTTPException(
            status_code=403, detail="Shared Expense not found"
        ) from None
    except TransactionRuleError as error:
        raise rule_violation(error) from None
    signal.group(group)
    return Response(status_code=204)


def _invited_group_or_403(session: Session, token: str) -> Group:
    """The Group behind a live invitation token; 403 for a revoked or
    unknown one, the answer every foreign or missing row gets."""
    try:
        return group_service.invited_group_or_raise(session, token)
    except group_service.NotInGroup:
        raise HTTPException(status_code=403, detail="Invitation not found") from None


@invitations_router.get("/{token}", response_model=InvitationOut)
def read_invitation(
    token: str,
    account: Account = Depends(get_current_account),
    session: Session = Depends(get_session),
) -> InvitationOut:
    """What the join step shows before joining: the Group's name and its
    unclaimed Member names, nothing else (ADR-0037)."""
    group = _invited_group_or_403(session, token)
    return InvitationOut(
        group_name=group.name,
        unclaimed_members=[
            InvitationMemberOut(id=member.id, name=member.name)
            for member in group_service.unclaimed_members(session, group)
        ],
        joined_group_id=(
            group.id if group_service.claims_member(session, account.id, group) else None
        ),
    )


@invitations_router.post("/{token}/join", response_model=GroupOut)
def join_group(
    token: str,
    payload: InvitationJoin,
    account: Account = Depends(get_current_account),
    session: Session = Depends(get_session),
    signal: ChangeSignal = Depends(),
) -> GroupOut:
    """Join the Group behind the link: claim an unclaimed Member or add
    oneself under a typed name. From here on the caller sees the same Group
    as everyone in it, with a Contact Wallet for every other Member whose
    name was free; the others come back unresolved (ADR-0038). An Account
    already in the Group, or a Member someone claimed, is a 422."""
    group = _invited_group_or_403(session, token)
    try:
        group_service.join_group(
            session,
            account.id,
            group,
            member_id=payload.member_id,
            name=payload.name,
        )
    except group_service.NotInGroup:
        session.rollback()
        raise HTTPException(status_code=403, detail="Member not found") from None
    except group_service.GroupRuleError as error:
        session.rollback()
        raise rule_violation(error) from None
    except (group_service.MemberNameTaken, IntegrityError) as cause:
        _conflict(session, _MEMBER_NAME_TAKEN, cause)
    signal.group(group)
    return group_out(session, account, group)
