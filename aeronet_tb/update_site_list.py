#!/usr/bin/env python3
"""Update the AERONET site id list ("id, name" per line) without ever changing existing ids.

Rules
  - a site is identified by its exact name (case matters: Cart_Site and CART_SITE are two sites)
  - existing lines are kept unchanged and in place; ids are never renumbered, reused or removed
    (sites AERONET no longer lists keep their id, old collocation files refer to them)
  - new names get max(id) + 1, + 2, ... : first the names of aeronet_locations_v3.txt that are
    not in the list (in that file's order), then names that only occur in the raw data archive
    (--scan-dir; AERONET's location list does not include every site with data)

Starting a new installation: give the existing list with --current (keeps all ids). Without any
list, AERONET's current sites are numbered from 0 (ids would not match older collocation files).

Files in --out-dir
  aeronet_site_name_id_current.txt     the list to use
  aeronet_site_name_id_<MonYYYY>.txt   dated copy of this version
  archive/aeronet_site_name_id_current_<YYYYMMDD_HHMMSS>.txt   previous current, unchanged
  site_list_changes.log                one line per added site, with date and source
Files are written to a temporary name and renamed, so an interrupted run changes nothing.

  python aeronet_tb/update_site_list.py --out-dir <dir> [--current <list>] [--scan-dir <all points dir>]
      [--locations <local aeronet_locations_v3.txt>] [--dry-run]
"""
import argparse
import glob
import os
import shutil
import sys
import urllib.request
from datetime import datetime

URL = 'https://aeronet.gsfc.nasa.gov/aeronet_locations_v3.txt'


def read_list(path):
    lines, ids = [], {}
    for raw in open(path):
        line = raw.rstrip('\n')
        if not line.strip():
            continue
        i, n = line.split(',', 1)
        i, n = int(i), n.strip()
        if n in ids:
            sys.exit(f'{path}: site {n} listed twice (ids {ids[n]} and {i})')
        if i in ids.values():
            sys.exit(f'{path}: id {i} used twice')
        ids[n] = i
        lines.append(line)
    return lines, ids


def location_names(text):
    """site names from aeronet_locations_v3.txt, in file order"""
    names = []
    for line in text.splitlines():
        line = line.replace('<br>', '').strip()
        if not line or '<' in line or line.startswith(('AERONET_Database', 'Site_Name')):
            continue
        names.append(line.split(',')[0].strip())
    return names


def archive_names(scan_dir):
    """site names of the data files, sorted: <start>_<end>_<Site>.<ext> (AERONET all-points
    snapshot) or <Site>.lev20 (download_aeronet.py archive)"""
    out = []
    for f in sorted(glob.glob(os.path.join(scan_dir, '*'))):
        name = os.path.basename(f)
        if name.endswith('.tmp') or name.startswith('.'):
            continue
        b = name.split('_', 2)
        if len(b) == 3 and b[0].isdigit() and b[1].isdigit() and len(b[0]) == 8:
            out.append(b[2].split('.', 1)[0])
        elif name.endswith('.lev20'):
            out.append(name[:-len('.lev20')])
    return out


def write_atomic(path, text):
    with open(path + '.tmp', 'w') as f:
        f.write(text)
    os.replace(path + '.tmp', path)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--out-dir', required=True)
    ap.add_argument('--current', help='list to start from (default <out-dir>/aeronet_site_name_id_current.txt)')
    ap.add_argument('--locations', help='local copy of aeronet_locations_v3.txt (default: download)')
    ap.add_argument('--scan-dir', action='append', default=[], help='raw data dir(s) to scan for site names')
    ap.add_argument('--dry-run', action='store_true')
    a = ap.parse_args()

    current = a.current or os.path.join(a.out_dir, 'aeronet_site_name_id_current.txt')
    if os.path.exists(current):
        lines, ids = read_list(current)
    else:                                   # new installation without a list to start from
        print(f'{current} does not exist: starting a new list (ids from 0)')
        lines, ids = [], {}
    n_before = len(ids)
    if a.locations:
        text = open(a.locations, errors='replace').read()
        src = a.locations
    else:
        text = urllib.request.urlopen(URL, timeout=60).read().decode('utf-8', 'replace')
        src = URL
    loc = location_names(text)
    if len(loc) < 1000:
        sys.exit(f'{src}: only {len(loc)} sites read - download incomplete? nothing changed')

    nid = max(ids.values()) + 1 if ids else 0
    added = []
    for n in loc:
        if n not in ids:
            ids[n] = nid
            added.append((nid, n, 'aeronet_locations_v3'))
            nid += 1
    for d in a.scan_dir:
        for n in archive_names(d):
            if n not in ids:
                ids[n] = nid
                added.append((nid, n, f'data:{d}'))
                nid += 1

    now = datetime.now()
    print(f'{current}: {n_before} sites before, {len(ids)} after')
    print(f'{src}: {len(loc)} sites; not in AERONET list any more (kept): '
          f'{sum(1 for n in ids if n not in set(loc) and n not in {x[1] for x in added})}')
    print(f'added {len(added)}:')
    for i, n, s in added:
        print(f'  {i}, {n}   ({s})')
    if a.dry_run or not added:
        print('dry run, nothing written' if a.dry_run else 'list is up to date, nothing written')
        return

    os.makedirs(os.path.join(a.out_dir, 'archive'), exist_ok=True)
    new_text = '\n'.join(lines + [f'{i}, {n}' for i, n, _ in added]) + '\n'
    out_current = os.path.join(a.out_dir, 'aeronet_site_name_id_current.txt')
    if os.path.exists(out_current):
        shutil.copy2(out_current, os.path.join(
            a.out_dir, 'archive', f'aeronet_site_name_id_current_{now:%Y%m%d_%H%M%S}.txt'))
    write_atomic(os.path.join(a.out_dir, f'aeronet_site_name_id_{now:%b%Y}.txt'), new_text)
    write_atomic(out_current, new_text)
    with open(os.path.join(a.out_dir, 'site_list_changes.log'), 'a') as f:
        for i, n, s in added:
            f.write(f'{now:%Y-%m-%d %H:%M:%S}  added {i}, {n}  ({s})\n')
    print(f'written {out_current} ({len(lines) + len(added)} sites)')


if __name__ == '__main__':
    main()
