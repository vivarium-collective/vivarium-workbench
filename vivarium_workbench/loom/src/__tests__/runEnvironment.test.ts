// Run settings as typed in the run bar (src/runEnvironment.ts): env-file or shell-export lines. The server checks the
// names and values again (lib/run_environment.py) and compose-api's runner applies them; each case names what it
// falsifies.
import { describe, it, expect } from 'vitest';
import { parseEnvironment, settingsOrThrow } from '../runEnvironment';

describe('parseEnvironment', () => {
  /** Falsifies: lines pasted from a launch script (exports, comments, quotes, blank lines) do not read as settings. */
  it('reads env-file and shell-export lines', () => {
    const text = [
      '# DnaA switches',
      'export V2ECOLI_DNAA_RIDA=1',
      '',
      'RIDA_RATE_MULTIPLIER = 0.5',
      'V2ECOLI_DNAA_ADAIR_KDS_NM="100,80,60"',
      "DNAA_AUTOREG_FORM='linear'",
      'V2ECOLI_EMPTY=',
    ].join('\n');
    expect(parseEnvironment(text)).toEqual({
      values: {
        V2ECOLI_DNAA_RIDA: '1', RIDA_RATE_MULTIPLIER: '0.5', V2ECOLI_DNAA_ADAIR_KDS_NM: '100,80,60',
        DNAA_AUTOREG_FORM: 'linear', V2ECOLI_EMPTY: '',
      },
      errors: [],
    });
  });

  /** Falsifies: a value keeps a trailing ` # comment` a shell would drop (the model would read `1  # on`), or loses a
   *  `#` a shell keeps (inside quotes, or with no space before it). */
  it('ends an unquoted value at a comment, as a shell does', () => {
    expect(parseEnvironment('V2ECOLI_A=1  # on\nV2ECOLI_B="a # b" # c\nV2ECOLI_C=a#b\nV2ECOLI_D=\'x\'').values)
      .toEqual({ V2ECOLI_A: '1', V2ECOLI_B: 'a # b', V2ECOLI_C: 'a#b', V2ECOLI_D: 'x' });
  });

  /** Falsifies: a quoted value that a shell would refuse is sent cut short or with stray text. */
  it('names a quoted value with no closing quote or text after it', () => {
    expect(parseEnvironment('V2ECOLI_A="open\nV2ECOLI_B="x" y').errors).toEqual([
      'line 1: V2ECOLI_A\'s quoted value has no closing "',
      'line 2: V2ECOLI_B\'s quoted value has text after it',
    ]);
  });

  /** Falsifies: a name set twice keeps the first value, unlike the shell the person copied it from. */
  it('keeps the last value of a name set twice', () => {
    expect(parseEnvironment('A_X=1\nA_X=2').values).toEqual({ A_X: '2' });
  });

  /** Falsifies: a line compose-api's runner would refuse (not NAME=value, a lower-case name) is quietly skipped. */
  it('names each line that is not a setting', () => {
    const parsed = parseEnvironment('V2ECOLI_OK=1\nnot a setting\nlower_case=1\n=1');
    expect(parsed.values).toEqual({ V2ECOLI_OK: '1' });
    expect(parsed.errors).toEqual([
      'line 2: expected NAME=value',
      'line 3: lower_case is not an upper-case variable name',
      'line 4: expected NAME=value',
    ]);
  });
});

describe('settingsOrThrow', () => {
  /** Falsifies: settings with an unreadable line are sent anyway, without the line the person typed. */
  it('throws naming the first unreadable line', () => {
    expect(() => settingsOrThrow('A_X=1\nbroken\nalso broken')).toThrow(
      'Run settings: line 2: expected NAME=value (and 1 more)');
    expect(settingsOrThrow('A_X=1')).toEqual({ A_X: '1' });
  });
});
