#!/usr/bin/env python3
"""Update the local AERONET level 2.0 AOD site archive from the AERONET web service.

Python version of the download part of the IDL cron (ForCron_lev20.pro: download_aeronet_update,
the empty/bad-file checks and remove_duplicate), without the SDA download (Fine_AOD, eta, Fine_AE
and Total_AE are computed from AOD with tauf_tauc by make_aeronet_timebased.py).

Per site of the site id list (file order):
  query   print_web_data_v3?year..day2=<today>&AOD20=1&AVG=10&ldp_year..&site=<Site>  (as IDL)
          window start: 1993-01-01 (IDL: date of the last downloaded record, which never fetched
          level 2.0 data released later for earlier dates; --idl-window restores that)
          ldp: latest Last_Date_Processed in the site's archive minus 1 day. AERONET returns only
          records processed AFTER ldp (exclusive), so the IDL value (the last record's own
          processing date) could miss records processed later the same day. No archive: 2000-01-01.
  filter  remove '<br>', drop lines with '<', skip the first 2 lines  (IDL: sed | grep -v | tail +3),
          streamed line by line; rows of other sites dropped.  A site name the web service does
          not know (e.g. the retired CART_SITE) makes it return EVERY site's data: the download
          stops at the first foreign row and the site is logged as skipped (IDL deleted such
          files; the Python cron excluded CART_SITE by name)
  merge   rows keyed by date + time: new keys are added, reprocessed records replace the old
          values (IDL remove_duplicate kept only new dates); the site file is rewritten sorted by
          date/time via a temporary file + rename
  check   before the merged site file replaces the old one, check_archive.check_lines verifies
          it holds only this site's rows, no malformed rows and no duplicate records; otherwise the
          old file is kept and the site is listed in failed.txt
  wait    --wait seconds between sites (IDL: 15)

Archive:  <archive>/<Site>.lev20   (same layout as the AERONET all-points files: 6 text lines,
          the column header, rows starting with Date(dd:mm:yyyy))
Run dir:  <updates>/<YYYYMMDD_HHMMSS>/  raw downloads (<Site>.txt, web format), run.log,
          changes.csv (site, day, added, replaced), failed.txt (sites to retry: rerun the job)
A lock file stops a second run while one is active.

  python aeronet_tb/download_aeronet.py --archive <dir> --updates <dir> --site-list <list>
      [--sites GSFC Cart_Site] [--wait 15] [--idl-window] [--init-from <all points snapshot dir>]
"""
import argparse
import csv
import fcntl
import glob
import os
import sys
import time
import urllib.request
from collections import Counter

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from check_archive import check_lines               # noqa: E402
from datetime import datetime, timedelta

BASE = 'https://aeronet.gsfc.nasa.gov/cgi-bin/print_web_data_v3'
PREAMBLE = ['AERONET Version 3', '{site}', 'Version 3: AOD Level 2.0',
            'The following data are automatically cloud cleared and quality assured with '
            'pre-field and post-field calibration applied.', 'Contact: see AERONET site page',
            'All Points,UNITS can be found at,,, https://aeronet.gsfc.nasa.gov/new_web/units.html']


def read_site_list(path):
    out = []
    for line in open(path):
        if ',' in line:
            i, n = line.split(',', 1)
            out.append((int(i), n.strip()))
    return out


def snapshot_name(path):
    """<start>_<end>_<Site>.lev20 -> Site ; <Site>.lev20 -> Site"""
    b = os.path.basename(path).rsplit('.', 1)[0]
    p = b.split('_', 2)
    return p[2] if len(p) == 3 and p[0].isdigit() and p[1].isdigit() and len(p[0]) == 8 else b


def read_archive(path):
    """(preamble lines, header, {(date, time): row}) ; rows are the raw text lines"""
    with open(path, errors='replace') as f:
        lines = f.read().splitlines()
    h = next(i for i, l in enumerate(lines) if l.startswith('Date(dd:mm:yyyy)'))
    rows = {}
    for l in lines[h + 1:]:
        f = l.split(',', 2)
        if len(f) == 3 and len(f[0]) == 10:
            rows[(f[0], f[1])] = l
    return lines[:h], lines[h], rows


def sort_key(k):
    d, t = k
    return d[6:10] + d[3:5] + d[0:2] + t


def ldp_of(rows, header):
    i = header.split(',').index('Last_Date_Processed')
    best = None
    for l in rows.values():
        try:
            d = datetime.strptime(l.split(',')[i], '%d:%m:%Y')
        except (ValueError, IndexError):
            continue
        best = d if best is None or d > best else best
    return best


class UnknownSite(Exception):
    """the web service does not know the site name: it then returns ALL sites (whole database)"""


def fetch_site(url, site, raw_path, tries=3, timeout=300):
    """Stream the download line by line with the IDL filter (sed 's/<br>//' | grep -v '<' |
    tail -n +3), keep the header and this site's rows (leading AERONET_Site column removed),
    and write the filtered text to raw_path.  Stops at once with UnknownSite if the first data
    row belongs to another site (unknown names return every site's data, ~60 GB)."""
    for k in range(tries):
        try:
            header, rows, n = None, [], 0
            with urllib.request.urlopen(url, timeout=timeout) as r, open(raw_path + '.tmp', 'w') as fo:
                for raw in r:
                    l = raw.decode('utf-8', 'replace').rstrip('\r\n').replace('<br>', '', 1)
                    if '<' in l:
                        continue
                    n += 1
                    if n <= 2:
                        continue
                    if header is None:
                        if not l.startswith('AERONET_Site,'):
                            break
                        header = l.split(',', 1)[1]
                        fo.write(l + '\n')
                        continue
                    f = l.split(',', 1)
                    if len(f) != 2:
                        continue
                    if f[0] != site:
                        if not rows:
                            raise UnknownSite(f'{site}: web service returned data of {f[0]} (site name '
                                              f'not known to AERONET, it returns all sites)')
                        continue                             # stray row of another site
                    rows.append(f[1])
                    fo.write(l + '\n')
            if rows:
                os.replace(raw_path + '.tmp', raw_path)
            else:
                os.remove(raw_path + '.tmp')
            return header, rows
        except UnknownSite:
            if os.path.exists(raw_path + '.tmp'):
                os.remove(raw_path + '.tmp')
            raise
        except Exception as e:                       # network trouble: retry, then report
            err = e
            time.sleep(10 * (k + 1))
    raise RuntimeError(f'download failed after {tries} tries: {err}')


def same_row(a, b):
    """rows equal by value (the snapshot writes -999. where the web service may write -999.000000)"""
    if a == b:
        return True
    fa, fb = a.split(','), b.split(',')
    if len(fa) != len(fb):
        return False
    for x, y in zip(fa, fb):
        if x != y:
            try:
                if float(x) != float(y):
                    return False
            except ValueError:
                return False
    return True


def write_atomic(path, text):
    with open(path + '.tmp', 'w') as f:
        f.write(text)
    os.replace(path + '.tmp', path)


def update_site(site, a, run_dir, log, changes):
    arch = os.path.join(a.archive, f'{site}.lev20')
    today = datetime.now()
    if os.path.exists(arch):
        pre, header, rows = read_archive(arch)
        last = ldp_of(rows, header)
        ldp = (last - timedelta(days=1)) if last else datetime(2000, 1, 1)
        if a.idl_window and rows:
            k = max(rows, key=sort_key)
            start = datetime.strptime(k[0], '%d:%m:%Y')
            i = header.split(',').index('Last_Date_Processed')
            ldp = datetime.strptime(rows[k].split(',')[i], '%d:%m:%Y')
        else:
            start = datetime(1993, 1, 1)
    else:
        pre, header, rows = None, None, {}
        ldp, start = datetime(2000, 1, 1), datetime(1993, 1, 1)
    url = (f'{BASE}?year={start.year}&month={start.month}&day={start.day}'
           f'&year2={today.year}&month2={today.month}&day2={today.day}&AOD20=1&AVG=10'
           f'&ldp_year={ldp.year}&ldp_month={ldp.month}&ldp_day={ldp.day}&site={site}')
    try:
        new_header, new = fetch_site(url, site, os.path.join(run_dir, f'{site}.txt'))
    except UnknownSite as e:
        log.write(f'{e}; skipped\n')
        return 0, 0
    if not new:
        log.write(f'{site}: no new data (ldp {ldp:%Y-%m-%d})\n')
        return 0, 0
    if header is not None and new_header != header:
        raise RuntimeError(f'{site}: column header of the download differs from the archive file')
    header = header or new_header
    pre = pre or [p.format(site=site) for p in PREAMBLE]
    added = replaced = 0
    per_day = Counter()
    for l in new:
        f = l.split(',', 2)
        k = (f[0], f[1])
        if k not in rows:
            added += 1
            per_day[(f[0], 'added')] += 1
        elif not same_row(rows[k], l):
            replaced += 1
            per_day[(f[0], 'replaced')] += 1
        else:
            continue
        rows[k] = l
    if added or replaced:
        lines = pre + [header] + [rows[k] for k in sorted(rows, key=sort_key)]
        res, _, _ = check_lines(site, lines)          # only this site, no bad or duplicate rows
        if res['fatal']:
            raise RuntimeError(f"{site}: merged file fails the check ({res['problem']}; foreign "
                               f"{res['foreign_sites']}); archive file left unchanged")
        write_atomic(arch, '\n'.join(lines) + '\n')
        days = sorted({d for d, _ in per_day}, key=lambda d: d[6:10] + d[3:5] + d[0:2])
        for d in days:
            changes.writerow([site, f'{d[6:10]}-{d[3:5]}-{d[0:2]}', per_day[(d, 'added')], per_day[(d, 'replaced')]])
    log.write(f'{site}: {len(new)} rows downloaded (ldp {ldp:%Y-%m-%d}), {added} added, '
              f'{replaced} replaced\n')
    return added, replaced


def init_archive(snapshot, archive):
    """copy <start>_<end>_<Site>.lev20 files to <archive>/<Site>.lev20 (existing files kept)"""
    os.makedirs(archive, exist_ok=True)
    n = 0
    for f in sorted(glob.glob(os.path.join(snapshot, '*.lev20'))):
        dst = os.path.join(archive, snapshot_name(f) + '.lev20')
        if not os.path.exists(dst):
            with open(f, 'rb') as fi, open(dst + '.tmp', 'wb') as fo:
                while True:
                    b = fi.read(1 << 24)
                    if not b:
                        break
                    fo.write(b)
            os.replace(dst + '.tmp', dst)
            n += 1
    print(f'archive initialized: {n} site files copied from {snapshot}')


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--archive', required=True)
    ap.add_argument('--updates', required=True)
    ap.add_argument('--site-list', required=True)
    ap.add_argument('--sites', nargs='*', help='only these sites (testing / retry)')
    ap.add_argument('--retry-failed', help='failed.txt of an earlier run: only those sites')
    ap.add_argument('--wait', type=float, default=15.0)
    ap.add_argument('--idl-window', action='store_true', help='IDL query window (see above)')
    ap.add_argument('--init-from', help='copy an all-points snapshot into the archive first')
    a = ap.parse_args()

    os.makedirs(a.updates, exist_ok=True)
    lock = open(os.path.join(a.updates, '.lock'), 'w')
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        sys.exit('another download_aeronet run is active (lock held), exiting')
    if a.init_from:
        init_archive(a.init_from, a.archive)

    sites = [n for _, n in read_site_list(a.site_list)]
    if a.retry_failed:
        want = {l.strip() for l in open(a.retry_failed) if l.strip()}
        sites = [s for s in sites if s in want]
    if a.sites:
        sites = [s for s in sites if s in set(a.sites)]
    run_dir = os.path.join(a.updates, datetime.now().strftime('%Y%m%d_%H%M%S'))
    os.makedirs(run_dir)
    failed, tot_add, tot_rep, nsite = [], 0, 0, 0
    with open(os.path.join(run_dir, 'run.log'), 'w', buffering=1) as log, \
            open(os.path.join(run_dir, 'changes.csv'), 'w', newline='', buffering=1) as fc:
        changes = csv.writer(fc)
        changes.writerow(['site', 'date', 'added', 'replaced'])
        log.write(f'{datetime.now():%Y-%m-%d %H:%M:%S} start, {len(sites)} sites, archive {a.archive}\n')
        for k, site in enumerate(sites):
            try:
                ad, rp = update_site(site, a, run_dir, log, changes)
                tot_add += ad
                tot_rep += rp
                nsite += bool(ad or rp)
            except Exception as e:
                failed.append(site)
                log.write(f'{site}: FAILED {e}\n')
            if k < len(sites) - 1:
                time.sleep(a.wait)
        log.write(f'{datetime.now():%Y-%m-%d %H:%M:%S} done: {nsite} sites changed, {tot_add} records '
                  f'added, {tot_rep} replaced, {len(failed)} failed\n')
    if failed:
        with open(os.path.join(run_dir, 'failed.txt'), 'w') as f:
            f.write('\n'.join(failed) + '\n')
    print(f'{run_dir}: {len(sites)} sites checked, {nsite} changed, {tot_add} records added, '
          f'{tot_rep} replaced, {len(failed)} failed' + (f' (see failed.txt)' if failed else ''))
    sys.exit(1 if failed else 0)


if __name__ == '__main__':
    main()
