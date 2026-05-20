from scipy import stats
import pandas as pd

# analytics.py

import math
from scipy import stats

def calculate_ab_results(count_a, clicks_a, count_b, clicks_b):
    if count_a < 5 or count_b < 5:
        return {"error": "Insufficient data"}

    cr_a = clicks_a / count_a
    cr_b = clicks_b / count_b
    
    # Стандартная ошибка (Standard Error)
    se_a = math.sqrt(cr_a * (1 - cr_a) / count_a)
    se_b = math.sqrt(cr_b * (1 - cr_b) / count_b)
    
    # Доверительный интервал 95% (Z=1.96)
    ci_a = [max(0, cr_a - 1.96 * se_a), min(1, cr_a + 1.96 * se_a)]
    ci_b = [max(0, cr_b - 1.96 * se_b), min(1, cr_b + 1.96 * se_b)]

    # Z-test и p-value
    combined_se = math.sqrt(se_a**2 + se_b**2)
    z_score = (cr_b - cr_a) / combined_se if combined_se > 0 else 0
    p_value = stats.norm.sf(abs(z_score)) * 2

    return {
        "cr_a": round(cr_a * 100, 2),
        "cr_b": round(cr_b * 100, 2),
        "ci_a": [round(x * 100, 2) for x in ci_a],
        "ci_b": [round(x * 100, 2) for x in ci_b],
        "p_value": round(p_value, 4),
        "is_significant": p_value < 0.05,
        "lift": round(((cr_b - cr_a) / cr_a * 100), 2) if cr_a > 0 else 0
    }