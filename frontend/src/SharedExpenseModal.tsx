import { useIntl } from 'react-intl'

import { type Category, type Group, type Wallet } from './api'
import { ModalShell } from './ModalShell'
import { SharedExpenseForm } from './SharedExpenseForm'

/** The Shared Expense form inside the shared modal shell (issue #141):
 * backdrop, Escape and Cancel all abandon the draft. */
export function SharedExpenseModal({
  group,
  wallets,
  categories,
  onSaved,
  onClose,
}: {
  group: Group
  wallets: Wallet[]
  categories: Category[]
  onSaved: (group: Group) => void
  onClose: () => void
}) {
  const { formatMessage } = useIntl()
  return (
    <ModalShell label={formatMessage({ id: 'sharedExpenseForm.title' })} onClose={onClose}>
      <SharedExpenseForm
        group={group}
        wallets={wallets}
        categories={categories}
        onSaved={onSaved}
        onCancel={onClose}
      />
    </ModalShell>
  )
}
