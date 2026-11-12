import numpy as np
from numpy.polynomial import polynomial as P_poly

def tauf_tauc(M_TAU, WAVLEN, NUMWAV, APRIORI_TYPE, DTAU, REF_WAVLEN,
               COMPUTE_ERRORS, FIT_DEGREE, PHYSICAL_FORCING):
    """
    Compute the total, fine and coarse mode aerosol optical depth (AOD),
    the total and fine mode Angstrom exponents (alpha), and the total
    spectral derivative of the Angstrom exponent (alpha') at a reference wavelength.

    Parameters
    ----------
    M_TAU            : array-like  - AOD vector at WAVLEN wavelengths (4+ wavelengths)
    WAVLEN           : array-like  - wavelength channel vector (um)
    NUMWAV           : int         - number of wavelength channels
    APRIORI_TYPE     : list/array  - 2-element list, e.g. ['stan', 'stan'] or ['smok', 'dust']
    DTAU             : float       - nominal rms error at the reference wavelength
    REF_WAVLEN       : float       - reference wavelength (um)
    COMPUTE_ERRORS   : str         - 'y' or 'n'
    FIT_DEGREE       : int         - spectral polynomial order (default 2)
    PHYSICAL_FORCING : str         - 'y' or 'n'

    Returns
    -------
    tau          : float - total AOD at ref_wavlen
    alpha        : float - total Angstrom exponent at ref_wavlen
    alphap       : float - Angstrom exponent derivative at ref_wavlen
    tau_f        : float - fine mode AOD at ref_wavlen
    alpha_f      : float - fine mode Angstrom exponent at ref_wavlen
    tau_c        : float - coarse mode AOD at ref_wavlen
    alpha_c      : float - coarse mode Angstrom exponent
    eta          : float - fine mode fraction (tau_f / tau)
    regression_tau : float - placeholder (-999.99)
    Dalpha       : float - rms error in alpha
    Dalphap      : float - rms error in alphap
    Dtau_f       : float - rms error in tau_f
    Dalpha_f     : float - rms error in alpha_f
    Dtau_c       : float - rms error in tau_c
    Deta         : float - rms error in eta
    """

    # ------------------------------------------------------------------ #
    # Default spectral polynomial order (as per ref. 1)
    # ------------------------------------------------------------------ #
    FIT_DEGREE = 2

    # ------------------------------------------------------------------ #
    # Fix coarse mode Angstrom parameters
    # ------------------------------------------------------------------ #
    if APRIORI_TYPE[1] != 'dust':
        # Generic case as per ref. 2
        alpha_c  = -0.15
        alphap_c =  0.0
    else:
        # Standard route – dust-dominated atmosphere (as per ref. 1)
        alpha_c  = -0.07
        alphap_c =  0.25

    # ------------------------------------------------------------------ #
    # Set up fine mode constants for alpha_f estimation
    # a, b_star, c_star correspond to a, b*, c* of reference 2.
    # Numerical constants (-.22, etc.) correspond to a, b, c of that paper.
    # ------------------------------------------------------------------ #
    if APRIORI_TYPE[0] == 'smoke':
        # Version 1.0 simulator path
        a_upper = -0.22
        b_upper =  0.43
        c_upper =  1.65   # generic upper bound

        a_lower = -0.22
        b_lower =  0.43
        c_lower =  1.15   # generic lower bound

        a = (a_lower + a_upper) / 2.0
        b = (b_lower + b_upper) / 2.0
        c = (c_lower + c_upper) / 2.0

    else:
        # Standard route – see visible.xls for source equations
        a_upper =  -0.22
        b_upper =  10**(-0.2388) * REF_WAVLEN**1.0275
        c_upper =  10**0.2633   * REF_WAVLEN**(-0.4683)

        a_lower = -0.3
        b_lower =  0.8
        c_lower =  0.63

        a = (a_lower + a_upper) / 2.0
        b = (b_lower + b_upper) / 2.0
        c = (c_lower + c_upper) / 2.0

    b_star = b + 2.0 * alpha_c * a
    c_star = c - alphap_c + b * alpha_c + a * alpha_c**2

    # ------------------------------------------------------------------ #
    # Compute the spectral polynomial (ln-ln fit)
    # NOTE: numpy.polyfit returns coefficients in DESCENDING order,
    #       i.e. P_np[0]*x^N + ... + P_np[N], which is the REVERSE of
    #       IDL's POLY_FIT / POLY convention (ascending order).
    #       We keep coefficients in IDL/ascending order (P[0] = constant)
    #       so that the alpha / alphap loops below work without change.
    # ------------------------------------------------------------------ #
    ln_wavlen = np.log(np.asarray(WAVLEN, dtype=np.float64))
    ln_tau    = np.log(np.asarray(M_TAU,  dtype=np.float64))

    # numpy.polyfit ascending → use np.polyfit then flip
    P_np = np.polyfit(ln_wavlen, ln_tau, FIT_DEGREE)   # descending order
    P    = P_np[::-1]                                   # ascending order (IDL convention)

    # Evaluate polynomial at REF_WAVLEN
    ln_ref = np.log(REF_WAVLEN)
    lntau_poly = np.polyval(P_np, ln_ref)   # equivalent to POLY(ln_ref, P) in IDL
    tau = np.exp(lntau_poly)
    regression_tau = -999.99

    # ------------------------------------------------------------------ #
    # Compute alpha at REF_WAVLEN
    # IDL loop: alpha = -sum_{i_degree=1}^{fit_degree} (expon+1)*P[expon+1]*ln(ref)^expon
    # where expon = fit_degree - i_degree  →  expon goes from fit_degree-1 down to 0
    # ------------------------------------------------------------------ #
    alpha = 0.0
    for i_degree in range(1, FIT_DEGREE + 1):
        expon  = FIT_DEGREE - i_degree
        alpha -= (expon + 1) * P[expon + 1] * ln_ref**expon

    # ------------------------------------------------------------------ #
    # Compute alphap (alpha') at REF_WAVLEN
    # ------------------------------------------------------------------ #
    alphap = 0.0
    for i_degree in range(2, FIT_DEGREE + 1):          # not executed if FIT_DEGREE < 2
        expon   = FIT_DEGREE - i_degree
        alphap -= (expon + 2) * (expon + 1) * P[expon + 2] * ln_ref**expon

    # ------------------------------------------------------------------ #
    # Compute derived fine and coarse mode parameters
    # ------------------------------------------------------------------ #
    alpha_offset  = alpha  - alpha_c
    alphap_offset = alphap - alphap_c
    t = alpha_offset - alphap_offset / alpha_offset

    alpha_f = (
        (t + b_star) + np.sqrt((t + b_star)**2 + 4.0 * (1.0 - a) * c_star)
    ) / (2.0 * (1.0 - a)) + alpha_c

    alpha_f_offset = alpha_f - alpha_c
    eta   = alpha_offset / alpha_f_offset
    tau_f = eta * tau
    tau_c = tau - tau_f

    # ------------------------------------------------------------------ #
    # Correct the alpha' bias and propagate through all derived parameters
    # (Appendix of reference 1)
    # ------------------------------------------------------------------ #
    alphap_bias_correction = 0.65 * np.exp(-(eta - 0.78)**2 / (2 * 0.18**2))
    if FIT_DEGREE != 2:
        # Bias correction only valid for default 2nd-order fit
        alphap_bias_correction = 0.0

    alphap_bias_corrected = alphap + alphap_bias_correction

    t_bias_corrected = alpha_offset - (alphap_bias_corrected - alphap_c) / alpha_offset

    alpha_f_bias_corrected = (
        (t_bias_corrected + b_star)
        + np.sqrt((t_bias_corrected + b_star)**2 + 4.0 * (1.0 - a) * c_star)
    ) / (2.0 * (1.0 - a)) + alpha_c

    eta_bias_corrected   = alpha_offset / (alpha_f_bias_corrected - alpha_c)
    tau_f_bias_corrected = eta_bias_corrected * tau
    tau_c_bias_corrected = tau - tau_f_bias_corrected

    # Overwrite with bias-corrected values
    t             = t_bias_corrected
    alphap        = alphap_bias_corrected
    alphap_offset = alphap - alphap_c      # updated offset used in error section
    eta           = eta_bias_corrected
    alpha_f       = alpha_f_bias_corrected
    alphap_f      = a * alpha_f**2 + b * alpha_f + c   # quadratic relation of ref. 2
    tau_f         = tau_f_bias_corrected
    tau_c         = tau_c_bias_corrected
    alpha_f_offset = alpha_f - alpha_c

    # ================================================================== #
    #                       ERROR COMPUTATIONS                           #
    # ================================================================== #
    if PHYSICAL_FORCING == 'y':
        COMPUTE_ERRORS = 'y'

    if COMPUTE_ERRORS == 'y':
        # k1, k2 as per simulate_CIMEL_errors.xls
        k2 = -2.5
        k1 = 10.0

        # rms errors over an ensemble of measurements (see ref. 1)
        Dalpha_c  = 0.15
        Dalphap_c = Dalpha_c

        # Error in alphap_f due to fine-mode model uncertainty (see visible.xls)
        Dalphap_f = (
            (a_upper - a_lower) / 2.0 * alpha_f**2
            + (b_upper - b_lower) / 2.0 * alpha_f
            + (c_upper - c_lower) / 2.0
        )

        # ---- Partial derivatives ----
        D            = np.sqrt((t + b_star)**2 + 4.0 * (1.0 - a) * c_star)
        alphap_f_est = a * alpha_f**2 + b * alpha_f + c
        temp1        = alphap_offset / alpha_offset**2 + 2.0 * a
        temp2        = 2.0 * (1.0 - a)

        dD_dalpha_c = (
            (t + b_star) * temp1 + 4.0 * a * alpha_c * (1.0 - a)
        ) / D

        # alpha_f relations
        dalpha_f_dalpha_c  = 1.0 + (temp1 + dD_dalpha_c) / temp2
        dalpha_f_dalphap_c = (
            1.0 + (t + b_star - temp2 * alpha_offset) / D
        ) / (temp2 * alpha_offset)
        dalpha_f_dalphap_f = 1.0 / np.sqrt(t**2 + 4.0 * (alphap_f_est - alphap_c))
        dalpha_f_dalphap   = -alpha_f_offset / alpha_offset / D
        dalpha_f_dalpha    =  alpha_f_offset * (1.0 + alphap_offset / alpha_offset**2) / D

        # eta relations
        deta_dalpha_c  = -1.0 / alpha_f_offset * (eta * dalpha_f_dalpha_c  + (1.0 - eta))
        deta_dalphap_c = -1.0 / alpha_f_offset * (eta * dalpha_f_dalphap_c)
        deta_dalphap_f = -1.0 / alpha_f_offset * (eta * dalpha_f_dalphap_f)
        deta_dalphap   = -1.0 / alpha_f_offset * (eta * dalpha_f_dalphap)
        deta_dalpha    =  1.0 / alpha_f_offset * (1.0 - eta * dalpha_f_dalpha)

        Dtau_rel = DTAU / tau
        Dalphap  = k1 * Dtau_rel
        Dalpha   = k2 * Dtau_rel

        # ---- Individual contributions to total rms errors ----
        # alpha_f contributions
        Dalpha_f_alphap   = dalpha_f_dalphap   * Dalphap
        Dalpha_f_alpha    = dalpha_f_dalpha    * Dalpha
        Dalpha_f_alphap_f = dalpha_f_dalphap_f * Dalphap_f
        Dalpha_f_alphap_c = dalpha_f_dalphap_c * Dalphap_c
        Dalpha_f_alpha_c  = dalpha_f_dalpha_c  * Dalpha_c

        # eta contributions
        Deta_alphap       = deta_dalphap   * Dalphap
        Deta_alpha        = deta_dalpha    * Dalpha
        Deta_alpha_alphap = Deta_alphap + Deta_alpha
        Deta_alphap_f     = deta_dalphap_f * Dalphap_f
        Deta_alphap_c     = deta_dalphap_c * Dalphap_c
        Deta_alpha_c      = deta_dalpha_c  * Dalpha_c

        # tau_f contributions
        Dtau_f_alphap       = Deta_alphap       * tau
        Dtau_f_alpha        = Deta_alpha        * tau
        Dtau_f_alpha_alphap = Dtau_f_alphap + Dtau_f_alpha
        Dtau_f_tau          = eta * DTAU
        Dtau_f_alphap_f     = Deta_alphap_f     * tau
        Dtau_f_alphap_c     = Deta_alphap_c     * tau
        Dtau_f_alpha_c      = Deta_alpha_c      * tau

        # tau_c contributions
        Dtau_c_alphap       = -Dtau_f_alphap
        Dtau_c_alpha        = -Dtau_f_alpha
        Dtau_c_alpha_alphap = -Dtau_f_alpha_alphap
        Dtau_c_tau          =  DTAU - Dtau_f_tau
        Dtau_c_alphap_f     = -Dtau_f_alphap_f
        Dtau_c_alphap_c     = -Dtau_f_alphap_c
        Dtau_c_alpha_c      = -Dtau_f_alpha_c

        # ---- Total rms stochastic errors ----
        Deta     = np.sqrt(Deta_alpha_alphap**2 + Deta_alphap_f**2
                           + Deta_alphap_c**2   + Deta_alpha_c**2)
        Dalpha_f = np.sqrt((Dalpha_f_alphap + Dalpha_f_alpha)**2
                           + Dalpha_f_alphap_f**2
                           + Dalpha_f_alphap_c**2
                           + Dalpha_f_alpha_c**2)
        Dtau_f   = np.sqrt((Dtau_f_alpha_alphap + Dtau_f_tau)**2
                           + Dtau_f_alphap_f**2
                           + Dtau_f_alphap_c**2
                           + Dtau_f_alpha_c**2)
        Dtau_c   = np.sqrt((Dtau_c_alpha_alphap + Dtau_c_tau)**2
                           + Dtau_c_alphap_f**2
                           + Dtau_c_alphap_c**2
                           + Dtau_c_alpha_c**2)

    else:
        # No error computation requested
        Dalpha   = 0.0
        Dalphap  = 0.0
        Dtau_f   = 0.0
        Dalpha_f = 0.0
        Dtau_c   = 0.0
        Deta     = 0.0

    # ================================================================== #
    #   QUADRATIC WEIGHTING near eta = 1 and eta = 0  (ref. 3)          #
    # ================================================================== #
    if PHYSICAL_FORCING == 'y':

        alpha_f_1 = alpha_f
        alpha_c_1 = alpha_c   # store initial (unforced) value

        alpha_f_max = alpha_f_1 + Dalpha_f
        alpha_f_min = alpha_f_1 - Dalpha_f
        alpha_c_max = alpha_c + Dalpha_c
        alpha_c_min = alpha_c - Dalpha_c

        # Theoretical maximum of alpha_f (from visible.xls combined with Rayleigh limit)
        alpha_f_max_test = np.array([
            4.0,
            10.0**( 0.18 * np.log10(REF_WAVLEN) + 0.57 )
        ])
        alpha_f_max_theoretical = np.min(alpha_f_max_test)

        m = 8   # weighting factor

        # ---- Near eta = 1 and eta = 0 ----
        if alpha_f_min < alpha or alpha_c_max > alpha:

            # Near eta = 1: modify alpha_f when its lower error bar fouls alpha
            if alpha_f_min < alpha and alpha_f_max > alpha:
                # alpha lies between alpha_f_min and alpha_f_max
                b2 = (0.5 - 2.0 / float(m)) / (2.0 * Dalpha_f**2)
                b1 = 1.0 / (m * Dalpha_f) - (2.0 * alpha - Dalpha_f) * b2
                b0 = -(alpha - Dalpha_f) * b1 - (alpha - Dalpha_f)**2 * b2
                omega   = b0 + b1 * alpha_f_1 + b2 * alpha_f_1**2
                alpha_f = omega * alpha_f_max + (1.0 - omega) * alpha
                alpha_f_min = alpha
            else:
                if alpha_f_max <= alpha:
                    # alpha is above alpha_f_max
                    alpha_f     = alpha
                    alpha_f_max = alpha

            # Near eta = 0
            if alpha > (alpha_c_1 - abs(Dalpha)) and alpha < (alpha_c_1 + abs(Dalpha)):
                # alpha lies between alpha_c_min and alpha_c_max
                c2 = (0.5 - 2.0 / m) / (2.0 * Dalpha**2)
                c1 = -1.0 / (m * abs(Dalpha)) - (2.0 * alpha_c_1 + abs(Dalpha)) * c2
                c0 = -(alpha_c_1 + abs(Dalpha)) * c1 - (alpha_c_1 + abs(Dalpha))**2 * c2
                omega   = c0 + c1 * alpha + c2 * alpha**2
                alpha_c = omega * (alpha - abs(Dalpha)) + (1.0 - omega) * alpha_c_1
            else:
                if alpha <= (alpha_c_1 - abs(Dalpha)):
                    # alpha is below alpha_c_min
                    alpha_c = alpha

        # ---- Upper limit: alpha_f beyond theoretical maximum ----
        if alpha_f_max > alpha_f_max_theoretical:
            if alpha_f_min < alpha_f_max_theoretical:
                # error bar straddles theoretical max
                alpha_f     = (alpha_f_max_theoretical + alpha_f_min) / 2.0
                alpha_f_max = alpha_f_max_theoretical
            elif alpha_f_min >= alpha_f_max_theoretical:
                # entire error bar above theoretical max
                alpha_f     = alpha_f_max_theoretical
                alpha_f_min = alpha_f_max_theoretical

        # ---- Recompute derived quantities with forced alpha_f / alpha_c ----
        alpha_f_offset = alpha_f - alpha_c
        alpha_offset   = alpha  - alpha_c
        # alpha_f_offset could be zero in the very unlikely event alpha_f < alpha < alpha_c
        eta   = alpha_offset / alpha_f_offset
        tau_f = eta * tau
        tau_c = tau - tau_f
        # Keep alphap_f coherent with the updated alpha_f
        alphap_f = a * alpha_f**2 + b * alpha_f + c   # quadratic relation of ref. 2

    # ================================================================== #
    #                          RETURN VALUES                             #
    # ================================================================== #
    return (tau, alpha, alphap, tau_f, alpha_f, tau_c, alpha_c, eta,
            regression_tau,
            Dalpha, Dalphap, Dtau_f, Dalpha_f, Dtau_c, Deta)
