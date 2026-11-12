# AERONET level 2.0 time-based database

Builds a daily ("time-based") AERONET level 2.0 AOD database for satellite/AERONET
collocation, and keeps it up to date from the AERONET web service.

Output: one file per day, `YYYYMM/YYYY_MM_DD_level2.0`. Each file has a header line and 35
columns (`Site_ID`, latitude, longitude, date, elevation, fractional day of year, the 22 AOD
wavelengths from 1640 to 340 nm, `AOD_554nm`, `Precipitable_Water(cm)`, `Ozone(Dobson)`,
`Fine_AOD`, `eta`, `Fine_AE`, `Total_AE`). Sites are ordered by `Site_ID`, each site's records
are together and in time order, and `-999.000000` marks missing values. `AOD_554nm` and the four
spectral deconvolution columns are computed with the O'Neill SDA (`tauf_tauc`) at 0.554 µm on
every record with at least four wavelengths, so AERONET's separate SDA product is not needed.

This is the Python successor of the IDL `ForCron_lev20.pro` system (download, change format,
combine). See "Differences from the IDL system" below.

## Requirements
- Linux, Python 3.8+, `numpy`, `pandas` (`pip install -r requirements.txt`)
- Internet access to `aeronet.gsfc.nasa.gov`
- Disk space: about 60 GB for the site archive and 15 GB for the daily files (2000 to 2026)

## Layout (everything under one base directory)
| folder | contents |
|---|---|
| `AERONET_siteid_list/` | `aeronet_site_name_id_current.txt` (`id, name`), dated copies, `archive/`, `site_list_changes.log` |
| `AOD20_site_archive/` | `<Site>.lev20`: all level 2.0 all-points AOD records of one site (AERONET format) |
| `AOD20_updates/<run>/` | one folder per download: the raw downloads, `run.log`, `changes.csv`, `failed.txt` |
| `AOD20_checks/` | archive audit reports |
| `AOD20_timebased_staging/<YYYY>/<Site>.csv` | processed records per site and year |
| `AOD20_timebased/` | **the product** (daily files) |

## First installation
```
python aeronet_update.py --base /data/AERONET \
    --site-list-seed /old/aeronet_site_name_id_current.txt \
    --init-from /data/AERONET_all_sites_all_points_AOD
```
- `--site-list-seed`: your existing site id list. All its ids are kept, so new files and old
  collocation files agree. Without it, AERONET's current site list is numbered from 0.
- `--init-from`: an AERONET all-points level 2.0 AOD snapshot, i.e. files named
  `<start>_<end>_<Site>.lev20` (the AERONET bulk download, "All Sites, All Points, AOD Level
  2.0"). It is copied into the site archive, and only newer data is downloaded. Without it, the
  first run downloads every site's whole record through the web service, which takes many hours.
- The first build makes all daily files from 2000-01-01 (`--start` to change it). On 48 cores it
  takes about 20 minutes for 58 million records.

## Regular update
```
python aeronet_update.py --base /data/AERONET
```
Run it monthly from cron (`examples/cron.example`) or as a SLURM scheduled job
(`examples/chip_slurm/`). It is safe to rerun at any time, and a lock stops two runs from
overlapping. Each run:
1. **Site list.** Appends sites that are new in `aeronet_locations_v3.txt`. Ids never change.
2. **Download.** For each site, asks for data AERONET processed since the site's last update,
   and merges it into the site archive. New records are added; reprocessed records replace the
   old ones.
3. **Site list again.** Appends sites first seen in the downloaded data.
4. **Audit.** Checks that every archive file holds only its own site's rows, with no malformed
   or duplicate rows. Any problem stops the run before the daily files change.
5. **Build.** Rebuilds only the site-years and days changed by downloads that have not been
   built yet.

The exit status is 0 if all is well, 1 if some sites failed to download (they are listed in
`failed.txt` and retried by the next run), and 2 if the run stopped because of an audit
failure or an error.

Other options:
- `--full-rebuild`: rebuild every daily file from the archive.
- `--skip-download`: audit and build only.
- `--sites A B`: only these sites, for testing.
- `--wait`: seconds between site downloads (default 15, as the IDL).
- `--workers`: number of parallel processes.

## Individual tools (`aeronet_tb/`)
Each tool can also be run on its own (`--help` for options):
- `update_site_list.py`: site id list (exact names; `Cart_Site` and `CART_SITE` are different sites)
- `download_aeronet.py`: web service download and merge into the site archive
- `check_archive.py`: archive audit (`--fail-on-problems`, `--fix`)
- `make_timebased.py`: SDA and daily files (full, or `--changes <run>/changes.csv`)
- `sda/`: the O'Neill SDA code (`tauf_tauc4.py`) and its wrapper (`script_tauf_tauc.py`)

## Test
`bash tests/test_small.sh [python]` takes about a minute. It builds a tiny database from
nothing for two sites and June 2025, checks the files, and checks that a second run finds
nothing to do.

## AERONET web service behaviour this code relies on (checked Nov 2026)
- **`ldp` is exclusive.** `ldp_year/month/day=D` returns only records whose
  `Last_Date_Processed` is after D. The download asks for the latest processing date in the
  site's archive minus one day, over the full date range from 1993. AERONET releases and
  re-releases level 2.0 data for old dates (records from 1996 and 2005 were reprocessed in
  Nov 2026).
- **An unknown site name returns every site's data** (the whole database), not an error. This
  happens with retired names such as `CART_SITE`. The download stops at the first row of
  another site and logs the site as skipped.
- **AERONET's site list is incomplete.** `aeronet_locations_v3.txt` omits some sites that have
  data (`Cold_Lake`, `Myanmar`), so the site list is also extended from the archive.
- Records can be withdrawn from level 2.0 or downgraded to level 1.5. A full re-download
  (`--init-from` a new snapshot into a new base directory) is the only way to drop them.

## Differences from the IDL system (`ForCron_lev20.pro`)
| | IDL | this code |
|---|---|---|
| SDA columns | AERONET SDA product at 500 nm, matched record by record | `tauf_tauc` at 554 nm from the AOD record; no SDA download |
| AOD_554nm | `tauf_tauc` on 1020-400 nm | `tauf_tauc` on all AOD wavelengths at their exact values |
| query window | from the date of the site's last record | from 1993, with `ldp` as above |
| reprocessed records | a second line was appended | replace the old record |
| daily files | lines appended into the master files | each day rebuilt whole, written to a temporary file and renamed |
| Site_ID | the line number in the list (which is id-1 for the sites from line 1183 on) | the id column of the list |
| file layout | 35 columns, no header | 35 columns plus a header |
| elevation, jday | 2 decimals; single precision | 6 decimals; full precision |
