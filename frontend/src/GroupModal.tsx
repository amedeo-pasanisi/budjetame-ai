import { useIntl } from 'react-intl'

import { type Group } from './api'
import { GroupForm } from './GroupForm'
import { ModalShell } from './ModalShell'

/** The Group form inside the shared modal shell (issue #139): backdrop,
 * Escape and Cancel all abandon the draft. With `editing` it renames that
 * Group (issue #138); without, it creates one. */
export function GroupModal({
  editing,
  onSaved,
  onClose,
}: {
  editing?: Group
  onSaved: (group: Group) => void
  onClose: () => void
}) {
  const { formatMessage } = useIntl()
  return (
    <ModalShell
      label={formatMessage({
        id: editing !== undefined ? 'groupForm.title.rename' : 'groupForm.title',
      })}
      onClose={onClose}
    >
      <GroupForm editing={editing} onSaved={onSaved} onCancel={onClose} />
    </ModalShell>
  )
}
