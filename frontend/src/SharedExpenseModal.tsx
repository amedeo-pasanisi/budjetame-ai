import { useIntl } from 'react-intl'

import { type Category, type Group, type SharedExpense, type Wallet } from './api'
import { ModalShell } from './ModalShell'
import { SharedExpenseForm } from './SharedExpenseForm'

/** The Shared Expense form inside the shared modal shell (issue #141):
 * backdrop, Escape and Cancel all abandon the draft. With `editing` it
 * corrects that Shared Expense, and can delete it (issue #143). */
export function SharedExpenseModal({
  group,
  wallets,
  categories,
  editing = null,
  onSaved,
  onDeleted,
  onClose,
}: {
  group: Group
  wallets: Wallet[]
  categories: Category[]
  editing?: SharedExpense | null
  onSaved: (group: Group) => void
  onDeleted?: (sharedExpenseId: number) => void
  onClose: () => void
}) {
  const { formatMessage } = useIntl()
  return (
    <ModalShell
      label={formatMessage({
        id: editing === null ? 'sharedExpenseForm.title' : 'sharedExpenseForm.title.edit',
      })}
      onClose={onClose}
    >
      <SharedExpenseForm
        key={editing?.id ?? 'new'}
        group={group}
        wallets={wallets}
        categories={categories}
        editing={editing}
        onSaved={onSaved}
        onDeleted={onDeleted}
        onCancel={onClose}
      />
    </ModalShell>
  )
}
