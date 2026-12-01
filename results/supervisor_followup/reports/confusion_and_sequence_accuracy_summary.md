# Confusion Matrix & Accuracy Across Sequence Task Report

Multi-seed evaluation across FUNSD and CORD covering token-level accuracy, entity-only token accuracy, macro document sequence accuracy, strict document/entity exact-sequence match, positional sequence-quartile accuracy (`Q1`–`Q4`), and top confusion pairs.

## FUNSD — Sequence Task Accuracy Breakdown

| Variant & Mode | Seeds | Token Acc (%) | Entity Token Acc (%) | Doc Token Acc (%) | Doc Exact Match (%) | Entity Exact Match (%) | Q1 (0-25%) | Q2 (25-50%) | Q3 (50-75%) | Q4 (75-100%) |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `base_baseline` | 3 | 83.88 ± 2.16 | 85.99 ± 1.77 | 83.96 ± 1.98 | 14.20 ± 2.14 | 91.38 ± 0.15 | 85.94 | 81.30 | 82.20 | 86.10 |
| `base_contrastive_v2_best` | 3 | 83.77 ± 0.65 | 86.87 ± 2.66 | 82.93 ± 1.31 | 9.26 ± 1.85 | 91.68 ± 0.53 | 84.93 | 81.46 | 82.93 | 85.76 |
| `base_full` | 3 | 83.94 ± 1.97 | 83.69 ± 0.90 | 83.61 ± 1.97 | 14.20 ± 1.07 | 91.45 ± 0.26 | 85.26 | 81.80 | 82.20 | 86.50 |
| `base_sens_bound_002` | 3 | 82.94 ± 0.62 | 85.51 ± 1.73 | 82.48 ± 0.37 | 9.26 ± 0.00 | 91.67 ± 0.28 | 84.11 | 80.54 | 82.21 | 84.89 |
| `base_sens_bound_005` | 3 | 83.07 ± 0.76 | 85.62 ± 0.92 | 82.08 ± 1.24 | 8.64 ± 2.14 | 91.88 ± 0.20 | 85.00 | 80.59 | 82.21 | 84.45 |
| `base_sens_bound_010` | 3 | 84.48 ± 1.15 | 86.31 ± 0.85 | 83.61 ± 1.31 | 8.64 ± 2.14 | 92.05 ± 0.44 | 84.74 | 80.54 | 85.73 | 86.90 |
| `base_sens_bound_015` | 3 | 83.07 ± 1.26 | 86.35 ± 1.32 | 82.63 ± 1.79 | 9.88 ± 2.14 | 91.77 ± 0.79 | 85.02 | 80.59 | 81.57 | 85.10 |
| `base_sens_bound_020` | 3 | 83.21 ± 1.61 | 87.08 ± 0.09 | 82.51 ± 1.96 | 10.49 ± 1.07 | 92.12 ± 0.44 | 85.49 | 81.77 | 81.00 | 84.59 |
| `base_sens_bound_030` | 3 | 84.13 ± 2.08 | 85.57 ± 1.20 | 83.52 ± 1.79 | 8.02 ± 1.07 | 91.60 ± 0.58 | 85.17 | 80.86 | 83.89 | 86.60 |
| `base_sens_cont_0002` | 3 | 83.62 ± 0.25 | 84.58 ± 0.69 | 82.46 ± 0.50 | 8.64 ± 2.83 | 91.77 ± 0.62 | 85.75 | 81.46 | 82.29 | 84.99 |
| `base_sens_cont_0005` | 3 | 82.84 ± 1.36 | 85.04 ± 1.03 | 81.93 ± 0.30 | 9.26 ± 1.85 | 91.85 ± 0.41 | 84.70 | 79.66 | 81.83 | 85.17 |
| `base_sens_cont_001` | 3 | 83.13 ± 0.02 | 85.12 ± 0.91 | 82.45 ± 0.72 | 8.64 ± 1.07 | 91.67 ± 0.38 | 84.64 | 80.33 | 81.65 | 85.93 |
| `base_sens_cont_002` | 3 | 82.86 ± 1.26 | 85.52 ± 1.23 | 82.23 ± 1.92 | 8.02 ± 1.07 | 91.78 ± 0.35 | 85.11 | 80.90 | 81.77 | 83.66 |
| `base_sens_cont_003` | 3 | 84.39 ± 0.72 | 86.32 ± 1.34 | 83.44 ± 0.43 | 8.64 ± 1.07 | 91.77 ± 0.70 | 85.15 | 81.03 | 84.32 | 87.06 |
| `base_sens_cont_005` | 3 | 84.11 ± 0.53 | 85.41 ± 1.31 | 83.28 ± 0.93 | 9.88 ± 1.07 | 91.70 ± 0.18 | 85.46 | 80.59 | 84.45 | 85.93 |
| `base_sens_cont_010` | 3 | 84.06 ± 0.95 | 84.85 ± 0.30 | 83.11 ± 1.84 | 9.88 ± 1.07 | 91.93 ± 0.43 | 85.03 | 80.48 | 84.59 | 86.13 |
| `base_sens_tau_005` | 3 | 83.24 ± 0.75 | 84.83 ± 0.79 | 82.26 ± 0.49 | 8.64 ± 1.07 | 91.75 ± 0.53 | 85.19 | 80.25 | 82.34 | 85.19 |
| `base_sens_tau_007` | 3 | 84.50 ± 0.61 | 86.53 ± 0.21 | 84.12 ± 1.55 | 11.11 ± 1.85 | 91.80 ± 0.57 | 84.70 | 81.99 | 85.15 | 86.16 |
| `base_sens_tau_010` | 3 | 83.25 ± 1.32 | 84.59 ± 0.82 | 82.44 ± 1.88 | 9.88 ± 2.14 | 91.55 ± 0.43 | 85.22 | 80.37 | 82.08 | 85.34 |
| `base_sens_tau_015` | 3 | 84.29 ± 0.64 | 86.02 ± 0.08 | 83.59 ± 0.31 | 9.26 ± 0.00 | 91.78 ± 0.57 | 84.96 | 81.79 | 84.44 | 85.99 |
| `base_sens_tau_020` | 3 | 82.95 ± 0.24 | 86.31 ± 1.83 | 82.47 ± 0.74 | 10.49 ± 1.07 | 91.97 ± 0.15 | 85.05 | 81.16 | 81.71 | 83.87 |
| `base_sens_tau_030` | 3 | 82.96 ± 1.09 | 85.15 ± 0.93 | 81.80 ± 1.59 | 6.79 ± 1.07 | 91.70 ± 0.69 | 85.05 | 80.10 | 81.85 | 84.83 |
| `large_baseline` | 3 | 85.42 ± 0.29 | 86.94 ± 0.57 | 85.90 ± 0.64 | 12.96 ± 1.85 | 92.28 ± 0.53 | 87.48 | 83.54 | 83.14 | 87.52 |
| `large_contrastive_v2_best` | 3 | 84.63 ± 0.73 | 87.04 ± 1.23 | 84.11 ± 1.31 | 12.35 ± 2.14 | 93.67 ± 0.68 | 87.77 | 83.13 | 82.23 | 85.41 |
| `large_full` | 3 | 84.77 ± 0.22 | 86.78 ± 0.21 | 84.37 ± 0.35 | 10.49 ± 4.28 | 92.80 ± 0.39 | 86.99 | 82.73 | 81.73 | 87.63 |

### FUNSD — Top Confusion Pairs (`entity_type`)

**`base_baseline`** (Matrix Accuracy: `83.94%`)

| Gold Class | Predicted Class | Mean Errors/Seed | % of Gold Class |
|---|---|---:|---:|
| `ANSWER` | `O` | 293.3 | 8.91% |
| `O` | `ANSWER` | 280.0 | 11.74% |
| `QUESTION` | `O` | 226.7 | 8.54% |
| `O` | `QUESTION` | 144.0 | 6.04% |
| `QUESTION` | `ANSWER` | 121.7 | 4.58% |
| `O` | `HEADER` | 93.7 | 3.93% |
| `ANSWER` | `QUESTION` | 88.0 | 2.67% |
| `HEADER` | `QUESTION` | 62.7 | 16.76% |

**`base_contrastive_v2_best`** (Matrix Accuracy: `83.77%`)

| Gold Class | Predicted Class | Mean Errors/Seed | % of Gold Class |
|---|---|---:|---:|
| `O` | `ANSWER` | 376.7 | 15.79% |
| `QUESTION` | `O` | 259.3 | 9.77% |
| `ANSWER` | `O` | 245.7 | 7.46% |
| `O` | `QUESTION` | 105.3 | 4.42% |
| `QUESTION` | `ANSWER` | 103.3 | 3.89% |
| `O` | `HEADER` | 101.0 | 4.23% |
| `HEADER` | `QUESTION` | 76.0 | 20.32% |
| `ANSWER` | `QUESTION` | 73.3 | 2.23% |

**`base_full`** (Matrix Accuracy: `83.94%`)

| Gold Class | Predicted Class | Mean Errors/Seed | % of Gold Class |
|---|---|---:|---:|
| `ANSWER` | `O` | 372.0 | 11.29% |
| `QUESTION` | `O` | 324.0 | 12.20% |
| `O` | `ANSWER` | 207.0 | 8.68% |
| `O` | `QUESTION` | 98.0 | 4.11% |
| `QUESTION` | `ANSWER` | 97.7 | 3.68% |
| `ANSWER` | `QUESTION` | 88.7 | 2.69% |
| `HEADER` | `QUESTION` | 69.0 | 18.45% |
| `O` | `HEADER` | 62.3 | 2.61% |

**`large_baseline`** (Matrix Accuracy: `85.52%`)

| Gold Class | Predicted Class | Mean Errors/Seed | % of Gold Class |
|---|---|---:|---:|
| `QUESTION` | `O` | 288.3 | 10.86% |
| `ANSWER` | `O` | 257.7 | 7.82% |
| `O` | `ANSWER` | 256.7 | 10.76% |
| `O` | `HEADER` | 96.0 | 4.03% |
| `O` | `QUESTION` | 91.0 | 3.82% |
| `QUESTION` | `ANSWER` | 85.7 | 3.23% |
| `HEADER` | `QUESTION` | 56.3 | 15.06% |
| `QUESTION` | `HEADER` | 49.0 | 1.85% |

**`large_contrastive_v2_best`** (Matrix Accuracy: `84.63%`)

| Gold Class | Predicted Class | Mean Errors/Seed | % of Gold Class |
|---|---|---:|---:|
| `ANSWER` | `O` | 290.0 | 8.80% |
| `O` | `ANSWER` | 260.0 | 10.90% |
| `QUESTION` | `O` | 236.0 | 8.89% |
| `O` | `HEADER` | 147.3 | 6.18% |
| `O` | `QUESTION` | 111.0 | 4.65% |
| `QUESTION` | `ANSWER` | 88.0 | 3.31% |
| `ANSWER` | `QUESTION` | 61.7 | 1.87% |
| `QUESTION` | `HEADER` | 50.7 | 1.91% |

**`large_full`** (Matrix Accuracy: `84.76%`)

| Gold Class | Predicted Class | Mean Errors/Seed | % of Gold Class |
|---|---|---:|---:|
| `O` | `ANSWER` | 257.7 | 10.80% |
| `ANSWER` | `O` | 244.0 | 7.41% |
| `QUESTION` | `O` | 214.7 | 8.09% |
| `QUESTION` | `ANSWER` | 148.0 | 5.57% |
| `O` | `HEADER` | 134.7 | 5.65% |
| `O` | `QUESTION` | 98.3 | 4.12% |
| `ANSWER` | `QUESTION` | 84.7 | 2.57% |
| `HEADER` | `QUESTION` | 59.7 | 15.95% |

## CORD — Sequence Task Accuracy Breakdown

| Variant & Mode | Seeds | Token Acc (%) | Entity Token Acc (%) | Doc Token Acc (%) | Doc Exact Match (%) | Entity Exact Match (%) | Q1 (0-25%) | Q2 (25-50%) | Q3 (50-75%) | Q4 (75-100%) |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `base_baseline` | 3 | 96.75 ± 0.19 | 96.75 ± 0.19 | 97.10 ± 0.14 | 79.33 ± 2.08 | 96.64 ± 0.13 | 97.16 | 96.03 | 97.67 | 96.02 |
| `base_contrastive_v2_best` | 3 | 97.40 ± 0.22 | 97.40 ± 0.22 | 97.57 ± 0.27 | 82.00 ± 1.00 | 97.12 ± 0.23 | 98.39 | 96.26 | 98.62 | 96.14 |
| `base_contrastive_v2_ent_sup05` | 3 | 97.18 ± 0.15 | 97.18 ± 0.15 | 97.50 ± 0.14 | 80.67 ± 0.58 | 97.02 ± 0.20 | 98.23 | 95.45 | 98.56 | 96.32 |
| `base_contrastive_v2_ioa` | 3 | 96.87 ± 0.30 | 96.87 ± 0.30 | 97.11 ± 0.23 | 78.67 ± 3.06 | 96.69 ± 0.12 | 98.18 | 94.53 | 98.45 | 96.14 |
| `base_contrastive_v2_sup03` | 3 | 97.35 ± 0.25 | 97.35 ± 0.25 | 97.57 ± 0.16 | 82.00 ± 0.00 | 97.10 ± 0.15 | 98.29 | 96.03 | 98.78 | 96.14 |
| `base_contrastive_v2_sup05` | 3 | 97.23 ± 0.22 | 97.23 ± 0.22 | 97.43 ± 0.16 | 80.67 ± 1.15 | 96.89 ± 0.19 | 98.34 | 95.85 | 98.39 | 96.14 |
| `base_contrastive_v2_sup10` | 3 | 97.40 ± 0.22 | 97.40 ± 0.22 | 97.57 ± 0.27 | 82.00 ± 1.00 | 97.12 ± 0.23 | 98.39 | 96.26 | 98.62 | 96.14 |
| `base_full` | 3 | 97.13 ± 0.36 | 97.13 ± 0.36 | 97.43 ± 0.13 | 79.67 ± 1.15 | 97.10 ± 0.00 | 97.59 | 96.09 | 98.17 | 96.56 |
| `base_sens_bound_002` | 3 | 97.06 ± 0.38 | 97.06 ± 0.38 | 97.36 ± 0.29 | 80.67 ± 0.58 | 96.97 ± 0.38 | 98.12 | 95.45 | 98.28 | 96.20 |
| `base_sens_bound_005` | 3 | 96.96 ± 0.26 | 96.96 ± 0.26 | 97.12 ± 0.32 | 79.67 ± 2.08 | 96.77 ± 0.39 | 98.12 | 95.34 | 98.28 | 95.90 |
| `base_sens_bound_010` | 3 | 96.92 ± 0.26 | 96.92 ± 0.26 | 97.27 ± 0.15 | 79.33 ± 1.15 | 96.79 ± 0.20 | 98.02 | 94.93 | 98.50 | 96.02 |
| `base_sens_bound_020` | 3 | 97.21 ± 0.11 | 97.21 ± 0.11 | 97.40 ± 0.23 | 80.67 ± 1.15 | 96.94 ± 0.08 | 98.39 | 95.45 | 98.56 | 96.26 |
| `base_sens_bound_030` | 3 | 96.96 ± 0.38 | 96.96 ± 0.38 | 97.33 ± 0.26 | 80.33 ± 1.15 | 96.84 ± 0.23 | 97.86 | 96.14 | 98.06 | 95.60 |
| `base_sens_cont_0002` | 3 | 97.30 ± 0.23 | 97.30 ± 0.23 | 97.66 ± 0.13 | 80.67 ± 0.58 | 97.07 ± 0.04 | 98.39 | 95.85 | 98.62 | 96.14 |
| `base_sens_cont_0005` | 3 | 97.35 ± 0.17 | 97.35 ± 0.17 | 97.54 ± 0.23 | 82.00 ± 0.00 | 97.10 ± 0.00 | 98.18 | 96.32 | 98.45 | 96.32 |
| `base_sens_cont_001` | 3 | 97.40 ± 0.28 | 97.40 ± 0.28 | 97.60 ± 0.34 | 81.00 ± 2.65 | 97.05 ± 0.31 | 98.34 | 96.03 | 98.62 | 96.44 |
| `base_sens_cont_002` | 3 | 96.69 ± 0.78 | 96.69 ± 0.78 | 97.22 ± 0.30 | 81.00 ± 1.00 | 96.66 ± 0.43 | 97.64 | 94.99 | 98.01 | 95.96 |
| `base_sens_cont_003` | 3 | 97.14 ± 0.34 | 97.14 ± 0.34 | 97.33 ± 0.35 | 79.33 ± 2.52 | 96.84 ± 0.29 | 98.23 | 95.62 | 98.56 | 95.96 |
| `base_sens_cont_005` | 3 | 97.28 ± 0.26 | 97.28 ± 0.26 | 97.36 ± 0.41 | 79.33 ± 2.52 | 96.97 ± 0.22 | 98.45 | 95.80 | 98.39 | 96.32 |
| `base_sens_tau_005` | 3 | 97.20 ± 0.22 | 97.20 ± 0.22 | 97.32 ± 0.28 | 80.00 ± 2.00 | 96.97 ± 0.12 | 98.23 | 95.45 | 98.34 | 96.62 |
| `base_sens_tau_007` | 3 | 97.33 ± 0.18 | 97.33 ± 0.18 | 97.53 ± 0.12 | 80.00 ± 1.00 | 97.05 ± 0.16 | 98.18 | 95.97 | 98.78 | 96.20 |
| `base_sens_tau_010` | 3 | 97.21 ± 0.17 | 97.21 ± 0.17 | 97.39 ± 0.35 | 80.00 ± 2.65 | 97.00 ± 0.16 | 98.50 | 95.74 | 98.45 | 95.96 |
| `base_sens_tau_015` | 3 | 97.11 ± 0.19 | 97.11 ± 0.19 | 97.35 ± 0.28 | 78.67 ± 1.15 | 96.84 ± 0.18 | 98.39 | 95.62 | 98.51 | 95.72 |
| `base_sens_tau_020` | 3 | 97.04 ± 0.22 | 97.04 ± 0.22 | 97.38 ± 0.07 | 81.67 ± 0.58 | 96.97 ± 0.12 | 98.02 | 95.11 | 98.78 | 96.08 |
| `large_baseline` | 3 | 97.61 ± 0.11 | 97.61 ± 0.11 | 97.87 ± 0.10 | 81.67 ± 2.31 | 97.17 ± 0.26 | 98.50 | 96.66 | 98.73 | 96.38 |
| `large_contrastive_v2_best` | 3 | 97.61 ± 0.13 | 97.61 ± 0.13 | 97.98 ± 0.29 | 82.00 ± 1.00 | 97.38 ± 0.09 | 98.50 | 97.06 | 99.06 | 95.60 |
| `large_full` | 3 | 97.89 ± 0.20 | 97.89 ± 0.20 | 98.10 ± 0.17 | 84.00 ± 1.73 | 97.58 ± 0.23 | 98.66 | 97.18 | 99.00 | 96.56 |

### CORD — Top Confusion Pairs (`super_category`)

**`base_baseline`** (Matrix Accuracy: `98.73%`)

| Gold Class | Predicted Class | Mean Errors/Seed | % of Gold Class |
|---|---|---:|---:|
| `MENU_SUB` | `MENU_MAIN` | 15.3 | 12.99% |
| `SUB_TOTAL` | `TOTAL` | 5.0 | 1.39% |
| `MENU_MAIN` | `MENU_SUB` | 4.7 | 0.37% |
| `TOTAL` | `SUB_TOTAL` | 3.7 | 0.59% |
| `SUB_TOTAL` | `MENU_MAIN` | 1.0 | 0.28% |
| `TOTAL` | `MENU_MAIN` | 0.3 | 0.05% |

**`base_contrastive_v2_best`** (Matrix Accuracy: `98.83%`)

| Gold Class | Predicted Class | Mean Errors/Seed | % of Gold Class |
|---|---|---:|---:|
| `MENU_SUB` | `MENU_MAIN` | 10.3 | 8.76% |
| `SUB_TOTAL` | `TOTAL` | 7.3 | 2.04% |
| `MENU_MAIN` | `MENU_SUB` | 6.7 | 0.53% |
| `TOTAL` | `SUB_TOTAL` | 3.3 | 0.54% |

**`base_contrastive_v2_ent_sup05`** (Matrix Accuracy: `98.37%`)

| Gold Class | Predicted Class | Mean Errors/Seed | % of Gold Class |
|---|---|---:|---:|
| `MENU_SUB` | `MENU_MAIN` | 16.3 | 13.84% |
| `MENU_MAIN` | `MENU_SUB` | 7.7 | 0.61% |
| `SUB_TOTAL` | `TOTAL` | 7.0 | 1.95% |
| `TOTAL` | `SUB_TOTAL` | 4.0 | 0.64% |
| `SUB_TOTAL` | `MENU_MAIN` | 2.7 | 0.74% |
| `TOTAL` | `MENU_MAIN` | 0.7 | 0.11% |

**`base_contrastive_v2_ioa`** (Matrix Accuracy: `98.25%`)

| Gold Class | Predicted Class | Mean Errors/Seed | % of Gold Class |
|---|---|---:|---:|
| `MENU_SUB` | `MENU_MAIN` | 22.0 | 18.64% |
| `MENU_MAIN` | `MENU_SUB` | 6.7 | 0.53% |
| `TOTAL` | `SUB_TOTAL` | 6.3 | 1.02% |
| `SUB_TOTAL` | `TOTAL` | 6.0 | 1.67% |
| `TOTAL` | `MENU_MAIN` | 0.3 | 0.05% |

**`base_contrastive_v2_sup03`** (Matrix Accuracy: `98.81%`)

| Gold Class | Predicted Class | Mean Errors/Seed | % of Gold Class |
|---|---|---:|---:|
| `MENU_SUB` | `MENU_MAIN` | 10.7 | 9.04% |
| `SUB_TOTAL` | `TOTAL` | 7.0 | 1.95% |
| `MENU_MAIN` | `MENU_SUB` | 5.0 | 0.40% |
| `TOTAL` | `SUB_TOTAL` | 3.7 | 0.59% |
| `SUB_TOTAL` | `MENU_MAIN` | 1.3 | 0.37% |
| `TOTAL` | `MENU_MAIN` | 0.3 | 0.05% |

**`base_contrastive_v2_sup05`** (Matrix Accuracy: `98.51%`)

| Gold Class | Predicted Class | Mean Errors/Seed | % of Gold Class |
|---|---|---:|---:|
| `MENU_SUB` | `MENU_MAIN` | 13.7 | 11.58% |
| `MENU_MAIN` | `MENU_SUB` | 9.7 | 0.77% |
| `SUB_TOTAL` | `TOTAL` | 7.0 | 1.95% |
| `TOTAL` | `SUB_TOTAL` | 4.7 | 0.75% |

**`base_contrastive_v2_sup10`** (Matrix Accuracy: `98.83%`)

| Gold Class | Predicted Class | Mean Errors/Seed | % of Gold Class |
|---|---|---:|---:|
| `MENU_SUB` | `MENU_MAIN` | 10.3 | 8.76% |
| `SUB_TOTAL` | `TOTAL` | 7.3 | 2.04% |
| `MENU_MAIN` | `MENU_SUB` | 6.7 | 0.53% |
| `TOTAL` | `SUB_TOTAL` | 3.3 | 0.54% |

**`base_full`** (Matrix Accuracy: `98.84%`)

| Gold Class | Predicted Class | Mean Errors/Seed | % of Gold Class |
|---|---|---:|---:|
| `MENU_SUB` | `MENU_MAIN` | 12.0 | 10.17% |
| `SUB_TOTAL` | `TOTAL` | 6.0 | 1.67% |
| `MENU_MAIN` | `MENU_SUB` | 5.0 | 0.40% |
| `TOTAL` | `SUB_TOTAL` | 4.3 | 0.70% |

**`large_baseline`** (Matrix Accuracy: `98.80%`)

| Gold Class | Predicted Class | Mean Errors/Seed | % of Gold Class |
|---|---|---:|---:|
| `MENU_SUB` | `MENU_MAIN` | 9.0 | 7.63% |
| `MENU_MAIN` | `MENU_SUB` | 8.7 | 0.69% |
| `SUB_TOTAL` | `TOTAL` | 6.7 | 1.86% |
| `TOTAL` | `SUB_TOTAL` | 3.7 | 0.59% |
| `TOTAL` | `MENU_MAIN` | 0.3 | 0.05% |

**`large_contrastive_v2_best`** (Matrix Accuracy: `99.07%`)

| Gold Class | Predicted Class | Mean Errors/Seed | % of Gold Class |
|---|---|---:|---:|
| `MENU_SUB` | `MENU_MAIN` | 7.3 | 6.21% |
| `MENU_MAIN` | `MENU_SUB` | 6.0 | 0.48% |
| `SUB_TOTAL` | `TOTAL` | 5.0 | 1.39% |
| `TOTAL` | `SUB_TOTAL` | 3.3 | 0.54% |
| `TOTAL` | `MENU_MAIN` | 0.3 | 0.05% |

**`large_full`** (Matrix Accuracy: `99.18%`)

| Gold Class | Predicted Class | Mean Errors/Seed | % of Gold Class |
|---|---|---:|---:|
| `MENU_MAIN` | `MENU_SUB` | 6.3 | 0.50% |
| `MENU_SUB` | `MENU_MAIN` | 6.0 | 5.08% |
| `SUB_TOTAL` | `TOTAL` | 4.0 | 1.11% |
| `TOTAL` | `SUB_TOTAL` | 2.0 | 0.32% |
| `TOTAL` | `MENU_MAIN` | 1.0 | 0.16% |
