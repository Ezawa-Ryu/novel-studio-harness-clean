import { randomUUID } from 'node:crypto';
import { constants } from 'node:fs';
import { cp, lstat, mkdir, readFile, readdir, realpath, rename, stat, writeFile } from 'node:fs/promises';
import { isAbsolute, join } from 'node:path';
import { setTimeout as pause } from 'node:timers/promises';
import { roles } from './contract.js';

const studio = 'Novel Studio';
const marker = '工作区.json';
const uuid = /^[a-f0-9]{8}(-[a-f0-9]{4}){3}-[a-f0-9]{12}$/i;

function titleOf(raw) {
  const title = raw.trim();
  if (title.length === 0 || title.length > 70 || /[<>:"/\\|?*\u0000-\u001f]/.test(title)
      || /[. ]$/.test(title) || /^(?:AUX|CON|PRN|NUL|COM[1-9]|LPT[1-9])(?:\.|$)/i.test(title)) {
    throw new Error('请输入一个可用作目录名的小说名。');
  }
  return title;
}

async function readMarker(root, title) {
  const dir = join(root, studio);
  const file = join(dir, marker);
  try {
    if (!(await lstat(dir)).isDirectory() || !(await lstat(file)).isFile()) return null;
    const item = JSON.parse(await readFile(file, 'utf8'));
    if (item.format !== 2 || item.title !== title || !item.sessions) return null;
    const ids = [];
    for (const role of roles) {
      const session = item.sessions[role.key];
      if (!session || !uuid.test(session.id ?? '') || !uuid.test(session.requestId ?? '')
          || typeof session.accepted !== 'boolean') return null;
      ids.push(session.id, session.requestId);
    }
    return new Set(ids).size === ids.length ? item : null;
  } catch (error) {
    if (error.code === 'ENOENT' || error instanceof SyntaxError) return null;
    throw error;
  }
}

async function saveMarker(root, item) {
  const dir = join(root, studio);
  const destination = join(dir, marker);
  const temp = join(dir, '工作区-' + randomUUID() + '.tmp');
  await writeFile(temp, JSON.stringify(item, null, 2) + '\n', { encoding: 'utf8', flag: 'wx' });
  await rename(temp, destination);
}

export function startupText(role) {
  return '【Novel Studio 自动启动 · 只读 · ' + role.key + '】'
    + '只回复一行：「我是 ' + role.key + '，已就绪，等你派活。」'
    + '这是角色签到。不要调用工具、读文件、检查进度或询问任务。';
}

export function createStudio(ports, template, timing = { waitMs: 12000, intervalMs: 200 }) {
  const jobs = new Map();

  async function newProject(root, title) {
    try {
      await mkdir(root);
    } catch (error) {
      if (error.code !== 'EEXIST') throw error;
      if (!(await lstat(root)).isDirectory()) throw new Error('目标已存在，请使用新目录。');
      const stored = await readMarker(root, title);
      if (stored !== null) return stored;
      throw new Error('目标目录已存在。请使用新名称。旧版项目目录需要单独迁移。');
    }
    const config = JSON.parse(await readFile(join(template, 'config.yaml'), 'utf8'));
    for (const name of await readdir(template)) {
      if (name === 'config.yaml') continue;
      await cp(join(template, name), join(root, name), {
        recursive: true, force: false, errorOnExist: true, mode: constants.COPYFILE_EXCL,
      });
    }
    await writeFile(join(root, 'config.yaml'), JSON.stringify({ ...config, title }, null, 2) + '\n', {
      encoding: 'utf8', flag: 'wx',
    });
    const item = {
      format: 2, title,
      sessions: Object.fromEntries(roles.map(({ key }) => [key, {
        id: randomUUID(), requestId: randomUUID(), accepted: false,
      }])),
    };
    await saveMarker(root, item);
    return item;
  }

  function verify(workspace, role, session, current) {
    if (current?.preset !== role.preset || current.cwd !== workspace.path
        || !ports.isMember(workspace.id, session.id)) {
      throw new Error(role.key + ' 的小说工作区或角色预设未正确绑定。请先核对 Harness 模式。');
    }
  }

  async function activate(root, workspace, item, role) {
    const session = item.sessions[role.key];
    let current = (await ports.sessions()).get(session.id);
    if (!current) {
      if (session.accepted) throw new Error(role.key + ' 原有会话缺失，已保留项目和其余会话。');
      const result = await ports.createSession({
        workspaceId: workspace.id, sessionId: session.id, agentPreset: role.preset,
      });
      if (result.sessionId !== session.id || result.agentPreset !== role.preset) {
        throw new Error(role.key + ' 会话创建未返回预期的角色和 ID。');
      }
      current = (await ports.sessions()).get(session.id);
    }
    verify(workspace, role, session, current);
    if (session.accepted) return;
    await ports.renameSession({ sessionId: session.id, title: role.title });
    await ports.makeReadOnly(session.id);
    await ports.prompt({
      sessionId: session.id, requestId: session.requestId, mode: 'queue',
      content: [{ type: 'text', text: startupText(role) }],
    });
    session.accepted = true;
    await saveMarker(root, item);
  }

  async function setup(root, title) {
    const item = await newProject(root, title);
    const workspace = await ports.adoptWorkspace(root);
    for (const role of roles) await activate(root, workspace, item, role);

    const deadline = Date.now() + timing.waitMs;
    let started;
    do {
      const current = await ports.sessions();
      started = roles.map(role => {
        const saved = item.sessions[role.key];
        const row = current.get(saved.id);
        verify(workspace, role, saved, row);
        return { role: role.key, sessionId: saved.id, visible: row.blank === false };
      });
      if (started.every(row => row.visible) || Date.now() >= deadline) break;
      await pause(timing.intervalMs);
    } while (true);

    return {
      id: workspace.id,
      title,
      sessions: started,
      firstSessionId: started.find(row => row.visible)?.sessionId ?? null,
      pending: started.filter(row => !row.visible).map(row => row.role),
    };
  }

  return {
    async create(parent, rawTitle) {
      if (!isAbsolute(parent)) throw new Error('请选择一个现有的绝对目录作为存放位置。');
      const title = titleOf(rawTitle);
      const resolved = await realpath(parent);
      if (!(await stat(resolved)).isDirectory()) throw new Error('存放位置必须是文件夹。');
      const root = join(resolved, title);
      if (!jobs.has(root)) jobs.set(root, setup(root, title).finally(() => jobs.delete(root)));
      return jobs.get(root);
    },
  };
}
