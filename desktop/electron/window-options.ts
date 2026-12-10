import type { BrowserWindowConstructorOptions } from 'electron'

export const windowOptions = {
  width: 1280,
  height: 820,
  minWidth: 620,
  minHeight: 550,
  backgroundColor: '#f8f7f3',
  title: 'sebLand',
  show: false,
  webPreferences: {
    contextIsolation: true,
    sandbox: true,
    nodeIntegration: false,
  },
} satisfies BrowserWindowConstructorOptions
