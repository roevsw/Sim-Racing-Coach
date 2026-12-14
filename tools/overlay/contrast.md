# What the overlay's text is worth over the track

Written by `python -m tools.overlay.contrast`; the two backdrops and the method are
described at the top of `tools/overlay/contrast.py`. Every number below was measured,
not chosen.

* runs measured: **188** (two layouts, 6 frames of a drive,
  two backdrops)
* lowest text : outline: **4.56:1** (`gear` in Sim Coach overlay, over bright)
* lowest outline : backdrop: **1.26:1** (`corner arrow`, over dark)
* runs under the ratio WCAG asks of them: **0**
* the words against the dark track with no outline at all: **6.11:1** at the lowest, so on a dark track the rim is not needed and is not what is seen
* the words against the bright frame with no outline at all: **1.00:1** at the lowest — which is what the outline above recovers

## Sim Coach overlay, over the bright backdrop

| run | size | weight | text : outline | outline : backdrop | text : backdrop | needs |
|---|---|---|---|---|---|---|
| `speed` | 48 | Bold | 8.16:1 | 8.14:1 | 1.00:1 | 3:1 |
| `gear` | 48 | Bold | 7.16:1 | 7.43:1 | 1.04:1 | 3:1 |
| `gear cue` | 16.5 | Bold | 10.75:1 | 1.65:1 | 6.53:1 | 4.5:1 |
| `corner arrow` | 12.75 | - | 5.94:1 | 5.90:1 | 1.06:1 | 4.5:1 |
| `corner name` | 12.75 | Bold | 9.46:1 | 9.74:1 | 1.00:1 | 4.5:1 |
| `corner distance` | 14.25 | Bold | 7.51:1 | 7.65:1 | 1.02:1 | 4.5:1 |
| `corner speed` | 14.25 | Bold | 6.22:1 | 8.31:1 | 1.34:1 | 4.5:1 |
| `delta label` | 7.875 | - | 11.68:1 | 9.24:1 | 1.26:1 | 4.5:1 |
| `delta` | 22.5 | Bold | 7.74:1 | 8.19:1 | 1.06:1 | 3:1 |
| `brake label` | 7.875 | - | 9.29:1 | 7.68:1 | 1.17:1 | 4.5:1 |
| `brake distance` | 11.25 | Bold | 5.80:1 | 8.07:1 | 1.42:1 | 4.5:1 |
| `speed` | 48 | Bold | 8.16:1 | 8.14:1 | 1.00:1 | 3:1 |
| `gear` | 48 | Bold | 7.16:1 | 7.43:1 | 1.04:1 | 3:1 |
| `pit name` | 12.75 | - | 7.75:1 | 7.85:1 | 1.01:1 | 4.5:1 |
| `pit limiter` | 12.75 | Bold | 5.81:1 | 9.56:1 | 1.65:1 | 4.5:1 |
| `speed` | 48 | Bold | 8.16:1 | 8.14:1 | 1.00:1 | 3:1 |
| `gear` | 48 | Bold | 7.16:1 | 7.43:1 | 1.04:1 | 3:1 |
| `pit name` | 12.75 | - | 7.75:1 | 7.85:1 | 1.01:1 | 4.5:1 |
| `pit limiter` | 12.75 | Bold | 7.38:1 | 9.43:1 | 1.28:1 | 4.5:1 |
| `speed` | 48 | Bold | 8.16:1 | 8.14:1 | 1.00:1 | 3:1 |
| `gear` | 48 | Bold | 4.56:1 | 7.44:1 | 1.63:1 | 3:1 |
| `gear cue` | 16.5 | Bold | 10.75:1 | 1.65:1 | 6.53:1 | 4.5:1 |
| `corner arrow` | 12.75 | - | 5.94:1 | 5.90:1 | 1.06:1 | 4.5:1 |
| `corner name` | 12.75 | Bold | 9.46:1 | 9.74:1 | 1.00:1 | 4.5:1 |
| `corner distance` | 14.25 | Bold | 7.51:1 | 7.65:1 | 1.02:1 | 4.5:1 |
| `corner speed` | 14.25 | Bold | 6.22:1 | 8.31:1 | 1.34:1 | 4.5:1 |
| `delta label` | 7.875 | - | 11.68:1 | 9.24:1 | 1.26:1 | 4.5:1 |
| `delta` | 22.5 | Bold | 7.74:1 | 8.19:1 | 1.06:1 | 3:1 |
| `brake label` | 7.875 | - | 9.29:1 | 7.68:1 | 1.17:1 | 4.5:1 |
| `brake distance` | 11.25 | Bold | 5.80:1 | 8.07:1 | 1.42:1 | 4.5:1 |
| `speed` | 48 | Bold | 9.08:1 | 9.17:1 | 1.01:1 | 3:1 |
| `gear` | 48 | Bold | 6.85:1 | 11.20:1 | 1.64:1 | 3:1 |
| `gear cue` | 16.5 | Bold | 10.75:1 | 1.65:1 | 6.53:1 | 4.5:1 |
| `corner arrow` | 12.75 | - | 5.94:1 | 5.90:1 | 1.06:1 | 4.5:1 |
| `corner name` | 12.75 | Bold | 9.46:1 | 9.74:1 | 1.00:1 | 4.5:1 |
| `corner distance` | 14.25 | Bold | 7.51:1 | 7.65:1 | 1.02:1 | 4.5:1 |
| `corner speed` | 14.25 | Bold | 6.22:1 | 8.31:1 | 1.34:1 | 4.5:1 |
| `delta label` | 7.875 | - | 11.68:1 | 9.24:1 | 1.26:1 | 4.5:1 |
| `delta` | 22.5 | Bold | 7.74:1 | 8.19:1 | 1.06:1 | 3:1 |
| `brake label` | 7.875 | - | 9.29:1 | 7.68:1 | 1.17:1 | 4.5:1 |
| `brake distance` | 11.25 | Bold | 5.80:1 | 8.07:1 | 1.42:1 | 4.5:1 |
| `speed` | 48 | Bold | 8.16:1 | 8.14:1 | 1.00:1 | 3:1 |
| `gear` | 48 | Bold | 7.16:1 | 7.43:1 | 1.04:1 | 3:1 |
| `gear cue` | 16.5 | Bold | 10.75:1 | 1.65:1 | 6.53:1 | 4.5:1 |
| `corner arrow` | 12.75 | - | 5.94:1 | 5.90:1 | 1.06:1 | 4.5:1 |
| `corner name` | 12.75 | Bold | 9.46:1 | 9.74:1 | 1.00:1 | 4.5:1 |
| `corner distance` | 14.25 | Bold | 7.51:1 | 7.65:1 | 1.02:1 | 4.5:1 |
| `corner speed` | 14.25 | Bold | 6.22:1 | 8.31:1 | 1.34:1 | 4.5:1 |
| `delta label` | 7.875 | - | 11.68:1 | 9.24:1 | 1.26:1 | 4.5:1 |
| `delta` | 22.5 | Bold | 7.74:1 | 8.19:1 | 1.06:1 | 3:1 |
| `brake label` | 7.875 | - | 9.29:1 | 7.68:1 | 1.17:1 | 4.5:1 |
| `brake distance` | 11.25 | Bold | 5.80:1 | 8.07:1 | 1.42:1 | 4.5:1 |
| `state` | 9 | - | 7.47:1 | 5.58:1 | 1.11:1 | 4.5:1 |

## Sim Coach overlay, over the dark backdrop

| run | size | weight | text : outline | outline : backdrop | text : backdrop | needs |
|---|---|---|---|---|---|---|
| `speed` | 48 | Bold | 13.55:1 | 1.33:1 | 10.00:1 | 3:1 |
| `gear` | 48 | Bold | 13.47:1 | 1.29:1 | 10.42:1 | 3:1 |
| `gear cue` | 16.5 | Bold | 11.09:1 | 1.30:1 | 8.53:1 | 4.5:1 |
| `corner arrow` | 12.75 | - | 13.07:1 | 1.29:1 | 10.10:1 | 4.5:1 |
| `corner name` | 12.75 | Bold | 13.51:1 | 1.33:1 | 10.26:1 | 4.5:1 |
| `corner distance` | 14.25 | Bold | 12.68:1 | 1.28:1 | 9.81:1 | 4.5:1 |
| `corner speed` | 14.25 | Bold | 10.24:1 | 1.30:1 | 7.87:1 | 4.5:1 |
| `delta label` | 7.875 | - | 17.57:1 | 1.29:1 | 12.33:1 | 4.5:1 |
| `delta` | 22.5 | Bold | 13.25:1 | 1.30:1 | 10.21:1 | 3:1 |
| `brake label` | 7.875 | - | 16.64:1 | 1.35:1 | 13.18:1 | 4.5:1 |
| `brake distance` | 11.25 | Bold | 10.38:1 | 1.30:1 | 8.01:1 | 4.5:1 |
| `speed` | 48 | Bold | 13.55:1 | 1.33:1 | 10.00:1 | 3:1 |
| `gear` | 48 | Bold | 13.47:1 | 1.29:1 | 10.42:1 | 3:1 |
| `pit name` | 12.75 | - | 13.04:1 | 1.34:1 | 10.10:1 | 4.5:1 |
| `pit limiter` | 12.75 | Bold | 8.66:1 | 1.32:1 | 6.58:1 | 4.5:1 |
| `speed` | 48 | Bold | 13.55:1 | 1.33:1 | 10.00:1 | 3:1 |
| `gear` | 48 | Bold | 13.47:1 | 1.29:1 | 10.42:1 | 3:1 |
| `pit name` | 12.75 | - | 13.04:1 | 1.34:1 | 10.10:1 | 4.5:1 |
| `pit limiter` | 12.75 | Bold | 11.13:1 | 1.31:1 | 8.47:1 | 4.5:1 |
| `speed` | 48 | Bold | 13.55:1 | 1.33:1 | 10.00:1 | 3:1 |
| `gear` | 48 | Bold | 8.63:1 | 1.29:1 | 6.67:1 | 3:1 |
| `gear cue` | 16.5 | Bold | 11.09:1 | 1.30:1 | 8.53:1 | 4.5:1 |
| `corner arrow` | 12.75 | - | 13.07:1 | 1.29:1 | 10.10:1 | 4.5:1 |
| `corner name` | 12.75 | Bold | 13.51:1 | 1.33:1 | 10.26:1 | 4.5:1 |
| `corner distance` | 14.25 | Bold | 12.68:1 | 1.28:1 | 9.81:1 | 4.5:1 |
| `corner speed` | 14.25 | Bold | 10.24:1 | 1.30:1 | 7.87:1 | 4.5:1 |
| `delta label` | 7.875 | - | 17.57:1 | 1.29:1 | 12.33:1 | 4.5:1 |
| `delta` | 22.5 | Bold | 13.25:1 | 1.30:1 | 10.21:1 | 3:1 |
| `brake label` | 7.875 | - | 16.64:1 | 1.35:1 | 13.18:1 | 4.5:1 |
| `brake distance` | 11.25 | Bold | 10.38:1 | 1.30:1 | 8.01:1 | 4.5:1 |
| `speed` | 48 | Bold | 13.51:1 | 1.47:1 | 10.19:1 | 3:1 |
| `gear` | 48 | Bold | 8.70:1 | 1.31:1 | 6.63:1 | 3:1 |
| `gear cue` | 16.5 | Bold | 11.09:1 | 1.30:1 | 8.53:1 | 4.5:1 |
| `corner arrow` | 12.75 | - | 13.07:1 | 1.29:1 | 10.10:1 | 4.5:1 |
| `corner name` | 12.75 | Bold | 13.51:1 | 1.33:1 | 10.26:1 | 4.5:1 |
| `corner distance` | 14.25 | Bold | 12.68:1 | 1.28:1 | 9.81:1 | 4.5:1 |
| `corner speed` | 14.25 | Bold | 10.24:1 | 1.30:1 | 7.87:1 | 4.5:1 |
| `delta label` | 7.875 | - | 17.57:1 | 1.29:1 | 12.33:1 | 4.5:1 |
| `delta` | 22.5 | Bold | 13.25:1 | 1.30:1 | 10.21:1 | 3:1 |
| `brake label` | 7.875 | - | 16.64:1 | 1.35:1 | 13.18:1 | 4.5:1 |
| `brake distance` | 11.25 | Bold | 10.38:1 | 1.30:1 | 8.01:1 | 4.5:1 |
| `speed` | 48 | Bold | 13.55:1 | 1.33:1 | 10.00:1 | 3:1 |
| `gear` | 48 | Bold | 13.47:1 | 1.29:1 | 10.42:1 | 3:1 |
| `gear cue` | 16.5 | Bold | 11.09:1 | 1.30:1 | 8.53:1 | 4.5:1 |
| `corner arrow` | 12.75 | - | 13.07:1 | 1.29:1 | 10.10:1 | 4.5:1 |
| `corner name` | 12.75 | Bold | 13.51:1 | 1.33:1 | 10.26:1 | 4.5:1 |
| `corner distance` | 14.25 | Bold | 12.68:1 | 1.28:1 | 9.81:1 | 4.5:1 |
| `corner speed` | 14.25 | Bold | 10.24:1 | 1.30:1 | 7.87:1 | 4.5:1 |
| `delta label` | 7.875 | - | 17.57:1 | 1.29:1 | 12.33:1 | 4.5:1 |
| `delta` | 22.5 | Bold | 13.25:1 | 1.30:1 | 10.21:1 | 3:1 |
| `brake label` | 7.875 | - | 16.64:1 | 1.35:1 | 13.18:1 | 4.5:1 |
| `brake distance` | 11.25 | Bold | 10.38:1 | 1.30:1 | 8.01:1 | 4.5:1 |
| `state` | 9 | - | 11.97:1 | 1.32:1 | 9.24:1 | 4.5:1 |

## Sim Coach overlay-2, over the bright backdrop

| run | size | weight | text : outline | outline : backdrop | text : backdrop | needs |
|---|---|---|---|---|---|---|
| `gear cue` | 13.5 | Bold | 10.70:1 | 1.67:1 | 6.43:1 | 4.5:1 |
| `corner arrow` | 15 | - | 4.99:1 | 5.19:1 | 1.04:1 | 4.5:1 |
| `corner name` | 15 | Bold | 9.11:1 | 9.09:1 | 1.00:1 | 4.5:1 |
| `corner distance` | 18 | Bold | 9.11:1 | 9.59:1 | 1.05:1 | 4.5:1 |
| `corner speed` | 18 | Bold | 6.33:1 | 8.34:1 | 1.32:1 | 4.5:1 |
| `delta label` | 7.875 | - | 11.65:1 | 9.29:1 | 1.25:1 | 4.5:1 |
| `delta` | 28.5 | Bold | 8.87:1 | 9.19:1 | 1.04:1 | 3:1 |
| `brake label` | 7.875 | - | 9.31:1 | 7.20:1 | 1.29:1 | 4.5:1 |
| `brake distance` | 25.5 | Bold | 6.80:1 | 8.57:1 | 1.26:1 | 3:1 |
| `pit name` | 15 | - | 7.68:1 | 8.08:1 | 1.05:1 | 4.5:1 |
| `pit limiter` | 13.5 | Bold | 6.16:1 | 9.74:1 | 1.58:1 | 4.5:1 |
| `pit name` | 15 | - | 7.68:1 | 8.08:1 | 1.05:1 | 4.5:1 |
| `pit limiter` | 13.5 | Bold | 7.75:1 | 9.44:1 | 1.21:1 | 4.5:1 |
| `gear cue` | 13.5 | Bold | 10.70:1 | 1.67:1 | 6.43:1 | 4.5:1 |
| `corner arrow` | 15 | - | 4.99:1 | 5.19:1 | 1.04:1 | 4.5:1 |
| `corner name` | 15 | Bold | 9.11:1 | 9.09:1 | 1.00:1 | 4.5:1 |
| `corner distance` | 18 | Bold | 9.11:1 | 9.59:1 | 1.05:1 | 4.5:1 |
| `corner speed` | 18 | Bold | 6.33:1 | 8.34:1 | 1.32:1 | 4.5:1 |
| `delta label` | 7.875 | - | 11.65:1 | 9.29:1 | 1.25:1 | 4.5:1 |
| `delta` | 28.5 | Bold | 8.87:1 | 9.19:1 | 1.04:1 | 3:1 |
| `brake label` | 7.875 | - | 9.31:1 | 7.20:1 | 1.29:1 | 4.5:1 |
| `brake distance` | 25.5 | Bold | 6.80:1 | 8.57:1 | 1.26:1 | 3:1 |
| `gear cue` | 13.5 | Bold | 10.70:1 | 1.67:1 | 6.43:1 | 4.5:1 |
| `corner arrow` | 15 | - | 4.99:1 | 5.19:1 | 1.04:1 | 4.5:1 |
| `corner name` | 15 | Bold | 9.11:1 | 9.09:1 | 1.00:1 | 4.5:1 |
| `corner distance` | 18 | Bold | 9.11:1 | 9.59:1 | 1.05:1 | 4.5:1 |
| `corner speed` | 18 | Bold | 6.33:1 | 8.34:1 | 1.32:1 | 4.5:1 |
| `delta label` | 7.875 | - | 11.65:1 | 9.29:1 | 1.25:1 | 4.5:1 |
| `delta` | 28.5 | Bold | 8.87:1 | 9.19:1 | 1.04:1 | 3:1 |
| `brake label` | 7.875 | - | 9.31:1 | 7.20:1 | 1.29:1 | 4.5:1 |
| `brake distance` | 25.5 | Bold | 6.80:1 | 8.57:1 | 1.26:1 | 3:1 |
| `gear cue` | 13.5 | Bold | 10.70:1 | 1.67:1 | 6.43:1 | 4.5:1 |
| `corner arrow` | 15 | - | 4.99:1 | 5.19:1 | 1.04:1 | 4.5:1 |
| `corner name` | 15 | Bold | 9.11:1 | 9.09:1 | 1.00:1 | 4.5:1 |
| `corner distance` | 18 | Bold | 9.11:1 | 9.59:1 | 1.05:1 | 4.5:1 |
| `corner speed` | 18 | Bold | 6.33:1 | 8.34:1 | 1.32:1 | 4.5:1 |
| `delta label` | 7.875 | - | 11.65:1 | 9.29:1 | 1.25:1 | 4.5:1 |
| `delta` | 28.5 | Bold | 8.87:1 | 9.19:1 | 1.04:1 | 3:1 |
| `brake label` | 7.875 | - | 9.31:1 | 7.20:1 | 1.29:1 | 4.5:1 |
| `brake distance` | 25.5 | Bold | 6.80:1 | 8.57:1 | 1.26:1 | 3:1 |
| `state` | 9.75 | - | 7.24:1 | 7.82:1 | 1.08:1 | 4.5:1 |

## Sim Coach overlay-2, over the dark backdrop

| run | size | weight | text : outline | outline : backdrop | text : backdrop | needs |
|---|---|---|---|---|---|---|
| `gear cue` | 13.5 | Bold | 11.00:1 | 1.31:1 | 8.40:1 | 4.5:1 |
| `corner arrow` | 15 | - | 12.83:1 | 1.26:1 | 10.22:1 | 4.5:1 |
| `corner name` | 15 | Bold | 13.47:1 | 1.33:1 | 10.26:1 | 4.5:1 |
| `corner distance` | 18 | Bold | 13.40:1 | 1.31:1 | 10.21:1 | 4.5:1 |
| `corner speed` | 18 | Bold | 10.41:1 | 1.30:1 | 8.01:1 | 4.5:1 |
| `delta label` | 7.875 | - | 17.51:1 | 1.31:1 | 13.36:1 | 4.5:1 |
| `delta` | 28.5 | Bold | 13.43:1 | 1.31:1 | 10.31:1 | 3:1 |
| `brake label` | 7.875 | - | 16.78:1 | 1.29:1 | 12.97:1 | 4.5:1 |
| `brake distance` | 25.5 | Bold | 11.05:1 | 1.30:1 | 8.50:1 | 3:1 |
| `pit name` | 15 | - | 12.96:1 | 1.30:1 | 9.94:1 | 4.5:1 |
| `pit limiter` | 13.5 | Bold | 8.50:1 | 1.32:1 | 6.11:1 | 4.5:1 |
| `pit name` | 15 | - | 12.96:1 | 1.30:1 | 9.94:1 | 4.5:1 |
| `pit limiter` | 13.5 | Bold | 10.98:1 | 1.35:1 | 8.27:1 | 4.5:1 |
| `gear cue` | 13.5 | Bold | 11.00:1 | 1.31:1 | 8.40:1 | 4.5:1 |
| `corner arrow` | 15 | - | 12.83:1 | 1.26:1 | 10.22:1 | 4.5:1 |
| `corner name` | 15 | Bold | 13.47:1 | 1.33:1 | 10.26:1 | 4.5:1 |
| `corner distance` | 18 | Bold | 13.40:1 | 1.31:1 | 10.21:1 | 4.5:1 |
| `corner speed` | 18 | Bold | 10.41:1 | 1.30:1 | 8.01:1 | 4.5:1 |
| `delta label` | 7.875 | - | 17.51:1 | 1.31:1 | 13.36:1 | 4.5:1 |
| `delta` | 28.5 | Bold | 13.43:1 | 1.31:1 | 10.31:1 | 3:1 |
| `brake label` | 7.875 | - | 16.78:1 | 1.29:1 | 12.97:1 | 4.5:1 |
| `brake distance` | 25.5 | Bold | 11.05:1 | 1.30:1 | 8.50:1 | 3:1 |
| `gear cue` | 13.5 | Bold | 11.00:1 | 1.31:1 | 8.40:1 | 4.5:1 |
| `corner arrow` | 15 | - | 12.83:1 | 1.26:1 | 10.22:1 | 4.5:1 |
| `corner name` | 15 | Bold | 13.47:1 | 1.33:1 | 10.26:1 | 4.5:1 |
| `corner distance` | 18 | Bold | 13.40:1 | 1.31:1 | 10.21:1 | 4.5:1 |
| `corner speed` | 18 | Bold | 10.41:1 | 1.30:1 | 8.01:1 | 4.5:1 |
| `delta label` | 7.875 | - | 17.51:1 | 1.31:1 | 13.36:1 | 4.5:1 |
| `delta` | 28.5 | Bold | 13.43:1 | 1.31:1 | 10.31:1 | 3:1 |
| `brake label` | 7.875 | - | 16.78:1 | 1.29:1 | 12.97:1 | 4.5:1 |
| `brake distance` | 25.5 | Bold | 11.05:1 | 1.30:1 | 8.50:1 | 3:1 |
| `gear cue` | 13.5 | Bold | 11.00:1 | 1.31:1 | 8.40:1 | 4.5:1 |
| `corner arrow` | 15 | - | 12.83:1 | 1.26:1 | 10.22:1 | 4.5:1 |
| `corner name` | 15 | Bold | 13.47:1 | 1.33:1 | 10.26:1 | 4.5:1 |
| `corner distance` | 18 | Bold | 13.40:1 | 1.31:1 | 10.21:1 | 4.5:1 |
| `corner speed` | 18 | Bold | 10.41:1 | 1.30:1 | 8.01:1 | 4.5:1 |
| `delta label` | 7.875 | - | 17.51:1 | 1.31:1 | 13.36:1 | 4.5:1 |
| `delta` | 28.5 | Bold | 13.43:1 | 1.31:1 | 10.31:1 | 3:1 |
| `brake label` | 7.875 | - | 16.78:1 | 1.29:1 | 12.97:1 | 4.5:1 |
| `brake distance` | 25.5 | Bold | 11.05:1 | 1.30:1 | 8.50:1 | 3:1 |
| `state` | 9.75 | - | 12.37:1 | 1.32:1 | 9.61:1 | 4.5:1 |
