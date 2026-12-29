# Study 03 statistical summary

## Projects

| Project | Days (T0 to T1) | Install mode | T0 findings | T1 findings |
|---|---|---|---|---|
| dokploy | 180.7 | `installed` | 224 | 240 |
| formbricks | 180.2 | `installed` | 602 | 2213 |
| linkwarden | 249.0 | `installed` | 55 | 125 |
| karakeep | 184.3 | `installed` | 273 | 291 |
| postiz-app | 180.0 | `installed` | 244 | 244 |
| kaneo | 180.2 | `installed` | 461 | 267 |
| openpanel | 183.1 | `installed` | 509 | 1427 |
| sim | 180.1 | `installed` | 6857 | 7745 |

## All measured repositories (primary)

| Rule | Repos | N (eff) | Still dead | Deleted | Renamed | Raw res. | Verified res. (95% CI) | H1 p (1-sided) | H1 (<5%) | Persistence (95% CI) | H2 p (1-sided) | H2 (>50%) |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| `unused-export` | 8 | 3899 | 1069 | 2454 | 72 | 376 (9.6%) | 7.7% (5.8% to 12.3%) | 0.9939 | **contradicted** | 30.3% (19.0% to 84.1%) | 0.7101 | **inconclusive** |
| `unused-type` | 8 | 4512 | 1791 | 2356 | 34 | 365 (8.1%) | 7.3% (5.8% to 11.8%) | 0.9917 | **contradicted** | 43.2% (39.2% to 85.5%) | 0.6718 | **inconclusive** |
| `unused-file` | 8 | 485 | 197 | 211 | 16 | 77 (15.9%) | 9.0% (2.5% to 17.4%) | 0.7205 | **inconclusive** | 48.3% (17.2% to 80.7%) | 0.5384 | **inconclusive** |
| `unused-dependency` | 8 | 207 | 76 | 104 | 0 | 27 (13.0%) | 6.3% (2.9% to 12.2%) | 0.7420 | **inconclusive** | 42.2% (14.3% to 70.7%) | 0.7155 | **inconclusive** |

## Sensitivity: installed repositories only

| Rule | Repos | N (eff) | Still dead | Deleted | Renamed | Raw res. | Verified res. (95% CI) | H1 p (1-sided) | H1 (<5%) | Persistence (95% CI) | H2 p (1-sided) | H2 (>50%) |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| `unused-export` | 8 | 3899 | 1069 | 2454 | 72 | 376 (9.6%) | 7.7% (5.8% to 12.3%) | 0.9939 | **contradicted** | 30.3% (19.0% to 84.1%) | 0.7101 | **inconclusive** |
| `unused-type` | 8 | 4512 | 1791 | 2356 | 34 | 365 (8.1%) | 7.3% (5.8% to 11.8%) | 0.9917 | **contradicted** | 43.2% (39.2% to 85.5%) | 0.6718 | **inconclusive** |
| `unused-file` | 8 | 485 | 197 | 211 | 16 | 77 (15.9%) | 9.0% (2.5% to 17.4%) | 0.7205 | **inconclusive** | 48.3% (17.2% to 80.7%) | 0.5384 | **inconclusive** |
| `unused-dependency` | 8 | 207 | 76 | 104 | 0 | 27 (13.0%) | 6.3% (2.9% to 12.2%) | 0.7420 | **inconclusive** | 42.2% (14.3% to 70.7%) | 0.7155 | **inconclusive** |

## Q3: Mechanical dependency impact at T1 (deduplicated per repository)

| Rule | Unused deps | Direct exclusive | Exclusive transitive pkgs | Exclusive disk (MiB) | Direct OSV | Exclusive OSV |
|---|---|---|---|---|---|---|
| `unused-dependency` | 100 | 47 | 799 | 113.5 | 3 | 9 |
| `unused-dev-dependency` | 57 | 17 | 91 | 17.1 | 1 | 5 |
