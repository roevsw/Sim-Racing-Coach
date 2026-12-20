# What the overlay's text is worth over the track

Written by `python -m tools.overlay.contrast`; the two backdrops and the method are
described at the top of `tools/overlay/contrast.py`. Every number below was measured,
not chosen.

The faces the runs were drawn with, resolved by `tools/overlay/render.py`:

* Consolas Regular: consola.ttf (Consolas) from %WINDIR%\Fonts — SimHub's own face
* Consolas Bold: consolab.ttf (Consolas Bold) from %WINDIR%\Fonts — SimHub's own face
* Segoe UI Regular: segoeui.ttf (Segoe UI) from %WINDIR%\Fonts — SimHub's own face
* Segoe UI Bold: segoeuib.ttf (Segoe UI Bold) from %WINDIR%\Fonts — SimHub's own face

* runs measured: **118** (the corner card, 6 frames of a drive,
  two backdrops)
* lowest text : outline: **4.45:1** (`gear` in Sim Coach overlay, over bright)
* lowest outline : backdrop: **1.22:1** (`delta label`, over dark)
* runs under the ratio WCAG asks of them: **0**
* the words against the dark track with no outline at all: **6.48:1** at the lowest, so on a dark track the rim is not needed and is not what is seen
* the words against the bright frame with no outline at all: **1.00:1** at the lowest — which is what the outline above recovers

## Sim Coach overlay, over the bright backdrop

| run | size | weight | text : outline | outline : backdrop | text : backdrop | needs |
|---|---|---|---|---|---|---|
| `speed` | 48 | Bold | 8.85:1 | 8.83:1 | 1.00:1 | 3:1 |
| `gear` | 48 | Bold | 8.13:1 | 8.41:1 | 1.03:1 | 3:1 |
| `gear cue` | 16.5 | Bold | 10.73:1 | 1.67:1 | 6.43:1 | 4.5:1 |
| `corner arrow` | 12.75 | - | 8.09:1 | 7.94:1 | 1.07:1 | 4.5:1 |
| `corner name` | 12.75 | Bold | 10.69:1 | 11.12:1 | 1.01:1 | 4.5:1 |
| `corner distance` | 14.25 | Bold | 7.94:1 | 8.34:1 | 1.05:1 | 4.5:1 |
| `corner speed` | 14.25 | Bold | 7.13:1 | 9.67:1 | 1.36:1 | 4.5:1 |
| `delta label` | 7.875 | - | 5.63:1 | 4.83:1 | 1.14:1 | 4.5:1 |
| `delta` | 22.5 | Bold | 7.80:1 | 8.32:1 | 1.07:1 | 3:1 |
| `target label` | 7.875 | - | 5.20:1 | 4.76:1 | 1.07:1 | 4.5:1 |
| `target gap` | 14.25 | Bold | 8.03:1 | 9.10:1 | 1.13:1 | 4.5:1 |
| `brake distance` | 11.25 | Bold | 5.66:1 | 7.53:1 | 1.33:1 | 4.5:1 |
| `speed` | 48 | Bold | 8.85:1 | 8.83:1 | 1.00:1 | 3:1 |
| `gear` | 48 | Bold | 8.13:1 | 8.41:1 | 1.03:1 | 3:1 |
| `target label` | 7.875 | - | 5.20:1 | 4.76:1 | 1.07:1 | 4.5:1 |
| `target gap` | 14.25 | Bold | 8.03:1 | 9.10:1 | 1.13:1 | 4.5:1 |
| `pit name` | 12.75 | - | 10.95:1 | 5.77:1 | 7.55:1 | 4.5:1 |
| `pit limiter` | 12.75 | Bold | 7.93:1 | 5.66:1 | 2.65:1 | 4.5:1 |
| `speed` | 48 | Bold | 8.85:1 | 8.83:1 | 1.00:1 | 3:1 |
| `gear` | 48 | Bold | 8.13:1 | 8.41:1 | 1.03:1 | 3:1 |
| `target label` | 7.875 | - | 5.20:1 | 4.76:1 | 1.07:1 | 4.5:1 |
| `target gap` | 14.25 | Bold | 8.03:1 | 9.10:1 | 1.13:1 | 4.5:1 |
| `pit name` | 12.75 | - | 10.95:1 | 5.77:1 | 7.55:1 | 4.5:1 |
| `pit limiter` | 12.75 | Bold | 10.06:1 | 5.64:1 | 3.62:1 | 4.5:1 |
| `speed` | 48 | Bold | 8.85:1 | 8.83:1 | 1.00:1 | 3:1 |
| `gear` | 48 | Bold | 5.17:1 | 8.42:1 | 1.63:1 | 3:1 |
| `gear cue` | 16.5 | Bold | 10.73:1 | 1.67:1 | 6.43:1 | 4.5:1 |
| `corner arrow` | 12.75 | - | 8.09:1 | 7.94:1 | 1.07:1 | 4.5:1 |
| `corner name` | 12.75 | Bold | 10.69:1 | 11.12:1 | 1.01:1 | 4.5:1 |
| `corner distance` | 14.25 | Bold | 7.94:1 | 8.34:1 | 1.05:1 | 4.5:1 |
| `corner speed` | 14.25 | Bold | 7.13:1 | 9.67:1 | 1.36:1 | 4.5:1 |
| `delta label` | 7.875 | - | 5.63:1 | 4.83:1 | 1.14:1 | 4.5:1 |
| `delta` | 22.5 | Bold | 7.80:1 | 8.32:1 | 1.07:1 | 3:1 |
| `target label` | 7.875 | - | 5.20:1 | 4.76:1 | 1.07:1 | 4.5:1 |
| `target gap` | 14.25 | Bold | 8.03:1 | 9.10:1 | 1.13:1 | 4.5:1 |
| `brake distance` | 11.25 | Bold | 5.66:1 | 7.53:1 | 1.33:1 | 4.5:1 |
| `speed` | 48 | Bold | 8.79:1 | 8.77:1 | 1.00:1 | 3:1 |
| `gear` | 48 | Bold | 4.45:1 | 7.30:1 | 1.64:1 | 3:1 |
| `gear cue` | 16.5 | Bold | 10.73:1 | 1.67:1 | 6.43:1 | 4.5:1 |
| `corner arrow` | 12.75 | - | 8.09:1 | 7.94:1 | 1.07:1 | 4.5:1 |
| `corner name` | 12.75 | Bold | 10.69:1 | 11.12:1 | 1.01:1 | 4.5:1 |
| `corner distance` | 14.25 | Bold | 7.94:1 | 8.34:1 | 1.05:1 | 4.5:1 |
| `corner speed` | 14.25 | Bold | 7.13:1 | 9.67:1 | 1.36:1 | 4.5:1 |
| `delta label` | 7.875 | - | 5.63:1 | 4.83:1 | 1.14:1 | 4.5:1 |
| `delta` | 22.5 | Bold | 7.80:1 | 8.32:1 | 1.07:1 | 3:1 |
| `target label` | 7.875 | - | 5.20:1 | 4.76:1 | 1.07:1 | 4.5:1 |
| `target gap` | 14.25 | Bold | 8.03:1 | 9.10:1 | 1.13:1 | 4.5:1 |
| `brake distance` | 11.25 | Bold | 5.66:1 | 7.53:1 | 1.33:1 | 4.5:1 |
| `speed` | 48 | Bold | 8.85:1 | 8.83:1 | 1.00:1 | 3:1 |
| `gear` | 48 | Bold | 8.13:1 | 8.41:1 | 1.03:1 | 3:1 |
| `gear cue` | 16.5 | Bold | 10.73:1 | 1.67:1 | 6.43:1 | 4.5:1 |
| `corner arrow` | 12.75 | - | 8.09:1 | 7.94:1 | 1.07:1 | 4.5:1 |
| `corner name` | 12.75 | Bold | 10.69:1 | 11.12:1 | 1.01:1 | 4.5:1 |
| `corner distance` | 14.25 | Bold | 7.94:1 | 8.34:1 | 1.05:1 | 4.5:1 |
| `corner speed` | 14.25 | Bold | 7.13:1 | 9.67:1 | 1.36:1 | 4.5:1 |
| `delta label` | 7.875 | - | 5.63:1 | 4.83:1 | 1.14:1 | 4.5:1 |
| `delta` | 22.5 | Bold | 7.80:1 | 8.32:1 | 1.07:1 | 3:1 |
| `brake distance` | 11.25 | Bold | 5.66:1 | 7.53:1 | 1.33:1 | 4.5:1 |
| `state` | 9 | - | 6.42:1 | 7.31:1 | 1.14:1 | 4.5:1 |

## Sim Coach overlay, over the dark backdrop

| run | size | weight | text : outline | outline : backdrop | text : backdrop | needs |
|---|---|---|---|---|---|---|
| `speed` | 48 | Bold | 13.58:1 | 1.35:1 | 9.96:1 | 3:1 |
| `gear` | 48 | Bold | 13.62:1 | 1.31:1 | 10.42:1 | 3:1 |
| `gear cue` | 16.5 | Bold | 11.00:1 | 1.31:1 | 8.40:1 | 4.5:1 |
| `corner arrow` | 12.75 | - | 13.47:1 | 1.31:1 | 10.27:1 | 4.5:1 |
| `corner name` | 12.75 | Bold | 13.26:1 | 1.33:1 | 10.12:1 | 4.5:1 |
| `corner distance` | 14.25 | Bold | 12.30:1 | 1.30:1 | 9.47:1 | 4.5:1 |
| `corner speed` | 14.25 | Bold | 10.12:1 | 1.31:1 | 7.72:1 | 4.5:1 |
| `delta label` | 7.875 | - | 14.19:1 | 1.22:1 | 11.86:1 | 4.5:1 |
| `delta` | 22.5 | Bold | 13.11:1 | 1.30:1 | 10.10:1 | 3:1 |
| `target label` | 7.875 | - | 14.19:1 | 1.24:1 | 11.44:1 | 4.5:1 |
| `target gap` | 14.25 | Bold | 13.05:1 | 1.30:1 | 10.02:1 | 4.5:1 |
| `brake distance` | 11.25 | Bold | 10.36:1 | 1.29:1 | 8.02:1 | 4.5:1 |
| `speed` | 48 | Bold | 13.58:1 | 1.35:1 | 9.96:1 | 3:1 |
| `gear` | 48 | Bold | 13.62:1 | 1.31:1 | 10.42:1 | 3:1 |
| `target label` | 7.875 | - | 14.19:1 | 1.24:1 | 11.44:1 | 4.5:1 |
| `target gap` | 14.25 | Bold | 13.05:1 | 1.30:1 | 10.02:1 | 4.5:1 |
| `pit name` | 12.75 | - | 12.77:1 | 1.47:1 | 9.88:1 | 4.5:1 |
| `pit limiter` | 12.75 | Bold | 8.51:1 | 1.31:1 | 6.48:1 | 4.5:1 |
| `speed` | 48 | Bold | 13.58:1 | 1.35:1 | 9.96:1 | 3:1 |
| `gear` | 48 | Bold | 13.62:1 | 1.31:1 | 10.42:1 | 3:1 |
| `target label` | 7.875 | - | 14.19:1 | 1.24:1 | 11.44:1 | 4.5:1 |
| `target gap` | 14.25 | Bold | 13.05:1 | 1.30:1 | 10.02:1 | 4.5:1 |
| `pit name` | 12.75 | - | 12.77:1 | 1.47:1 | 9.88:1 | 4.5:1 |
| `pit limiter` | 12.75 | Bold | 10.95:1 | 1.31:1 | 8.35:1 | 4.5:1 |
| `speed` | 48 | Bold | 13.58:1 | 1.35:1 | 9.96:1 | 3:1 |
| `gear` | 48 | Bold | 8.72:1 | 1.31:1 | 6.67:1 | 3:1 |
| `gear cue` | 16.5 | Bold | 11.00:1 | 1.31:1 | 8.40:1 | 4.5:1 |
| `corner arrow` | 12.75 | - | 13.47:1 | 1.31:1 | 10.27:1 | 4.5:1 |
| `corner name` | 12.75 | Bold | 13.26:1 | 1.33:1 | 10.12:1 | 4.5:1 |
| `corner distance` | 14.25 | Bold | 12.30:1 | 1.30:1 | 9.47:1 | 4.5:1 |
| `corner speed` | 14.25 | Bold | 10.12:1 | 1.31:1 | 7.72:1 | 4.5:1 |
| `delta label` | 7.875 | - | 14.19:1 | 1.22:1 | 11.86:1 | 4.5:1 |
| `delta` | 22.5 | Bold | 13.11:1 | 1.30:1 | 10.10:1 | 3:1 |
| `target label` | 7.875 | - | 14.19:1 | 1.24:1 | 11.44:1 | 4.5:1 |
| `target gap` | 14.25 | Bold | 13.05:1 | 1.30:1 | 10.02:1 | 4.5:1 |
| `brake distance` | 11.25 | Bold | 10.36:1 | 1.29:1 | 8.02:1 | 4.5:1 |
| `speed` | 48 | Bold | 13.54:1 | 1.32:1 | 10.26:1 | 3:1 |
| `gear` | 48 | Bold | 8.55:1 | 1.29:1 | 6.61:1 | 3:1 |
| `gear cue` | 16.5 | Bold | 11.00:1 | 1.31:1 | 8.40:1 | 4.5:1 |
| `corner arrow` | 12.75 | - | 13.47:1 | 1.31:1 | 10.27:1 | 4.5:1 |
| `corner name` | 12.75 | Bold | 13.26:1 | 1.33:1 | 10.12:1 | 4.5:1 |
| `corner distance` | 14.25 | Bold | 12.30:1 | 1.30:1 | 9.47:1 | 4.5:1 |
| `corner speed` | 14.25 | Bold | 10.12:1 | 1.31:1 | 7.72:1 | 4.5:1 |
| `delta label` | 7.875 | - | 14.19:1 | 1.22:1 | 11.86:1 | 4.5:1 |
| `delta` | 22.5 | Bold | 13.11:1 | 1.30:1 | 10.10:1 | 3:1 |
| `target label` | 7.875 | - | 14.19:1 | 1.24:1 | 11.44:1 | 4.5:1 |
| `target gap` | 14.25 | Bold | 13.05:1 | 1.30:1 | 10.02:1 | 4.5:1 |
| `brake distance` | 11.25 | Bold | 10.36:1 | 1.29:1 | 8.02:1 | 4.5:1 |
| `speed` | 48 | Bold | 13.58:1 | 1.35:1 | 9.96:1 | 3:1 |
| `gear` | 48 | Bold | 13.62:1 | 1.31:1 | 10.42:1 | 3:1 |
| `gear cue` | 16.5 | Bold | 11.00:1 | 1.31:1 | 8.40:1 | 4.5:1 |
| `corner arrow` | 12.75 | - | 13.47:1 | 1.31:1 | 10.27:1 | 4.5:1 |
| `corner name` | 12.75 | Bold | 13.26:1 | 1.33:1 | 10.12:1 | 4.5:1 |
| `corner distance` | 14.25 | Bold | 12.30:1 | 1.30:1 | 9.47:1 | 4.5:1 |
| `corner speed` | 14.25 | Bold | 10.12:1 | 1.31:1 | 7.72:1 | 4.5:1 |
| `delta label` | 7.875 | - | 14.19:1 | 1.22:1 | 11.86:1 | 4.5:1 |
| `delta` | 22.5 | Bold | 13.11:1 | 1.30:1 | 10.10:1 | 3:1 |
| `brake distance` | 11.25 | Bold | 10.36:1 | 1.29:1 | 8.02:1 | 4.5:1 |
| `state` | 9 | - | 12.15:1 | 1.33:1 | 8.92:1 | 4.5:1 |
