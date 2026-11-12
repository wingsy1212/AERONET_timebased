#!/bin/bash
# Full rebuild of the daily files from the site archive (no download), e.g. after a code change.
#SBATCH --job-name=aeronet_rebuild
#SBATCH --account=pi_zzbatmos
#SBATCH --partition=2021
#SBATCH --qos=normal
#SBATCH --nodes=1
#SBATCH --ntasks=1
#SBATCH --cpus-per-task=48
#SBATCH --mem=160G
#SBATCH --time=04:00:00

AERONET_BASE=/umbc/rs/pi_zzbatmos/common/Data/AERONET
CODE=/umbc/rs/pi_zzbatmos/users/yshi2/Collocation_C_code/aeronet_timebased
PYTHON=/umbc/rs/zzbatmos/users/yshi2/conda_envs/ame/bin/python3

$PYTHON $CODE/aeronet_update.py --base $AERONET_BASE --skip-download --full-rebuild --workers 48
