import { fileURLToPath } from 'node:url';
import { createStudio } from './studio.js';
import { packageName, remoteContribution, serviceKey } from './contract.js';

export const name = 'novel-studio';
export const inject = ['typert', 'workspaceRegistry', 'workspaceController', 'sessionController', 'sessions', 'permissionPresets'];

export function apply(ctx) {
  const studio = createStudio({
    async adoptWorkspace(path) {
      const { workspace } = await ctx.workspaceController.create({ path });
      return { id: workspace.workspaceId, path: workspace.path };
    },
    isMember: (workspaceId, sessionId) => ctx.workspaceRegistry.get(workspaceId)?.sessionIds.includes(sessionId),
    async sessions() {
      const { items } = await ctx.sessionController.list({}, new AbortController().signal);
      return new Map(items.map(item => [item.sessionId, {
        cwd: item.cwd, blank: item.blank, preset: item.projections?.values.agentPreset,
      }]));
    },
    createSession: request => ctx.sessionController.create(request),
    renameSession: request => ctx.sessionController.rename(request),
    makeReadOnly(sessionId) {
      const session = ctx.sessions.get(sessionId);
      if (!session) throw new Error('无法设置会话的只读权限。');
      ctx.permissionPresets.set(session, 'read-only');
    },
    prompt: request => ctx.sessionController.prompt(request, new AbortController().signal),
  }, fileURLToPath(new URL('./template/', import.meta.url)));

  const service = {
    ctx,
    create(parent, title) {
      if (this.ctx?.invocation?.peer?.principal?.kind !== 'owner') {
        throw new Error('此操作须由本地 Harness 所有者执行。');
      }
      return studio.create(parent, title);
    },
  };
  service.typertRemote = { service, serviceKey, namespace: serviceKey };
  Object.defineProperty(service, Symbol.for('cordis.tracker'), {
    value: { associate: serviceKey, property: 'ctx' },
  });
  ctx.provide(serviceKey, service);
  ctx.typert.register({
    package: packageName, face: 'host', schemas: [], invocations: remoteContribution().descriptors,
  });
}
