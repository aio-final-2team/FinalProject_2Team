import { build } from 'esbuild';
import { existsSync } from 'node:fs';
import { dirname, relative, resolve } from 'node:path';

/** 실제 화면을 그리되 API와 화면 바깥 연결만 바꿔요. */
export async function fixture(source, mocks = {}) {
  const result = await build({ stdin: { contents: source, resolveDir: process.cwd(), loader: 'tsx' }, loader: { '.svg': 'text' },
    define: { 'import.meta.env': '{}' }, bundle: true, write: false, platform: 'node', format: 'esm', jsx: 'automatic',
    packages: 'external', external: ['react', 'react/*', 'react-dom/*'], plugins: [{ name: 'fixtures', setup(b) {
      b.onResolve({ filter: /.*/ }, ({ path, namespace }) =>
        namespace !== 'fixture' && path in mocks ? { path, namespace: 'fixture' } : undefined);
      b.onResolve({ filter: /^(react|@capacitor\/.+)$/ }, ({ path, namespace }) =>
        namespace !== 'fixture' && path in mocks ? { path, namespace: 'fixture' } : undefined);
      b.onResolve({ filter: /^\./ }, ({ path, importer, namespace }) => {
        if (namespace === 'fixture' || !importer) return;
        const key = '@/'+relative(resolve('src'), resolve(dirname(importer), path)).replaceAll('\\', '/');
        if (key in mocks) return { path: key, namespace: 'fixture' };
      });
      b.onResolve({ filter: /^@\// }, ({ path }) => path in mocks
        ? { path, namespace: 'fixture' } : { path: ['.ts', '.tsx', ''].map(ext => resolve('src', path.slice(2)) + ext).find(existsSync) });
      b.onLoad({ filter: /.*/, namespace: 'fixture' }, ({ path }) => ({ contents: mocks[path], loader: 'tsx' }));
    } }], logLevel: 'silent' });
  // 번들 안의 React도 같은 패키지에서 읽어요.
  const { writeFile, unlink } = await import('node:fs/promises');
  const path = resolve(`tests/.render-${process.pid}-${Math.random()}.mjs`);
  await writeFile(path, result.outputFiles[0].text);
  try { return await import(`file://${path}`); } finally { await unlink(path); }
}
export const shells = {
  '@/components/Icon': 'export const Icon = () => null;',
  '@/components/Dock': 'export const Dock = ({children}) => <div>{children}</div>; export const BackRow = Dock; export const PrimaryButton = ({children}) => <button>{children}</button>;',
  '@/components/AuthPhoto': 'export const AuthPhoto = () => <img alt=""/>;',
};
