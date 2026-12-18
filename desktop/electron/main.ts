import { app, BrowserWindow, dialog, ipcMain, Notification, shell } from 'electron'
import type { IpcMainEvent, IpcMainInvokeEvent } from 'electron'
import { join } from 'node:path'
import { backendExitMessage, findBackendEnvironment, startBackend } from './backend.js'
import { failurePage } from './failure-page.js'
import { windowOptions } from './window-options.js'
import { workspaceFile } from './workspace-file.js'

let window: BrowserWindow | undefined
let backend: ReturnType<typeof startBackend> | undefined
let preferences: ReturnType<typeof workspaceFile> | undefined
let origin: string | undefined
let token: string | null = null
let failure: { reason: string; stderr: string } | undefined
let quitting: 'draining' | 'done' | undefined
let starting = false
let badgeCount = 0
const notifications = new Set<Notification>()
const devUrl = app.isPackaged ? undefined : process.env.SEBLAND_DESKTOP_DEV_URL

function openExternal(value: string) {
  if (typeof value !== 'string') return
  try {
    const url = new URL(value)
    if (url.protocol === 'http:' || url.protocol === 'https:') {
      void shell.openExternal(url.href).catch((error: Error) => console.error(error.message))
    }
  } catch {
    // A malformed URL does not identify a destination.
  }
}

function isRendererUrl(url: string) {
  return Boolean(origin && URL.parse(url)?.origin === origin)
}

function canUseRenderer(event: IpcMainEvent | IpcMainInvokeEvent, errorPage = false) {
  if (event.sender !== window?.webContents || !event.senderFrame ||
      event.senderFrame !== event.sender.mainFrame) return false
  if (errorPage) return event.senderFrame.url === failurePage
  return isRendererUrl(event.senderFrame.url)
}

function dockFallback() {
  if (window?.isFocused() || !app.dock) return
  badgeCount += 1
  app.dock.setBadge(String(badgeCount))
  app.dock.bounce('informational')
}

function showNotification(title: string, body: string) {
  if (window?.isFocused() || typeof title !== 'string' || typeof body !== 'string') return
  if (!Notification.isSupported()) {
    dockFallback()
    return
  }
  const notification = new Notification({ title, body })
  notifications.add(notification)
  notification.once('failed', (_, error) => {
    console.error('macOS 通知发送失败：', error)
    notifications.delete(notification)
    dockFallback()
  })
  notification.once('close', () => notifications.delete(notification))
  notification.once('click', bringForward)
  notification.show()
}

function bringForward() {
  if (!window) return
  if (window.isMinimized()) window.restore()
  window.show()
  window.focus()
}

function createWindow() {
  const instance = new BrowserWindow({
    ...windowOptions,
    webPreferences: { ...windowOptions.webPreferences, preload: join(import.meta.dirname, 'preload.cjs') },
  })
  window = instance
  instance.once('ready-to-show', () => instance.show())
  instance.on('focus', () => {
    badgeCount = 0
    app.dock?.setBadge('')
  })
  instance.on('closed', () => { window = undefined })
  instance.webContents.session.setPermissionRequestHandler((contents, permission, callback, details) => {
    callback(permission === 'clipboard-sanitized-write' && contents === instance.webContents &&
      details.isMainFrame && isRendererUrl(details.requestingUrl))
  })
  instance.webContents.session.setPermissionCheckHandler((contents, permission, requestingOrigin, details) =>
    permission === 'clipboard-sanitized-write' && contents === instance.webContents &&
    details.isMainFrame && isRendererUrl(requestingOrigin))
  instance.webContents.setWindowOpenHandler(({ url }) => {
    openExternal(url)
    return { action: 'deny' }
  })
  instance.webContents.on('will-frame-navigate', (event) => {
    if (event.isMainFrame && isRendererUrl(event.url)) return
    event.preventDefault()
    if (event.isMainFrame) openExternal(event.url)
  })
  instance.webContents.on('will-redirect', (event) => {
    if (event.isMainFrame && isRendererUrl(event.url)) return
    event.preventDefault()
    if (event.isMainFrame) openExternal(event.url)
  })
  return instance
}

async function showFailure(reason: string, stderr: string) {
  origin = undefined
  token = null
  failure = { reason, stderr }
  if (!quitting) await window?.loadURL(failurePage)
}

async function connect() {
  if (!window || starting || quitting) return
  starting = true
  failure = undefined
  let connection: typeof backend
  try {
    await window.loadURL(failurePage)
    const env = await findBackendEnvironment()
    await preferences?.drain()
    if (quitting) return
    preferences = workspaceFile(app.getPath('userData'), env, !!devUrl)
    if (devUrl) {
      const url = new URL(devUrl)
      if (url.protocol !== 'http:' || url.hostname !== '127.0.0.1' || !url.port) {
        throw new Error('开发服务器必须使用 127.0.0.1 的 HTTP 地址。')
      }
      origin = url.origin
      await window?.loadURL(origin + '/')
      return
    }
    const ui = app.isPackaged ? join(process.resourcesPath, 'ui') : join(app.getAppPath(), 'dist')
    connection = startBackend(process.env.SEBLAND_DESKTOP_BACKEND || 'sebland', ui, env)
    backend = connection
    const handshake = await connection.ready
    if (quitting) return
    origin = `http://127.0.0.1:${handshake.port}`
    token = handshake.token
    await window?.loadURL(origin + '/')
    const connected = connection
    void connected.exit.then(async (result) => {
      if (backend !== connected || quitting) return
      backend = undefined
      await showFailure(backendExitMessage(result), connected.stderr())
    }).catch(console.error)
  } catch (error) {
    await connection?.stop()
    if (backend === connection) backend = undefined
    await showFailure(error instanceof Error ? error.message : String(error), connection?.stderr() ?? '')
  } finally {
    starting = false
  }
}

if (!app.requestSingleInstanceLock()) {
  app.quit()
} else {
  ipcMain.on('backend:token', (event) => { event.returnValue = canUseRenderer(event) ? token : null })
  ipcMain.handle('backend:failure', (event) => canUseRenderer(event, true) ? failure : undefined)
  ipcMain.handle('backend:retry', (event) => canUseRenderer(event, true) ? connect() : undefined)
  ipcMain.handle('workspace:load', (event) => {
    if (!canUseRenderer(event) || !preferences || quitting) throw new Error('无法读取工作区偏好。')
    return preferences.load()
  })
  ipcMain.handle('workspace:save', (event, value: unknown) => {
    if (!canUseRenderer(event) || !preferences || quitting) throw new Error('无法保存工作区偏好。')
    return preferences.save(value)
  })
  ipcMain.handle('desktop:choose-folder', async (event) => {
    if (!canUseRenderer(event) || !window) return null
    const { canceled, filePaths } = await dialog.showOpenDialog(window, { properties: ['openDirectory'] })
    return canceled ? null : filePaths[0] ?? null
  })
  ipcMain.handle('desktop:open-external', (event, url) => {
    if (canUseRenderer(event)) openExternal(url)
  })
  ipcMain.on('desktop:notify', (event, title, body) => {
    if (canUseRenderer(event)) showNotification(title, body)
  })

  process.once('SIGINT', () => app.quit())
  process.once('SIGTERM', () => app.quit())
  app.on('second-instance', bringForward)
  app.on('window-all-closed', () => app.quit())
  app.on('before-quit', (event) => {
    if (quitting === 'done') return
    event.preventDefault()
    if (quitting) return
    quitting = 'draining'
    void Promise.all([backend?.stop(), preferences?.drain()]).finally(() => {
      quitting = 'done'
      app.quit()
    })
  })
  void app.whenReady().then(() => {
    createWindow()
    return connect()
  }).catch(console.error)
}
