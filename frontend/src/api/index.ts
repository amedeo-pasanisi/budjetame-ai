/** The API client, split by resource behind one shared transport (issue #17).
 * Screens keep importing from './api' — this barrel is that entry point.
 */

export { ApiError, TOKEN_KEY, apiErrorMessage } from './transport'
export { openChangeStream } from './changeStream'
export { setLocale, getLocale, formatEuros, formatSignedEuros, formatMonth, formatShortMonth, formatLedgerDate } from './format'

export {
  type Account,
  deleteAccount,
  fetchAccountLanguage,
  fetchAuthConfig,
  fetchCurrentAccount,
  googleSignIn,
  login,
  register,
  requestPasswordReset,
  resetPassword,
  updateAccountLanguage,
} from './auth'

export {
  type Wallet,
  type WalletInvitation,
  type WalletType,
  createWallet,
  deleteWallet,
  fetchWallets,
  freezeWallet,
  renameWallet,
  undoWalletDelete,
  unfreezeWallet,
} from './wallets'

export {
  type ContactInvitation,
  type ContactInvitationAnswer,
  acceptContactInvitation,
  createContactInvitation,
  cutContactLink,
  fetchContactInvitation,
  revokeContactInvitation,
} from './contactLinks'

export {
  type Category,
  type CategoryType,
  CategoryMergeConflict,
  createCategory,
  deleteCategory,
  fetchCategories,
  mergeCategories,
  updateCategory,
} from './categories'

export {
  type RecurringLink,
  type RecurringLinkInput,
  type Transaction,
  type TransactionFilters,
  type TransactionInput,
  type TransactionPage,
  type TransactionType,
  type ExportFile,
  PAGE_LIMIT,
  createTransaction,
  deleteTransaction,
  exportTransactions,
  fetchTransactions,
  undoTransaction,
  updateTransaction,
} from './transactions'

export {
  type SharedExpenseInput,
  type SharedExpenseResult,
  saveSharedExpense,
} from './sharedExpenses'

export {
  type BudgetView,
  type CategoryExpense,
  type DashboardSummary,
  type MonthBucket,
  type Trend,
  type TrendKind,
  type TrendView,
  fetchBudget,
  fetchDashboardSummary,
  fetchTrend,
} from './dashboard'

export {
  type ImportPreview,
  type ImportRow,
  type ImportRowInput,
  type ImportRowRevalidation,
  type ImportRowStatus,
  type ImportRowValidation,
  confirmImport,
  previewImport,
  revalidateImportRows,
  validateImportRow,
} from './imports'

export {
  type BackupFile,
  exportBackup,
  restoreBackup,
} from './backup'

export {
  type AssistantModel,
  type AssistantProvider,
  type AssistantSettingsInput,
  type AssistantSettingsStatus,
  ASSISTANT_PROVIDERS,
  fetchAssistantModels,
  fetchAssistantSettings,
  removeAssistantSettings,
  saveAssistantSettings,
} from './assistantSettings'

export {
  type AssistantBlock,
  type AssistantMessage,
  type AssistantTurnResult,
  sendAssistantTurn,
} from './assistant'

export {
  type DraftBundleApproval,
  type DraftLink,
  type DraftPurpose,
  type DraftTransaction,
  type DraftTransactionInput,
  type DraftTransactionType,
  approveDraftBundle,
  approveDraftChange,
  approveDraftTransaction,
  createDraftTransaction,
  discardDraftBundle,
  discardDraftTransaction,
  fetchDraftTransactions,
  updateDraftTransaction,
} from './draftTransactions'

export {
  type IntervalUnit,
  type RecurringDefinition,
  type RecurringDefinitionApi,
  type RecurringDefinitionInput,
  type RecurringOccurrence,
} from './recurringDefinitions'

export {
  type RecurringCost,
  type RecurringCostInput,
  createRecurringCost,
  deleteRecurringCost,
  freezeRecurringCost,
  undoRecurringCostDelete,
  unfreezeRecurringCost,
  fetchRecurringCostNextUnpaidOccurrences,
  fetchRecurringCostOccurrences,
  fetchRecurringCosts,
  setRecurringCostOccurrenceSkipped,
  updateRecurringCost,
} from './recurringCosts'

export {
  type RecurringIncome,
  type RecurringIncomeInput,
  createRecurringIncome,
  deleteRecurringIncome,
  freezeRecurringIncome,
  undoRecurringIncomeDelete,
  unfreezeRecurringIncome,
  fetchRecurringIncomeNextUnpaidOccurrences,
  fetchRecurringIncomeOccurrences,
  fetchRecurringIncomes,
  setRecurringIncomeOccurrenceSkipped,
  updateRecurringIncome,
} from './recurringIncomes'
