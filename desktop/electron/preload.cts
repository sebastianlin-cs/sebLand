import { contextBridge, ipcRenderer } from 'electron'

if (location.protocol === 'data:') {
  window.addEventListener('DOMContentLoaded', () => {
    void ipcRenderer.invoke('backend:failure').then((failure) => {
      if (!failure) return
      const heading = document.querySelector('#heading')!
      const reason = document.querySelector('#reason')!
      const stderr = document.querySelector<HTMLPreElement>('#stderr')!
      const retry = document.querySelector<HTMLButtonElement>('#retry')!
      heading.textContent = '无法连接本地服务'
      reason.textContent = failure.reason
      stderr.textContent = failure.stderr
      stderr.hidden = !failure.stderr
      retry.hidden = false
      retry.addEventListener('click', () => {
        retry.disabled = true
        void ipcRenderer.invoke('backend:retry')
      })
    })
  })
} else {
  contextBridge.exposeInMainWorld('sebland', {
    token: ipcRenderer.sendSync('backend:token') as string | null,
    loadWorkspacePrefs: () => ipcRenderer.invoke('workspace:load'),
    saveWorkspacePrefs: (value: unknown) => ipcRenderer.invoke('workspace:save', value),
    chooseFolder: () => ipcRenderer.invoke('desktop:choose-folder'),
    openExternal: (url: string) => ipcRenderer.invoke('desktop:open-external', url),
    notify: (title: string, body: string) => ipcRenderer.send('desktop:notify', title, body),
  })
}
