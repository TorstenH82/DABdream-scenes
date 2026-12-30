# DABdream+ scene guide

How to write your own visualization scene for the Android radio app **DABdream+**.

A scene is a single text file with the extension `.dds`. It contains a fragment shader in GLSL,
similar to those on Shadertoy, and draws a picture that moves with the music.

## Quick start

1. Copy the first example from section 8 into a text file and name it `MyScene.dds`.
2. Copy the file to your device.
3. In DABdream+ open **Settings → Scene Catalog**, select **Custom scene** (last in the list) and
   tap **Import…**, then choose the file. Importing needs **DABdream+ Premium**.
4. The app tests the scene and switches it on. Play a station to see it move.
5. Change something, then import the file again with **Replace…**.

Good to know:

- There is one custom scene at a time. A new import replaces the previous one, so keep your files.
- If the scene has a mistake, the app shows **Error importing scene** with the message of the
  graphics driver, usually with the line number. The previous scene stays.
- Graphics drivers differ: a scene that works on your phone can fail or look different on a head
  unit. Test it where you want to use it.
- **With an AI assistant:** give it this file and describe the scene you want. If the import
  fails, send it the error message.
- Scenes are meant to entertain passengers. Don't use one that distracts you while driving.

## Contents

| Section | Topic |
|---|---|
| 1 – 2 | Platform and all inputs at a glance |
| 3 – 4 | Sound: spectrum, waveform, peak hold |
| 4b | Embedded images |
| 4c – 4d3 | Slideshow position, colours, station switch |
| 4e – 4g | Full-range spectrum, dark / light theme, channel levels |
| 4h – 4i | Previous frame (trails, scrolling), dot-matrix look, render scale |
| 5 – 7 | Output, language rules, good practice |
| 8 | Two complete examples |

---

## 1. Platform

| Item | Value |
|---|---|
| API | OpenGL ES 2.0 |
| Shader language | GLSL ES 1.00 (`texture2D`, `gl_FragColor`, no `#version` line) |
| Shader type | Fragment shader only; the vertex shader is fixed (full-screen quad) |
| Frame rate | ~30 fps, a frame is drawn only when new audio data has arrived |
| Output surface | Transparent `TextureView` drawn over the app UI (alpha matters) |

A precision statement is required. Recommended header:

```glsl
#ifdef GL_FRAGMENT_PRECISION_HIGH
precision highp float;
#else
precision mediump float;
#endif
```

---

## 2. Inputs

Declare only what you use. Unused or undeclared uniforms are harmless.

```glsl
varying mediump vec2 fragCoord;        // normalized screen position
uniform mediump vec3 iResolution;      // view size in pixels
uniform float        iTime;            // seconds
uniform int          iFrame;           // frame counter
uniform sampler2D    iChannel0;        // audio: FFT + waveform
uniform sampler2D    iChannel1;        // FFT peak hold
uniform sampler2D    iChannel2;        // optional embedded image (see 4b), up to iChannel7
uniform vec3         iChannelResolution[3];   // [2] = embedded image size in pixels
uniform vec4         iSlideshow;       // slideshow rectangle over the view (see 4c)
uniform vec3         iAccent;          // main colour of slideshow / station logo (see 4d)
uniform float        iDarkTheme;       // app theme: 1 = dark, 0 = light (see 4f)
uniform vec3         iThemeColor;      // theme colour chosen in the settings (see 4d2)
uniform vec4         iLevels;          // channel levels: needleL, needleR, peakL, peakR (see 4g)
uniform vec4         iBands[8];        // 32 full-range spectrum bands, 30 Hz ... 20 kHz (see 4e)
uniform vec4         iBandsPeak[8];    // their peak hold (see 4e)
uniform float        iTimeDelta;       // seconds since the previous frame
uniform float        iStationTime;     // seconds since the station changed (see 4d3)
// only with a "@feedback" block (see 4h):
varying vec2         fbCoord;          // where to read the previous frame for this pixel
uniform sampler2D    iFeedback;        // the previous frame
uniform float        iScroll;          // whole pixels scrolled this frame
```

### `fragCoord` (varying, vec2)

- **Already normalized**: `0.0 … 1.0` in both axes.
- `(0,0)` = bottom-left, `(1,1)` = top-right.
- This is **not** Shadertoy's pixel `fragCoord`. For pixels use `fragCoord * iResolution.xy`.
- The name must be exactly `fragCoord` (it comes from the fixed vertex shader).
- **Pixel-exact layouts** (grids of whole LEDs): `fragCoord` is `mediump` (fp16 on many phones), so
  `fragCoord * iResolution.xy` can be off by a pixel on large views. `gl_FragCoord` is exact, but
  it counts from the **surface** corner, and the canvas is often only the upper part of the
  surface (the station panel slides over the view; the scene sees the visible part as its
  canvas). Get the canvas origin once and round it, with a highp `fragCoord` where available:

```glsl
#ifdef GL_FRAGMENT_PRECISION_HIGH
varying highp vec2 fragCoord;
#else
varying mediump vec2 fragCoord;
#endif
...
vec2 canvas0 = floor(gl_FragCoord.xy - fragCoord * iResolution.xy + 0.5);
vec2 px = gl_FragCoord.xy - canvas0;     // exact pixels from the canvas' lower left
```

### `iResolution` (uniform vec3)

- `(width, height, 1.0)` of the view in pixels.
- Aspect ratio: `iResolution.x / iResolution.y` (landscape > 1, portrait < 1).
- **Can briefly be 0 or stale while the view is resized.** Always guard it, otherwise the shader flashes:

```glsl
vec2 res = iResolution.xy;
if (res.x < 16.0 || res.y < 16.0) res = vec2(1920.0, 1080.0);
```

### `iTime` (uniform float)

- Seconds since the scene was (re)started.
- **Wraps to 0 every 3600 s** (kept small for float precision). Animations should tolerate a jump once per hour, e.g. use `mod(iTime, period)` for cycles.

### `iTimeDelta` (uniform float)

- Seconds since this scene's previous frame (first frame 1/30 s, capped at 0.25 s).
- The frame rate differs between devices: anything that changes per frame (fades, rotation of a
  feedback warp) should scale with it, e.g. `col *= pow(0.5, iTimeDelta / halfLife)`.
- Older app versions read 0.

### `iFrame` (uniform int)

- Frame counter since the scene was (re)started.

### `iChannelResolution[N]` (uniform vec3 array)

- Entries 0 and 1 are `(256, 1, 1)`. Note: the audio texture is actually 2 rows high; do not rely on this uniform for its height.
- Entries 2+ are the pixel size of embedded images (see 4b). Declare the array large enough (e.g. `[3]` when using `iChannel2`).

---

## 3. `iChannel0` – audio texture (FFT + waveform)

| Property | Value |
|---|---|
| Size | **256 × 2** texels |
| Format | `GL_LUMINANCE`, 8 bit → value in `.r` (`.g` and `.b` are identical), range **0.0 … 1.0** |
| Filtering | `GL_LINEAR`, `GL_CLAMP_TO_EDGE` |
| Row 0 | **FFT spectrum** – sample with `y = 0.25` (or `0.0`, same row thanks to clamping) |
| Row 1 | **Waveform** – sample with `y = 0.75` |
| x | `0.0 … 1.0` across the row; clamp to `0.001 … 0.999` to stay off the edges |

```glsl
float fft  = texture2D(iChannel0, vec2(x, 0.25)).r;   // spectrum, 0..1
float wave = texture2D(iChannel0, vec2(x, 0.75)).r;   // waveform, 0..1, silence = 0.5
```

### Row 0 – FFT spectrum

- Source: 512 PCM samples (16 bit mono: stereo is mixed down) per frame, Hamming window, 512-point FFT.
  The separate left / right levels are only available through `iLevels` (4g).
- Value = magnitude in dB divided by 70, clamped to `0 … 1`.
- **x axis is linear in frequency** (not logarithmic) and covers only the **lowest quarter of the useful bins** (the musically relevant low/mid range). `x = 0` = lowest bin, `x = 1` = upper end of that range.
- A slope correction lifts higher frequencies (`× (1 + 1.2·x)`, computed per texel), so the spectrum is roughly balanced across x without extra tilt in the shader.
- Temporal smoothing: `new = 0.3·old + 0.7·current` per frame.

#### Resolution: only 64 real values

The row has 256 texels, but it holds only **64 different FFT values** (bins 0 … 63 of the 512-point FFT):

| Item | Value |
|---|---|
| Real values | 64 (bin `b` = 0 … 63) |
| Texel → bin | texel `i` (0 … 255) holds bin `floor(i * 63 / 255)` → each bin repeated over **~4 texels** (bin 63 only in the last texel) |
| Bin width | sample rate / 512 → **≈ 86 Hz** at 44.1 kHz, **≈ 94 Hz** at 48 kHz |
| Covered range | 0 … ≈ 5.5 kHz (44.1 kHz) / ≈ 6 kHz (48 kHz) |
| Bin 0 | DC / rumble – usually skip it |

Consequences for shaders:

- **More than 64 bars cannot show more detail.** Neighbouring bars that read texels of the same bin show the same height (pairs/groups of equal bars).
- **Logarithmic (octave) layouts squeeze the bass**: with a log/curved mapping the first bars all fall into bins 0 … 2 and look alike. Give each low bar at least its own bin.
- Within one bin, neighbouring texels differ only by the per-texel slope correction → evenly rising "staircase" bars if several bars read the same bin.
- **Frequency labels above ≈ 6 kHz** (e.g. "10K", "20K") are decorative only – that range is not in the data.
- With linear filtering, a sample at a texel border blends two bins; sample at the **centre of a bin** for a clean value.

Reading one real bin per bar (bin centre):

```glsl
// bin b (0..63) -> x at the centre of its texels
float binX(float b) { return ((b + 0.5) * 255.0 / 63.0 + 0.5) / 256.0; }

float bin = 1.0 + barIndex;                       // skip bin 0, one real bin per bar
float lvl = texture2D(iChannel0, vec2(binX(bin), 0.25)).r;
float pk  = max(texture2D(iChannel1, vec2(binX(bin), 0.5)).r, lvl);   // peak: same x layout
```

For bars wider than one bin, average the bins they cover (sample each bin centre), not arbitrary points inside the bar.

### Row 1 – Waveform

- 512 samples resampled to 256 texels.
- Value = `sample * 0.5 + 0.5` → **silence = 0.5**, full negative = 0.0, full positive = 1.0.
- Stabilized: the row starts at a rising zero crossing (the first quarter of the buffer is searched), so the shape does not jump sideways.
- Temporal smoothing: `new = 0.5·old + 0.5·current`.
- Centered use: `float s = texture2D(iChannel0, vec2(x, 0.75)).r - 0.5;` (range −0.5 … +0.5).

---

## 4. `iChannel1` – FFT peak hold

| Property | Value |
|---|---|
| Size | **256 × 1** texels |
| Format | `GL_LUMINANCE`, 8 bit, range **0.0 … 1.0** in `.r` |
| Filtering | `GL_LINEAR`, `GL_CLAMP_TO_EDGE` |
| x layout | **Identical to the FFT row of `iChannel0`** (same x = same frequency bin) |
| Sample | `texture2D(iChannel1, vec2(x, 0.5)).r` |

Behaviour per bin (computed on the CPU, the shader itself has no memory):

1. If the current FFT value ≥ peak → peak jumps to the value and a **0.5 s hold** starts.
2. After the hold, the peak **falls at 0.6 per second** (full height in ~1.7 s) until it meets the FFT value again.
3. Peak ≥ FFT value at the same x (sample both at the same x and apply the same gain).

Typical use: a "peak LED" above each bar.

**Per-shader peak timing (optional):** a shader can set its own hold time and fall speed with one comment block anywhere in the file:

```glsl
/* @peak hold=0.3 fall=1.2 */
```

- `hold` = seconds a new peak stays up (default 0.5), `fall` = full heights per second (default 0.6).
- Either value may be omitted; missing values (or no block) keep the defaults.
- The block is removed before compiling.

```glsl
float lvl  = texture2D(iChannel0, vec2(x, 0.25)).r * GAIN;
float peak = max(texture2D(iChannel1, vec2(x, 0.5)).r * GAIN, lvl);
```

---

## 4b. `iChannel2` … `iChannel7` – embedded images (optional)

A shader file can carry its own images. Each image is a **base64-encoded PNG (or JPG/WebP) inside a comment block** starting with `@iChannelN`:

```glsl
uniform sampler2D iChannel2;   // embedded image

/* @iChannel2 png linear clamp
iVBORw0KGgoAAAANSUhEUgAAAEAAAABACAYAAACqaXHeAAAA...
...base64, any line length, line breaks allowed...
*/
```

| Item | Value |
|---|---|
| Channels | `2` … `7` (0 and 1 are audio) |
| Options | `linear` (default) or `nearest`; `clamp` (default) or `repeat` |
| `repeat` | only with power-of-two sizes (64, 128, 256 …); otherwise clamp is used |
| Orientation | upright: `texture2D(iChannel2, fragCoord)` shows the image as it looks in an image viewer |
| Colour | RGBA, **premultiplied alpha** (rgb already multiplied by a) – matches the output convention |
| Size | `iChannelResolution[N].xy` = pixel size (declare the array large enough, e.g. `iChannelResolution[3]`); scaled down above 2048 px |

- The block is removed before compiling, so it costs nothing at run time.
- Keep images small: base64 is ~1.33 × the PNG size (a 256×256 logo ≈ 20–80 KB of text).
- Keep the image's aspect ratio when sampling (fit it into the screen using `iResolution` and the image size), otherwise it gets stretched between portrait and landscape.
- Convert an image:
  - Linux/macOS: `base64 -w 76 logo.png > logo.b64`
  - Windows PowerShell: `[Convert]::ToBase64String([IO.File]::ReadAllBytes("logo.png")) | Out-File logo.b64`

Example (logo centred, 30 % of the screen height, exact aspect):

```glsl
vec2  res   = iResolution.xy;                     // after the resize guard
vec2  img   = vec2(256.0, 128.0);                 // image size in px (or iChannelResolution[2].xy)
float h     = 0.30 * res.y;
vec2  sizePx = vec2(h * img.x / img.y, h);
vec2  tuv   = (fragCoord * res - 0.5 * (res - sizePx)) / sizePx;
vec4  logo  = texture2D(iChannel2, tuv);
float inside = step(0.0, tuv.x) * step(tuv.x, 1.0) * step(0.0, tuv.y) * step(tuv.y, 1.0);
logo *= inside;                                    // premultiplied: rgb and a together
gl_FragColor = logo + gl_FragColor * (1.0 - logo.a);   // "over" onto the scene
```

---

## 4c. `iSlideshow` – slideshow position

The slideshow (station logo / MOT image) is drawn **on top of** the visualization. `iSlideshow`
tells the shader where, so it can keep important content (scales, labels, figures) clear of it.

```glsl
uniform vec4 iSlideshow;   // (left, bottom, right, top)
```

| Component | Meaning |
|---|---|
| `x` | left edge of the slideshow |
| `y` | bottom edge |
| `z` | right edge |
| `w` | top edge |

- Units: **fragCoord units** (`0.0 … 1.0`, `(0,0)` = bottom-left), clipped to the view. Pixels: multiply by `iResolution.xy`.
- `vec4(0.0)`: no slideshow shown, or it is fully transparent.
- Older app versions do not set the uniform: it reads `vec4(0.0)`. Always handle that case (layout without slideshow).
- Updated on every layout change: presets shown/hidden, rotation, a new image with another aspect ratio, the setting below.

Where the slideshow is:

| Situation | Position |
|---|---|
| Landscape, station info shown | left (default) or right (setting "Slideshow on the right (landscape)") |
| Landscape, station info hidden | centred |
| Portrait | centred, upper part |

Typical use – detect the side and the free range beside it:

```glsl
float ssC     = 0.5 * (iSlideshow.x + iSlideshow.z);                 // horizontal centre
bool  hasSS   = iSlideshow.z > iSlideshow.x + 0.01;                    // shown
bool  oneSide = hasSS && abs(ssC - 0.5) > 0.1;                         // left or right, not centred
bool  ssRight = oneSide && ssC > 0.5;
// free horizontal range (0..1) on the other side; whole width if none or centred
float freeL = oneSide && !ssRight ? iSlideshow.z : 0.0;
float freeR = ssRight ? iSlideshow.x : 1.0;
```

---

## 4d. `iAccent` – station colour

```glsl
uniform vec3 iAccent;   // rgb 0..1
```

The main colour of what the band shows: the slideshow image, else the station logo. The app picks
the most prominent saturated colour (white, black and grey parts are ignored). Images without a
clear colour, stations without a logo and the app's placeholder give the app icon's neutral
silver (about `vec3(0.71, 0.71, 0.72)`). A new colour fades in over about a second, so scenes
can use it directly.

- The colour can be dark or pale: derive what you need, e.g. `hue = iAccent / max(r,g,b)` for
  the colour at full brightness and `(max - min) / max` for its saturation (0 = silver).
- Unset (older app, or a scene shown before the first image) reads `vec3(0.0)`: treat it like
  silver.

## 4d2. `iThemeColor` – theme colour from the settings

```glsl
uniform vec3 iThemeColor;   // rgb 0..1
```

The "Theme Color" the user chose in the app settings (called "Accent Color" up to 26.12.30; the colour of
the menu-bar highlights and buttons). Unlike `iAccent` it does not change with the station: use it
for scenes that should match the app rather than the slideshow. A change fades over about a second.

- Unset (app versions before 26.12.20) reads `vec3(0.0)`: use a fallback colour of the scene.
- Brightness and saturation depend on the choice: derive what you need as for `iAccent`.

## 4d3. `iStationTime` – station switch

```glsl
uniform float iStationTime;   // seconds
```

Seconds since the playing station changed, for an intro or a transition on every switch. The clock
starts at the switch, about a second before the new station is heard, and counts drawn time only:
when the picture stands still while the station is tuned in, the clock stands still too.

- At most 3600 (also before the first station).
- Unset (older app versions) reads `0.0`, never otherwise. Use it together with `iTime`:

```glsl
float t = iTime;                                          // since the scene was started
if (iStationTime > 0.0) t = min(t, iStationTime);         // ... or since the station switch
```


## 4e. `iBands` / `iBandsPeak` – full-range spectrum

```glsl
uniform vec4 iBands[8];       // 32 bands, 4 per vec4: band k = iBands[k / 4] component k % 4
uniform vec4 iBandsPeak[8];   // peak hold of each band, same layout
```

`iChannel0` covers only 0 … ~6 kHz (kept unchanged for the existing scenes). `iBands` covers the
whole audible range: **32 bands, logarithmically spaced from 30 Hz to 20 kHz**, computed by the app
from the same FFT.

| Item | Value |
|---|---|
| Band k | from `30 · (20000/30)^(k/32)` to `30 · (20000/30)^((k+1)/32)` Hz (each ~1/3 octave) |
| Value | 0 … 1, same dB scale as the FFT row (dB / 70); higher bands lifted by `1 + 0.4 · k/31` |
| Smoothing | like the FFT row: `new = 0.3·old + 0.7·current` |
| Peak hold | `iBandsPeak`: same hold / fall as `iChannel1`, including the scene's `@peak` block |
| Bass | the FFT has one value per ~90 Hz: bands below ~150 Hz are interpolated and look alike |
| Treble | DAB / DAB+ audio usually ends at 14 … 16 kHz (32 kHz services at 16 kHz): the top bands stay low or 0 |
| Older app versions | not set: reads 0 – fall back to `iChannel0` if all bands are 0 |

**Indexing (GLSL ES 1.00):** fragment shaders may index uniform arrays only with constant
expressions or loop indices. Read a band like this:

```glsl
// band i (0..31; a fraction blends the two neighbours)
float bandAt(float i, bool peak) {
    float v0 = 0.0, v1 = 0.0;
    float i0 = clamp(floor(i), 0.0, 31.0), i1 = min(i0 + 1.0, 31.0);
    for (int k = 0; k < 8; k++) {
        vec4 b = peak ? iBandsPeak[k] : iBands[k];
        vec4 m0 = vec4(equal(vec4(0.0, 1.0, 2.0, 3.0), vec4(i0 - 4.0 * float(k))));
        vec4 m1 = vec4(equal(vec4(0.0, 1.0, 2.0, 3.0), vec4(i1 - 4.0 * float(k))));
        v0 += dot(b, m0);
        v1 += dot(b, m1);
    }
    return mix(v0, v1, fract(i));
}

// position of a frequency (Hz) in band units
float bandOf(float hz) { return 32.0 * log(hz / 30.0) / log(20000.0 / 30.0) - 0.5; }
```

**Recommended range for spectrum bars: 90 Hz … 14 kHz** (bands 5 … 30, or `bandOf(90.0)` …
`bandOf(14000.0)`). Tested on real devices:

- Below ~90 Hz the bands are interpolated from the same FFT values: the first bars of a wider range
  all move alike (50 Hz … 20 kHz: the first 3 – 4 bars).
- Above ~14 kHz DAB / DAB+ often has no signal: the last bars stay low or empty. Services with a
  low bitrate can end even earlier.
- Ending much lower (e.g. band 27 = ~8 kHz) loses the bright highs (cymbals, hi-hats).

Use another range only for a reason, e.g. a scene that shows only the bass. Beat detection is a
separate matter: it uses the low bands 1 … 5 directly.

The two arrays take 16 uniform vectors (the GLES 2.0 minimum for a fragment shader is 16; real
devices have 64 or more). See the second example in section 8.

## 4f. `iDarkTheme` – app theme

```glsl
uniform float iDarkTheme;   // 1.0 = dark theme, 0.0 = light theme
```

The theme the player currently shows (dark / light, also when it switches automatically at sunset).
A switch fades over about a second, so values between 0 and 1 occur: blend the two looks with
`mix(lightLook, darkLook, iDarkTheme)` instead of testing `> 0.5`.

- Unset (app versions before 26.12.10) reads `0.0`: the light look must work on its own.

## 4g. `iLevels` – left / right channel levels

```glsl
uniform vec4 iLevels;   // x = left, y = right: RMS with VU ballistics; z = left, w = right: peak hold
```

- Linear, `0.0 … 1.0` of full scale (a full-scale sine has RMS 0.707). Mono stations: left = right.
- `x` / `y` move like the needle of a real VU meter (damped spring: ~300 ms rise, ~1.5 % overshoot).
  Use them directly as needle position, e.g. voltage ratio `level / pow(10.0, refDbfs / 20.0)`.
- `z` / `w`: highest sample of the shown window, held 0.5 s, then falling 1.5 full scale per second.
- In sync with the sound (same timing as the FFT). Unset (app versions before 26.12.10) reads `0.0`.

## 4h. Feedback buffer – the previous frame (optional)

A scene can get its own previous frame back as a texture. That gives trails and smears like
MilkDrop (warp the previous frame a little, fade it, draw new things on top) or a scrolling
history (shift the previous frame, draw the newest data into the free strip). Switch it on with
one block anywhere in the file:

```glsl
/* @feedback linear scale=0.5 */       // MilkDrop-like: smooth sampling, half-size buffer
/* @feedback nearest scroll=0.12 */    // scrolling: sharp, 12 % of the width per second
```

| Option | Meaning | Default |
|---|---|---|
| `linear` / `nearest` | sampling of `iFeedback` (and of the copy to the view) | `linear` |
| `scale=` | buffer size relative to the view, `0.25` … `1`. Smaller = faster; the result is scaled up | `1` |
| `scroll=` | scroll speed in view widths per second; sets `iScroll` and shifts `fbCoord` | off |

Without the block nothing of this exists: no buffers, no extra pass, no cost.

**What the app does** (only for scenes with the block): two RGBA buffers are used in turn. The
scene draws into one while reading the other as `iFeedback`; the result is copied to the view
and the buffers swap. `iResolution` is the **buffer** size (smaller with `scale` < 1). The
buffers start transparent black when the scene starts. When the view changes size (rotation,
panel shown / hidden) the picture is kept and stretched to the new size, like any scene
stretches to its new canvas. The buffers are freed when another scene is selected.

```glsl
varying vec2      fbCoord;      // no "highp" here: not every GPU has it in fragment shaders
uniform sampler2D iFeedback;
uniform float     iScroll;      // only with scroll=
```

- **`fbCoord`** is `fragCoord` shifted right by `iScroll` pixels, computed by the app in full
  precision. For scrolling, read the previous frame with `texture2D(iFeedback, fbCoord)`
  **without any arithmetic on it**: older GPUs (Mali-400 & co.) only have half floats in the
  fragment shader, and a computed coordinate would be off by up to a pixel at 1920 px – the
  history would jitter or smear. A varying passed straight into `texture2D` keeps its precision.
- **Warps** (zoom, rotate, swirl) compute their own coordinate from `fragCoord`; the small error
  disappears in the `linear` blur.
- **`iScroll`** is a whole number of pixels (the app carries the remainder to the next frame, so
  the speed is exact). The new strip is `fragCoord.x > 1.0 - iScroll / iResolution.x`.
- **Fading: the buffers have 8 bits per channel.** `prev * 0.97` gets stuck on faint pixels
  (rounding brings them back to the same value), so trails never fully disappear. Subtract a
  little as well: `prev = max(prev * fade - 1.0 / 255.0, 0.0);`
- **Premultiplied output** as usual (section 5): the buffer stores what the scene outputs and
  the view shows it unchanged.
- **Frame rate**: scale per-frame changes with `iTimeDelta` (fade, rotation, zoom), or the look
  changes with the device.
- **Texture units**: the buffer takes the unit after the scene's last `iChannel`. A scene that
  uses `iChannel7` gets no feedback (drawn without it).
- **If the driver refuses** the buffer, the scene is drawn without feedback (`iFeedback` then
  reads empty) and logcat says so (`CommonScene: @feedback: no framebuffer`).
- **Older app versions** don't know the block and would draw garbage: scenes with feedback need
  app 26.12.14 or newer.

Scrolling history (new data comes in on the right):

```glsl
/* @feedback nearest scroll=0.12 */
varying mediump vec2 fragCoord;
varying vec2         fbCoord;
uniform mediump vec3 iResolution;
uniform sampler2D    iChannel0;
uniform sampler2D    iFeedback;
uniform float        iScroll;

void main() {
    if (fragCoord.x < 1.0 - iScroll / iResolution.x) {      // old part: shifted history
        gl_FragColor = texture2D(iFeedback, fbCoord);
        return;
    }
    float lo = 1.0, hi = 0.0;                                // new strip: waveform min / max
    for (int i = 0; i < 16; i++) {
        float w = texture2D(iChannel0, vec2((float(i) + 0.5) / 16.0, 0.75)).r;
        lo = min(lo, w); hi = max(hi, w);
    }
    float on = step(lo, fragCoord.y) * step(fragCoord.y, hi);
    gl_FragColor = vec4(vec3(0.2, 0.8, 1.0) * on, on);
}
```

Warp and fade (MilkDrop-like):

```glsl
/* @feedback linear scale=0.5 */
varying mediump vec2 fragCoord;
uniform float     iTime, iTimeDelta;
uniform sampler2D iChannel0;
uniform sampler2D iFeedback;

void main() {
    vec2  c = fragCoord - 0.5;
    float a = 0.4 * iTimeDelta;                              // rotate 0.4 rad per second
    c = mat2(cos(a), -sin(a), sin(a), cos(a)) * c * pow(0.6, iTimeDelta);   // and zoom in
    vec4 prev = texture2D(iFeedback, c + 0.5);
    prev = max(prev * pow(0.3, iTimeDelta) - 1.0 / 255.0, 0.0);             // fade
    float w    = texture2D(iChannel0, vec2(fragCoord.x, 0.75)).r;
    float line = smoothstep(0.012, 0.0, abs(fragCoord.y - w));
    vec3  col  = 0.5 + 0.5 * cos(iTime + vec3(0.0, 2.0, 4.0));
    gl_FragColor = max(prev, vec4(col * line, line));
}
```

---

## 4i. `@dots` / `@scale` – dot-matrix scenes and render scale (optional, app 26.12.24+)

Both draw the scene into a small buffer and enlarge it to the view; they differ in the enlarging:

| | `@dots` | `@scale` |
|---|---|---|
| Enlarging | every pixel a sharp dot of whole screen pixels | smooth stretch |
| Pixel edges | hard (pixel art stays crisp, visible on tablets / head units) | soft |
| Matrix (gap, round dots) | yes | no |
| Pixel size | by count (`@dots 150` ≈ 150 rows on any screen) | fraction of the view, 1/2 … 1/5 |
| Use for | pixel art, LCD / LED look | smooth scenes that only need to be cheaper |

A sharp `@scale` (nearest) would give uneven pixel widths at most screen sizes (5.3 screen pixels
per scene pixel = some 5, some 6 wide); `@dots` avoids that with whole pixels per dot.

For pixel-art scenes on a dot matrix (LCD / LED look). The scene draws its picture at **one
fragment per dot**; the app scales every dot up to a sharp square and adds the gap of the matrix.
The scene logic then runs on a few thousand dots instead of every screen pixel.

```glsl
/* @dots 220 min=3 fill=0.8 gap=0.45 round=0 */
```

| Option | Meaning | Default |
|---|---|---|
| first number (60..600) | dots across the **shorter side of the surface** (sets the dot size) | 160 |
| `min=` (1..16) | smallest dot in screen pixels | 3 |
| `fill=` (0.3..1) | lit share of a dot; the rest is the gap | 0.8 |
| `gap=` (0..1) | brightness of the gap, as a factor on the dot's colour | 0.45 |
| `round=` (0..0.5) | corner radius of a dot, share of the dot | 0 |

What the scene gets:
- `iResolution` = number of dots (e.g. 480 × 270), `fragCoord` 0..1 over the dots,
  `gl_FragCoord` = dot index + 0.5. All other uniforms as usual.
- `uniform float iDotSize;` (optional): screen pixels per dot.
- No dot or gap code in the shader: `floor(gl_FragCoord.xy)` is the dot.

Grid: the dot size comes from the surface, not from the visible view, so it stays the same while
the station panel slides. The grid covers the whole view: it is centred across and stands on the
view's bottom edge; the dots at the left, right and top edge are cut where the view is not a whole
number of dots. `iSlideshow` is in
`fragCoord` units of the grid (differs from the view by less than one dot).

The gap is a whole number of screen pixels, `round((1 - fill) × dot size)`, so every dot looks the
same: an odd pixel goes to the left / bottom, the rest is split evenly. Looks:
- `fill=1 gap=0.45 round=0.5`: round dots that touch, dark spots between them (like a reflective colour
  dot-matrix LCD).
- `fill=0.85`: a thin one-pixel grid line for dots of 4–9 pixels.
- `fill=0.7`: clearly separated LED dots.

With `@feedback`: the dot buffers are the feedback pair (`iFeedback` at `fbCoord` is the previous
picture in dots, `iScroll` counts dots); `scale=` is ignored.

Older apps keep the block as a comment and draw the scene at full resolution without gaps
(smooth instead of dotted, and as expensive as a normal scene).

### `@scale` – smooth scenes at lower resolution (app 26.12.24+)

```glsl
/* @scale 0.5 */
```

The same path for scenes that should stay smooth: the scene is drawn at 1/2, 1/3, 1/4 or 1/5 of
the screen resolution (the value is rounded to 1/n) and stretched with linear filtering, no gap.
It costs about 1/n² of the scene's work and makes the picture softer; good for soft, heavy scenes,
not for fine lines or text.

- `iResolution` = the reduced size (about view / n, plus at most one texel at the right and top:
  the canvas is up to one texel larger than the view). `gl_FragCoord` counts buffer texels.
- The buffer is sized for the whole screen, so it is not rebuilt while the station panel slides
  (unlike `@feedback scale=`, which follows the view).
- With `@feedback`: the feedback pair is the scaled buffer; `nearest` reads of `iFeedback` stay
  nearest, only the stretch to the screen is linear. `scale=` in `@feedback` is not used; keep it
  for older apps, which ignore `@scale`.
- With `@dots` as well, `@dots` wins.
- Older apps draw the scene at full resolution (or as `@feedback scale=` says).

---

## 5. Output

- Write `gl_FragColor`.
- The view is **transparent** and composited over the app UI (station logo, buttons). Alpha is used.
- Use **premultiplied alpha**: `rgb` must already be multiplied by `a` (`rgb ≤ a`).
  - Opaque background: `gl_FragColor = vec4(color, 1.0);`
  - Transparent background: `gl_FragColor = vec4(color * a, a);`
- **Emissive/glow effects** on a transparent background: derive alpha from brightness and keep the hue at full strength, so colours are not washed out on light backgrounds:

```glsl
float lum   = max(col.r, max(col.g, col.b));
float alpha = 1.0 - pow(1.0 - lum, 2.0);          // >1 exponent = more solid colour
vec3  hue   = col / max(lum, 0.001);
gl_FragColor = vec4(hue * alpha, alpha);
```

- During silence no frames are drawn (the last frame stays); after a while the view is cleared to transparent.

---

## 6. GLSL ES 1.00 rules to respect

- Loops need **constant** bounds for portability (`for (int i = 0; i < 20; i++)`); use `break` for dynamic limits.
  Never bound a loop by a screen-size-dependent value (`i < n_bars`): some GPUs reject or mis-run it.
  To find "which bar / LED / row is this pixel in", compute the index directly instead of searching:
  `float i = floor(uv.x / pitch - offset + 0.5);` then check `abs(uv.x - pitch * (i + offset)) < halfWidth`.
- No dynamic indexing of uniform/local arrays with non-constant expressions (except in loops with a constant bound).
- No `fwidth`/`dFdx` (derivatives extension not guaranteed). Compute anti-aliasing from pixel size instead: `aa = 1.0 / iResolution.y`.
- `smoothstep(e0, e1, x)` with `e0 >= e1` is undefined – use `1.0 - smoothstep(e1, e0, x)`.
- `pow(x, y)` with `x < 0` is undefined; `atan(y, x)` with both 0 is undefined.
- `mediump` has ~10 bit precision and a range of ±16384: avoid squaring large pixel values in mediump.
- Integer ↔ float conversions must be explicit (`float(i)`).

---

## 7. Good practice

- **Resize guard** for `iResolution` (see above).
- **Aspect-aware layout**: work in height units `vec2 q = vec2((uv.x - 0.5) * aspect, uv.y - 0.5);` so shapes are not stretched.
- **Portrait vs. landscape** layouts switched by a ratio threshold (e.g. `aspect >= 1.0`).
- **Fixed pixel sizes** (e.g. LED size in px, rounded so a whole number fits) keep elements the same size in both orientations.
- **Settings as `#define`s** at the top with a comment each (e.g. `AMPLIFICATION`, `BG_OPACITY`).
- **Background** configurable: `BG_COLOR` + `BG_OPACITY` (0 = transparent).
- **Slideshow-aware layout** (optional): read `iSlideshow` (4c) and move content to the free side; fall back to the normal layout when it is `vec4(0.0)`.
- **Graceful fallback for newer uniforms**: older app versions leave `iSlideshow`, `iAccent`, `iDarkTheme`,
  `iLevels`, `iBands` at zero. A scene should still look right then.
- **Statefulness**: a shader has no memory between frames (except its own previous image with a
  `@feedback` block, 4h). Anything that needs smoothing over time
  (needle ballistics, peak hold, colour fades) must come from the app (`iChannel1`, `iBandsPeak`,
  `iLevels`, `iAccent`, `iDarkTheme` are already smoothed / held).

---

## 8. Examples

Both are complete scenes: copy the code into a `.dds` file and import it.

### Spectrum and peak line

The smallest useful scene, on a transparent background.

```glsl
#ifdef GL_FRAGMENT_PRECISION_HIGH
precision highp float;
#else
precision mediump float;
#endif

varying mediump vec2 fragCoord;        // 0..1, y = 0 at bottom
uniform mediump vec3 iResolution;      // pixels
uniform float        iTime;            // seconds (wraps every 3600 s)
uniform sampler2D    iChannel0;        // row 0 (y=0.25) FFT, row 1 (y=0.75) waveform
uniform sampler2D    iChannel1;        // peak hold, same x as FFT, y=0.5
// uniform vec4      iSlideshow;       // optional: slideshow rectangle (4c), 0 = none
// uniform vec3      iAccent;          // optional: station colour (4d)
// uniform vec4      iBands[8];        // optional: 32 full-range bands (4e)
// uniform float     iDarkTheme;       // optional: app theme, 1 = dark (4f)
// uniform vec4      iLevels;          // optional: L/R level with VU ballistics, peak hold (4g)

#define GAIN        1.0
#define BG_OPACITY  0.0                 // 0 = transparent

void main() {
    vec2 res = iResolution.xy;
    if (res.x < 16.0 || res.y < 16.0) res = vec2(1920.0, 1080.0);
    vec2 uv = clamp(fragCoord, 0.0, 1.0);

    float x    = clamp(uv.x, 0.001, 0.999);
    float fft  = texture2D(iChannel0, vec2(x, 0.25)).r * GAIN;
    float wave = texture2D(iChannel0, vec2(x, 0.75)).r - 0.5;
    float peak = max(texture2D(iChannel1, vec2(x, 0.5)).r * GAIN, fft);

    // Example: spectrum bar + peak line
    float aa   = 1.0 / res.y;
    float bar  = 1.0 - smoothstep(fft - aa, fft + aa, uv.y);
    float pk   = 1.0 - smoothstep(0.0, 3.0 * aa, abs(uv.y - peak));
    vec3  col  = vec3(0.2, 0.8, 1.0) * bar + vec3(1.0) * pk;

    float a = clamp(max(col.r, max(col.g, col.b)), 0.0, 1.0);
    a = a + BG_OPACITY * (1.0 - a);
    gl_FragColor = vec4(col, a);        // premultiplied (col <= a)
}
```

### Bars in the station colour

Uses the full-range spectrum, takes the colour of the slideshow or station logo and stays beside
the slideshow when that is on one side.

```glsl
/* @peak hold=0.4 fall=0.8 */
#ifdef GL_FRAGMENT_PRECISION_HIGH
precision highp float;
#else
precision mediump float;
#endif

varying mediump vec2 fragCoord;        // 0..1, y = 0 at bottom
uniform mediump vec3 iResolution;      // pixels
uniform vec4 iBands[8];                // 32 bands, 30 Hz .. 20 kHz
uniform vec4 iBandsPeak[8];            // their peak hold
uniform vec4 iSlideshow;               // left, bottom, right, top; 0 = none
uniform vec3 iAccent;                  // colour of slideshow / logo; 0 = older app

#define BARS     24.0                  // number of bars
#define FIRST    5.0                   // first band (90 Hz) ...
#define LAST     30.0                  // ... and last band (14 kHz)
#define FILL     0.7                   // width of a bar, rest = gap
#define HEIGHT   0.8                   // height of a full bar

// x = level, y = peak of band i (0..31, a fraction blends two bands)
vec2 bandAt(float i) {
    vec2 v = vec2(0.0);
    for (int k = 0; k < 8; k++) {
        vec4 m = max(1.0 - abs(vec4(0.0, 1.0, 2.0, 3.0) + 4.0 * float(k) - i), 0.0);
        v += vec2(dot(iBands[k], m), dot(iBandsPeak[k], m));
    }
    return v;
}

void main() {
    vec2 res = iResolution.xy;
    if (res.x < 16.0 || res.y < 16.0) res = vec2(1920.0, 1080.0);
    vec2 uv = clamp(fragCoord, 0.0, 1.0);

    // free range beside the slideshow; the whole width if it is centred or hidden
    float centre  = 0.5 * (iSlideshow.x + iSlideshow.z);
    bool  oneSide = iSlideshow.z > iSlideshow.x + 0.01 && abs(centre - 0.5) > 0.1;
    float left    = oneSide && centre < 0.5 ? iSlideshow.z : 0.0;
    float right   = oneSide && centre > 0.5 ? iSlideshow.x : 1.0;
    float x = (uv.x - left - 0.03) / (right - left - 0.06);
    if (x < 0.0 || x >= 1.0) { gl_FragColor = vec4(0.0); return; }

    // which bar is this pixel in?
    float n   = floor(x * BARS);
    vec2  lv  = bandAt(mix(FIRST, LAST, n / (BARS - 1.0))) * HEIGHT;
    float in1 = step(abs(fract(x * BARS) - 0.5), 0.5 * FILL);

    float aa  = 1.0 / res.y;
    float bar = in1 * (1.0 - smoothstep(lv.x - aa, lv.x + aa, uv.y));
    float pk  = in1 * (1.0 - smoothstep(2.0 * aa, 4.0 * aa, abs(uv.y - max(lv.x, lv.y) - 5.0 * aa)));

    // station colour at full brightness; silver without one
    float most = max(iAccent.r, max(iAccent.g, iAccent.b));
    vec3  hue  = most > 0.02 ? iAccent / most : vec3(0.9);

    vec3  col = hue * bar * (0.45 + 0.55 * uv.y / HEIGHT);
    col = min(max(col, mix(hue, vec3(1.0), 0.5) * pk), 1.0);
    gl_FragColor = vec4(col, max(bar, pk));                // premultiplied (col <= a)
}
```
