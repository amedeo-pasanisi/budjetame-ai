import { useIntl } from 'react-intl'

import {
  type Category,
  type RecurringCost,
  type RecurringIncome,
  type SharedExpenseResult,
  type Transaction,
  type TransactionInput,
  type Wallet,
} from './api'
import { ModalShell } from './ModalShell'
import { TransactionForm, type TransactionInitialValues } from './TransactionForm'
import type { TransactionFormType, WalletTarget } from './transactionFields'

type TransactionModalProps = {
  wallets: Wallet[]
  categories: Category[]
  recurringCosts: RecurringCost[]
  recurringIncomes: RecurringIncome[]
  editing: Transaction | null
  /** Partial initial values for a form that is not editing (issue #124,
   * ADR-0036), passed through to the form: a Draft Transaction opens
   * pre-filled from them. */
  initialValues?: TransactionInitialValues | null
  /** The caller-supplied save (issue #124, ADR-0036), passed through to
   * the form: when set, the form's Save goes through it — Approve for a
   * Draft Transaction — instead of the create or update endpoint. */
  save?: (input: TransactionInput) => Promise<Transaction>
  /** The message the form's banner shows from the start (issue #125,
   * ADR-0036), passed through to the form: the rule a one-tap Approve
   * broke. */
  initialError?: string | null
  /** Passed through to the form (issue #156): the Transfer leg of a
   * mirrored Draft that stays the Account's own to pick. */
  mirrorOwnLeg?: 'source' | 'destination' | null
  /** Passed through to the form (issues #156, #157): the Draft mirrors a
   * linked person's Transaction, so its type, amount, date and Wallets
   * (but `mirrorOwnLeg`) are fixed. */
  fixedByMirror?: boolean
  onSaved: (transaction: Transaction) => void
  /** Passed through to the form (issue #153): what the Shared Expense
   * form wrote. Setting it offers an Expense's "Split with others" switch
   * on a new Transaction. */
  onSharedExpenseSaved?: (result: SharedExpenseResult) => void
  /** Passed through to the form: who the Shared Expense form suggests. */
  recentContactIds?: number[]
  /** Called with the deleted Transaction after a successful single-tap delete
   * (ADR-0031). The screen pushes it into the undo buffer. */
  onDeleted: (deleted: Transaction) => void
  onClose: () => void
  /** Inline entity creation (ADR-0013): opens the Category create modal
   * hosted by the screen, locked to the transaction's current type. */
  onAddCategory: (type: 'expense' | 'income') => void
  /** The freshly created Category the screen reports back: the field selects
   * it, leaving the rest of the draft untouched. */
  categoryToSelect: number | null
  /** Inline entity creation (ADR-0013): opens the Wallet create modal
   * hosted by the screen, for the field whose sentinel was picked — the
   * form's current type rides along so the modal can restrict the
   * allowed Wallet types (ADR-0017). */
  onAddWallet: (target: WalletTarget, type: TransactionFormType) => void
  /** The freshly created Wallet the screen reports back, with the field
   * whose sentinel was picked. */
  walletToSelect: { id: number; target: WalletTarget } | null
  /** Inline entity creation (ADR-0013): opens the Recurring Cost create
   * modal hosted by the screen, stacked on top of this one. */
  onAddRecurringCost: () => void
  /** The freshly created Recurring Cost's id, reported back so the form's
   * Recurring Cost field selects it. */
  recurringCostToSelect: number | null
  /** Inline entity creation (ADR-0013): opens the Recurring Income create
   * modal hosted by the screen, stacked on top of this one. */
  onAddRecurringIncome: () => void
  /** The freshly created Recurring Income's id, reported back so the
   * form's Recurring Income field selects it. */
  recurringIncomeToSelect: number | null
}

/** The create/edit/delete Transaction form inside the shared modal shell
 * (US8–US10, issue #41). The form itself is unchanged from the inline
 * days; the shell adds the dismissal paths — backdrop click, Cancel, and
 * Escape all abandon the draft without saving. */
export function TransactionModal({
  wallets,
  categories,
  recurringCosts,
  recurringIncomes,
  editing,
  initialValues = null,
  save,
  initialError = null,
  mirrorOwnLeg = null,
  fixedByMirror = false,
  onSaved,
  onSharedExpenseSaved,
  recentContactIds,
  onDeleted,
  onClose,
  onAddCategory,
  categoryToSelect,
  onAddWallet,
  walletToSelect,
  onAddRecurringCost,
  recurringCostToSelect,
  onAddRecurringIncome,
  recurringIncomeToSelect,
}: TransactionModalProps) {
  const { formatMessage } = useIntl()
  return (
    <ModalShell
      label={formatMessage({ id: editing === null ? 'txForm.title.new' : 'txForm.title.edit' })}
      onClose={onClose}
    >
      <TransactionForm
        key={editing?.id ?? 'create'}
        wallets={wallets}
        categories={categories}
        recurringCosts={recurringCosts}
        recurringIncomes={recurringIncomes}
        editing={editing}
        initialValues={initialValues}
        save={save}
        initialError={initialError}
        mirrorOwnLeg={mirrorOwnLeg}
        fixedByMirror={fixedByMirror}
        onSaved={onSaved}
        onSharedExpenseSaved={onSharedExpenseSaved}
        recentContactIds={recentContactIds}
        onDeleted={onDeleted}
        onCancel={onClose}
        onAddCategory={onAddCategory}
        categoryToSelect={categoryToSelect}
        onAddWallet={onAddWallet}
        walletToSelect={walletToSelect}
        onAddRecurringCost={onAddRecurringCost}
        recurringCostToSelect={recurringCostToSelect}
        onAddRecurringIncome={onAddRecurringIncome}
        recurringIncomeToSelect={recurringIncomeToSelect}
      />
    </ModalShell>
  )
}
