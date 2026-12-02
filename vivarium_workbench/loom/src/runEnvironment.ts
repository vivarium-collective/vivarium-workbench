// src/runEnvironment.ts — a run's environment settings, as typed in the run bar.
//
// Settings are variables a model reads when it is imported (v2ecoli's DnaA
// switches). A compose-api run carries them as its document's `environment`;
// compose-api's runner sets them before the model loads, for the name prefixes
// the environment declares (the server: lib/run_environment.py). Here they are
// typed as an env file (shell `export` lines work), one `NAME=value` per line.

/** compose-api's runner's rule for a name (compose_api/environments/runner.py). */
const NAME = /^[A-Z][A-Z0-9_]*$/;

export interface ParsedEnvironment {
  values: Record<string, string>;
  /** One message per line that is not a setting; empty when every line reads. */
  errors: string[];
}

/** `NAME=value` lines, as an env file reads them: blank lines and `#` comment
 *  lines are skipped, a leading `export ` is dropped, a value in quotes is the
 *  text between them, an unquoted value ends at a ` #` comment, and a name set
 *  twice keeps its last value. Values are taken literally: nothing is expanded
 *  (`$HOME`, backticks, `;`) and there are no escapes. */
export function parseEnvironment(text: string): ParsedEnvironment {
  const values: Record<string, string> = {};
  const errors: string[] = [];
  text.split(/\r?\n/).forEach((raw, i) => {
    let line = raw.trim();
    if (!line || line.startsWith('#')) return;
    if (/^export\s/.test(line)) line = line.replace(/^export\s+/, '');
    const eq = line.indexOf('=');
    if (eq <= 0) {
      errors.push(`line ${i + 1}: expected NAME=value`);
      return;
    }
    const name = line.slice(0, eq).trim();
    let value = line.slice(eq + 1).trim();
    if (!NAME.test(name)) {
      errors.push(`line ${i + 1}: ${name} is not an upper-case variable name`);
      return;
    }
    const quote = value[0];
    if (quote === '"' || quote === "'") {
      const close = value.indexOf(quote, 1);
      const rest = close < 0 ? '' : value.slice(close + 1).trim();
      if (close < 0 || (rest && !rest.startsWith('#'))) {
        errors.push(`line ${i + 1}: ${name}'s quoted value ${close < 0 ? 'has no closing ' + quote : 'has text after it'}`);
        return;
      }
      value = value.slice(1, close);
    } else {
      value = line.slice(eq + 1).replace(/\s#.*$/, '').trim();
    }
    values[name] = value;
  });
  return { values, errors };
}

/** The settings to send, or an Error naming the first line that does not read. */
export function settingsOrThrow(text: string): Record<string, string> {
  const parsed = parseEnvironment(text);
  if (parsed.errors.length > 0) {
    throw new Error(`Run settings: ${parsed.errors[0]}${parsed.errors.length > 1 ? ` (and ${parsed.errors.length - 1} more)` : ''}`);
  }
  return parsed.values;
}

const KEY = (compositeId: string) => `loom.runSettings.${compositeId}`;

/** The settings last typed for this composite, in this browser (a convenience:
 *  storage that is unavailable or cleared just starts empty). */
export function loadSettings(compositeId: string | null): string {
  if (!compositeId) return '';
  try { return window.localStorage.getItem(KEY(compositeId)) ?? ''; } catch { return ''; }
}

export function saveSettings(compositeId: string | null, text: string): void {
  if (!compositeId) return;
  try {
    if (text.trim()) window.localStorage.setItem(KEY(compositeId), text);
    else window.localStorage.removeItem(KEY(compositeId));
  } catch { /* storage unavailable: the settings still apply to this run */ }
}

/** Whether this workspace's runs go to compose-api, from the server's readiness
 *  check (`dispatch`). False when it cannot be asked (a published bundle has no
 *  server, or compose-api is unreachable). It decides only whether an empty field
 *  is offered: saved settings show and are sent whatever it answers. */
export async function runsOnCompose(signal?: AbortSignal): Promise<boolean> {
  try {
    const r = await fetch('/api/remote-dispatch-preflight', { signal });
    if (!r.ok) return false;
    const body = await r.json();
    return body?.dispatch === 'compose-api';
  } catch {
    return false;
  }
}
