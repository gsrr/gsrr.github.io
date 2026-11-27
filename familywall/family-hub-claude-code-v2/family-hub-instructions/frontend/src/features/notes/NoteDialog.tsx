import { Trash2 } from 'lucide-react'
import { useEffect, useRef, useState, type FormEvent } from 'react'
import { Button } from '@/components/ui/button'
import { Dialog } from '@/components/ui/dialog'
import { Field, FormError, Input, Textarea } from '@/components/ui/input'
import { IconButton } from '@/components/ui/tooltip'
import type { Note } from '@/types'
import { cn } from '@/utils/cn'
import { NOTE_CONTENT_MAX, NOTE_TITLE_MAX, weightedLength } from '@/utils/textLimit'

export { NOTE_CONTENT_MAX as CONTENT_MAX, NOTE_TITLE_MAX as TITLE_MAX }

/** Fields sent on save. Create sends both; edit sends only the fields that changed. */
export type NoteTextChange = { title?: string; content?: string }

/**
 * Same dialog for create and edit. Only title (required) and content (optional).
 * Category/date/sharing/recurrence are edited inline on the card, never here.
 *
 * Length limits are weighted (ASCII 1, other code points 2). Input is never truncated: there is
 * no maxLength, so Chinese IME composition and paste are never interrupted. While an IME is
 * composing, the counter and errors keep their last committed state; after composition ends the
 * text is validated and saving is blocked while over the limit.
 */
export function NoteDialog({
  open,
  onOpenChange,
  note,
  onSubmit,
  onDelete,
  error,
  busy,
}: {
  open: boolean
  onOpenChange: (o: boolean) => void
  note: Note | null
  onSubmit: (v: NoteTextChange) => void
  onDelete?: () => void
  error?: string | null
  busy?: boolean
}) {
  const readOnly = !!note && !note.permissions.can_edit
  const [title, setTitle] = useState('')
  const [content, setContent] = useState('')
  const [touched, setTouched] = useState(false)
  const [composing, setComposing] = useState(false)
  // last value seen outside IME composition (what the counter shows while composing)
  const committed = useRef({ title: '', content: '' })

  useEffect(() => {
    if (open) {
      setTitle(note?.title ?? '')
      setContent(note?.content ?? '')
      committed.current = { title: note?.title ?? '', content: note?.content ?? '' }
      setTouched(false)
      setComposing(false)
    }
  }, [open, note])

  const shownTitle = composing ? committed.current.title : title
  const shownContent = composing ? committed.current.content : content
  const titleLen = weightedLength(shownTitle.trim())
  const contentLen = weightedLength(shownContent)

  const titleChanged = !note || title.trim() !== note.title
  const contentChanged = !note || content !== note.content
  const titleError = !shownTitle.trim()
    ? '請輸入標題'
    : titleLen > NOTE_TITLE_MAX
      ? `標題超過上限（${titleLen}/${NOTE_TITLE_MAX}），${note && !titleChanged ? '修改標題時' : ''}請縮短`
      : null
  const contentError =
    contentLen > NOTE_CONTENT_MAX
      ? `內容超過上限（${contentLen}/${NOTE_CONTENT_MAX}），${note && !contentChanged ? '修改內容時' : ''}請縮短`
      : null
  // An existing oversized field that is NOT being changed is not re-sent, so it does not block saving.
  const blocking = (titleChanged && titleError) || (contentChanged && contentError) || (!title.trim() && 'empty')

  const submit = (e: FormEvent) => {
    e.preventDefault()
    setTouched(true)
    if (readOnly || composing || blocking) return
    if (!note) return onSubmit({ title: title.trim(), content })
    const change: NoteTextChange = {}
    if (titleChanged) change.title = title.trim()
    if (contentChanged) change.content = content
    if (!Object.keys(change).length) return onOpenChange(false)
    onSubmit(change)
  }

  const ime = (field: 'title' | 'content') => ({
    onCompositionStart: () => setComposing(true),
    onCompositionEnd: (e: { currentTarget: { value: string } }) => {
      committed.current = { ...committed.current, [field]: e.currentTarget.value }
      setComposing(false)
    },
  })

  return (
    <Dialog
      open={open}
      onOpenChange={onOpenChange}
      title={note ? (readOnly ? '便利貼' : '編輯便利貼') : '新增便利貼'}
      description={readOnly ? `由 ${note!.owner.display_name} 分享，僅供檢視` : undefined}
      className="max-w-lg"
      footer={
        readOnly ? (
          <Button variant="outline" onClick={() => onOpenChange(false)}>關閉</Button>
        ) : (
          <>
            {note && onDelete && (
              <IconButton label="刪除便利貼" className="mr-auto text-red-600 hover:bg-red-50" onClick={onDelete}>
                <Trash2 className="h-5 w-5" />
              </IconButton>
            )}
            <Button variant="outline" onClick={() => onOpenChange(false)}>取消</Button>
            <Button type="submit" form="note-form" disabled={busy || composing || !!(touched && blocking)}>儲存</Button>
          </>
        )
      }
    >
      <form id="note-form" onSubmit={submit} className="space-y-4" noValidate>
        <div>
          <Field label="標題" error={(touched || titleLen > NOTE_TITLE_MAX) && !readOnly ? titleError : null}>
            {(p) => (
              <Input
                {...p}
                value={title}
                onChange={(e) => {
                  setTitle(e.target.value)
                  if (!composing) committed.current.title = e.target.value
                }}
                {...ime('title')}
                autoFocus={!readOnly}
                readOnly={readOnly}
              />
            )}
          </Field>
          {!readOnly && <Counter used={titleLen} max={NOTE_TITLE_MAX} label="標題" />}
        </div>
        <div>
          <Field label="內容" error={!readOnly ? contentError : null}>
            {(p) => (
              <Textarea
                {...p}
                value={content}
                onChange={(e) => {
                  setContent(e.target.value)
                  if (!composing) committed.current.content = e.target.value
                }}
                {...ime('content')}
                rows={5}
                readOnly={readOnly}
              />
            )}
          </Field>
          {!readOnly && <Counter used={contentLen} max={NOTE_CONTENT_MAX} label="內容" />}
        </div>
        {!readOnly && <p className="text-xs text-slate-500">英數字計 1，中文及其他字元計 2；空白與換行也會計入。</p>}
        <FormError message={error} />
      </form>
    </Dialog>
  )
}

function Counter({ used, max, label }: { used: number; max: number; label: string }) {
  const over = used > max
  return (
    <p
      className={cn('mt-1 text-right text-xs tabular-nums', over ? 'font-medium text-red-600' : 'text-slate-500')}
      data-testid={`counter-${label}`}
    >
      <span className="sr-only">已使用字數 </span>
      {used}/{max}
    </p>
  )
}
