# Study 07 Analysis Summary

## Primary Verdicts

| Hypothesis | Verdict | Direct Live (Judge A) | Skewed 6h Policy (Judge B) |
|---|---|---|---|
| H1: `get_proven_dead` false-dead < 2% | **supported** | 1.21% (2/165, 95% CI 0.15% to 4.31%) | 1.19% (mean N=168.0, 95% MC 1.19% to 1.19%) |
| H2: Runtime-only `never_called` false-cold > 5% | **supported** | 9.11% (497/5453, 95% CI 8.36% to 9.91%) | 9.35% (95% MC 9.35% to 9.35%) |
| H3: Static join reduces false-dead risk | **supported** | -7.90 pp (95% CI -9.09 pp to -4.72 pp, p=4.161e-05) | -8.16 pp |

## Per-Application Direct Live Capture (Judge A)

| App | Observed Fns | Never Called | Runtime False-Cold | Proven Dead | Proven-Dead False-Dead | Untracked Blocked (Held-out Called) |
|---|---|---|---|---|---|---|
| `audiobookshelf` | 4046 | 3243 | 360/3243 (11.10%) | 39 | 1/39 (2.56%) | 74 |
| `node-red` | 1704 | 1173 | 124/1173 (10.57%) | 0 | 0/0 (N/A) | 67 |
| `uptime-kuma` | 1701 | 1037 | 13/1037 (1.25%) | 126 | 1/126 (0.79%) | 1 |
| **POOLED** | 7451 | 5453 | 497/5453 (9.11%) | 165 | 2/165 (1.21%) | 142 |

## Pooled False-Dead Curve Across Observation Windows (Judge B, Raw vs Gated)

| Model | Window (h) | Mean Calls | Gate Pass | Raw Runtime `never_called` | Gated Runtime `never_called` | Raw `proven_dead` | Gated `proven_dead` |
|---|---|---|---|---|---|---|---|
| uniform | 1 | 807,897 | 0.00% | 9.35% | N/A | 1.19% | N/A |
| uniform | 2 | 1,036,080 | 0.00% | 9.35% | N/A | 1.19% | N/A |
| uniform | 4 | 1,515,213 | 0.00% | 9.35% | N/A | 1.19% | N/A |
| uniform | 6 | 1,966,798 | 100.00% | 9.35% | 9.35% | 1.19% | 1.19% |
| uniform | 12 | 3,378,837 | 100.00% | 9.35% | 9.35% | 1.19% | 1.19% |
| uniform | 24 | 6,166,492 | 100.00% | 9.35% | 9.35% | 1.19% | 1.19% |
| uniform | 48 | 11,755,702 | 100.00% | 9.35% | 9.35% | 1.19% | 1.19% |
| uniform | 72 | 17,324,922 | 100.00% | 9.35% | 9.35% | 1.19% | 1.19% |
| uniform | 168 | 39,670,307 | 100.00% | 9.35% | 9.35% | 1.19% | 1.19% |
| skewed | 1 | 810,849 | 0.00% | 9.35% | N/A | 1.19% | N/A |
| skewed | 2 | 1,037,433 | 0.00% | 9.35% | N/A | 1.19% | N/A |
| skewed | 4 | 1,494,684 | 0.00% | 9.35% | N/A | 1.19% | N/A |
| skewed | 6 | 1,976,624 | 100.00% | 9.35% | 9.35% | 1.19% | 1.19% |
| skewed | 12 | 3,378,924 | 100.00% | 9.35% | 9.35% | 1.19% | 1.19% |
| skewed | 24 | 6,294,576 | 100.00% | 9.35% | 9.35% | 1.19% | 1.19% |
| skewed | 48 | 11,704,210 | 100.00% | 9.35% | 9.35% | 1.19% | 1.19% |
| skewed | 72 | 17,038,747 | 100.00% | 9.35% | 9.35% | 1.19% | 1.19% |
| skewed | 168 | 38,604,481 | 100.00% | 9.35% | 9.35% | 1.19% | 1.19% |
| sparse | 1 | 582,631 | 0.00% | 10.11% | N/A | 1.19% | N/A |
| sparse | 2 | 587,055 | 0.00% | 9.96% | N/A | 1.19% | N/A |
| sparse | 4 | 596,512 | 0.00% | 9.75% | N/A | 1.19% | N/A |
| sparse | 6 | 605,270 | 100.00% | 9.66% | 11.52% | 1.19% | 2.38% |
| sparse | 12 | 634,551 | 100.00% | 9.50% | 11.35% | 1.19% | 2.38% |
| sparse | 24 | 687,850 | 100.00% | 9.38% | 11.17% | 1.19% | 2.35% |
| sparse | 48 | 801,660 | 100.00% | 9.36% | 9.65% | 1.19% | 1.38% |
| sparse | 72 | 919,512 | 100.00% | 9.35% | 9.35% | 1.19% | 1.19% |
| sparse | 168 | 1,361,879 | 100.00% | 9.35% | 9.35% | 1.19% | 1.19% |

## Rare-Path Class Breakdown (Direct Live Capture, Pooled)

| Rare-Path Class | Runtime `never_called` False-Cold | `get_proven_dead` False-Dead | Blocked by `file_not_observed` |
|---|---|---|---|
| `admin` | 88 | 0 | 30 |
| `error` | 19 | 0 | 5 |
| `cron` | 383 | 1 | 103 |
| `shutdown` | 31 | 1 | 12 |
