import { useIntl } from 'react-intl'

import { type Group } from './api'
import { GroupForm } from './GroupForm'
import { ModalShell } from './ModalShell'

/** The create-Group form inside the shared modal shell (issue #139):
 * backdrop, Escape and Cancel all abandon the draft. */
export function GroupModal({
  onCreated,
  onClose,
}: {
  onCreated: (group: Group) => void
  onClose: () => void
}) {
  const { formatMessage } = useIntl()
  return (
    <ModalShell label={formatMessage({ id: 'groupForm.title' })} onClose={onClose}>
      <GroupForm onCreated={onCreated} onCancel={onClose} />
    </ModalShell>
  )
}
