
### analytics

| layout | window | engine | threads | scale | median s | p95 s | CPU s | peak RSS MB |
|---|---|---|---|---|---|---|---|---|
| daily_rg122880 | 24h | duckdb | 2 | 1x | 2.352 | 2.374 | 4.71 | 581 |
| daily_rg122880 | 24h | duckdb | 2 | 3x | 7.212 | 7.235 | 14.46 | 1369 |
| daily_rg122880 | 24h | duckdb | 2 | 5x | 11.684 | 11.760 | 23.44 | 1302 |
| daily_rg122880 | 24h | duckdb | 4 | 1x | 1.268 | 1.269 | 5.01 | 624 |
| daily_rg122880 | 24h | duckdb | 4 | 3x | 3.874 | 3.878 | 15.41 | 1427 |
| daily_rg122880 | 24h | duckdb | 4 | 5x | 6.403 | 6.431 | 25.36 | 2047 |
| daily_rg122880 | 24h | duckdb | 8 | 1x | 0.892 | 0.896 | 6.66 | 669 |
| daily_rg122880 | 24h | duckdb | 8 | 3x | 2.723 | 2.758 | 21.28 | 1473 |
| daily_rg122880 | 24h | duckdb | 8 | 5x | 4.499 | 4.525 | 35.04 | 2074 |
| daily_rg122880 | 24h | polars | 2 | 1x | 1.982 | 1.990 | 3.91 | 1017 |
| daily_rg122880 | 24h | polars | 2 | 3x | 6.121 | 6.128 | 12.12 | 2048 |
| daily_rg122880 | 24h | polars | 2 | 5x | 10.126 | 10.139 | 20.30 | 3129 |
| daily_rg122880 | 24h | polars | 4 | 1x | 1.094 | 1.103 | 4.18 | 1101 |
| daily_rg122880 | 24h | polars | 4 | 3x | 3.352 | 3.357 | 12.95 | 2372 |
| daily_rg122880 | 24h | polars | 4 | 5x | 5.823 | 5.910 | 23.22 | 3388 |
| daily_rg122880 | 24h | polars | 8 | 1x | 0.795 | 0.797 | 5.95 | 1069 |
| daily_rg122880 | 24h | polars | 8 | 3x | 2.574 | 2.612 | 18.87 | 2765 |
| daily_rg122880 | 24h | polars | 8 | 5x | 4.614 | 4.782 | 31.81 | 3605 |
| daily_rg122880 | 7d | duckdb | 2 | 1x | 18.288 | 18.394 | 36.36 | 2079 |
| daily_rg122880 | 7d | duckdb | 2 | 3x | 67.758 | 69.628 | 119.12 | 2094 |
| daily_rg122880 | 7d | duckdb | 2 | 5x | 143.965 | 144.607 | 208.55 | 2120 |
| daily_rg122880 | 7d | duckdb | 4 | 1x | 10.290 | 10.547 | 39.89 | 2084 |
| daily_rg122880 | 7d | duckdb | 4 | 3x | 49.204 | 50.497 | 133.82 | 2144 |
| daily_rg122880 | 7d | duckdb | 4 | 5x | 146.136 | 159.056 | 253.43 | 2135 |
| daily_rg122880 | 7d | duckdb | 8 | 1x | 7.165 | 7.223 | 55.62 | 2115 |
| daily_rg122880 | 7d | duckdb | 8 | 3x | 63.219 | 64.791 | 204.02 | 2162 |
| daily_rg122880 | 7d | polars | 2 | 1x | 19.401 | 19.554 | 40.52 | 3663 |
| daily_rg122880 | 7d | polars | 2 | 3x | 90.499 | 92.118 | 168.56 | 3619 |
| daily_rg122880 | 7d | polars | 4 | 1x | 11.713 | 11.815 | 42.81 | 3551 |
| daily_rg122880 | 7d | polars | 4 | 3x | 60.158 | 60.687 | 190.44 | 3713 |
| daily_rg122880 | 7d | polars | 8 | 1x | 9.389 | 9.671 | 55.67 | 3731 |
| daily_rg122880 | 7d | polars | 8 | 3x | 51.644 | 52.601 | 248.37 | 3731 |
| hourly | 24h | duckdb | 2 | 1x | 2.927 | 2.930 | 5.85 | 604 |
| hourly | 24h | duckdb | 2 | 3x | 8.142 | 8.175 | 16.36 | 1365 |
| hourly | 24h | duckdb | 2 | 5x | 13.793 | 13.840 | 27.73 | 2058 |
| hourly | 24h | duckdb | 4 | 1x | 1.459 | 1.466 | 5.74 | 642 |
| hourly | 24h | duckdb | 4 | 3x | 4.262 | 4.279 | 17.00 | 1424 |
| hourly | 24h | duckdb | 4 | 5x | 7.359 | 7.383 | 29.23 | 2074 |
| hourly | 24h | duckdb | 8 | 1x | 0.955 | 0.963 | 7.31 | 673 |
| hourly | 24h | duckdb | 8 | 3x | 2.856 | 2.869 | 22.25 | 1471 |
| hourly | 24h | duckdb | 8 | 5x | 5.020 | 5.052 | 39.40 | 2078 |
| hourly | 24h | polars | 2 | 1x | 2.195 | 2.204 | 4.38 | 1578 |
| hourly | 24h | polars | 2 | 3x | 6.545 | 6.569 | 12.95 | 3393 |
| hourly | 24h | polars | 2 | 5x | 12.194 | 12.209 | 24.98 | 3222 |
| hourly | 24h | polars | 4 | 1x | 1.194 | 1.263 | 4.79 | 1284 |
| hourly | 24h | polars | 4 | 3x | 3.692 | 3.769 | 14.08 | 3187 |
| hourly | 24h | polars | 4 | 5x | 7.348 | 7.378 | 29.29 | 3147 |
| hourly | 24h | polars | 8 | 1x | 0.919 | 0.994 | 6.89 | 1284 |
| hourly | 24h | polars | 8 | 3x | 2.693 | 2.731 | 20.04 | 3239 |
| hourly | 24h | polars | 8 | 5x | 6.044 | 6.046 | 40.99 | 3244 |
| hourly | 7d | duckdb | 2 | 1x | 20.117 | 20.170 | 40.28 | 2068 |
| hourly | 7d | duckdb | 2 | 3x | 76.003 | 77.669 | 131.07 | 2093 |
| hourly | 7d | duckdb | 2 | 5x | 142.282 | 146.356 | 233.24 | 2113 |
| hourly | 7d | duckdb | 4 | 1x | 10.944 | 10.965 | 43.23 | 2097 |
| hourly | 7d | duckdb | 4 | 3x | 49.705 | 49.830 | 144.65 | 2120 |
| hourly | 7d | duckdb | 4 | 5x | 147.634 | 160.027 | 284.27 | 2132 |
| hourly | 7d | duckdb | 8 | 1x | 7.503 | 7.523 | 58.70 | 2106 |
| hourly | 7d | duckdb | 8 | 3x | 51.444 | 54.548 | 209.12 | 2158 |
| hourly | 7d | duckdb | 8 | 5x | 203.748 | 204.948 | 424.25 | 2168 |
| hourly | 7d | polars | 2 | 1x | 21.254 | 21.862 | 44.81 | 3582 |
| hourly | 7d | polars | 2 | 3x | 88.176 | 88.498 | 179.51 | 3663 |
| hourly | 7d | polars | 2 | 5x | 164.223 | 164.802 | 319.70 | 3731 |
| hourly | 7d | polars | 4 | 1x | 13.634 | 13.836 | 50.36 | 3651 |
| hourly | 7d | polars | 4 | 3x | 56.767 | 56.905 | 206.97 | 3889 |
| hourly | 7d | polars | 4 | 5x | failed (OOM >4GB scope) | | | |
| hourly | 7d | polars | 8 | 1x | 11.172 | 11.672 | 67.73 | 3732 |
| hourly | 7d | polars | 8 | 3x | 51.865 | 53.094 | 276.81 | 4085 |

### compact

| row_group_size | engine | threads | scale | median s | p95 s | CPU s | peak RSS MB |
|---|---|---|---|---|---|---|---|
| 122880 | duckdb | 2 | 1x | 2.954 | 2.977 | 5.85 | 2094 |
| 122880 | duckdb | 2 | 3x | 11.540 | 11.587 | 20.59 | 2117 |
| 122880 | duckdb | 2 | 5x | 38.983 | 39.796 | 40.81 | 2142 |
| 122880 | duckdb | 4 | 1x | 1.722 | 1.759 | 6.54 | 2060 |
| 122880 | duckdb | 4 | 3x | 10.814 | 12.791 | 24.50 | 2123 |
| 122880 | duckdb | 4 | 5x | 38.629 | 39.658 | 51.05 | 2146 |
| 122880 | duckdb | 8 | 1x | 1.382 | 1.423 | 9.58 | 2086 |
| 122880 | duckdb | 8 | 3x | 12.206 | 15.905 | 36.56 | 2179 |
| 122880 | duckdb | 8 | 5x | 41.860 | 42.935 | 73.70 | 2219 |
| 122880 | polars | 2 | 1x | 2.720 | 2.852 | 5.31 | 2728 |
| 122880 | polars | 2 | 3x | 11.225 | 11.327 | 22.97 | 3162 |
| 122880 | polars | 2 | 5x | 22.481 | 22.666 | 48.91 | 3650 |
| 122880 | polars | 4 | 1x | 1.581 | 1.670 | 5.49 | 2626 |
| 122880 | polars | 4 | 3x | 6.706 | 7.051 | 26.22 | 3338 |
| 122880 | polars | 4 | 5x | 14.082 | 14.404 | 55.43 | 3802 |
| 122880 | polars | 8 | 1x | 1.213 | 1.251 | 7.67 | 2791 |
| 122880 | polars | 8 | 3x | 5.375 | 5.466 | 32.34 | 3494 |
| 122880 | polars | 8 | 5x | 10.624 | 10.788 | 65.64 | 3965 |
| 30720 | duckdb | 2 | 1x | 3.243 | 3.368 | 6.41 | 2079 |
| 30720 | duckdb | 4 | 1x | 2.129 | 2.161 | 7.46 | 2090 |
| 30720 | duckdb | 8 | 1x | 1.803 | 1.833 | 10.02 | 2136 |
| 30720 | polars | 2 | 1x | 2.596 | 2.617 | 5.10 | 2815 |
| 30720 | polars | 4 | 1x | 1.315 | 1.407 | 4.80 | 2611 |
| 30720 | polars | 8 | 1x | 1.006 | 1.021 | 7.00 | 2938 |

### flush

| engine | threads | scale | median s | p95 s | CPU s | peak RSS MB |
|---|---|---|---|---|---|---|
| duckdb | 2 | 1x | 0.144 | 0.165 | 0.22 | 214 |
| duckdb | 2 | 3x | 0.368 | 0.383 | 0.67 | 451 |
| duckdb | 2 | 5x | 0.646 | 0.698 | 1.20 | 637 |
| duckdb | 4 | 1x | 0.093 | 0.099 | 0.24 | 255 |
| duckdb | 4 | 3x | 0.205 | 0.245 | 0.75 | 489 |
| duckdb | 4 | 5x | 0.461 | 0.532 | 1.53 | 708 |
| duckdb | 8 | 1x | 0.120 | 0.122 | 0.29 | 329 |
| duckdb | 8 | 3x | 0.165 | 0.190 | 1.15 | 496 |
| duckdb | 8 | 5x | 0.342 | 0.388 | 2.02 | 746 |

### recheck

| engine | threads | scale | median s | p95 s | CPU s | peak RSS MB |
|---|---|---|---|---|---|---|
| duckdb | 2 | 1x | 0.049 | 0.052 | 0.08 | 208 |
| duckdb | 2 | 3x | 0.135 | 0.147 | 0.25 | 347 |
| duckdb | 2 | 5x | 0.225 | 0.234 | 0.45 | 549 |
| duckdb | 4 | 1x | 0.043 | 0.052 | 0.10 | 229 |
| duckdb | 4 | 3x | 0.085 | 0.097 | 0.26 | 382 |
| duckdb | 4 | 5x | 0.137 | 0.143 | 0.50 | 560 |
| duckdb | 8 | 1x | 0.041 | 0.055 | 0.10 | 312 |
| duckdb | 8 | 3x | 0.078 | 0.105 | 0.40 | 426 |
| duckdb | 8 | 5x | 0.113 | 0.124 | 0.71 | 629 |

### history

| layout | window | vessel | engine | threads | scale | median s | p95 s | CPU s | peak RSS MB |
|---|---|---|---|---|---|---|---|---|---|
| daily_rg122880 | 24h | busy | duckdb | 2 | 1x | 0.021 | 0.022 | 0.02 | 103 |
| daily_rg122880 | 24h | busy | duckdb | 2 | 3x | 0.024 | 0.026 | 0.03 | 104 |
| daily_rg122880 | 24h | busy | duckdb | 2 | 5x | 0.025 | 0.026 | 0.03 | 105 |
| daily_rg122880 | 24h | busy | duckdb | 4 | 1x | 0.021 | 0.024 | 0.03 | 112 |
| daily_rg122880 | 24h | busy | duckdb | 4 | 3x | 0.025 | 0.027 | 0.03 | 115 |
| daily_rg122880 | 24h | busy | duckdb | 4 | 5x | 0.027 | 0.029 | 0.03 | 113 |
| daily_rg122880 | 24h | busy | duckdb | 8 | 1x | 0.022 | 0.024 | 0.03 | 130 |
| daily_rg122880 | 24h | busy | duckdb | 8 | 3x | 0.027 | 0.030 | 0.04 | 131 |
| daily_rg122880 | 24h | busy | duckdb | 8 | 5x | 0.026 | 0.030 | 0.04 | 132 |
| daily_rg122880 | 24h | busy | polars | 2 | 1x | 0.025 | 0.027 | 0.03 | 104 |
| daily_rg122880 | 24h | busy | polars | 2 | 3x | 0.027 | 0.030 | 0.03 | 102 |
| daily_rg122880 | 24h | busy | polars | 2 | 5x | 0.026 | 0.029 | 0.03 | 103 |
| daily_rg122880 | 24h | busy | polars | 4 | 1x | 0.024 | 0.029 | 0.03 | 115 |
| daily_rg122880 | 24h | busy | polars | 4 | 3x | 0.028 | 0.032 | 0.04 | 118 |
| daily_rg122880 | 24h | busy | polars | 4 | 5x | 0.025 | 0.027 | 0.03 | 116 |
| daily_rg122880 | 24h | busy | polars | 8 | 1x | 0.025 | 0.028 | 0.04 | 132 |
| daily_rg122880 | 24h | busy | polars | 8 | 3x | 0.026 | 0.028 | 0.04 | 135 |
| daily_rg122880 | 24h | busy | polars | 8 | 5x | 0.027 | 0.028 | 0.04 | 130 |
| daily_rg122880 | 24h | oscar_wilde | duckdb | 2 | 1x | 0.008 | 0.009 | 0.01 | 98 |
| daily_rg122880 | 24h | oscar_wilde | duckdb | 2 | 3x | 0.010 | 0.011 | 0.01 | 96 |
| daily_rg122880 | 24h | oscar_wilde | duckdb | 2 | 5x | 0.011 | 0.014 | 0.01 | 105 |
| daily_rg122880 | 24h | oscar_wilde | duckdb | 4 | 1x | 0.008 | 0.010 | 0.01 | 102 |
| daily_rg122880 | 24h | oscar_wilde | duckdb | 4 | 3x | 0.010 | 0.011 | 0.01 | 105 |
| daily_rg122880 | 24h | oscar_wilde | duckdb | 4 | 5x | 0.012 | 0.013 | 0.02 | 105 |
| daily_rg122880 | 24h | oscar_wilde | duckdb | 8 | 1x | 0.014 | 0.019 | 0.02 | 115 |
| daily_rg122880 | 24h | oscar_wilde | duckdb | 8 | 3x | 0.011 | 0.012 | 0.02 | 114 |
| daily_rg122880 | 24h | oscar_wilde | duckdb | 8 | 5x | 0.013 | 0.013 | 0.02 | 121 |
| daily_rg122880 | 24h | oscar_wilde | polars | 2 | 1x | 0.005 | 0.006 | 0.01 | 85 |
| daily_rg122880 | 24h | oscar_wilde | polars | 2 | 3x | 0.006 | 0.007 | 0.01 | 84 |
| daily_rg122880 | 24h | oscar_wilde | polars | 2 | 5x | 0.006 | 0.007 | 0.01 | 85 |
| daily_rg122880 | 24h | oscar_wilde | polars | 4 | 1x | 0.005 | 0.006 | 0.01 | 95 |
| daily_rg122880 | 24h | oscar_wilde | polars | 4 | 3x | 0.005 | 0.006 | 0.01 | 92 |
| daily_rg122880 | 24h | oscar_wilde | polars | 4 | 5x | 0.006 | 0.007 | 0.01 | 96 |
| daily_rg122880 | 24h | oscar_wilde | polars | 8 | 1x | 0.007 | 0.010 | 0.01 | 106 |
| daily_rg122880 | 24h | oscar_wilde | polars | 8 | 3x | 0.007 | 0.007 | 0.01 | 108 |
| daily_rg122880 | 24h | oscar_wilde | polars | 8 | 5x | 0.007 | 0.012 | 0.01 | 110 |
| daily_rg122880 | 24h | sparse | duckdb | 2 | 1x | 0.002 | 0.002 | 0.00 | 68 |
| daily_rg122880 | 24h | sparse | duckdb | 2 | 3x | 0.005 | 0.005 | 0.01 | 71 |
| daily_rg122880 | 24h | sparse | duckdb | 2 | 5x | 0.008 | 0.008 | 0.01 | 72 |
| daily_rg122880 | 24h | sparse | duckdb | 4 | 1x | 0.002 | 0.002 | 0.00 | 68 |
| daily_rg122880 | 24h | sparse | duckdb | 4 | 3x | 0.005 | 0.005 | 0.01 | 71 |
| daily_rg122880 | 24h | sparse | duckdb | 4 | 5x | 0.008 | 0.009 | 0.01 | 72 |
| daily_rg122880 | 24h | sparse | duckdb | 8 | 1x | 0.003 | 0.004 | 0.00 | 69 |
| daily_rg122880 | 24h | sparse | duckdb | 8 | 3x | 0.005 | 0.005 | 0.01 | 72 |
| daily_rg122880 | 24h | sparse | duckdb | 8 | 5x | 0.008 | 0.011 | 0.01 | 72 |
| daily_rg122880 | 24h | sparse | polars | 2 | 1x | 0.003 | 0.003 | 0.00 | 80 |
| daily_rg122880 | 24h | sparse | polars | 2 | 3x | 0.003 | 0.004 | 0.00 | 80 |
| daily_rg122880 | 24h | sparse | polars | 2 | 5x | 0.003 | 0.004 | 0.00 | 83 |
| daily_rg122880 | 24h | sparse | polars | 4 | 1x | 0.003 | 0.005 | 0.00 | 89 |
| daily_rg122880 | 24h | sparse | polars | 4 | 3x | 0.004 | 0.005 | 0.00 | 90 |
| daily_rg122880 | 24h | sparse | polars | 4 | 5x | 0.004 | 0.005 | 0.00 | 92 |
| daily_rg122880 | 24h | sparse | polars | 8 | 1x | 0.004 | 0.008 | 0.01 | 106 |
| daily_rg122880 | 24h | sparse | polars | 8 | 3x | 0.004 | 0.008 | 0.01 | 99 |
| daily_rg122880 | 24h | sparse | polars | 8 | 5x | 0.007 | 0.009 | 0.01 | 107 |
| daily_rg122880 | 24h | typical | duckdb | 2 | 1x | 0.008 | 0.009 | 0.01 | 99 |
| daily_rg122880 | 24h | typical | duckdb | 2 | 3x | 0.010 | 0.011 | 0.01 | 105 |
| daily_rg122880 | 24h | typical | duckdb | 2 | 5x | 0.012 | 0.013 | 0.01 | 101 |
| daily_rg122880 | 24h | typical | duckdb | 4 | 1x | 0.008 | 0.010 | 0.01 | 104 |
| daily_rg122880 | 24h | typical | duckdb | 4 | 3x | 0.010 | 0.011 | 0.01 | 102 |
| daily_rg122880 | 24h | typical | duckdb | 4 | 5x | 0.012 | 0.013 | 0.02 | 108 |
| daily_rg122880 | 24h | typical | duckdb | 8 | 1x | 0.008 | 0.010 | 0.01 | 115 |
| daily_rg122880 | 24h | typical | duckdb | 8 | 3x | 0.010 | 0.012 | 0.02 | 114 |
| daily_rg122880 | 24h | typical | duckdb | 8 | 5x | 0.013 | 0.013 | 0.02 | 113 |
| daily_rg122880 | 24h | typical | polars | 2 | 1x | 0.005 | 0.006 | 0.01 | 82 |
| daily_rg122880 | 24h | typical | polars | 2 | 3x | 0.006 | 0.007 | 0.01 | 83 |
| daily_rg122880 | 24h | typical | polars | 2 | 5x | 0.011 | 0.013 | 0.01 | 83 |
| daily_rg122880 | 24h | typical | polars | 4 | 1x | 0.006 | 0.010 | 0.01 | 90 |
| daily_rg122880 | 24h | typical | polars | 4 | 3x | 0.005 | 0.006 | 0.01 | 94 |
| daily_rg122880 | 24h | typical | polars | 4 | 5x | 0.006 | 0.006 | 0.01 | 93 |
| daily_rg122880 | 24h | typical | polars | 8 | 1x | 0.008 | 0.011 | 0.01 | 103 |
| daily_rg122880 | 24h | typical | polars | 8 | 3x | 0.006 | 0.010 | 0.01 | 103 |
| daily_rg122880 | 24h | typical | polars | 8 | 5x | 0.006 | 0.008 | 0.01 | 110 |
| daily_rg122880 | 30d | busy | duckdb | 2 | 1x | 0.593 | 0.614 | 0.86 | 563 |
| daily_rg122880 | 30d | busy | duckdb | 4 | 1x | 0.527 | 0.543 | 0.92 | 577 |
| daily_rg122880 | 30d | busy | duckdb | 8 | 1x | 0.507 | 0.529 | 1.10 | 607 |
| daily_rg122880 | 30d | busy | polars | 2 | 1x | 0.816 | 0.824 | 1.05 | 569 |
| daily_rg122880 | 30d | busy | polars | 4 | 1x | 0.782 | 0.801 | 1.19 | 564 |
| daily_rg122880 | 30d | busy | polars | 8 | 1x | 0.705 | 0.720 | 1.42 | 631 |
| daily_rg122880 | 30d | oscar_wilde | duckdb | 2 | 1x | 0.088 | 0.089 | 0.21 | 197 |
| daily_rg122880 | 30d | oscar_wilde | duckdb | 4 | 1x | 0.056 | 0.062 | 0.23 | 218 |
| daily_rg122880 | 30d | oscar_wilde | duckdb | 8 | 1x | 0.045 | 0.048 | 0.28 | 274 |
| daily_rg122880 | 30d | oscar_wilde | polars | 2 | 1x | 0.081 | 0.082 | 0.15 | 116 |
| daily_rg122880 | 30d | oscar_wilde | polars | 4 | 1x | 0.055 | 0.073 | 0.18 | 135 |
| daily_rg122880 | 30d | oscar_wilde | polars | 8 | 1x | 0.040 | 0.045 | 0.20 | 177 |
| daily_rg122880 | 30d | sparse | duckdb | 2 | 1x | 0.030 | 0.035 | 0.10 | 172 |
| daily_rg122880 | 30d | sparse | duckdb | 4 | 1x | 0.024 | 0.037 | 0.11 | 179 |
| daily_rg122880 | 30d | sparse | duckdb | 8 | 1x | 0.022 | 0.024 | 0.14 | 216 |
| daily_rg122880 | 30d | sparse | polars | 2 | 1x | 0.040 | 0.043 | 0.08 | 113 |
| daily_rg122880 | 30d | sparse | polars | 4 | 1x | 0.031 | 0.039 | 0.11 | 121 |
| daily_rg122880 | 30d | sparse | polars | 8 | 1x | 0.022 | 0.025 | 0.13 | 154 |
| daily_rg122880 | 30d | typical | duckdb | 2 | 1x | 0.084 | 0.086 | 0.21 | 188 |
| daily_rg122880 | 30d | typical | duckdb | 4 | 1x | 0.054 | 0.057 | 0.23 | 234 |
| daily_rg122880 | 30d | typical | duckdb | 8 | 1x | 0.040 | 0.045 | 0.28 | 273 |
| daily_rg122880 | 30d | typical | polars | 2 | 1x | 0.076 | 0.077 | 0.15 | 103 |
| daily_rg122880 | 30d | typical | polars | 4 | 1x | 0.048 | 0.062 | 0.17 | 122 |
| daily_rg122880 | 30d | typical | polars | 8 | 1x | 0.035 | 0.049 | 0.21 | 167 |
| daily_rg122880 | 7d | busy | duckdb | 2 | 1x | 0.134 | 0.146 | 0.18 | 223 |
| daily_rg122880 | 7d | busy | duckdb | 2 | 3x | 0.147 | 0.151 | 0.21 | 312 |
| daily_rg122880 | 7d | busy | duckdb | 2 | 5x | 0.156 | 0.160 | 0.24 | 293 |
| daily_rg122880 | 7d | busy | duckdb | 4 | 1x | 0.128 | 0.135 | 0.21 | 246 |
| daily_rg122880 | 7d | busy | duckdb | 4 | 3x | 0.140 | 0.146 | 0.25 | 261 |
| daily_rg122880 | 7d | busy | duckdb | 4 | 5x | 0.139 | 0.151 | 0.26 | 297 |
| daily_rg122880 | 7d | busy | duckdb | 8 | 1x | 0.118 | 0.121 | 0.23 | 274 |
| daily_rg122880 | 7d | busy | duckdb | 8 | 3x | 0.133 | 0.138 | 0.27 | 300 |
| daily_rg122880 | 7d | busy | duckdb | 8 | 5x | 0.137 | 0.151 | 0.31 | 308 |
| daily_rg122880 | 7d | busy | polars | 2 | 1x | 0.181 | 0.187 | 0.23 | 258 |
| daily_rg122880 | 7d | busy | polars | 2 | 3x | 0.194 | 0.199 | 0.24 | 266 |
| daily_rg122880 | 7d | busy | polars | 2 | 5x | 0.192 | 0.201 | 0.24 | 279 |
| daily_rg122880 | 7d | busy | polars | 4 | 1x | 0.175 | 0.186 | 0.26 | 274 |
| daily_rg122880 | 7d | busy | polars | 4 | 3x | 0.186 | 0.190 | 0.28 | 277 |
| daily_rg122880 | 7d | busy | polars | 4 | 5x | 0.186 | 0.193 | 0.28 | 287 |
| daily_rg122880 | 7d | busy | polars | 8 | 1x | 0.170 | 0.174 | 0.30 | 285 |
| daily_rg122880 | 7d | busy | polars | 8 | 3x | 0.178 | 0.182 | 0.32 | 290 |
| daily_rg122880 | 7d | busy | polars | 8 | 5x | 0.174 | 0.179 | 0.32 | 302 |
| daily_rg122880 | 7d | oscar_wilde | duckdb | 2 | 1x | 0.024 | 0.025 | 0.05 | 141 |
| daily_rg122880 | 7d | oscar_wilde | duckdb | 2 | 3x | 0.032 | 0.036 | 0.08 | 208 |
| daily_rg122880 | 7d | oscar_wilde | duckdb | 2 | 5x | 0.041 | 0.043 | 0.10 | 269 |
| daily_rg122880 | 7d | oscar_wilde | duckdb | 4 | 1x | 0.018 | 0.028 | 0.06 | 163 |
| daily_rg122880 | 7d | oscar_wilde | duckdb | 4 | 3x | 0.025 | 0.028 | 0.09 | 222 |
| daily_rg122880 | 7d | oscar_wilde | duckdb | 4 | 5x | 0.034 | 0.038 | 0.12 | 274 |
| daily_rg122880 | 7d | oscar_wilde | duckdb | 8 | 1x | 0.016 | 0.024 | 0.09 | 189 |
| daily_rg122880 | 7d | oscar_wilde | duckdb | 8 | 3x | 0.029 | 0.035 | 0.15 | 250 |
| daily_rg122880 | 7d | oscar_wilde | duckdb | 8 | 5x | 0.030 | 0.034 | 0.15 | 313 |
| daily_rg122880 | 7d | oscar_wilde | polars | 2 | 1x | 0.021 | 0.023 | 0.04 | 97 |
| daily_rg122880 | 7d | oscar_wilde | polars | 2 | 3x | 0.025 | 0.026 | 0.04 | 113 |
| daily_rg122880 | 7d | oscar_wilde | polars | 2 | 5x | 0.029 | 0.030 | 0.05 | 124 |
| daily_rg122880 | 7d | oscar_wilde | polars | 4 | 1x | 0.016 | 0.019 | 0.04 | 110 |
| daily_rg122880 | 7d | oscar_wilde | polars | 4 | 3x | 0.024 | 0.031 | 0.07 | 125 |
| daily_rg122880 | 7d | oscar_wilde | polars | 4 | 5x | 0.024 | 0.029 | 0.06 | 142 |
| daily_rg122880 | 7d | oscar_wilde | polars | 8 | 1x | 0.012 | 0.014 | 0.05 | 134 |
| daily_rg122880 | 7d | oscar_wilde | polars | 8 | 3x | 0.017 | 0.022 | 0.06 | 153 |
| daily_rg122880 | 7d | oscar_wilde | polars | 8 | 5x | 0.019 | 0.024 | 0.07 | 170 |
| daily_rg122880 | 7d | sparse | duckdb | 2 | 1x | 0.011 | 0.012 | 0.02 | 120 |
| daily_rg122880 | 7d | sparse | duckdb | 2 | 3x | 0.020 | 0.021 | 0.05 | 176 |
| daily_rg122880 | 7d | sparse | duckdb | 2 | 5x | 0.030 | 0.032 | 0.08 | 223 |
| daily_rg122880 | 7d | sparse | duckdb | 4 | 1x | 0.013 | 0.014 | 0.04 | 131 |
| daily_rg122880 | 7d | sparse | duckdb | 4 | 3x | 0.017 | 0.024 | 0.06 | 193 |
| daily_rg122880 | 7d | sparse | duckdb | 4 | 5x | 0.025 | 0.027 | 0.09 | 236 |
| daily_rg122880 | 7d | sparse | duckdb | 8 | 1x | 0.015 | 0.019 | 0.06 | 144 |
| daily_rg122880 | 7d | sparse | duckdb | 8 | 3x | 0.022 | 0.027 | 0.10 | 207 |
| daily_rg122880 | 7d | sparse | duckdb | 8 | 5x | 0.025 | 0.041 | 0.11 | 267 |
| daily_rg122880 | 7d | sparse | polars | 2 | 1x | 0.010 | 0.011 | 0.02 | 91 |
| daily_rg122880 | 7d | sparse | polars | 2 | 3x | 0.015 | 0.016 | 0.03 | 111 |
| daily_rg122880 | 7d | sparse | polars | 2 | 5x | 0.020 | 0.021 | 0.03 | 128 |
| daily_rg122880 | 7d | sparse | polars | 4 | 1x | 0.009 | 0.012 | 0.03 | 103 |
| daily_rg122880 | 7d | sparse | polars | 4 | 3x | 0.012 | 0.014 | 0.03 | 120 |
| daily_rg122880 | 7d | sparse | polars | 4 | 5x | 0.017 | 0.021 | 0.04 | 137 |
| daily_rg122880 | 7d | sparse | polars | 8 | 1x | 0.008 | 0.010 | 0.04 | 127 |
| daily_rg122880 | 7d | sparse | polars | 8 | 3x | 0.011 | 0.013 | 0.04 | 146 |
| daily_rg122880 | 7d | sparse | polars | 8 | 5x | 0.014 | 0.019 | 0.04 | 165 |
| daily_rg122880 | 7d | typical | duckdb | 2 | 1x | 0.023 | 0.024 | 0.05 | 147 |
| daily_rg122880 | 7d | typical | duckdb | 2 | 3x | 0.031 | 0.032 | 0.08 | 209 |
| daily_rg122880 | 7d | typical | duckdb | 2 | 5x | 0.039 | 0.041 | 0.10 | 259 |
| daily_rg122880 | 7d | typical | duckdb | 4 | 1x | 0.016 | 0.022 | 0.06 | 160 |
| daily_rg122880 | 7d | typical | duckdb | 4 | 3x | 0.025 | 0.031 | 0.09 | 221 |
| daily_rg122880 | 7d | typical | duckdb | 4 | 5x | 0.032 | 0.036 | 0.12 | 277 |
| daily_rg122880 | 7d | typical | duckdb | 8 | 1x | 0.015 | 0.019 | 0.08 | 186 |
| daily_rg122880 | 7d | typical | duckdb | 8 | 3x | 0.024 | 0.030 | 0.13 | 248 |
| daily_rg122880 | 7d | typical | duckdb | 8 | 5x | 0.036 | 0.043 | 0.18 | 309 |
| daily_rg122880 | 7d | typical | polars | 2 | 1x | 0.020 | 0.020 | 0.04 | 95 |
| daily_rg122880 | 7d | typical | polars | 2 | 3x | 0.026 | 0.031 | 0.05 | 110 |
| daily_rg122880 | 7d | typical | polars | 2 | 5x | 0.027 | 0.028 | 0.05 | 122 |
| daily_rg122880 | 7d | typical | polars | 4 | 1x | 0.014 | 0.022 | 0.04 | 108 |
| daily_rg122880 | 7d | typical | polars | 4 | 3x | 0.019 | 0.023 | 0.05 | 123 |
| daily_rg122880 | 7d | typical | polars | 4 | 5x | 0.022 | 0.029 | 0.06 | 137 |
| daily_rg122880 | 7d | typical | polars | 8 | 1x | 0.011 | 0.013 | 0.05 | 131 |
| daily_rg122880 | 7d | typical | polars | 8 | 3x | 0.016 | 0.020 | 0.06 | 152 |
| daily_rg122880 | 7d | typical | polars | 8 | 5x | 0.017 | 0.020 | 0.06 | 172 |
| daily_rg30720 | 24h | busy | duckdb | 2 | 1x | 0.025 | 0.036 | 0.03 | 101 |
| daily_rg30720 | 24h | busy | duckdb | 4 | 1x | 0.023 | 0.025 | 0.03 | 109 |
| daily_rg30720 | 24h | busy | duckdb | 8 | 1x | 0.023 | 0.025 | 0.03 | 122 |
| daily_rg30720 | 24h | oscar_wilde | duckdb | 2 | 1x | 0.007 | 0.008 | 0.01 | 87 |
| daily_rg30720 | 24h | oscar_wilde | duckdb | 4 | 1x | 0.007 | 0.008 | 0.01 | 83 |
| daily_rg30720 | 24h | oscar_wilde | duckdb | 8 | 1x | 0.008 | 0.009 | 0.01 | 89 |
| daily_rg30720 | 24h | sparse | duckdb | 2 | 1x | 0.006 | 0.007 | 0.01 | 71 |
| daily_rg30720 | 24h | sparse | duckdb | 4 | 1x | 0.006 | 0.007 | 0.01 | 72 |
| daily_rg30720 | 24h | sparse | duckdb | 8 | 1x | 0.006 | 0.006 | 0.01 | 72 |
| daily_rg30720 | 24h | typical | duckdb | 2 | 1x | 0.008 | 0.009 | 0.01 | 84 |
| daily_rg30720 | 24h | typical | duckdb | 4 | 1x | 0.008 | 0.008 | 0.01 | 85 |
| daily_rg30720 | 24h | typical | duckdb | 8 | 1x | 0.008 | 0.009 | 0.01 | 88 |
| daily_rg30720 | 7d | busy | duckdb | 2 | 1x | 0.146 | 0.154 | 0.22 | 262 |
| daily_rg30720 | 7d | busy | duckdb | 4 | 1x | 0.131 | 0.146 | 0.23 | 298 |
| daily_rg30720 | 7d | busy | duckdb | 8 | 1x | 0.130 | 0.138 | 0.27 | 311 |
| daily_rg30720 | 7d | oscar_wilde | duckdb | 2 | 1x | 0.028 | 0.029 | 0.07 | 219 |
| daily_rg30720 | 7d | oscar_wilde | duckdb | 4 | 1x | 0.023 | 0.036 | 0.08 | 215 |
| daily_rg30720 | 7d | oscar_wilde | duckdb | 8 | 1x | 0.023 | 0.034 | 0.10 | 236 |
| daily_rg30720 | 7d | sparse | duckdb | 2 | 1x | 0.024 | 0.027 | 0.06 | 192 |
| daily_rg30720 | 7d | sparse | duckdb | 4 | 1x | 0.019 | 0.027 | 0.07 | 190 |
| daily_rg30720 | 7d | sparse | duckdb | 8 | 1x | 0.022 | 0.030 | 0.12 | 211 |
| daily_rg30720 | 7d | typical | duckdb | 2 | 1x | 0.027 | 0.031 | 0.07 | 217 |
| daily_rg30720 | 7d | typical | duckdb | 4 | 1x | 0.024 | 0.034 | 0.08 | 230 |
| daily_rg30720 | 7d | typical | duckdb | 8 | 1x | 0.025 | 0.036 | 0.14 | 236 |
| daily_unsorted | 24h | busy | duckdb | 2 | 1x | 0.065 | 0.066 | 0.12 | 135 |
| daily_unsorted | 24h | busy | duckdb | 4 | 1x | 0.042 | 0.050 | 0.13 | 179 |
| daily_unsorted | 24h | busy | duckdb | 8 | 1x | 0.037 | 0.040 | 0.18 | 214 |
| daily_unsorted | 24h | oscar_wilde | duckdb | 2 | 1x | 0.035 | 0.036 | 0.07 | 129 |
| daily_unsorted | 24h | oscar_wilde | duckdb | 4 | 1x | 0.021 | 0.032 | 0.08 | 155 |
| daily_unsorted | 24h | oscar_wilde | duckdb | 8 | 1x | 0.018 | 0.020 | 0.11 | 190 |
| daily_unsorted | 24h | sparse | duckdb | 2 | 1x | 0.003 | 0.003 | 0.00 | 70 |
| daily_unsorted | 24h | sparse | duckdb | 4 | 1x | 0.002 | 0.003 | 0.00 | 72 |
| daily_unsorted | 24h | sparse | duckdb | 8 | 1x | 0.003 | 0.003 | 0.00 | 72 |
| daily_unsorted | 24h | typical | duckdb | 2 | 1x | 0.015 | 0.015 | 0.03 | 117 |
| daily_unsorted | 24h | typical | duckdb | 4 | 1x | 0.012 | 0.019 | 0.04 | 126 |
| daily_unsorted | 24h | typical | duckdb | 8 | 1x | 0.012 | 0.014 | 0.05 | 145 |
| daily_unsorted | 7d | busy | duckdb | 2 | 1x | 0.449 | 0.455 | 0.85 | 267 |
| daily_unsorted | 7d | busy | duckdb | 4 | 1x | 0.292 | 0.312 | 0.93 | 312 |
| daily_unsorted | 7d | busy | duckdb | 8 | 1x | 0.239 | 0.251 | 1.28 | 324 |
| daily_unsorted | 7d | oscar_wilde | duckdb | 2 | 1x | 0.237 | 0.251 | 0.50 | 192 |
| daily_unsorted | 7d | oscar_wilde | duckdb | 4 | 1x | 0.127 | 0.138 | 0.53 | 212 |
| daily_unsorted | 7d | oscar_wilde | duckdb | 8 | 1x | 0.091 | 0.096 | 0.74 | 259 |
| daily_unsorted | 7d | sparse | duckdb | 2 | 1x | 0.012 | 0.013 | 0.03 | 126 |
| daily_unsorted | 7d | sparse | duckdb | 4 | 1x | 0.011 | 0.016 | 0.03 | 140 |
| daily_unsorted | 7d | sparse | duckdb | 8 | 1x | 0.012 | 0.014 | 0.04 | 151 |
| daily_unsorted | 7d | typical | duckdb | 2 | 1x | 0.173 | 0.181 | 0.37 | 180 |
| daily_unsorted | 7d | typical | duckdb | 4 | 1x | 0.095 | 0.100 | 0.40 | 208 |
| daily_unsorted | 7d | typical | duckdb | 8 | 1x | 0.069 | 0.074 | 0.55 | 251 |
| hourly | 24h | busy | duckdb | 2 | 1x | 0.068 | 0.070 | 0.13 | 145 |
| hourly | 24h | busy | duckdb | 2 | 3x | 0.067 | 0.075 | 0.13 | 145 |
| hourly | 24h | busy | duckdb | 2 | 5x | 0.069 | 0.071 | 0.13 | 152 |
| hourly | 24h | busy | duckdb | 4 | 1x | 0.048 | 0.051 | 0.15 | 167 |
| hourly | 24h | busy | duckdb | 4 | 3x | 0.048 | 0.051 | 0.15 | 168 |
| hourly | 24h | busy | duckdb | 4 | 5x | 0.048 | 0.053 | 0.15 | 166 |
| hourly | 24h | busy | duckdb | 8 | 1x | 0.038 | 0.041 | 0.19 | 201 |
| hourly | 24h | busy | duckdb | 8 | 3x | 0.037 | 0.041 | 0.18 | 211 |
| hourly | 24h | busy | duckdb | 8 | 5x | 0.038 | 0.043 | 0.19 | 212 |
| hourly | 24h | busy | polars | 2 | 1x | 0.071 | 0.080 | 0.13 | 111 |
| hourly | 24h | busy | polars | 2 | 3x | 0.071 | 0.077 | 0.12 | 114 |
| hourly | 24h | busy | polars | 2 | 5x | 0.072 | 0.073 | 0.12 | 114 |
| hourly | 24h | busy | polars | 4 | 1x | 0.053 | 0.056 | 0.15 | 128 |
| hourly | 24h | busy | polars | 4 | 3x | 0.051 | 0.072 | 0.15 | 127 |
| hourly | 24h | busy | polars | 4 | 5x | 0.053 | 0.070 | 0.15 | 135 |
| hourly | 24h | busy | polars | 8 | 1x | 0.042 | 0.044 | 0.18 | 165 |
| hourly | 24h | busy | polars | 8 | 3x | 0.039 | 0.043 | 0.17 | 166 |
| hourly | 24h | busy | polars | 8 | 5x | 0.042 | 0.047 | 0.17 | 174 |
| hourly | 24h | oscar_wilde | duckdb | 2 | 1x | 0.034 | 0.035 | 0.07 | 127 |
| hourly | 24h | oscar_wilde | duckdb | 2 | 3x | 0.036 | 0.037 | 0.08 | 130 |
| hourly | 24h | oscar_wilde | duckdb | 2 | 5x | 0.039 | 0.052 | 0.08 | 135 |
| hourly | 24h | oscar_wilde | duckdb | 4 | 1x | 0.023 | 0.025 | 0.09 | 152 |
| hourly | 24h | oscar_wilde | duckdb | 4 | 3x | 0.022 | 0.025 | 0.09 | 148 |
| hourly | 24h | oscar_wilde | duckdb | 4 | 5x | 0.029 | 0.031 | 0.11 | 158 |
| hourly | 24h | oscar_wilde | duckdb | 8 | 1x | 0.017 | 0.019 | 0.11 | 182 |
| hourly | 24h | oscar_wilde | duckdb | 8 | 3x | 0.017 | 0.021 | 0.12 | 184 |
| hourly | 24h | oscar_wilde | duckdb | 8 | 5x | 0.022 | 0.027 | 0.13 | 189 |
| hourly | 24h | oscar_wilde | polars | 2 | 1x | 0.039 | 0.040 | 0.08 | 88 |
| hourly | 24h | oscar_wilde | polars | 2 | 3x | 0.038 | 0.046 | 0.08 | 91 |
| hourly | 24h | oscar_wilde | polars | 2 | 5x | 0.045 | 0.053 | 0.09 | 92 |
| hourly | 24h | oscar_wilde | polars | 4 | 1x | 0.024 | 0.026 | 0.09 | 103 |
| hourly | 24h | oscar_wilde | polars | 4 | 3x | 0.024 | 0.028 | 0.09 | 106 |
| hourly | 24h | oscar_wilde | polars | 4 | 5x | 0.024 | 0.029 | 0.09 | 107 |
| hourly | 24h | oscar_wilde | polars | 8 | 1x | 0.017 | 0.018 | 0.11 | 129 |
| hourly | 24h | oscar_wilde | polars | 8 | 3x | 0.018 | 0.020 | 0.11 | 136 |
| hourly | 24h | oscar_wilde | polars | 8 | 5x | 0.017 | 0.022 | 0.12 | 135 |
| hourly | 24h | sparse | duckdb | 2 | 1x | 0.003 | 0.003 | 0.01 | 78 |
| hourly | 24h | sparse | duckdb | 2 | 3x | 0.004 | 0.005 | 0.01 | 83 |
| hourly | 24h | sparse | duckdb | 2 | 5x | 0.006 | 0.008 | 0.02 | 86 |
| hourly | 24h | sparse | duckdb | 4 | 1x | 0.003 | 0.003 | 0.01 | 79 |
| hourly | 24h | sparse | duckdb | 4 | 3x | 0.003 | 0.004 | 0.01 | 84 |
| hourly | 24h | sparse | duckdb | 4 | 5x | 0.005 | 0.006 | 0.02 | 89 |
| hourly | 24h | sparse | duckdb | 8 | 1x | 0.003 | 0.003 | 0.01 | 81 |
| hourly | 24h | sparse | duckdb | 8 | 3x | 0.006 | 0.007 | 0.04 | 85 |
| hourly | 24h | sparse | duckdb | 8 | 5x | 0.004 | 0.004 | 0.02 | 91 |
| hourly | 24h | sparse | polars | 2 | 1x | 0.020 | 0.026 | 0.04 | 84 |
| hourly | 24h | sparse | polars | 2 | 3x | 0.022 | 0.028 | 0.04 | 88 |
| hourly | 24h | sparse | polars | 2 | 5x | 0.023 | 0.024 | 0.05 | 89 |
| hourly | 24h | sparse | polars | 4 | 1x | 0.013 | 0.016 | 0.05 | 97 |
| hourly | 24h | sparse | polars | 4 | 3x | 0.016 | 0.018 | 0.06 | 101 |
| hourly | 24h | sparse | polars | 4 | 5x | 0.017 | 0.025 | 0.06 | 104 |
| hourly | 24h | sparse | polars | 8 | 1x | 0.011 | 0.012 | 0.07 | 125 |
| hourly | 24h | sparse | polars | 8 | 3x | 0.012 | 0.013 | 0.07 | 130 |
| hourly | 24h | sparse | polars | 8 | 5x | 0.013 | 0.015 | 0.08 | 133 |
| hourly | 24h | typical | duckdb | 2 | 1x | 0.014 | 0.015 | 0.03 | 112 |
| hourly | 24h | typical | duckdb | 2 | 3x | 0.017 | 0.020 | 0.04 | 125 |
| hourly | 24h | typical | duckdb | 2 | 5x | 0.018 | 0.022 | 0.04 | 134 |
| hourly | 24h | typical | duckdb | 4 | 1x | 0.011 | 0.013 | 0.04 | 127 |
| hourly | 24h | typical | duckdb | 4 | 3x | 0.013 | 0.017 | 0.05 | 144 |
| hourly | 24h | typical | duckdb | 4 | 5x | 0.016 | 0.019 | 0.06 | 140 |
| hourly | 24h | typical | duckdb | 8 | 1x | 0.012 | 0.014 | 0.06 | 144 |
| hourly | 24h | typical | duckdb | 8 | 3x | 0.016 | 0.019 | 0.08 | 165 |
| hourly | 24h | typical | duckdb | 8 | 5x | 0.015 | 0.017 | 0.08 | 163 |
| hourly | 24h | typical | polars | 2 | 1x | 0.024 | 0.025 | 0.05 | 87 |
| hourly | 24h | typical | polars | 2 | 3x | 0.029 | 0.035 | 0.06 | 91 |
| hourly | 24h | typical | polars | 2 | 5x | 0.031 | 0.035 | 0.06 | 90 |
| hourly | 24h | typical | polars | 4 | 1x | 0.016 | 0.017 | 0.06 | 99 |
| hourly | 24h | typical | polars | 4 | 3x | 0.019 | 0.021 | 0.07 | 104 |
| hourly | 24h | typical | polars | 4 | 5x | 0.023 | 0.026 | 0.09 | 104 |
| hourly | 24h | typical | polars | 8 | 1x | 0.013 | 0.014 | 0.08 | 127 |
| hourly | 24h | typical | polars | 8 | 3x | 0.014 | 0.015 | 0.09 | 134 |
| hourly | 24h | typical | polars | 8 | 5x | 0.014 | 0.015 | 0.09 | 135 |
| hourly | 30d | busy | duckdb | 2 | 1x | 1.983 | 2.020 | 3.83 | 595 |
| hourly | 30d | busy | duckdb | 4 | 1x | 1.336 | 1.406 | 4.35 | 605 |
| hourly | 30d | busy | duckdb | 8 | 1x | 1.064 | 1.112 | 5.61 | 628 |
| hourly | 30d | busy | polars | 2 | 1x | 2.243 | 2.337 | 3.99 | 587 |
| hourly | 30d | busy | polars | 4 | 1x | 1.418 | 1.519 | 3.98 | 610 |
| hourly | 30d | busy | polars | 8 | 1x | 1.156 | 1.171 | 5.22 | 664 |
| hourly | 30d | oscar_wilde | duckdb | 2 | 1x | 0.956 | 0.976 | 2.12 | 184 |
| hourly | 30d | oscar_wilde | duckdb | 4 | 1x | 0.520 | 0.532 | 2.26 | 215 |
| hourly | 30d | oscar_wilde | duckdb | 8 | 1x | 0.373 | 0.407 | 3.09 | 274 |
| hourly | 30d | oscar_wilde | polars | 2 | 1x | 1.087 | 1.092 | 2.25 | 105 |
| hourly | 30d | oscar_wilde | polars | 4 | 1x | 0.590 | 0.602 | 2.40 | 121 |
| hourly | 30d | oscar_wilde | polars | 8 | 1x | 0.408 | 0.421 | 3.21 | 157 |
| hourly | 30d | sparse | duckdb | 2 | 1x | 0.067 | 0.071 | 0.24 | 136 |
| hourly | 30d | sparse | duckdb | 4 | 1x | 0.046 | 0.050 | 0.25 | 157 |
| hourly | 30d | sparse | duckdb | 8 | 1x | 0.039 | 0.044 | 0.27 | 180 |
| hourly | 30d | sparse | polars | 2 | 1x | 0.523 | 0.535 | 1.13 | 96 |
| hourly | 30d | sparse | polars | 4 | 1x | 0.286 | 0.297 | 1.23 | 108 |
| hourly | 30d | sparse | polars | 8 | 1x | 0.232 | 0.243 | 1.91 | 150 |
| hourly | 30d | typical | duckdb | 2 | 1x | 0.696 | 0.708 | 1.58 | 203 |
| hourly | 30d | typical | duckdb | 4 | 1x | 0.382 | 0.394 | 1.71 | 230 |
| hourly | 30d | typical | duckdb | 8 | 1x | 0.274 | 0.276 | 2.30 | 280 |
| hourly | 30d | typical | polars | 2 | 1x | 0.918 | 0.929 | 1.93 | 124 |
| hourly | 30d | typical | polars | 4 | 1x | 0.508 | 0.517 | 2.10 | 116 |
| hourly | 30d | typical | polars | 8 | 1x | 0.352 | 0.360 | 2.80 | 157 |
| hourly | 7d | busy | duckdb | 2 | 1x | 0.454 | 0.462 | 0.88 | 258 |
| hourly | 7d | busy | duckdb | 2 | 3x | 0.464 | 0.477 | 0.89 | 276 |
| hourly | 7d | busy | duckdb | 2 | 5x | 0.472 | 0.495 | 0.93 | 290 |
| hourly | 7d | busy | duckdb | 4 | 1x | 0.299 | 0.307 | 0.95 | 288 |
| hourly | 7d | busy | duckdb | 4 | 3x | 0.292 | 0.298 | 0.95 | 311 |
| hourly | 7d | busy | duckdb | 4 | 5x | 0.319 | 0.353 | 1.05 | 333 |
| hourly | 7d | busy | duckdb | 8 | 1x | 0.257 | 0.281 | 1.32 | 310 |
| hourly | 7d | busy | duckdb | 8 | 3x | 0.240 | 0.252 | 1.27 | 332 |
| hourly | 7d | busy | duckdb | 8 | 5x | 0.252 | 0.260 | 1.32 | 348 |
| hourly | 7d | busy | polars | 2 | 1x | 0.505 | 0.529 | 0.90 | 251 |
| hourly | 7d | busy | polars | 2 | 3x | 0.496 | 0.519 | 0.88 | 251 |
| hourly | 7d | busy | polars | 2 | 5x | 0.522 | 0.580 | 0.93 | 253 |
| hourly | 7d | busy | polars | 4 | 1x | 0.349 | 0.379 | 0.96 | 261 |
| hourly | 7d | busy | polars | 4 | 3x | 0.335 | 0.353 | 0.94 | 272 |
| hourly | 7d | busy | polars | 4 | 5x | 0.347 | 0.364 | 0.96 | 265 |
| hourly | 7d | busy | polars | 8 | 1x | 0.289 | 0.308 | 1.24 | 291 |
| hourly | 7d | busy | polars | 8 | 3x | 0.286 | 0.298 | 1.21 | 291 |
| hourly | 7d | busy | polars | 8 | 5x | 0.295 | 0.307 | 1.26 | 293 |
| hourly | 7d | oscar_wilde | duckdb | 2 | 1x | 0.232 | 0.241 | 0.51 | 163 |
| hourly | 7d | oscar_wilde | duckdb | 2 | 3x | 0.244 | 0.247 | 0.54 | 186 |
| hourly | 7d | oscar_wilde | duckdb | 2 | 5x | 0.256 | 0.269 | 0.58 | 195 |
| hourly | 7d | oscar_wilde | duckdb | 4 | 1x | 0.129 | 0.132 | 0.55 | 191 |
| hourly | 7d | oscar_wilde | duckdb | 4 | 3x | 0.140 | 0.145 | 0.61 | 206 |
| hourly | 7d | oscar_wilde | duckdb | 4 | 5x | 0.139 | 0.151 | 0.62 | 222 |
| hourly | 7d | oscar_wilde | duckdb | 8 | 1x | 0.094 | 0.100 | 0.75 | 233 |
| hourly | 7d | oscar_wilde | duckdb | 8 | 3x | 0.098 | 0.105 | 0.78 | 260 |
| hourly | 7d | oscar_wilde | duckdb | 8 | 5x | 0.106 | 0.116 | 0.83 | 267 |
| hourly | 7d | oscar_wilde | polars | 2 | 1x | 0.262 | 0.275 | 0.54 | 94 |
| hourly | 7d | oscar_wilde | polars | 2 | 3x | 0.260 | 0.263 | 0.54 | 96 |
| hourly | 7d | oscar_wilde | polars | 2 | 5x | 0.271 | 0.280 | 0.56 | 95 |
| hourly | 7d | oscar_wilde | polars | 4 | 1x | 0.144 | 0.156 | 0.59 | 109 |
| hourly | 7d | oscar_wilde | polars | 4 | 3x | 0.146 | 0.152 | 0.59 | 112 |
| hourly | 7d | oscar_wilde | polars | 4 | 5x | 0.159 | 0.168 | 0.64 | 114 |
| hourly | 7d | oscar_wilde | polars | 8 | 1x | 0.103 | 0.107 | 0.79 | 147 |
| hourly | 7d | oscar_wilde | polars | 8 | 3x | 0.100 | 0.105 | 0.78 | 151 |
| hourly | 7d | oscar_wilde | polars | 8 | 5x | 0.112 | 0.120 | 0.83 | 154 |
| hourly | 7d | sparse | duckdb | 2 | 1x | 0.017 | 0.024 | 0.06 | 119 |
| hourly | 7d | sparse | duckdb | 2 | 3x | 0.025 | 0.028 | 0.09 | 144 |
| hourly | 7d | sparse | duckdb | 2 | 5x | 0.035 | 0.038 | 0.13 | 152 |
| hourly | 7d | sparse | duckdb | 4 | 1x | 0.014 | 0.019 | 0.07 | 123 |
| hourly | 7d | sparse | duckdb | 4 | 3x | 0.019 | 0.026 | 0.10 | 151 |
| hourly | 7d | sparse | duckdb | 4 | 5x | 0.026 | 0.030 | 0.14 | 159 |
| hourly | 7d | sparse | duckdb | 8 | 1x | 0.017 | 0.021 | 0.11 | 139 |
| hourly | 7d | sparse | duckdb | 8 | 3x | 0.016 | 0.027 | 0.11 | 163 |
| hourly | 7d | sparse | duckdb | 8 | 5x | 0.022 | 0.024 | 0.16 | 185 |
| hourly | 7d | sparse | polars | 2 | 1x | 0.122 | 0.124 | 0.26 | 91 |
| hourly | 7d | sparse | polars | 2 | 3x | 0.140 | 0.149 | 0.30 | 93 |
| hourly | 7d | sparse | polars | 2 | 5x | 0.145 | 0.154 | 0.31 | 93 |
| hourly | 7d | sparse | polars | 4 | 1x | 0.072 | 0.081 | 0.30 | 110 |
| hourly | 7d | sparse | polars | 4 | 3x | 0.081 | 0.096 | 0.34 | 109 |
| hourly | 7d | sparse | polars | 4 | 5x | 0.087 | 0.095 | 0.37 | 109 |
| hourly | 7d | sparse | polars | 8 | 1x | 0.057 | 0.060 | 0.45 | 148 |
| hourly | 7d | sparse | polars | 8 | 3x | 0.066 | 0.069 | 0.52 | 148 |
| hourly | 7d | sparse | polars | 8 | 5x | 0.071 | 0.075 | 0.55 | 149 |
| hourly | 7d | typical | duckdb | 2 | 1x | 0.169 | 0.188 | 0.38 | 176 |
| hourly | 7d | typical | duckdb | 2 | 3x | 0.200 | 0.209 | 0.45 | 189 |
| hourly | 7d | typical | duckdb | 2 | 5x | 0.217 | 0.242 | 0.50 | 202 |
| hourly | 7d | typical | duckdb | 4 | 1x | 0.096 | 0.103 | 0.42 | 204 |
| hourly | 7d | typical | duckdb | 4 | 3x | 0.112 | 0.119 | 0.49 | 215 |
| hourly | 7d | typical | duckdb | 4 | 5x | 0.122 | 0.130 | 0.53 | 230 |
| hourly | 7d | typical | duckdb | 8 | 1x | 0.070 | 0.071 | 0.56 | 240 |
| hourly | 7d | typical | duckdb | 8 | 3x | 0.081 | 0.085 | 0.64 | 264 |
| hourly | 7d | typical | duckdb | 8 | 5x | 0.085 | 0.091 | 0.69 | 275 |
| hourly | 7d | typical | polars | 2 | 1x | 0.218 | 0.232 | 0.46 | 93 |
| hourly | 7d | typical | polars | 2 | 3x | 0.245 | 0.251 | 0.51 | 95 |
| hourly | 7d | typical | polars | 2 | 5x | 0.250 | 0.255 | 0.52 | 114 |
| hourly | 7d | typical | polars | 4 | 1x | 0.121 | 0.139 | 0.49 | 111 |
| hourly | 7d | typical | polars | 4 | 3x | 0.139 | 0.148 | 0.57 | 112 |
| hourly | 7d | typical | polars | 4 | 5x | 0.143 | 0.155 | 0.58 | 113 |
| hourly | 7d | typical | polars | 8 | 1x | 0.085 | 0.087 | 0.66 | 151 |
| hourly | 7d | typical | polars | 8 | 3x | 0.095 | 0.099 | 0.74 | 148 |
| hourly | 7d | typical | polars | 8 | 5x | 0.100 | 0.104 | 0.78 | 149 |

### ingest_rows

| rows | method | threads | scale | median s | p95 s | CPU s | peak RSS MB |
|---|---|---|---|---|---|---|---|
| 2500 | executemany | 2 | 1x | 0.971 | 1.066 | 1.02 | 92 |
| 2500 | executemany | 2 | 3x | 1.081 | 1.129 | 1.13 | 93 |
| 2500 | executemany | 2 | 5x | 0.988 | 1.054 | 1.04 | 93 |
| 2500 | polars_bulk | 2 | 1x | 0.006 | 0.006 | 0.01 | 117 |
| 2500 | polars_bulk | 2 | 3x | 0.006 | 0.006 | 0.01 | 119 |
| 2500 | polars_bulk | 2 | 5x | 0.010 | 0.010 | 0.01 | 117 |
| 500 | executemany | 2 | 1x | 0.204 | 0.207 | 0.22 | 86 |
| 500 | executemany | 2 | 3x | 0.204 | 0.208 | 0.21 | 84 |
| 500 | executemany | 2 | 5x | 0.252 | 0.263 | 0.26 | 88 |
| 500 | polars_bulk | 2 | 1x | 0.003 | 0.003 | 0.00 | 114 |
| 500 | polars_bulk | 2 | 3x | 0.003 | 0.003 | 0.00 | 112 |
| 500 | polars_bulk | 2 | 5x | 0.003 | 0.004 | 0.00 | 113 |
| 50000 | polars_bulk | 2 | 1x | 0.059 | 0.062 | 0.06 | 183 |
| 50000 | polars_bulk | 2 | 3x | 0.063 | 0.064 | 0.06 | 175 |
| 50000 | polars_bulk | 2 | 5x | 0.061 | 0.064 | 0.06 | 194 |

### ingest_file

| format | engine | threads | scale | median s | p95 s | CPU s | peak RSS MB |
|---|---|---|---|---|---|---|---|
| csv | duckdb | 2 | 1x | 0.236 | 0.248 | 0.33 | 310 |
| csv | duckdb | 2 | 3x | 0.547 | 0.551 | 0.90 | 591 |
| csv | duckdb | 2 | 5x | 0.851 | 0.866 | 1.46 | 694 |
| csv | duckdb | 4 | 1x | 0.205 | 0.209 | 0.32 | 305 |
| csv | duckdb | 4 | 3x | 0.445 | 0.459 | 0.92 | 658 |
| csv | duckdb | 4 | 5x | 0.583 | 0.684 | 1.49 | 787 |
| csv | polars | 2 | 1x | 0.220 | 0.226 | 0.39 | 343 |
| csv | polars | 2 | 3x | 0.634 | 0.668 | 1.21 | 537 |
| csv | polars | 2 | 5x | 1.061 | 1.097 | 2.05 | 779 |
| csv | polars | 4 | 1x | 0.162 | 0.189 | 0.42 | 408 |
| csv | polars | 4 | 3x | 0.337 | 0.345 | 1.20 | 622 |
| csv | polars | 4 | 5x | 0.636 | 0.656 | 2.14 | 880 |
| json | duckdb | 2 | 1x | 0.059 | 0.061 | 0.06 | 192 |
| json | duckdb | 2 | 3x | 0.095 | 0.102 | 0.10 | 373 |
| json | duckdb | 2 | 5x | 0.141 | 0.156 | 0.14 | 495 |
| json | duckdb | 4 | 1x | 0.057 | 0.063 | 0.06 | 192 |
| json | duckdb | 4 | 3x | 0.096 | 0.108 | 0.10 | 373 |
| json | duckdb | 4 | 5x | 0.155 | 0.157 | 0.16 | 495 |
| json | polars | 2 | 1x | 0.027 | 0.035 | 0.03 | 194 |
| json | polars | 2 | 3x | 0.078 | 0.095 | 0.08 | 373 |
| json | polars | 2 | 5x | 0.145 | 0.165 | 0.15 | 519 |
| json | polars | 4 | 1x | 0.028 | 0.035 | 0.03 | 201 |
| json | polars | 4 | 3x | 0.082 | 0.099 | 0.08 | 373 |
| json | polars | 4 | 5x | 0.147 | 0.166 | 0.15 | 510 |

### remote

| layout | window | vessel | threads | scale | median s | p95 s | CPU s | peak RSS MB |
|---|---|---|---|---|---|---|---|---|
| r2-hourly-cold | 24h | busy | 2 | 1x | 2.078 | 2.532 | 1.01 | 257 |
| r2-hourly-cold | 24h | busy | 4 | 1x | 1.721 | 2.827 | 0.83 | 257 |
| r2-hourly-cold | 24h | busy | 8 | 1x | 1.747 | 2.068 | 1.13 | 257 |
| r2-hourly-cold | 24h | oscar_wilde | 2 | 1x | 1.773 | 2.108 | 0.84 | 198 |
| r2-hourly-cold | 24h | oscar_wilde | 4 | 1x | 1.242 | 1.555 | 0.87 | 205 |
| r2-hourly-cold | 24h | oscar_wilde | 8 | 1x | 0.986 | 1.342 | 0.85 | 221 |
| r2-hourly-cold | 6d | busy | 2 | 1x | 13.243 | 13.606 | 3.57 | 482 |
| r2-hourly-cold | 6d | busy | 4 | 1x | 9.307 | 9.496 | 3.73 | 514 |
| r2-hourly-cold | 6d | busy | 8 | 1x | 7.253 | 11.726 | 2.44 | 536 |
| r2-hourly-cold | 6d | oscar_wilde | 2 | 1x | 9.642 | 13.850 | 2.79 | 355 |
| r2-hourly-cold | 6d | oscar_wilde | 4 | 1x | 10.105 | 10.947 | 2.67 | 377 |
| r2-hourly-cold | 6d | oscar_wilde | 8 | 1x | 4.981 | 7.132 | 2.62 | 385 |
| r2-hourly-warm | 24h | busy | 2 | 1x | 0.210 | 0.225 | 0.19 | 257 |
| r2-hourly-warm | 24h | busy | 4 | 1x | 0.213 | 0.232 | 0.31 | 257 |
| r2-hourly-warm | 24h | busy | 8 | 1x | 0.210 | 0.216 | 0.41 | 293 |
| r2-hourly-warm | 24h | oscar_wilde | 2 | 1x | 0.177 | 0.192 | 0.14 | 198 |
| r2-hourly-warm | 24h | oscar_wilde | 4 | 1x | 0.185 | 0.198 | 0.22 | 214 |
| r2-hourly-warm | 24h | oscar_wilde | 8 | 1x | 0.175 | 0.222 | 0.30 | 257 |
| r2-hourly-warm | 6d | busy | 2 | 1x | 0.667 | 0.749 | 0.90 | 514 |
| r2-hourly-warm | 6d | busy | 4 | 1x | 0.588 | 0.837 | 1.17 | 536 |
| r2-hourly-warm | 6d | busy | 8 | 1x | 0.599 | 0.642 | 1.25 | 565 |
| r2-hourly-warm | 6d | oscar_wilde | 2 | 1x | 0.496 | 0.547 | 0.59 | 377 |
| r2-hourly-warm | 6d | oscar_wilde | 4 | 1x | 0.432 | 0.595 | 0.85 | 381 |
| r2-hourly-warm | 6d | oscar_wilde | 8 | 1x | 0.412 | 0.557 | 1.01 | 418 |
