import { readdirSync, readFileSync } from 'node:fs';
import { dirname, join, relative, resolve } from 'node:path';
import { describe, expect, it } from 'vitest';

const APP = __dirname;

/** Which layers each layer may import from (besides itself) */
const ALLOWED: Record<string, string[]> = {
  types: [],
  utils: ['types'],
  state: ['utils', 'types'],
  services: ['state', 'utils', 'types'],
  components: ['services', 'state', 'utils', 'types'],
};

function layerOf(path: string): string {
  return relative(APP, path).split('/')[0]!.replace(/\.(ts|js)$/, '');
}

function importsOf(file: string): string[] {
  return [...readFileSync(file, 'utf8').matchAll(/from '((?:\.|@\/app\/|@app\/)[^']*)'/g)].map(([, path]) =>
    path!.startsWith('.') ? resolve(dirname(file), path!) : join(APP, path!.replace(/^@(\/app|app)\//, '')));
}

describe('architecture', () => {
  it('imports only point down: components > services > state > utils > types', () => {
    const files = readdirSync(APP, { recursive: true, encoding: 'utf8' })
      .filter(file => file.endsWith('.ts') && !file.endsWith('.test.ts') && file !== 'main.ts')
      .map(file => join(APP, file));
    expect(files.length).toBeGreaterThan(20);

    const violations = files.flatMap(file => {
      const layer = layerOf(file);
      return importsOf(file)
        .filter(target => layerOf(target) !== layer && !ALLOWED[layer]?.includes(layerOf(target)))
        .map(target => `${relative(APP, file)} -> ${relative(APP, target)}`);
    });

    expect(violations).toEqual([]);
  });
});
