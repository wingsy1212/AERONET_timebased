#!/bin/bash
# End-to-end test on a new machine (needs internet access to aeronet.gsfc.nasa.gov, ~2 minutes):
# builds a tiny database from nothing (no site list, no snapshot) for two small sites and
# June 2025, checks it, then runs the update again, which must find nothing to do.
#   bash tests/test_small.sh [python]
set -e
cd "$(dirname "$0")/.."
PY=${1:-python3}
BASE=tests/test_base
rm -rf $BASE
RUN="$PY aeronet_update.py --base $BASE --sites Mt_Cimone Sterzing_Airfield --wait 1 \
     --start 2025-06-01 --end 2025-06-30 --workers 2"

echo "== run 1: new database"
$RUN
echo "== run 2: update (nothing should change)"
$RUN | tee $BASE/run2.log

$PY - <<EOF
import glob, os, sys
base = '$BASE'
ids = {}
for l in open(f'{base}/AERONET_siteid_list/aeronet_site_name_id_current.txt'):
    i, n = l.split(',', 1); ids[n.strip()] = int(i)
want = {ids['Mt_Cimone'], ids['Sterzing_Airfield']}
files = sorted(glob.glob(f'{base}/AOD20_timebased/202506/*_level2.0'))
bad = []
if len(ids) < 1500: bad.append(f'site list has only {len(ids)} sites')
if not files: bad.append('no daily files for June 2025')
n = 0
for f in files:
    lines = open(f).read().splitlines()
    if lines[0].split(',')[:2] != ['Site_ID', 'Site_Latitude(Degrees)'] or len(lines[0].split(',')) != 35:
        bad.append(f'{f}: header'); break
    for l in lines[1:]:
        r = l.split(',')
        n += 1
        if len(r) != 35 or int(r[0]) not in want or r[3][3:] != '06:2025':
            bad.append(f'{f}: bad row {l[:60]}'); break
log = open(f'{base}/run2.log').read()
if 'nothing changed since the last build' not in log: bad.append('second run rebuilt something')
audits = sorted(glob.glob(f'{base}/AOD20_checks/*.csv'))
if len(audits) != 2: bad.append(f'{len(audits)} audit reports, expected 2')
print(f'{len(files)} daily files, {n} records, {len(ids)} sites in the list')
print('TEST PASSED' if not bad else 'TEST FAILED: ' + '; '.join(bad))
sys.exit(1 if bad else 0)
EOF
