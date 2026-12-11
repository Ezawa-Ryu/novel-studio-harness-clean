export const packageName = '@local/dsh-novel-studio';
export const serviceKey = 'novelStudio';
export const roles = Object.freeze([
  { key: 'L1', title: 'L1 · 规划', preset: 'novel-studio-l1' },
  { key: 'L2', title: 'L2 · 细纲', preset: 'novel-studio-l2' },
  { key: 'L3', title: 'L3 · 执笔', preset: 'novel-studio-l3' },
]);

// Keep one wire definition for both faces. These methods take plain strings.
export function remoteContribution() {
  const string = {
    mode: 'strict',
    typeSymbol: 'string',
    jsonSchema: { type: 'string' },
    create: () => ({
      parse(value) {
        if (typeof value !== 'string') throw new TypeError('expected a string');
        return value;
      },
    }),
  };
  const result = { mode: 'strict', typeSymbol: 'NovelStudioResult', create: () => ({ parse: value => value }) };
  const methods = { create: ['parent', 'title'] };
  return {
    package: packageName,
    descriptors: Object.entries(methods).map(([method, fields]) => ({
      id: packageName + '#' + serviceKey + '/' + method,
      namespace: serviceKey,
      service: serviceKey,
      method,
      invocation: { kind: 'direct' },
      parameters: fields.map(wire => ({ name: wire, wire, source: 'json', codec: string })),
      result,
    })),
  };
}
