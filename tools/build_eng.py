#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Build a clearer English screen-text file (`eng`) for the DDCS V3.1 controller from the owner's own backup.

Usage: tools/build_eng.py [path/to/backup/eng]

Writes (only inside controller/build, which is git-ignored):
  controller/build/eng-english/install/eng   the new text
  controller/build/eng-restore/install/eng   byte-identical copy of the original
Only the quoted text of the fields listed in NEW below changes. Entry order, count, numeric fields,
-t/-m/-min/-max, CRLF line endings and every other byte stay identical (checked). No vendor text is
stored here: replacements are keyed by entry number and field, holding only the new wording.
"""
import hashlib, pathlib, re, sys

R = pathlib.Path(__file__).resolve().parent.parent
DEFAULT = R/'backup/2026-12-18-nand1-1/eng'

# Short on-screen words and menu lines: new text must not be longer than the original.
SHORT = set(range(449, 487)) | {105, 106, 107, 121, 122}
NAME_MAX, NAME_PREF, OPT_MAX = 79, 58, 19  # 80- and 20-byte slots; 58 = longest stock name

NEW = {
    # --- 2nd-function menus (key prefixes unchanged) ---
    471: {'s1': 'X-:go 0 Y-:set 0 Z-:home'},      # top menu: go to work zero (moves) / set zero / home
    473: {'s1': 'X-:all to 0 X+:X to 0'},         # go-to-zero submenu (moves)
    474: {'s1': 'Y+:Y to 0 Z+:Z to 0'},
    475: {'s1': 'A-:probe  X+:halve X'},          # probe submenu; X+/Y+ halve the coordinate (centre finding)
    486: {'s1': 'Y+:halve Y  Z+:mode 3'},
    478: {'s1': 'Y-:zero all X+:zero X'},         # set-zero submenu (no move)
    479: {'s1': 'Y+:zero Y Z+:zero Z'},
    480: {'s1': 'Z-:home all X+:home X'},         # home submenu (moves)
    481: {'s1': 'Y+:home Y Z+:home Z'},
    # --- status words / prompts ---
    450: {'s1': 'GO 0'},
    470: {'s1': 'Normal'},
    105: {'s1': 'Low'},
    122: {'s1': 'Home the machine now?'},
    # --- parameter names and options ---
    6:    {'s1': 'A axis rotates about', 'i3': 'none'},
    104:  {'s1': 'A axis shortest path on G0'},
    115:  {'s1': 'Units'},
    2047: {'s1': 'M-code IO output handled by', 'i0': 'software'},
    34:   {'s1': 'X axis pulses per unit'},
    35:   {'s1': 'Y axis pulses per unit'},
    36:   {'s1': 'Z axis pulses per unit'},
    38:   {'s1': 'A axis pulses per unit'},
    39:   {'i1': 'pulse/rev'},
    40:   {'s1': '4th axis letter'},
    **{n: {'s1': f'{a} axis DIR signal active level'} for n, a in zip(range(390, 394), 'XYZA')},
    **{n: {'s1': f'{a} axis pulse signal active level'} for n, a in zip(range(418, 422), 'XYZA')},
    **{n: {'s1': f'{a} axis jog speed'} for n, a in zip(range(100, 104), 'XYZA')},
    **{n: {'s1': f'{a} axis max jog speed'} for n, a in zip(range(41, 45), 'XYZA')},
    **{n: {'s1': f'{a} axis jog acceleration'} for n, a in zip(range(45, 49), 'XYZA')},
    **{n: {'s1': f'{a} axis jog deceleration'} for n, a in zip(range(263, 267), 'XYZA')},
    **{n: {'s1': f'Jog step {i} distance'} for i, n in enumerate(range(2020, 2024), 1)},
    15:   {'s1': 'Feed rate source'},
    76:   {'s1': 'Default feed rate'},
    99:   {'s1': 'Cutting acceleration'},
    80:   {'s1': 'G0 rapid speed'},
    113:  {'s1': 'Arc interpolation method', 'i0': 'Hardware', 'i1': 'Software'},
    124:  {'s1': 'Arc centripetal acceleration'},
    125:  {'s1': 'Arc speed factor'},
    89:   {'s1': 'Z lift distance on pause'},
    2031: {'s1': 'Single-axis acc limited by jog acceleration'},
    2037: {'s1': 'Feed override applies to G0'},
    2043: {'s1': 'Subroutines'},
    219:  {'s1': 'Stop spindle on pause'},
    220:  {'s1': 'Spindle speed source'},
    227:  {'s1': 'Spindle on/off signal active level'},
    422:  {'s1': 'PWM signal active level'},
    222:  {'s1': 'Respond to M3/M5 spindle commands'},
    224:  {'s1': 'Spindle M3/M4/M5 delay'},
    2045: {'s1': 'M4 port definition'},
    228:  {'s1': 'M8/M9 output active level'},
    229:  {'s1': 'M10/M11 output active level'},
    223:  {'s1': 'Respond to M8/M9 and M10/M11'},
    225:  {'s1': 'M8/M9 delay'},
    226:  {'s1': 'M10/M11 delay'},
    49:   {'s1': 'Homing repeat count'},
    51:   {'s1': 'Limit switches active during homing'},
    **{n: {'s1': f'Enable homing on {a}'} for n, a in zip(range(52, 56), 'XYZA')},
    **{n: {'s1': f'{a} axis home switch active level'} for n, a in zip(range(60, 64), 'XYZA')},
    **{n: {'s1': f'{a} axis homing speed'} for n, a in zip(range(56, 60), 'XYZA')},
    **{n: {'s1': f'{a} axis back-off after homing'} for n, a in zip(range(83, 87), 'XYZA')},
    126:  {'s1': 'Ask to home at power-on'},
    **{n: {'s1': f'{a} axis home signal source'} for n, a in zip(range(116, 120), 'XYZA')},
    68:   {'s1': 'Tool setting (probe) mode'},
    70:   {'s1': 'Probe signal active level'},
    69:   {'s1': 'Tool setter / plate thickness'},
    71:   {'s1': 'Probe start position'},
    **{n: {'s1': f'Fixed probe position {a}'} for n, a in zip(range(72, 75), 'XYZ')},
    75:   {'s1': 'Back-off after probing'},
    2000: {'s1': 'Tool diameter'},
    **{n: {'s1': f'Probe plate thickness {a}'} for n, a in zip(range(2001, 2004), 'XYZ')},
    2004: {'s1': 'X shift before edge probing'},
    2005: {'s1': 'Y shift before edge probing'},
    2006: {'s1': 'Z height before X/Y edge probing'},
    **{n: {'s1': f'Back-off after touching {a} edge'} for n, a in zip(range(2007, 2010), 'XYZ')},
    2010: {'s1': 'Probe plate centre'},
    **{n: {'s1': f'Enable limit switch {a}--'} for n, a in zip(range(400, 404), 'XYZA')},
    **{n: {'s1': f'Enable limit switch {a}++'} for n, a in zip(range(404, 408), 'XYZA')},
    **{n: {'s1': f'Limit switch {a}-- active level'} for n, a in zip(range(408, 412), 'XYZA')},
    **{n: {'s1': f'Limit switch {a}++ active level'} for n, a in zip(range(412, 416), 'XYZA')},
    374:  {'s1': 'Enable soft limits'},
    **{n: {'s1': f'Soft limit position {a}--'} for n, a in zip(range(375, 379), 'XYZA')},
    **{n: {'s1': f'Soft limit position {a}++'} for n, a in zip(range(379, 383), 'XYZA')},
    2038: {'s1': 'Soft limit alarm when idle'},
    432:  {'s1': 'Standard MPG signal active level'},
    428:  {'s1': 'Enable MPG E-stop input'},
    429:  {'s1': 'MPG E-stop active level'},
    2044: {'s1': 'Start manual mode in MPG'},
    423:  {'s1': 'Enable external E-stop input'},
    424:  {'s1': 'External E-stop active level'},
    425:  {'s1': 'Enable external Start/Pause keys'},
    426:  {'s1': 'Ext-key1 active level'},
    427:  {'s1': 'Ext-key2 active level'},
    446:  {'s1': 'Ext-key1 function'},
    447:  {'s1': 'Ext-key2 function'},
    2046: {'s1': 'Ext-key filter coefficient'},
    **{n: {'s1': f'Enable {a} axis backlash comp.'} for n, a in zip(range(437, 441), 'XYZA')},
    3:    {'s1': 'Tool path key function'},
    120:  {'s1': 'USB stick partition type'},
    250:  {'s1': 'Live toolpath drawing'},
    253:  {'s1': 'Toolpath drawing mode'},
    88:   {'s1': 'Enable beep'},
    2029: {'s1': 'Invert colours'},
}

FIELD = re.compile(rb'-(s[123]|i\d+)\s*"([^"]*)"')
ENTRY = re.compile(rb'#(\d+)')


def die(msg):
    sys.exit(f'build_eng: FAIL: {msg}')


def main():
    src_path = pathlib.Path(sys.argv[1]) if len(sys.argv) > 1 else DEFAULT
    src = src_path.read_bytes()
    digest = hashlib.sha256(src).hexdigest()
    print(f'source {src_path} ({len(src)} bytes) sha256 {digest}')
    manifest = src_path.parent.with_name(src_path.parent.name + '.sha256')
    if manifest.exists():
        want = next((l.split()[0] for l in manifest.read_text().splitlines() if l.split()[1:] == ['eng']), None)
        if want is None:
            die(f'{manifest} has no eng line')
        if want != digest:
            die(f'eng does not match {manifest}: not the backed-up original')
        print(f'sha256 matches {manifest.name}')
    else:
        print('no .sha256 manifest next to the source; not verified')

    ign = R/'controller/build'
    import subprocess
    if subprocess.run(['git', '-C', str(R), 'check-ignore', '-q', str(ign/'eng-english/install/eng')]).returncode:
        die('controller/build/ is not git-ignored')

    lines = src.split(b'\r\n')
    if lines[-1] != b'' or any(b'\n' in l or b'\r' in l for l in lines):
        die('source is not consistently CRLF-terminated')
    lines = lines[:-1]

    seen, out, changes = {}, [], []
    for ln, line in enumerate(lines):
        m = ENTRY.match(line)
        if not m:
            out.append(line); continue
        n = int(m.group(1))
        if n in seen:
            die(f'entry #{n} appears twice (lines {seen[n]+1}, {ln+1})')
        seen[n] = ln
        want = NEW.get(n, {})
        fields = {f.group(1).decode(): f for f in FIELD.finditer(line)}
        missing = set(want) - set(fields)
        if missing:
            die(f'#{n}: field(s) {sorted(missing)} not present')
        new_line, pos = b'', 0
        for key, f in sorted(fields.items(), key=lambda kv: kv[1].start()):
            if key not in want:
                continue
            old, new = f.group(2), want[key].encode('ascii')
            text = want[key]
            if not all(32 <= c < 127 for c in new) or b'"' in new:
                die(f'#{n} {key}: new text must be printable ASCII without quotes')
            if not new:
                die(f'#{n} {key}: empty replacement')
            if new == old:
                die(f'#{n} {key}: replacement equals original (remove it)')
            if key.startswith('i') and len(new) > OPT_MAX:
                die(f'#{n} {key}: option "{text}" is {len(new)} bytes > {OPT_MAX}')
            if key == 's1':
                if len(new) > NAME_MAX:
                    die(f'#{n} s1: "{text}" is {len(new)} bytes > {NAME_MAX}')
                if n in SHORT and len(new) > len(old):
                    die(f'#{n} s1: "{text}" ({len(new)}) is longer than the original ({len(old)})')
                if n not in SHORT and len(new) > max(NAME_PREF, len(old)):
                    die(f'#{n} s1: "{text}" ({len(new)}) is longer than {NAME_PREF}')
            if key.startswith('s') and key != 's1':
                die(f'#{n} {key}: only s1 and options may be changed')
            new_line += line[pos:f.start(2)] + new
            pos = f.end(2)
            changes.append((n, key, old.decode('latin-1'), text))
        out.append(new_line + line[pos:])

    unknown = set(NEW) - set(seen)
    if unknown:
        die(f'entries not in source: {sorted(unknown)}')
    if len(seen) != 307:
        die(f'expected 307 entries, found {len(seen)}')

    result = b''.join(l + b'\r\n' for l in out)
    # Independent check: re-parse, put the old text back, and require the original bytes exactly.
    back = result.split(b'\r\n')[:-1]
    if len(back) != len(lines):
        die('line count changed')
    for ln, (a, b) in enumerate(zip(lines, back)):
        m = ENTRY.match(b)
        if a == b:
            continue
        if not m:
            die(f'line {ln+1} changed but has no entry')
        n = int(m.group(1)); fa = list(FIELD.finditer(a)); fb = list(FIELD.finditer(b))
        if [f.group(1) for f in fa] != [f.group(1) for f in fb]:
            die(f'#{n}: field list changed')
        rebuilt, pos = b'', 0
        for x, y in zip(fa, fb):
            if x.group(2) != y.group(2) and x.group(1).decode() not in NEW.get(n, {}):
                die(f'#{n}: unexpected change in {x.group(1).decode()}')
            rebuilt += b[pos:y.start(2)] + x.group(2); pos = y.end(2)
        if rebuilt + b[pos:] != a:
            die(f'#{n}: bytes outside the replaced fields differ')

    B = R/'controller/build'
    for sub, data in (('eng-english', result), ('eng-restore', src)):
        p = B/sub/'install/eng'; p.parent.mkdir(parents=True, exist_ok=True); p.write_bytes(data)
        print(f'wrote {p.relative_to(R)} ({len(data)} bytes) sha256 {hashlib.sha256(data).hexdigest()}')
    assert (B/'eng-restore/install/eng').read_bytes() == src

    print(f'\n{len(changes)} changes in {len({c[0] for c in changes})} entries:')
    for n, key, old, new in changes:
        print(f'  #{n:<5} {key:<3} "{old}" -> "{new}"')
    print('OK: all limits held, all other bytes identical')


if __name__ == '__main__':
    main()
