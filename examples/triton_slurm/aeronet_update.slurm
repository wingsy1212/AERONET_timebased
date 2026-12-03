#!/bin/bash
# Monthly update of the AERONET time-based database on triton (SLURM 23.11, partition research,
# no --account / --qos).  scrontab is disabled on triton, so the login-node user crontab submits
# this job (see aeronet_update.cron).  Rerunning at any time is safe (a lock prevents overlaps).
# The download waits --wait seconds between sites (about 8 h for ~1800 sites), so few CPUs are
# needed; the workers are only for the audit and the incremental build.
#SBATCH --job-name=aeronet_update
#SBATCH --partition=research
#SBATCH --nodes=1
#SBATCH --ntasks=1
#SBATCH --cpus-per-task=8
#SBATCH --mem=32G
#SBATCH --time=20:00:00
#SBATCH --output=/mnt/mfs/yshi1/AERONET/logs/%x-%j.out

AERONET_BASE=/mnt/mfs/yshi1/AERONET                                  # data root
CODE=/accounts/yshi1/git/AERONET_timebased
PYTHON=/accounts/yshi1/miniforge3/envs/colloc/bin/python3            # needs numpy, pandas
WORKERS=8

# scheduled jobs (cron) do not get the user environment: everything is explicit
$PYTHON $CODE/aeronet_update.py --base $AERONET_BASE --workers $WORKERS
