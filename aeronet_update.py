#!/usr/bin/env python3
"""AERONET level 2.0 time-based database: create it once, then keep it up to date.

All data live under one base directory:
  <base>/AERONET_siteid_list/      site id list ("id, name"); ids never change, new sites appended
  <base>/AOD20_site_archive/       one all-points level 2.0 AOD file per site (<Site>.lev20)
  <base>/AOD20_updates/<run>/      each download: raw downloads, run.log, changes.csv, failed.txt
  <base>/AOD20_checks/             archive audits (one csv per run)
  <base>/AOD20_timebased_staging/  processed records per site and year (SDA done)
  <base>/AOD20_timebased/          the product: YYYYMM/YYYY_MM_DD_level2.0, 35 columns + header

One run = five steps; a lock prevents two runs at the same time:
  1. site list    append sites that are new in AERONET's list (aeronet_locations_v3.txt)
  2. download     merge newly processed level 2.0 data into the site archive (only that site's
                  rows; a merged file that fails the check is not written)
  3. site list    append sites first seen in the downloaded data
  4. audit        every archive file holds only its own site's rows, no malformed or duplicate
                  rows; any problem stops the run before the daily files change
  5. build        full build the first time (or --full-rebuild), otherwise only the site-years
                  and days changed by downloads not built yet

First installation (example):
  python aeronet_update.py --base /data/AERONET \\
      --site-list-seed old/aeronet_site_name_id_current.txt \\
      --init-from /data/AERONET_all_sites_all_points_AOD      # AERONET all-points snapshot
  (without --init-from the first download fetches every site's whole record: many hours;
   without --site-list-seed AERONET's current sites are numbered from 0)
Regular update (cron / scheduler, e.g. monthly):
  python aeronet_update.py --base /data/AERONET
Other options: --full-rebuild, --start/--end (build period, default 2000-01-01 .. today),
  --skip-download, --workers N, --wait S (seconds between site downloads, default 15),
  --sites A B (testing: only these sites)
Exit status: 0 ok, 1 some sites failed to download (retried next run), 2 stopped (audit or error).
"""
import argparse
import fcntl
import os
import shutil
import subprocess
import sys
from datetime import date, datetime

HERE = os.path.dirname(os.path.abspath(__file__))
TB = os.path.join(HERE, 'aeronet_tb')
LIST_NAME = 'aeronet_site_name_id_current.txt'


def paths(base):
    return {k: os.path.join(base, v) for k, v in dict(
        sitelist='AERONET_siteid_list', archive='AOD20_site_archive', updates='AOD20_updates',
        checks='AOD20_checks', staging='AOD20_timebased_staging', out='AOD20_timebased').items()}


def log(msg):
    print(f'{datetime.now():%Y-%m-%d %H:%M:%S}  {msg}', flush=True)


def run(tool, *args, ok=(0,)):
    cmd = [sys.executable, os.path.join(TB, tool)] + [str(a) for a in args]
    log('$ ' + ' '.join(cmd))
    r = subprocess.run(cmd)
    if r.returncode not in ok:
        log(f'{tool} failed (exit {r.returncode}): stopping')
        sys.exit(2)
    return r.returncode


def run_dirs(updates):
    if not os.path.isdir(updates):
        return []
    return sorted(d for d in os.listdir(updates)
                  if d[:8].isdigit() and os.path.exists(os.path.join(updates, d, 'changes.csv')))


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--base', default=os.environ.get('AERONET_BASE'),
                    help='data root (or environment variable AERONET_BASE)')
    ap.add_argument('--site-list-seed', help='first installation: existing site id list to start from')
    ap.add_argument('--init-from', help='first installation: AERONET all-points AOD snapshot directory')
    ap.add_argument('--full-rebuild', action='store_true')
    ap.add_argument('--start', default='2000-01-01')
    ap.add_argument('--end', default=date.today().isoformat())
    ap.add_argument('--skip-download', action='store_true')
    ap.add_argument('--workers', type=int, default=os.cpu_count() or 4)
    ap.add_argument('--wait', type=float, default=15.0)
    ap.add_argument('--sites', nargs='*', help='only these sites (testing)')
    a = ap.parse_args()
    if not a.base:
        ap.error('give --base or set AERONET_BASE')
    p = paths(a.base)
    for d in p.values():
        os.makedirs(d, exist_ok=True)
    lock = open(os.path.join(a.base, '.aeronet_update.lock'), 'w')
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        log('another aeronet_update run is active on this base directory: exiting')
        sys.exit(2)
    log(f'start, base {a.base}')
    current = os.path.join(p['sitelist'], LIST_NAME)
    sites = ['--sites'] + a.sites if a.sites else []

    # 1. site list
    if not os.path.exists(current) and a.site_list_seed:
        os.makedirs(os.path.join(p['sitelist'], 'archive'), exist_ok=True)
        shutil.copy2(a.site_list_seed, os.path.join(p['sitelist'], 'archive',
                                                    'seed_' + os.path.basename(a.site_list_seed)))
        shutil.copy2(a.site_list_seed, current)
        log(f'site list seeded from {a.site_list_seed}')
    scan = ['--scan-dir', p['archive']] + (['--scan-dir', a.init_from] if a.init_from else [])
    run('update_site_list.py', '--out-dir', p['sitelist'], *scan)

    # 2. download
    status = 0
    if not a.skip_download:
        init = []
        if a.init_from and not any(f.endswith('.lev20') for f in os.listdir(p['archive'])):
            init = ['--init-from', a.init_from]
        status = run('download_aeronet.py', '--archive', p['archive'], '--updates', p['updates'],
                     '--site-list', current, '--wait', a.wait, *init, *sites, ok=(0, 1))
        if status == 1:
            log('some sites failed to download (see failed.txt); they are retried next run')
        # 3. sites first seen in the data
        run('update_site_list.py', '--out-dir', p['sitelist'], '--scan-dir', p['archive'])

    # 4. audit
    tag = datetime.now().strftime('%Y%m%d_%H%M%S')
    run('check_archive.py', p['archive'], '--out', os.path.join(p['checks'], f'archive_{tag}'),
        '--workers', a.workers, '--fail-on-problems')

    # 5. build
    state = os.path.join(p['out'], '.built_runs')
    built = set(open(state).read().split()) if os.path.exists(state) else set()
    runs = run_dirs(p['updates'])
    common = ['--archive', p['archive'], '--site-ids', current, '--staging', p['staging'],
              '--out', p['out'], '--start', a.start, '--end', a.end, '--workers', a.workers, *sites]
    # an incremental build re-assembles each changed day from ALL sites' staging files, so without
    # staging (e.g. daily files copied to a new server without it) it would drop the other sites
    no_staging = not os.path.isdir(p['staging']) or not any(
        d.isdigit() for d in os.listdir(p['staging']))
    if a.full_rebuild or not os.path.exists(state) or no_staging:
        log('full build' + (' (no staging files yet)' if no_staging and os.path.exists(state) else ''))
        run('make_timebased.py', *common)
        built = set(runs)
    else:
        pending = [r for r in runs if r not in built]
        changes = [os.path.join(p['updates'], r, 'changes.csv') for r in pending]
        nchg = sum(max(0, sum(1 for _ in open(c)) - 1) for c in changes)
        if nchg:
            log(f'incremental build: {nchg} changed site-days from {len(pending)} download run(s)')
            run('make_timebased.py', *common, '--changes', *changes)
        else:
            log('nothing changed since the last build')
        built |= set(pending)
    with open(state + '.tmp', 'w') as f:
        f.write('\n'.join(sorted(built)) + '\n')
    os.replace(state + '.tmp', state)
    log(f'done (download status {status})')
    sys.exit(status)


if __name__ == '__main__':
    main()
