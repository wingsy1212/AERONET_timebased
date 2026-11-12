#!/usr/bin/env python3
"""Audit an AERONET site archive: every file must hold only its own site's records.

For each <Site>.lev20 (or snapshot <start>_<end>_<Site>.lev20):
  - the column header (line starting Date(dd:mm:yyyy)) exists and has the expected columns
  - every data row has the header's number of fields
  - every row's AERONET_Site_Name equals the file's site name   (foreign rows are listed by site)
  - site coordinates: the distinct (lat, lon) values (more than one = moved or mixed site)
  - duplicate records (same date and time)
Writes <out>.csv (one line per file) and prints the files with problems.

  python aeronet_tb/check_archive.py <archive dir> --out <report> [--workers 32] [--fix]
--fix removes foreign and malformed rows and duplicate records from the files (temporary file +
rename; the removed rows are saved to <file>.removed) - only with --fix, never by default.
"""
import argparse
import csv
import glob
import os
from collections import Counter
from multiprocessing import Pool


def site_of(path):
    b = os.path.basename(path).rsplit('.', 1)[0]
    p = b.split('_', 2)
    return p[2] if len(p) == 3 and p[0].isdigit() and p[1].isdigit() and len(p[0]) == 8 else b


def check_lines(site, lines):
    """Check the lines of one site file (preamble, header, rows).
    Returns (result dict, kept rows, removed rows); result['fatal'] is True when the file holds
    foreign rows, malformed rows or duplicate records, or has no usable header."""
    res = dict(site=site, rows=0, malformed=0, foreign=0, foreign_sites='', coords=0,
               coord_list='', duplicates=0, problem='', fatal=False)
    try:
        h = next(i for i, l in enumerate(lines) if l.startswith('Date(dd:mm:yyyy)'))
    except StopIteration:
        res.update(problem='no column header', fatal=True)
        return res, [], []
    hdr = lines[h].split(',')
    try:
        iname, ila, ilo = (hdr.index('AERONET_Site_Name'), hdr.index('Site_Latitude(Degrees)'),
                           hdr.index('Site_Longitude(Degrees)'))
    except ValueError:
        res.update(problem='header without site name/coordinate columns', fatal=True)
        return res, [], []
    nf = len(hdr)
    foreign, coords, seen = Counter(), Counter(), set()
    keep, removed = [], []
    for l in lines[h + 1:]:
        if not l.strip():
            continue
        f = l.split(',')
        if len(f) != nf:
            res['malformed'] += 1
            removed.append(l)
            continue
        res['rows'] += 1
        if f[iname] != site:
            foreign[f[iname]] += 1
            removed.append(l)
            continue
        coords[(f[ila], f[ilo])] += 1
        k = (f[0], f[1])
        if k in seen:
            res['duplicates'] += 1
            removed.append(l)
            continue
        seen.add(k)
        keep.append(l)
    res['foreign'] = sum(foreign.values())
    res['foreign_sites'] = ';'.join(f'{s}:{n}' for s, n in foreign.most_common(10))
    res['coords'] = len(coords)
    res['coord_list'] = ';'.join(f'{a}/{b}:{n}' for (a, b), n in coords.most_common(4))
    probs = [p for p, bad in (('foreign rows', res['foreign']), ('malformed rows', res['malformed']),
                              ('duplicate records', res['duplicates'])) if bad]
    res['fatal'] = bool(probs)
    if res['coords'] > 1:
        probs.append('several coordinates')
    if res['rows'] == 0:
        probs.append('no data rows')
    res['problem'] = ', '.join(probs)
    return res, keep, removed


def check(task):
    path, fix = task
    site = site_of(path)
    with open(path, errors='replace') as f:
        lines = f.read().splitlines()
    res, keep, removed = check_lines(site, lines)
    res = dict(file=os.path.basename(path), **res)
    if fix and removed:
        h = next(i for i, l in enumerate(lines) if l.startswith('Date(dd:mm:yyyy)'))
        with open(path + '.removed', 'a') as fo:
            fo.write('\n'.join(removed) + '\n')
        with open(path + '.tmp', 'w') as fo:
            fo.write('\n'.join(lines[:h + 1] + keep) + '\n')
        os.replace(path + '.tmp', path)
        res['problem'] += ' (fixed)'
    return res


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('archive')
    ap.add_argument('--out', required=True, help='report path (without .csv)')
    ap.add_argument('--workers', type=int, default=16)
    ap.add_argument('--fix', action='store_true')
    ap.add_argument('--fail-on-problems', action='store_true',
                    help='exit status 1 if any file has foreign/malformed/duplicate rows')
    a = ap.parse_args()
    files = sorted(glob.glob(os.path.join(a.archive, '*.lev20')))
    files.sort(key=lambda f: -os.path.getsize(f))
    with Pool(a.workers) as pool:
        res = list(pool.imap_unordered(check, [(f, a.fix) for f in files]))
    res.sort(key=lambda r: r['site'])
    with open(a.out + '.csv', 'w', newline='') as fo:
        w = csv.DictWriter(fo, fieldnames=list(res[0]))
        w.writeheader()
        w.writerows(res)
    bad = [r for r in res if r['problem']]
    kinds = Counter(p.strip() for r in bad for p in r['problem'].replace(' (fixed)', '').split(','))
    print(f'{len(res)} files, {sum(r["rows"] for r in res)} rows; files with problems: {len(bad)} {dict(kinds)}')
    for r in bad:
        if r['fatal']:
            print(f"  {r['site']}: {r['problem']}; rows {r['rows']}, foreign {r['foreign']} "
                  f"[{r['foreign_sites']}], malformed {r['malformed']}, duplicates {r['duplicates']}")
    print(f'report: {a.out}.csv')
    nfatal = sum(1 for r in res if r['fatal'] and 'fixed' not in r['problem'])
    if a.fail_on_problems and nfatal:
        print(f'{nfatal} files with foreign/malformed/duplicate rows: stopping')
        raise SystemExit(1)


if __name__ == '__main__':
    main()
