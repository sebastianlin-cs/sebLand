import { useEffect, useRef, useState } from 'react'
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
      <label>会话标题<input data-initial-focus required onFocus={(e) => e.target.select()}
        value={title} onChange={(e) => setTitle(e.target.value)} /></label>
      <ErrorLine>{error}</ErrorLine>
      <footer className="dialog-actions">
        <button type="button" disabled={busy} onClick={close}>取消</button>
        <button className="primary" disabled={busy || !title.trim() || title.trim() === thread.title}>保存</button>
      </footer>
    </form>
  </Dialog>
}

export function HideItem({ item, verify, hide, close }: {
  item: Project | Thread; verify(item: Project | Thread, signal: AbortSignal): Promise<Thread[]>
  hide(item: Project | Thread): void; close(): void
}) {
  const isThread = 'project' in item
  const action = isThread ? '归档会话' : '关闭项目'
  const name = isThread ? item.title : item.name
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const lifetime = useRef(new AbortController())
  useEffect(() => {
    const controller = new AbortController()
    lifetime.current = controller
    return () => controller.abort()
  }, [])

  async function confirm() {
    const { signal } = lifetime.current
    setBusy(true)
    setError('')
    try {
      const fresh = await verify(item, signal)
      if (signal.aborted) return
      const locked = fresh.find(protectedWork)
      if (locked) {
        setError((isThread ? '' : '「' + locked.title + '」') + protectedWork(locked) + '。请先处理完再试。')
        return
      }
      hide(item)
      close()
    } catch (failure) {
      if (!signal.aborted) setError('无法检查最新状态，操作未执行。' + displayError(failure))
    } finally {
      if (!signal.aborted) setBusy(false)
    }
  }
  return <Dialog title={action} close={close}>
    <div className="confirm-body">
      <strong className="item-name">{name}</strong>
      {isThread ? <p>归档后从侧栏移除。对话记录和工作目录都会保留，可在「会话库 → 已归档」中恢复。</p>
        : <p>从侧栏隐藏项目和其中的会话。文件、记录和任务都会保留，可在「会话库 → 已关闭项目」中重新打开。</p>}
      <ErrorLine>{error}</ErrorLine>
    </div>
    <footer className="dialog-actions">
      <button onClick={close}>取消</button>
      <button className="primary" disabled={busy} onClick={() => void confirm()}>{busy ? '正在检查…' : action}</button>
    </footer>
  </Dialog>
}
