import { checkedPrefs, emptyPrefs } from '../../electron/workspace-prefs'
import type { WorkspacePrefs } from '../../electron/workspace-prefs'

export { emptyPrefs, type WorkspacePrefs }

const key = 'sebland.workspace.v1'

export async function loadWorkspacePrefs(): Promise<WorkspacePrefs> {
  try {
    if (window.sebland) return checkedPrefs(await window.sebland.loadWorkspacePrefs())
    const stored = window.localStorage.getItem(key)
    return stored === null ? emptyPrefs() : checkedPrefs(JSON.parse(stored))
  } catch {
    throw new Error('无法读取工作区偏好。')
  }
}

export async function saveWorkspacePrefs(value: WorkspacePrefs): Promise<void> {
  try {
    const prefs = checkedPrefs(value)
    if (window.sebland) await window.sebland.saveWorkspacePrefs(prefs)
    else window.localStorage.setItem(key, JSON.stringify(prefs))
  } catch {
    throw new Error('无法保存工作区偏好。')
  }
}
