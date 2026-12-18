import { useState } from 'react'
import type { FormEvent } from 'react'
import { Dialog, ErrorLine } from './Dialogs'
import { api, displayError } from './lib/api'
import type { Project, Thread } from './lib/contracts'
import { protectedWork } from './lib/workspace'

export function RenameThread({ thread, saved, close }: {
  thread: Thread; saved(value: Thread): void; close(): void
}) {
  const [title, setTitle] = useState(thread.title)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  async function rename(event: FormEvent) {
    event.preventDefault()
    setBusy(true)
    try {
      saved(await api<Thread>(`/threads/${thread.id}`, 'PATCH', { title: title.trim() }))
      close()
    } catch (failure) {
      setError(displayError(failure))
      setBusy(false)
    }
  }
  return <Dialog title="重命名会话" close={() => { if (!busy) close() }}>
    <form className="form" onSubmit={(event) => void rename(event)}>
      <label>会话标题<input autoFocus required onFocus={(e) => e.target.select()}
        value={title} onChange={(e) => setTitle(e.target.value)} /></label>
      <ErrorLine>{error}</ErrorLine>
      <footer className="dialog-actions">
        <button type="button" disabled={busy} onClick={close}>取消</button>
        <button className="primary" disabled={busy || !title.trim() || title.trim() === thread.title}>保存</button>
      </footer>
    </form>
  </Dialog>
}

export function HideItem({ item, threads, hide, close }: {
  item: Project | Thread; threads: Thread[]; hide(item: Project | Thread): void; close(): void
}) {
  const isThread = 'project' in item
  const action = isThread ? '归档会话' : '关闭项目'
  const affected = threads.filter((t) => isThread ? t.id === item.id : t.project === item.id)
  const locked = affected.find(protectedWork)
  const name = isThread ? item.title : item.name
  return <Dialog title={locked ? '暂时无法' + action : action} close={close}>
    <div className="confirm-body">
      <strong className="item-name">{name}</strong>
      {locked ? <p className="item-name">{!isThread && `「${locked.title}」`}{protectedWork(locked)}。请先处理完再试。</p>
        : isThread ? <p>归档后从侧栏移除。对话记录和工作目录都会保留，可在「会话库 → 已归档」中恢复。</p>
          : <p>从侧栏隐藏项目和其中的 {affected.length} 条会话。文件、记录和任务都会保留，可在「会话库 → 已关闭项目」中重新打开。</p>}
    </div>
    <footer className="dialog-actions">
      <button onClick={close}>{locked ? '知道了' : '取消'}</button>
      {!locked && <button className="primary" onClick={() => { hide(item); close() }}>{action}</button>}
    </footer>
  </Dialog>
}
