#!/bin/bash
# Monthly update of the AERONET time-based database on a SLURM cluster (example: UMBC chip).
# Edit the four settings below for your site. Rerunning at any time is safe.
#SBATCH --job-name=aeronet_update
#SBATCH --account=pi_zzbatmos
#SBATCH --partition=2021
#SBATCH --qos=medium
#SBATCH --nodes=1
#SBATCH --ntasks=1
#SBATCH --cpus-per-task=16
#SBATCH --mem=64G
#SBATCH --time=20:00:00

AERONET_BASE=/umbc/rs/pi_zzbatmos/common/Data/AERONET               # data root
CODE=/umbc/rs/pi_zzbatmos/users/yshi2/Collocation_C_code/aeronet_timebased
PYTHON=/umbc/rs/zzbatmos/users/yshi2/conda_envs/ame/bin/python3     # needs numpy, pandas
WORKERS=16

# scheduled jobs (scrontab, cron) do not get the user environment: everything is explicit
$PYTHON $CODE/aeronet_update.py --base $AERONET_BASE --workers $WORKERS
