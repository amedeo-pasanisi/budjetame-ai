/** i18n and accessibility tests for the Import screen (WCAG 3.1.2, 1.3.1,
 * 2.5.3, 4.1.3): the pick, Preview and done phases are said in the Locale;
 * the file input has a name; a row's button is named by what the row shows;
 * a refused read is announced. */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { useEffect } from 'react'
import { fireEvent, screen } from '@testing-library/react'

import { renderWithIntl } from './test/renderWithIntl'

import { ImportScreen } from './ImportScreen'
import { useImportDraft } from './importDraft'
import type { ImportPreview, ImportRow } from './api'

vi.mock('./api', () => {
  class ApiError extends Error {}
  return {
    ApiError,
    TOKEN_KEY: 'budjetame.token',
    apiErrorMessage: (_error: unknown, _conflict: string, fallback: string) => fallback,
    formatEuros: (value: string) => `€${value}`,
    previewImport: vi.fn(),
    confirmImport: vi.fn(),
    validateImportRow: vi.fn(),
    revalidateImportRows: vi.fn(),
  }
})

import { confirmImport, previewImport } from './api'

const previewImportMock = vi.mocked(previewImport)
const confirmImportMock = vi.mocked(confirmImport)

const row = (overrides: Partial<ImportRow>): ImportRow => ({
  row: 1,
  status: 'ok',
  type: 'expense',
  date: '2026-08-01',
  amount: '4.50',
  wallet: 'Cash',
  source_wallet: null,
  destination_wallet: null,
  category: 'Food',
  description: 'Coffee',
  latitude: null,
  longitude: null,
  error: null,
  ...overrides,
})

/** One ready row, one duplicate, one problem. */
const preview: ImportPreview = {
  rows: [
    row({}),
    row({ row: 2, status: 'duplicate', type: 'income', description: null }),
    row({ row: 3, status: 'error', type: 'transfer', error: "Unknown wallet 'Cash'" }),
  ],
  ok_count: 1,
  duplicate_count: 1,
  error_count: 1,
}

function Harness() {
  const controller = useImportDraft()
  useEffect(() => {
    controller.open()
    // The harness mounts once; opening on mount is the whole point.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])
  if (controller.draft === null) return null
  return (
    <ImportScreen
      controller={controller}
      wallets={[]}
      categories={[]}
      onWalletCreated={vi.fn()}
      onCategoryCreated={vi.fn()}
      onDone={vi.fn()}
    />
  )
}

const READ_BUTTON = { en: 'Read and validate', it: 'Leggi e convalida' }
const FILE_LABEL = { en: 'File to import', it: 'File da importare' }

function renderPick(locale: 'en' | 'it') {
  renderWithIntl(<Harness />, { locale })
  fireEvent.change(screen.getByLabelText(FILE_LABEL[locale]), {
    target: { files: [new File(['rows'], 'rows.csv', { type: 'text/csv' })] },
  })
}

async function openPreview(locale: 'en' | 'it') {
  previewImportMock.mockResolvedValue(preview)
  renderPick(locale)
  fireEvent.click(screen.getByRole('button', { name: READ_BUTTON[locale] }))
  await screen.findByRole('list')
}

beforeEach(() => {
  localStorage.setItem('budjetame.token', 'budjetame.token')
  previewImportMock.mockReset()
  confirmImportMock.mockReset()
})

afterEach(() => {
  vi.clearAllMocks()
})

describe('ImportScreen i18n', () => {
  it('says the pick phase in Italian under locale it', () => {
    renderWithIntl(<Harness />, { locale: 'it' })

    expect(screen.getByRole('heading', { name: 'Importa' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Annulla' })).toBeInTheDocument()
    expect(screen.getByText(/Carica un file/)).toHaveTextContent(
      'Nulla viene scritto finché non confermi l\'anteprima.',
    )
    expect(screen.getByRole('button', { name: 'Leggi e convalida' })).toBeDisabled()
  })

  it('keeps the template column names in English, marked as English', () => {
    renderWithIntl(<Harness />, { locale: 'it' })

    expect(screen.getByText(/^date, type, amount, wallet/)).toHaveAttribute('lang', 'en')
  })

  it('says the Preview in Italian under locale it', async () => {
    await openPreview('it')

    expect(screen.getByRole('button', { name: 'Scegli un altro file' })).toBeInTheDocument()
    expect(screen.getByText('1 pronta')).toBeInTheDocument()
    expect(screen.getByText('1 duplicato')).toBeInTheDocument()
    expect(screen.getByText('1 problema')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Importa 1 riga' })).toBeEnabled()
    expect(screen.getByRole('checkbox', { name: 'Seleziona riga 1' })).toBeChecked()
    expect(screen.getByText('2026-08-01 · Spesa')).toBeInTheDocument()
    expect(screen.getByText('2026-08-01 · Entrata')).toBeInTheDocument()
    expect(screen.getByText('2026-08-01 · Trasferimento')).toBeInTheDocument()
    expect(screen.getByText('Pronta')).toBeInTheDocument()
    expect(screen.getByText('Duplicato')).toBeInTheDocument()
    expect(screen.getByText('Problema')).toBeInTheDocument()
    expect(
      screen.getByText(
        'Già nel database o ripetuta in questo file — questa riga verrà saltata.',
      ),
    ).toBeInTheDocument()
  })

  it('says the done phase in Italian under locale it', async () => {
    confirmImportMock.mockResolvedValue([{ warning: true }] as never)
    await openPreview('it')

    fireEvent.click(screen.getByRole('button', { name: 'Importa 1 riga' }))

    expect(await screen.findByText('1 transazione importata.')).toBeInTheDocument()
    expect(
      screen.getByText(
        'Importato — ma l\'importazione ha reso negativo un portafoglio Contanti.',
      ),
    ).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Indietro' })).toBeInTheDocument()
  })
})

describe('ImportScreen accessible names', () => {
  it('names the file input', () => {
    renderWithIntl(<Harness />)

    expect(screen.getByLabelText('File to import')).toHaveAttribute('type', 'file')
  })

  it('names a row button by what the row shows, then the edit action', async () => {
    await openPreview('en')

    const problem = screen.getByRole('button', { name: /, edit row 3$/ })
    expect(problem).not.toHaveAttribute('aria-label')
    expect(problem).toHaveAccessibleName(
      /2026-08-01 · Transfer.*Problem.*€4\.50.*Unknown wallet 'Cash'.*, edit row 3$/,
    )
  })

  it('says the row button edit suffix in Italian under locale it', async () => {
    await openPreview('it')

    expect(screen.getByRole('button', { name: /Pronta.*, modifica riga 1$/ })).toBeInTheDocument()
  })
})

describe('ImportScreen announcements', () => {
  it('announces a refused read as an alert', async () => {
    previewImportMock.mockRejectedValue(new Error('Not a .csv or .xlsx file'))
    renderPick('en')

    fireEvent.click(screen.getByRole('button', { name: 'Read and validate' }))

    expect(await screen.findByRole('alert')).toHaveTextContent('Not a .csv or .xlsx file')
  })
})
