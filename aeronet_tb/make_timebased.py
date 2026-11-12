#!/usr/bin/env python3
"""Build the AERONET time-based daily files used by the collocation code, from the site archive.

Input   <archive>/<Site>.lev20   level 2.0 all-points AOD per site (download_aeronet.py), or the
        AERONET snapshot files <start>_<end>_<Site>.lev20 (same layout: 6 text lines, header,
        rows starting with Date(dd:mm:yyyy))
Output  <out>/YYYYMM/YYYY_MM_DD_level2.0: a header line and 35 columns (the IDL layout:
        Site_ID, lat, lon, date, elevation, jday, AOD_1640nm .. AOD_340nm (22), AOD_554nm,
        Precipitable_Water(cm), Ozone(Dobson), Fine_AOD, eta, Fine_AE, Total_AE), sites ordered
        by Site_ID, each site's records together and in time order, -999.000000 = missing.

Science (prepare_AERONET pipeline): script_tauf_tauc.process_aeronet_file runs the O'Neill SDA
(tauf_tauc4) on every record with >= 4 wavelengths at 0.554 um; AOD_554nm = tau, Fine_AOD =
tau_f, eta = eta, Fine_AE = alpha_f, Total_AE = alpha.  No SDA product is needed.
Site_ID: exact site name in the site id list (4 digits, zero padded); names that are not in the
list get -999 and are reported (run update_site_list.py first, it adds them).

Only rows whose AERONET_Site_Name equals the file's site are used (safeguard; the archive is
checked by download_aeronet.py and check_archive.py).

Two stages, so an update only redoes what changed:
  process   per site: read the archive file once, run the SDA year by year, write
            <staging>/<YYYY>/<Site>.csv (formatted rows, no header)
  assemble  per day: collect the rows of that day from <staging>/<YYYY>/*.csv, sort by Site_ID
            and time, write the day file
Every file is written to a temporary name and renamed, so an interrupted run never leaves a
partial file; rerunning a period replaces its files (no appending, no duplicates).

  # full build (default from 2000-01-01, as the IDL)
  python make_timebased.py --archive <dir> --site-ids <list> --staging <dir> --out <dir> --workers 48
  # update after download_aeronet.py: only the sites/years/days in its changes.csv
  python make_timebased.py ... --changes <run dir>/changes.csv [more changes.csv]
  options: --start/--end YYYY-MM-DD, --sites A B (testing), --stage process|assemble
Normally run through aeronet_update.py, which fills in all paths from one base directory.
"""
import argparse
import csv
import glob
import logging
import os
import sys
import tempfile
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta
from multiprocessing import Pool

import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, 'sda'))        # bundled O'Neill SDA code (script_tauf_tauc, tauf_tauc4)
from script_tauf_tauc import process_aeronet_file   # noqa: E402

COLS = [
    'Site_ID', 'Site_Latitude(Degrees)', 'Site_Longitude(Degrees)', 'Date(dd:mm:yyyy)',
    'Site_Elevation(m)', 'Day_of_Year(Fraction)',
    'AOD_1640nm', 'AOD_1020nm', 'AOD_870nm', 'AOD_865nm', 'AOD_779nm',
    'AOD_675nm', 'AOD_667nm', 'AOD_620nm', 'AOD_560nm', 'AOD_555nm',
    'AOD_551nm', 'AOD_532nm', 'AOD_531nm', 'AOD_510nm', 'AOD_500nm',
    'AOD_490nm', 'AOD_443nm', 'AOD_440nm', 'AOD_412nm', 'AOD_400nm',
    'AOD_380nm', 'AOD_340nm', 'AOD_554nm',
    'Precipitable_Water(cm)', 'Ozone(Dobson)',
    'Fine_AOD', 'eta', 'Fine_AE', 'Total_AE']
SDA = {'AOD_554nm': 'SDA_tau', 'Fine_AOD': 'SDA_tau_f', 'eta': 'SDA_eta',
       'Fine_AE': 'SDA_alpha_f', 'Total_AE': 'SDA_alpha'}


def site_of(path):
    """<start>_<end>_<Site>.lev20 -> Site ; <Site>.lev20 -> Site"""
    b = os.path.basename(path).rsplit('.', 1)[0]
    p = b.split('_', 2)
    return p[2] if len(p) == 3 and p[0].isdigit() and p[1].isdigit() and len(p[0]) == 8 else b


def read_site_ids(path):
    ids = {}
    for line in open(path):
        if ',' in line:
            i, n = line.split(',', 1)
            ids[n.strip()] = int(i)
    return ids


def write_atomic(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path + '.tmp', 'w') as f:
        f.write(text)
    os.replace(path + '.tmp', path)


def fmt(x, nd):
    return f'{x:.{nd}f}' if x != -999.0 else ('-999.0000' if nd == 4 else '-999.000000')


def format_rows(df, site_id):
    """processed DataFrame -> (sort key, csv line) list, 35 columns"""
    out = pd.DataFrame({'Site_ID': f'{site_id:04d}' if site_id >= 0 else '-999'}, index=df.index)
    for c in COLS[1:]:
        src = SDA.get(c, c)
        out[c] = df[src] if src in df.columns else -999.0
    out = out.fillna(-999.0)
    lines = []
    for r in out.itertuples(index=False):
        vals = [r[0]]
        for c, v in zip(COLS[1:], r[1:]):
            if c == 'Date(dd:mm:yyyy)':
                vals.append(v)
            else:
                vals.append(fmt(float(v), 4 if c.startswith('Site_L') else 6))
        lines.append(','.join(vals))
    return lines


def fix_coordinates(rows, header, site, notes):
    """records with -999 site coordinates get the site's most common valid coordinates"""
    h = header.split(',')
    ila, ilo = h.index('Site_Latitude(Degrees)'), h.index('Site_Longitude(Degrees)')
    good = Counter()
    for l in rows:
        f = l.split(',')
        if float(f[ila]) > -900 and float(f[ilo]) > -900:
            good[(f[ila], f[ilo])] += 1
    if len(good) > 1:
        notes.append(f'{site}: {len(good)} different coordinates {list(good)[:3]}')
    out, nfix = [], 0
    for l in rows:
        f = l.split(',')
        if float(f[ila]) <= -900 or float(f[ilo]) <= -900:
            if not good:
                continue
            f[ila], f[ilo] = good.most_common(1)[0][0]
            l = ','.join(f)
            nfix += 1
        out.append(l)
    if nfix:
        notes.append(f'{site}: {nfix} records with -999 coordinates set to {good.most_common(1)[0][0]}')
    return out


def process_site(task):
    """one archive file -> staging/<YYYY>/<Site>.csv for the requested years"""
    path, years, staging, site_ids, tmpdir = task
    site = site_of(path)
    sid = site_ids.get(site, -999)
    notes = [] if sid >= 0 else [f'{site}: not in the site id list, Site_ID -999']
    with open(path, errors='replace') as f:
        lines = f.read().splitlines()
    try:
        h = next(i for i, l in enumerate(lines) if l.startswith('Date(dd:mm:yyyy)'))
    except StopIteration:
        return site, 0, [f'{site}: no column header, skipped']
    header = lines[h]
    nfield = len(header.split(','))
    iname = header.split(',').index('AERONET_Site_Name')
    by_year = defaultdict(list)
    foreign = Counter()
    malformed = 0
    for l in lines[h + 1:]:
        if len(l) > 10 and l[2] == ':' and l[5] == ':':
            f = l.split(',')
            if len(f) != nfield:                          # safeguard: malformed row
                malformed += 1
                continue
            if f[iname] != site:                          # safeguard: only this site's rows
                foreign[f[iname]] += 1
                continue
            y = int(l[6:10])
            if years is None or y in years:
                by_year[y].append(l)
    if malformed:
        notes.append(f'{site}: {malformed} malformed rows ignored')
    if foreign:
        notes.append(f'{site}: {sum(foreign.values())} rows of other sites ignored {dict(foreign.most_common(3))}')
    nrec = 0
    todo = sorted(by_year) if years is None else sorted(years)
    for y in todo:
        out = os.path.join(staging, str(y), f'{site}.csv')
        rows = fix_coordinates(by_year.get(y, []), header, site, notes)
        if not rows:
            if os.path.exists(out):                      # data removed from the archive
                os.remove(out)
            continue
        fd, tmp = tempfile.mkstemp(suffix='.csv', dir=tmpdir)
        with os.fdopen(fd, 'w') as f:
            f.write(header + '\n' + '\n'.join(rows) + '\n')
        try:
            df = process_aeronet_file(tmp)
        finally:
            os.remove(tmp)
        if df is None or df.empty:
            if os.path.exists(out):
                os.remove(out)
            continue
        text = format_rows(df, sid)
        write_atomic(out, '\n'.join(text) + '\n')
        nrec += len(text)
    return site, nrec, notes


def assemble_year(task):
    """staging/<YYYY>/*.csv -> day files for the requested days of that year"""
    year, days, staging, out, level = task
    by_day = defaultdict(list)
    for f in glob.glob(os.path.join(staging, str(year), '*.csv')):
        with open(f) as fh:
            for l in fh:
                d = l.split(',', 4)[3]                      # dd:mm:yyyy
                key = f'{d[6:10]}_{d[3:5]}_{d[0:2]}'
                if key in days:
                    by_day[key].append(l)
    header = ','.join(COLS) + '\n'
    nfile = nrec = 0
    for key in days:
        path = os.path.join(out, key[:4] + key[5:7], f'{key}_{level}')
        rows = by_day.get(key)
        if not rows:
            if os.path.exists(path):                        # no data left for this day
                os.remove(path)
            continue
        rows.sort(key=lambda l: (int(l.split(',', 1)[0]), float(l.split(',', 6)[5])))
        write_atomic(path, header + ''.join(rows))
        nfile += 1
        nrec += len(rows)
    return year, nfile, nrec


def read_changes(paths):
    """changes.csv of download_aeronet.py -> {site: {years}}, {days 'YYYY_MM_DD'}"""
    sites, days = defaultdict(set), set()
    for p in paths:
        for r in csv.DictReader(open(p)):
            sites[r['site']].add(int(r['date'][:4]))
            days.add(r['date'].replace('-', '_'))
    return sites, days


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--archive', required=True)
    ap.add_argument('--staging', required=True)
    ap.add_argument('--out', required=True)
    ap.add_argument('--start', default='2000-01-01')
    ap.add_argument('--end', default=date.today().isoformat())
    ap.add_argument('--changes', nargs='*', help='changes.csv of download runs: update only those')
    ap.add_argument('--sites', nargs='*', help='only these sites (testing)')
    ap.add_argument('--site-ids', required=True, help='site id list ("id, name" per line)')
    ap.add_argument('--stage', choices=['process', 'assemble', 'both'], default='both')
    ap.add_argument('--level', default='level2.0')
    ap.add_argument('--workers', type=int, default=8)
    a = ap.parse_args()
    logging.basicConfig(level=logging.WARNING, format='%(levelname)s %(message)s')
    d0 = datetime.strptime(a.start, '%Y-%m-%d').date()
    d1 = datetime.strptime(a.end, '%Y-%m-%d').date()
    site_ids = read_site_ids(a.site_ids)

    files = {site_of(f): f for f in sorted(glob.glob(os.path.join(a.archive, '*.lev20')))}
    if a.changes:
        csites, cdays = read_changes(a.changes)
        tasks_sites = {s: {y for y in ys if d0.year <= y <= d1.year} for s, ys in csites.items()}
        days = {d for d in cdays if a.start.replace('-', '_') <= d <= a.end.replace('-', '_')}
    else:
        tasks_sites = {s: set(range(d0.year, d1.year + 1)) for s in files}
        days = {(d0 + timedelta(n)).strftime('%Y_%m_%d') for n in range((d1 - d0).days + 1)}
    if a.sites:
        tasks_sites = {s: y for s, y in tasks_sites.items() if s in set(a.sites)}
    missing = sorted(s for s in tasks_sites if s not in files)
    tasks_sites = {s: y for s, y in tasks_sites.items() if s in files and y}
    print(f'{len(tasks_sites)} sites, {a.start} to {a.end}, {len(days)} days, {a.workers} workers')
    if missing:
        print(f'not in the archive (skipped): {missing}')

    if a.stage in ('process', 'both'):
        os.makedirs(a.staging, exist_ok=True)
        tmpdir = tempfile.mkdtemp(prefix='.tmp_', dir=a.staging)
        order = sorted(tasks_sites, key=lambda s: -os.path.getsize(files[s]))    # big sites first
        tasks = [(files[s], tasks_sites[s], a.staging, site_ids, tmpdir) for s in order]
        nrec, notes = 0, []
        with Pool(a.workers) as pool:
            for k, (site, n, nt) in enumerate(pool.imap_unordered(process_site, tasks)):
                nrec += n
                notes += nt
                if (k + 1) % 100 == 0:
                    print(f'  processed {k + 1}/{len(tasks)} sites', flush=True)
        os.rmdir(tmpdir)
        print(f'process: {len(tasks)} sites, {nrec} records -> {a.staging}')
        for n in notes:
            print('  note:', n)

    if a.stage in ('assemble', 'both'):
        by_year = defaultdict(set)
        for d in days:
            by_year[int(d[:4])].add(d)
        tasks = [(y, sorted(ds), a.staging, a.out, a.level) for y, ds in sorted(by_year.items())]
        nfile = nrec = 0
        with Pool(min(a.workers, max(1, len(tasks)))) as pool:
            for y, nf, nr in pool.imap_unordered(assemble_year, tasks):
                nfile += nf
                nrec += nr
        print(f'assemble: {nfile} daily files, {nrec} records -> {a.out}')


if __name__ == '__main__':
    main()
