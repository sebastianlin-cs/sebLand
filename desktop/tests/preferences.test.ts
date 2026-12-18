import { mkdir, mkdtemp, readFile, readdir, rename, rm, stat, symlink, writeFile } from 'node:fs/promises'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { workspaceFile } from '../electron/workspace-file'
import { checkedPrefs } from '../electron/workspace-prefs'
import { emptyPrefs, loadWorkspacePrefs, saveWorkspacePrefs } from '../src/lib/preferences'

const sample = {
  pinned: ['bbbbeeee', '12345678'], archived: ['ccccaaaa'], closed: ['1111aaaa'],
  projectOrder: ['a1000001', '1111aaaa'], collapsed: ['a1000001'],
  lastProject: 'a1000001', lastThreads: { a1000001: '12345678' },
}

describe('偏好边界只接收项目与会话编号', () => {
  it('去重保序，每次读取都是独立快照', () => {
    const prefs = checkedPrefs({ ...sample, pinned: [...sample.pinned, sample.pinned[0]] })
    expect(prefs).toEqual(sample)
    prefs.pinned.pop()
    delete prefs.lastThreads.a1000001
    expect(sample.pinned).toHaveLength(2)
    expect(sample.lastThreads.a1000001).toBe('12345678')
  })

  it.each([
    { pinned: ['../notes'] }, { archived: ['AAEEDDCC'] }, { closed: [12345678] },
    { collapsed: 'a1000001' }, { projectOrder: new Array(1) }, { pinned: Array(20_001).fill('12345678') },
    { lastProject: '/private/workspace' }, { lastThreads: { a1000001: 'secret' } },
    { lastThreads: JSON.parse('{"__proto__":"a1000001"}') }, { draft: '消息正文' },
  ])('拒绝无效字段 #%#', (invalid) => {
    expect(() => checkedPrefs({ ...sample, ...invalid })).toThrow('格式无效')
  })
})

describe('Electron 偏好存储', () => {
  let directory: string
  let env: NodeJS.ProcessEnv
  beforeEach(async () => {
    directory = await mkdtemp(join(tmpdir(), 'sebland-workspace-'))
    env = { HOME: directory, SEBLAND_HOME: '~/.sebland' }
  })
  afterEach(async () => { await rm(directory, { recursive: true, force: true }) })

  it('新实例跨端口复用，隔离数据目录、开发服务和假服务，不写入路径、令牌或会话正文', async () => {
    const store = workspaceFile(directory, env, false)
    expect(await store.load()).toEqual(emptyPrefs())
    await store.save(sample)
    const restart = workspaceFile(directory, { HOME: directory, PORT: '65530', TOKEN: 'rotated' }, false)
    expect(await restart.load()).toEqual(sample)
    const other = { ...env, SEBLAND_HOME: join(directory, 'elsewhere') }
    expect(await workspaceFile(directory, other, false).load()).toEqual(emptyPrefs())
    expect(await workspaceFile(directory, { ...env, SEBLAND_DESKTOP_BACKEND: 'sebland' }, true).load()).toEqual(emptyPrefs())
    const mock = { ...env, SEBLAND_DESKTOP_BACKEND: '/project/mock/sebland-mock' }
    expect(await workspaceFile(directory, mock, false).load()).toEqual(emptyPrefs())
    await expect(store.save({ ...sample, draft: '未发草稿' })).rejects.toThrow('格式无效')
    const files = await readdir(directory)
    expect(files).toHaveLength(1)
    const file = join(directory, files[0])
    expect(JSON.parse(await readFile(file, 'utf8'))).toEqual(sample)
    expect((await stat(file)).mode & 0o777).toBe(0o600)
  })

  it('数据目录创建前后沿用同一偏好，符号链接改指其他目录后独立', async () => {
    const first = join(directory, 'first')
    const alias = join(directory, 'active')
    await mkdir(first)
    await symlink(first, alias)
    const symlinkEnv = { SEBLAND_HOME: join(alias, 'home') }
    await workspaceFile(directory, symlinkEnv, false).save(sample)
    await mkdir(join(first, 'home'))
    expect(await workspaceFile(directory, { SEBLAND_HOME: join(first, 'home') }, false).load()).toEqual(sample)
    await rm(alias)
    await symlink(directory, alias)
    expect(await workspaceFile(directory, symlinkEnv, false).load()).toEqual(emptyPrefs())
  })

  it('按后端顺序先解析软链再处理上级目录', async () => {
    const target = join(directory, 'nested', 'child')
    await mkdir(target, { recursive: true })
    await symlink(target, join(directory, 'link'))
    await workspaceFile(directory, { SEBLAND_HOME: directory + '/link/../state' }, false).save(sample)
    expect(await workspaceFile(directory, { SEBLAND_HOME: join(directory, 'nested', 'state') }, false).load()).toEqual(sample)
    expect(await workspaceFile(directory, { SEBLAND_HOME: join(directory, 'state') }, false).load()).toEqual(emptyPrefs())
  })

  it('连续保存后立即等待退出，恢复最后一次选择，文件完整且没有残留', async () => {
    const store = workspaceFile(directory, env, false)
    const actions = Array.from({ length: 16 }, (_, index) =>
      store.save({ ...sample, lastProject: index.toString(16).padStart(8, '0') }))
    await store.drain()
    expect(await workspaceFile(directory, env, false).load()).toEqual({ ...sample, lastProject: '0000000f' })
    expect(await readdir(directory)).toHaveLength(1)
    await Promise.all(actions)
  })

  it('损坏时拒绝加载，原文件不变。替换失败会清理临时文件，且不阻断后续写入', async () => {
    const store = workspaceFile(directory, env, false)
    await store.save(sample)
    const [name] = await readdir(directory)
    const file = join(directory, name)
    await writeFile(file, '{')
    await expect(store.load()).rejects.toThrow('无法读取工作区偏好。')
    expect(await readFile(file, 'utf8')).toBe('{')
    await rename(file, file + '.bad')
    await mkdir(file)
    await expect(store.save(sample)).rejects.toThrow('无法保存工作区偏好。')
    expect((await readdir(directory)).sort()).toEqual([name, name + '.bad'])
    await rm(file, { recursive: true })
    await store.save(sample)
    expect(await store.load()).toEqual(sample)
  })
})

describe('桌面桥和浏览器开发模式', () => {
  afterEach(() => { vi.unstubAllGlobals() })

  it('只使用桌面桥，IPC 失败时不另写浏览器存储，也不显示底层路径', async () => {
    const save = vi.fn().mockRejectedValue(new Error('/private'))
    const setItem = vi.fn()
    vi.stubGlobal('window', {
      sebland: { loadWorkspacePrefs: () => sample, saveWorkspacePrefs: save },
      localStorage: { setItem },
    })
    expect(await loadWorkspacePrefs()).toEqual(sample)
    await expect(saveWorkspacePrefs(sample)).rejects.toEqual(new Error('无法保存工作区偏好。'))
    expect(save).toHaveBeenCalledWith(sample)
    expect(setItem).not.toHaveBeenCalled()
  })

  it('同源存储缺失时返回默认值，读取时校验，禁用存储时报错', async () => {
    const values = new Map<string, string>()
    vi.stubGlobal('window', {
      localStorage: {
        getItem: (key: string) => values.get(key) ?? null,
        setItem: (key: string, value: string) => values.set(key, value),
      },
    })
    expect(await loadWorkspacePrefs()).toEqual(emptyPrefs())
    await saveWorkspacePrefs(sample)
    expect(await loadWorkspacePrefs()).toEqual(sample)
    for (const key of values.keys()) values.set(key, '{}')
    await expect(loadWorkspacePrefs()).rejects.toThrow('无法读取工作区偏好。')
    vi.stubGlobal('window', { get localStorage() { throw new Error('disabled') } })
    await expect(loadWorkspacePrefs()).rejects.toThrow('无法读取')
    await expect(saveWorkspacePrefs(sample)).rejects.toThrow('无法保存')
  })
})
