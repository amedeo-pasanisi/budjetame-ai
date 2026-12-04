import { useState } from 'react'
import { useIntl } from 'react-intl'

import type {
  Category,
  DraftTransaction,
  SharedExpenseInput,
  SharedExpenseResult,
  Wallet,
} from './api'
import { ModalShell } from './ModalShell'
import { SharedExpenseForm } from './SharedExpenseForm'
import { sharedExpenseStart } from './sharedExpenses'

/** A Shared Expense the Assistant wrote that could not be saved as it
 * stands (issue #161): the Shared Expense form, pre-filled from its lines,
 * with the rule that refused it in the banner. Its Save is the bundle's
 * Approve with the form's payload, so the Drafts go in the same step. */
export function DraftBundleModal({
  drafts,
  wallets,
  categories,
  message,
  choices,
  save,
  onSaved,
  onClose,
}: {
  drafts: DraftTransaction[]
  wallets: Wallet[]
  categories: Category[]
  message: string | null
  /** What the card had chosen, over what the lines carry. */
  choices: { walletId: number | null; categoryId: number | null }
  save: (input: SharedExpenseInput) => Promise<SharedExpenseResult>
  onSaved: (result: SharedExpenseResult) => void
  onClose: () => void
}) {
  const { formatMessage } = useIntl()
  const [start] = useState(() => {
    const contacts = wallets.filter((wallet) => wallet.type === 'contact' && !wallet.frozen)
    const read = sharedExpenseStart(drafts, contacts)
    return {
      ...read,
      walletId: choices.walletId ?? read.walletId,
      categoryId: choices.categoryId ?? read.categoryId,
    }
  })
  const [amount, setAmount] = useState(start.amount)
  const [date, setDate] = useState(start.date)
  const [description, setDescription] = useState(start.description)
  return (
    <ModalShell label={formatMessage({ id: 'drafts.bundle.title' })} onClose={onClose}>
      <SharedExpenseForm
        typeSelector={null}
        wallets={wallets}
        categories={categories}
        amount={amount}
        onAmountChange={setAmount}
        date={date}
        onDateChange={setDate}
        description={description}
        onDescriptionChange={setDescription}
        start={start}
        initialError={message}
        save={save}
        onSaved={onSaved}
        onCancel={onClose}
      />
    </ModalShell>
  )
}
