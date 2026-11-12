import pandas as pd
import numpy as np
import logging

# Import the main math function from your tauf_tauc4.py file
# (Make sure tauf_tauc4.py is in the same directory)
from tauf_tauc4 import tauf_tauc

MIN_WAVELENGTHS = 4  # O'Neill SDA requires at least 4 wavelengths
REF_WAVLEN = 0.554   # Reference wavelength (500nm = 0.5um)

def get_aod_columns(df):
    """
    Pairs up AOD_XXXnm with Exact_XXXnm.
    """
    aod_exact_pairs = []
    for col in df.columns:
        if col.startswith('AOD_') and col.endswith('nm'):
            suffix = col[4:]             # e.g. "500nm"
            exact_col = f"Exact_{suffix}"   # e.g. "Exact_500nm"
            if exact_col in df.columns:
                aod_exact_pairs.append((col, exact_col))
    return aod_exact_pairs

def run_sda_on_row(row, aod_exact_pairs):
    """
    Extracts AOD and exact wavelengths from a single row, 
    runs the SDA algorithm, and appends the new SDA_ columns.
    """
    # 1. Collect valid AOD + exact wavelength pairs
    wavlens_used = []
    m_taus_used = []

    for aod_col, exact_col in aod_exact_pairs:
        aod = row.get(aod_col, np.nan)
        wav = row.get(exact_col, np.nan)
        
        # Only use if both AOD and Exact Wavelength are valid numbers
        if pd.notna(aod) and pd.notna(wav) and aod > 0:
            wavlens_used.append(wav)
            m_taus_used.append(aod)

    NUMWAV = len(wavlens_used)
    result_dict = row.to_dict()

    # 2. If we don't have enough wavelengths, fill with NaNs and return
    if NUMWAV < MIN_WAVELENGTHS:
        return result_dict  # Or handle as you prefer (e.g., skip row)

    # 3. Call the SDA algorithm from tauf_tauc4.py
    # (Assuming standard inputs: apriori_type, dtau, compute_errors, etc.)
    try:
        # Note: You may need to adjust these parameters to match your exact tauf_tauc definition
        apriori_type = ["stan", "stan"]
        dtau = 0.006
        
        result = tauf_tauc(
            M_TAU=np.array(m_taus_used), 
            WAVLEN=np.array(wavlens_used), 
            NUMWAV=NUMWAV, 
            APRIORI_TYPE=apriori_type, 
            DTAU=dtau, 
            REF_WAVLEN=REF_WAVLEN, 
# COMPUTE_ERRORS, FIT_DEGREE, PHYSICAL_FORCING
            COMPUTE_ERRORS='y', 
            FIT_DEGREE=2, 
            PHYSICAL_FORCING='y'
        )
        
        (tau, alpha, alphap, tau_f, alpha_f, tau_c, alpha_c, eta,
         regression_tau, Dalpha, Dalphap, Dtau_f, Dalpha_f, Dtau_c, Deta) = result

    except Exception as e:
        logging.warning(f"SDA calculation failed for row: {e}")
        return result_dict

    def r4(x):
        """Round to 4 significant figures, return nan if not finite."""
        if not np.isfinite(x): return np.nan
        return float(f"{x:.4g}")

    # 4. Append SDA results with "SDA_" prefix
    sda_fields = {
        'SDA_tau'          : r4(tau),
        'SDA_alpha'        : r4(alpha),
        'SDA_alphap'       : r4(alphap),
        'SDA_tau_f'        : r4(tau_f),
        'SDA_tau_c'        : r4(tau_c),
        'SDA_alpha_f'      : r4(alpha_f),
        'SDA_alpha_c'      : r4(alpha_c),
        'SDA_eta'          : r4(eta),
        'SDA_Dalpha'       : r4(Dalpha),
        'SDA_Dalphap'      : r4(Dalphap),
        'SDA_Dtau_f'       : r4(Dtau_f),
        'SDA_Dalpha_f'     : r4(Dalpha_f),
        'SDA_Dtau_c'       : r4(Dtau_c),
        'SDA_Deta'         : r4(Deta),
        'SDA_N_wav'        : NUMWAV,
        'SDA_wavlens_used' : ','.join([f"{w:.4f}" for w in wavlens_used]),
    }
    result_dict.update(sda_fields)

    return result_dict

def process_aeronet_file(filepath):
    """
    Main function to be called by the Agent.
    Reads the downloaded site file, cleans it, applies SDA, and returns a DataFrame.
    """
    logging.info(f"Loading and processing AOD file: {filepath}")
    
    # 1. Read the cleaned file (our Step 3 cleaner leaves exactly 1 header row)
    try:
        df = pd.read_csv(filepath)
    except Exception as e:
        logging.error(f"Could not read {filepath}: {e}")
        return pd.DataFrame()

    # 2. Strip whitespace from columns
    df.columns = df.columns.str.strip()

    # 3. Drop unwanted columns
    drop_mask = (
        df.columns.str.startswith('Triplet_Variability_') |
        df.columns.str.endswith('_Empty') |
        df.columns.str.contains('AOD_Empty')
    )
    df = df.loc[:, ~drop_mask]

    # 4. Shorten 'Exact_Wavelengths' names
    df.columns = df.columns.str.replace(r'Exact_Wavelengths_of_AOD\(um\)_', 'Exact_', regex=True)
    df.columns = df.columns.str.replace(r'Exact_Wavelengths_of_PW\(um\)_', 'Exact_PW_', regex=True)

    # 5. Parse datetime
    try:
        df['datetime'] = pd.to_datetime(
            df['Date(dd:mm:yyyy)'] + ' ' + df['Time(hh:mm:ss)'],
            format='%d:%m:%Y %H:%M:%S'
        )
    except Exception as e:
        logging.error(f"Date parsing failed for {filepath}: {e}")
        return pd.DataFrame()

    # 6. Find AOD/Exact pairs and filter rows
    aod_exact_pairs = get_aod_columns(df)
    
    aod_cols = [aod_col for aod_col, _ in aod_exact_pairs]
    valid_counts = df[aod_cols].notna().sum(axis=1)
    df = df[valid_counts >= MIN_WAVELENGTHS].copy()
    
    if df.empty:
        logging.warning(f"No rows in {filepath} have >= {MIN_WAVELENGTHS} valid AOD wavelengths.")
        return df

    # 7. Apply the SDA Math to every row
    # (Using apply allows us to process row-by-row efficiently)
    logging.info(f"Applying SDA math to {len(df)} rows...")
    processed_dicts = df.apply(lambda row: run_sda_on_row(row, aod_exact_pairs), axis=1)
    
    # Convert back to DataFrame
    final_df = pd.DataFrame(processed_dicts.tolist())
    
    logging.info(f"Successfully processed {len(final_df)} records.")
    return final_df
