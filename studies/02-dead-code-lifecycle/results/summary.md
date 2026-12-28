# Study 02 statistical summary

## Projects

| Project | Days (T0 to T1) | Install mode | T0 findings | T1 findings |
|---|---|---|---|---|
| documenso | 180.8 | `installed` | 1277 | 1588 |
| plane | 180.9 | `installed` | 651 | 668 |
| immich | 180.3 | `no_node_modules` | 188 | 147 |
| react-hook-form | 181.5 | `installed` | 95 | 99 |
| dub | 180.5 | `installed` | 638 | 279 |
| ghostfolio | 180.3 | `installed` | 64 | 67 |
| hoppscotch | 180.1 | `installed` | 716 | 760 |
| uptime-kuma | 180.2 | `installed` | 165 | 298 |

## All measured repositories (primary)

| Rule | Repos | N (eff) | Still dead | Deleted | Renamed | Raw res. | Verified res. (95% CI) | H1 (<5%) | Persistence (95% CI) | H2 (>50%) |
|---|---|---|---|---|---|---|---|---|---|---|
| `unused-export` | 7 | 1136 | 784 | 317 | 110 | 35 (3.1%) | 2.8% (1.4% to 4.0%) | **supported** | 71.2% (51.5% to 85.4%) | **supported** |
| `unused-type` | 6 | 1363 | 1134 | 215 | 95 | 14 (1.0%) | 1.0% (0.0% to 1.4%) | **supported** | 84.1% (36.2% to 96.7%) | **inconclusive** |
| `unused-file` | 8 | 912 | 479 | 421 | 75 | 12 (1.3%) | 1.0% (0.1% to 2.2%) | **supported** | 53.2% (21.4% to 94.4%) | **inconclusive** |
| `unused-dependency` | 7 | 103 | 82 | 19 | 0 | 2 (1.9%) | 1.9% (0.0% to 3.4%) | **supported** | 81.2% (64.2% to 95.5%) | **supported** |

## Sensitivity: installed repositories only

| Rule | Repos | N (eff) | Still dead | Deleted | Renamed | Raw res. | Verified res. (95% CI) | H1 (<5%) | Persistence (95% CI) | H2 (>50%) |
|---|---|---|---|---|---|---|---|---|---|---|
| `unused-export` | 6 | 1027 | 732 | 264 | 110 | 31 (3.0%) | 2.8% (1.1% to 4.2%) | **supported** | 73.5% (52.1% to 88.3%) | **supported** |
| `unused-type` | 5 | 1303 | 1104 | 185 | 95 | 14 (1.1%) | 1.1% (0.0% to 1.4%) | **supported** | 85.6% (33.5% to 98.4%) | **inconclusive** |
| `unused-file` | 7 | 898 | 473 | 414 | 75 | 11 (1.2%) | 1.0% (0.1% to 2.3%) | **supported** | 53.3% (21.3% to 95.0%) | **inconclusive** |
| `unused-dependency` | 6 | 98 | 77 | 19 | 0 | 2 (2.0%) | 2.0% (0.0% to 3.5%) | **supported** | 80.2% (60.8% to 94.4%) | **supported** |

## Q3: Mechanical dependency impact at T1 (deduplicated per repository)

| Rule | Unused deps | Direct exclusive | Exclusive transitive pkgs | Exclusive disk (MiB) | Direct OSV | Exclusive OSV |
|---|---|---|---|---|---|---|
| `unused-dependency` | 84 | 32 | 109 | 61.1 | 2 | 2 |
| `unused-dev-dependency` | 69 | 31 | 322 | 150.7 | 0 | 9 |
