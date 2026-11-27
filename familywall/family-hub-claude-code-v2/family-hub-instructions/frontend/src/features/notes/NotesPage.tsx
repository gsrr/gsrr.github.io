import { Plus, Search, StickyNote, X } from 'lucide-react'
import { useEffect, useState } from 'react'
import { useParams } from 'react-router-dom'
import { AppHeader, Page } from '@/components/AppHeader'
import { CardGrid } from '@/components/CardGrid'
import { ConfirmDialog } from '@/components/ConfirmDialog'
import { Empty, ErrorState, Loading } from '@/components/States'
import { useToast } from '@/components/Toast'
import { Input } from '@/components/ui/input'
import { IconButton } from '@/components/ui/tooltip'
import { useFamily } from '@/features/family/hooks'
import { errorMessage } from '@/services/api'
import type { Note, NoteFilters } from '@/types'
import { FilterPopover } from './FilterPopover'
import { useCreateNote, useDeleteNote, useNotes, useUpdateNote } from './hooks'
import { DEFAULT_FILTERS, activeFilterCount } from './meta'
import { NoteCard } from './NoteCard'
import { NoteDialog, type NoteTextChange } from './NoteDialog'

export function NotesPage() {
  const { familyId = '' } = useParams()
  const family = useFamily(familyId)
  const toast = useToast()

  const [filters, setFilters] = useState<NoteFilters>(DEFAULT_FILTERS)
  const [searchOpen, setSearchOpen] = useState(false)
  const [searchText, setSearchText] = useState('')
  useEffect(() => {
    const t = window.setTimeout(() => setFilters((f) => ({ ...f, q: searchText })), 250)
    return () => window.clearTimeout(t)
  }, [searchText])

  const notes = useNotes(familyId, filters)
  const create = useCreateNote(familyId)
  const update = useUpdateNote(familyId)
  const del = useDeleteNote(familyId)

  const [dialog, setDialog] = useState<{ open: boolean; note: Note | null }>({ open: false, note: null })
  const [confirmDelete, setConfirmDelete] = useState<Note | null>(null)
  const [saveError, setSaveError] = useState<string | null>(null)

  const openCreate = () => {
    setSaveError(null)
    setDialog({ open: true, note: null })
  }
  const openNote = (note: Note) => {
    setSaveError(null)
    setDialog({ open: true, note })
  }

  const patch = (note: Note, p: Parameters<typeof update.mutate>[0]['patch']) =>
    update.mutate({ id: note.id, patch: p }, { onError: (e) => toast(`儲存失敗，已還原：${errorMessage(e)}`) })

  const submitDialog = (change: NoteTextChange) => {
    setSaveError(null)
    const done = { onSuccess: () => setDialog({ open: false, note: null }), onError: (e: unknown) => setSaveError(errorMessage(e)) }
    if (dialog.note) update.mutate({ id: dialog.note.id, patch: change }, done)
    else create.mutate({ title: change.title ?? '', content: change.content ?? '' }, done)
  }

  const filtering = !!filters.q.trim() || activeFilterCount(filters) > 0

  return (
    <>
      <AppHeader
        backTo={`/families/${familyId}`}
        title="家庭便利貼"
        subtitle={family.data?.name}
        actions={
          <>
            <IconButton
              label={searchOpen ? '關閉搜尋' : '搜尋'}
              onClick={() => {
                if (searchOpen) setSearchText('')
                setSearchOpen(!searchOpen)
              }}
            >
              {searchOpen ? <X className="h-5 w-5" /> : <Search className="h-5 w-5" />}
            </IconButton>
            <FilterPopover filters={filters} onChange={(f) => setFilters((old) => ({ ...old, ...f }))} />
            <IconButton label="新增便利貼" onClick={openCreate}>
              <Plus className="h-5 w-5" />
            </IconButton>
          </>
        }
      >
        {searchOpen && (
          <div className="mx-auto max-w-6xl px-3 pb-2 sm:px-4">
            <Input
              type="search"
              aria-label="搜尋標題或內容"
              placeholder="搜尋標題或內容"
              value={searchText}
              onChange={(e) => setSearchText(e.target.value)}
              maxLength={100}
              autoFocus
            />
          </div>
        )}
      </AppHeader>
      <Page>
        {notes.isPending ? (
          <Loading />
        ) : notes.isError ? (
          <ErrorState error={notes.error} onRetry={() => notes.refetch()} />
        ) : notes.data.length === 0 ? (
          filtering ? (
            <Empty icon={<Search className="h-10 w-10" />} title="沒有符合條件的便利貼" />
          ) : (
            <Empty icon={<StickyNote className="h-10 w-10" />} title="還沒有便利貼">
              <button type="button" onClick={openCreate} className="text-sm font-medium text-slate-700 underline underline-offset-4">
                新增第一張
              </button>
            </Empty>
          )
        ) : (
          <CardGrid>
            {notes.data.map((n) => (
              <NoteCard key={n.id} note={n} onOpen={() => openNote(n)} onPatch={(p) => patch(n, p)} />
            ))}
          </CardGrid>
        )}
      </Page>

      <NoteDialog
        open={dialog.open}
        onOpenChange={(open) => setDialog((d) => ({ ...d, open }))}
        note={dialog.note}
        onSubmit={submitDialog}
        onDelete={dialog.note ? () => setConfirmDelete(dialog.note) : undefined}
        error={saveError}
        busy={create.isPending || update.isPending}
      />
      <ConfirmDialog
        open={!!confirmDelete}
        onOpenChange={(o) => !o && setConfirmDelete(null)}
        title="刪除便利貼"
        message={`確定要刪除「${confirmDelete?.title ?? ''}」嗎？此動作無法復原。`}
        confirmLabel="刪除"
        danger
        onConfirm={async () => {
          if (!confirmDelete) return
          await del.mutateAsync(confirmDelete.id)
          setDialog({ open: false, note: null })
        }}
      />
    </>
  )
}
