window.__ModuleLoader__.load({
  id: '@local/dsh-novel-studio',
  factory(require) {
    const React = require('react');
    const h = React.createElement;
    const dictionaries = {
      zh: { create: '创建小说工作区', folder: '存放位置', choose: '选择文件夹',
        name: '小说名称', cancel: '关闭', createNow: '创建', busy: '正在准备三个会话…',
        note: '创建后会用当前默认模型分别启动三个只读会话。会话出现在下方工作区里。',
        invalid: '请填写小说名称和现有的存放位置。',
        pending: '启动消息已提交。以下会话尚在等待 Harness 启动：' },
      en: { create: 'Create novel workspace', folder: 'Parent folder', choose: 'Choose folder',
        name: 'Novel title', cancel: 'Close', createNow: 'Create', busy: 'Preparing three chats…',
        note: 'The current default model starts three read-only chats in the new workspace.',
        invalid: 'Enter a title and an existing parent folder.',
        pending: 'Startup messages submitted. Waiting for Harness to start: ' },
    };

    function remoteContribution() {
      const string = {
        mode: 'strict',
        typeSymbol: 'string',
        jsonSchema: { type: 'string' },
        create: () => ({ parse(value) {
          if (typeof value !== 'string') throw new TypeError('expected a string');
          return value;
        } }),
      };
      const result = { mode: 'strict', typeSymbol: 'NovelStudioResult', create: () => ({ parse: value => value }) };
      return {
        package: '@local/dsh-novel-studio',
        descriptors: Object.entries({ create: ['parent', 'title'] })
          .map(([method, fields]) => ({
            id: '@local/dsh-novel-studio#novelStudio/' + method,
            service: 'novelStudio', namespace: 'novelStudio', method, invocation: { kind: 'direct' },
            parameters: fields.map(wire => ({ name: wire, wire, source: 'json', codec: string })),
            result,
          })),
      };
    }

    const surface = {
      font: 'inherit', color: 'inherit', border: '1px solid color-mix(in srgb, currentColor 18%, transparent)',
      background: 'transparent', borderRadius: 8, padding: '6px 9px', cursor: 'pointer',
    };
    const accent = { ...surface, background: 'color-mix(in srgb, #238f7e 22%, transparent)' };
    const input = { ...surface, cursor: 'text', minWidth: 0, textAlign: 'left' };
    const line = { display: 'flex', alignItems: 'center', gap: 7 };
    const errorStyle = { color: 'var(--text-error, #bd4949)', fontSize: '12px', overflowWrap: 'anywhere' };

    function checked(response) {
      if (!response?.ok) throw new Error(response?.error?.message ?? 'Harness RPC failed');
      return response.value;
    }

    return {
      inject: ['slots', 'locale', 'remote', 'remote.directoryPicker', 'uiWorkspace', 'remoteAccess'],
      apply(ctx) {
        ctx.effect(() => ctx.locale.register('novel-studio', dictionaries), 'novel studio translations');
        const t = ctx.locale.bind('novel-studio');
        let service;
        const ready = ctx.remote.$mount(remoteContribution()).then(async () => {
          // The namespace is registered by this plugin. Bind it in a child
          // scope after mounting, so the parent can start without a cycle.
          await ctx.inject(['remote.novelStudio'], function bindNovelStudio(scope) {
            service = scope['remote.novelStudio'];
            scope.effect(() => () => { service = undefined; });
          });
        });
        const call = async (method, ...args) => {
          await ready;
          if (!service) throw new Error('Novel Studio service is unavailable');
          return checked(await service[method](...args));
        };
        let openDialog = false;
        const dialogListeners = new Set();
        function setDialog(open) {
          openDialog = open;
          for (const listener of dialogListeners) listener();
        }

        function CreateDialog() {
          const visible = React.useSyncExternalStore(listener => {
            dialogListeners.add(listener);
            return () => dialogListeners.delete(listener);
          }, () => openDialog);
          const ref = React.useRef(null);
          const [title, setTitle] = React.useState('');
          const [parent, setParent] = React.useState('');
          const [error, setError] = React.useState('');
          const [busy, setBusy] = React.useState(false);
          const [waiting, setWaiting] = React.useState('');
          React.useEffect(() => {
            const dialog = ref.current;
            if (visible && !dialog.open) dialog.showModal();
            if (!visible && dialog.open) dialog.close();
          }, [visible]);

          const close = () => { if (!busy) { setError(''); setWaiting(''); setDialog(false); } };
          async function pick() {
            try {
              setError('');
              const chosen = checked(await ctx.remote.directoryPicker.pick());
              if (chosen) setParent(chosen);
            } catch (e) { setError(e.message); }
          }
          async function submit(event) {
            event.preventDefault();
            if (busy) return;
            if (!title.trim() || !parent.trim()) return setError(t('invalid'));
            setError('');
            setWaiting('');
            setBusy(true);
            try {
              const project = await call('create', parent.trim(), title.trim());
              if (project.pending.length) {
                setWaiting(t('pending') + project.pending.join(', '));
                return;
              }
              if (project.firstSessionId) ctx.uiWorkspace.openSession(project.firstSessionId);
              setDialog(false);
              setTitle('');
            } catch (e) { setError(e.message); }
            finally { setBusy(false); }
          }

          return h('dialog', {
            ref,
            onCancel: event => { event.preventDefault(); close(); },
            style: {
              colorScheme: 'light dark', color: 'CanvasText', background: 'Canvas', border: '1px solid GrayText',
              borderRadius: 14, padding: 22, width: 'min(490px, calc(100% - 36px))', maxWidth: '100%', font: 'inherit',
            },
          }, h('form', { onSubmit: submit, style: { display: 'grid', gap: 13 } },
            h('h2', { style: { margin: 0, fontSize: '1.2em' } }, t('create')),
            h('label', { style: { display: 'grid', gap: 6 } }, t('name'),
              h('input', { value: title, required: true, maxLength: 70, disabled: busy,
                onChange: e => setTitle(e.target.value), style: input })),
            h('label', { htmlFor: 'novel-studio-parent' }, t('folder')),
            h('div', { style: line },
              h('input', { id: 'novel-studio-parent', required: true, value: parent, disabled: busy,
                onChange: e => setParent(e.target.value), style: { ...input, flex: 1 } }),
              h('button', { type: 'button', disabled: busy, onClick: pick, style: surface }, t('choose'))),
            h('p', { style: { margin: 0, fontSize: 13 } }, t('note')),
            error && h('div', { role: 'alert', style: errorStyle }, error),
            waiting && h('div', { role: 'status' }, waiting),
            h('div', { style: { ...line, justifyContent: 'flex-end' } },
              h('button', { type: 'button', disabled: busy, onClick: close, style: surface }, t('cancel')),
              h('button', { type: 'submit', disabled: busy, style: accent }, t(busy ? 'busy' : 'createNow')))));
        }

        function Sidebar({ wide, children }) {
          const owner = ctx.remoteAccess.source('global', '', 'novelStudio/create').getSnapshot();
          if (!owner) return children;
          return h('div', { style: { display: 'grid', width: '100%', minWidth: 0, gap: 6 } },
            children,
            h('button', { type: 'button', onClick: () => setDialog(true), title: t('create'),
              'aria-label': t('create'), style: accent }, wide ? t('create') : '+'));
        }

        ctx.slots.inject('sidebar.session.action', () => ctx.slots.register({
          name: 'sidebar.session.action', id: 'novel-studio.workspace', order: 70,
        }, Sidebar));
        ctx.slots.inject('shell.overlay', () => ctx.slots.register({
          name: 'shell.overlay', id: 'novel-studio.create',
        }, CreateDialog));
      },
    };
  },
});
