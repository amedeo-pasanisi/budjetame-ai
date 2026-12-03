import { useIntl } from 'react-intl'

import { type Group, type GroupMember, type Wallet } from './api'
import { MemberForm } from './MemberForm'
import { ModalShell } from './ModalShell'

type MemberModalProps = {
  group: Group
  /** The Account's active Wallets: the add form picks among the Contact
   * ones and checks a typed name against them. */
  wallets: Wallet[]
  /** The Member being edited; absent while adding. */
  member?: GroupMember
  onChanged: (group: Group) => void
  onRemoved: (memberId: number) => void
  onClose: () => void
}

/** The add / edit Member form inside the shared modal shell (issue #139):
 * backdrop, Escape and Cancel all abandon the draft. */
export function MemberModal({
  group,
  wallets,
  member,
  onChanged,
  onRemoved,
  onClose,
}: MemberModalProps) {
  const { formatMessage } = useIntl()
  return (
    <ModalShell
      label={formatMessage({
        id: member === undefined ? 'memberForm.title.add' : 'memberForm.title.edit',
      })}
      onClose={onClose}
    >
      <MemberForm
        key={member?.id ?? 'add'}
        group={group}
        wallets={wallets}
        member={member}
        onChanged={onChanged}
        onRemoved={onRemoved}
        onCancel={onClose}
      />
    </ModalShell>
  )
}
