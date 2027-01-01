#!/usr/bin/env python3
"""
Builds the published scene files and catalog.json from the encrypted scenes alone.

Publishing a scene = putting its ready .ddsx file into inbox/ (any file name) and pushing.
Everything else is read from the scene itself:

    /* @product scene_<id> version=<n> minApp=<versionCode> */
    /* @store { "name": {...}, "description": {...}, "preview": {...} } */

For each file in inbox/ this script
  - decrypts it in memory (key from the environment variable STORE_KEY, a repository secret),
  - moves it to scenes/<id>/<id>-v<n>.ddsx (refuses a changed file under a published version),
  - renders scenes/<id>/<id>-v<n>-thumb.webp (480x270) and -preview.webp (animated, 640x360),
and then rewrites catalog.json from the newest version of every scene.

Previews: headless Chromium (WebGL, software renderer) with synthetic music, a 120 bpm beat with
bass kicks, snare and hi-hats, so every audio input moves (iChannel0 FFT + waveform, iChannel1
peak hold, iBands / iBandsPeak).

    STORE_KEY=... python3 tools/build.py [--force <id> ...]
"""
import argparse
import base64
import datetime
import hashlib
import io
import json
import os
import re
import subprocess
import sys

# Pillow and Playwright are imported only for rendering (see render / save_previews), so
# "--plan" runs without them.

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
INBOX = os.path.join(ROOT, "inbox")
SCENES = os.path.join(ROOT, "scenes")
BG = (22, 23, 26, 255)          # player background (dark theme)
THUMB = (480, 270)
PREVIEW = (640, 360)
RENDER = (1280, 720)            # render size of both
CATALOG_FORMAT = 1


def decrypt(path):
    key_b64 = os.environ.get("STORE_KEY")
    if not key_b64:
        sys.exit("STORE_KEY is not set")
    key = base64.b64decode(key_b64)
    data = base64.b64decode(open(path, "rb").read())
    return subprocess.run(["openssl", "enc", "-d", "-aes-256-cbc", "-K", key.hex(),
                           "-iv", hashlib.md5(key).hexdigest()],
                          input=data, check=True, capture_output=True).stdout.decode("utf-8")


def store_data(src, where):
    """(id, version, minApp, free, store dict) from the scene's @product and @store blocks.
    A free scene has the word "free" in its @product line."""
    m = re.search(r"/\*\s*@product\s+scene_([a-z0-9_]+)([^*]*)\*/", src)
    if not m:
        sys.exit(f"{where}: no  /* @product scene_<id> version=<n> minApp=<versionCode> [free] */  line")
    words = m.group(2).split()
    opts = dict(t.split("=", 1) for t in words if "=" in t)
    free = "free" in words
    try:
        ver, min_app = int(opts["version"]), int(opts["minApp"])
    except (KeyError, ValueError):
        sys.exit(f"{where}: @product needs version=<n> and minApp=<versionCode>")
    s = re.search(r"/\*\s*@store\s*(\{.*?\})\s*\*/", src, re.S)
    if not s:
        sys.exit(f"{where}: no  /* @store {{...}} */  block")
    try:
        store = json.loads(s.group(1))
    except json.JSONDecodeError as e:
        sys.exit(f"{where}: @store is not valid JSON ({e})")
    for k in ("name", "description"):
        if "en" not in store.get(k, {}):
            sys.exit(f"{where}: @store needs {k} with at least 'en'")
    return m.group(1), ver, min_app, free, store


RENDER_JS = r"""
async ([src, images, cfg]) => {
  const W = cfg.w, H = cfg.h;
  const c = document.createElement('canvas'); c.width = W; c.height = H;
  document.body.appendChild(c);
  const gl = c.getContext('webgl', {premultipliedAlpha: true, preserveDrawingBuffer: true, alpha: true});
  if (!gl) throw new Error('no WebGL');

  // "@feedback" block like CommonScene: linear|nearest, scale=0.25..1, scroll=widths per second
  const fbm = src.match(/\/\*\s*@feedback(?=\s|\*)([^*]*)\*\//);
  const FB = fbm ? {nearest: false, scale: 1, scroll: 0} : null;
  if (FB) for (const tok of fbm[1].trim().split(/\s+/)) {
    const [k, v] = tok.toLowerCase().split('='), f = parseFloat(v);
    if (k === 'nearest') FB.nearest = true; else if (k === 'linear') FB.nearest = false;
    else if (k === 'scale' && f >= 0.25 && f <= 1) FB.scale = f;
    else if (k === 'scroll' && f >= 0 && f <= 10) FB.scroll = f;
  }
  // "@dots" block like CommonScene (musicviz/DOTS_PLAN.md): the scene is drawn at dot resolution
  // into a buffer (grid from texel 0,0, one transparent column / row more), then the dot pass
  const dtm = src.match(/\/\*\s*@dots(?=\s|\*)([^*]*)\*\//);
  const DOTS = dtm ? {count: 160, min: 3, fill: 0.8, gap: 0.45, round: 0} : null;
  if (DOTS) for (const tok of dtm[1].trim().split(/\s+/)) {
    if (!tok) continue;
    const [k, v] = tok.toLowerCase().includes('=') ? tok.toLowerCase().split('=') : ['', tok];
    const f = parseFloat(v);
    if (k === '' && f >= 60 && f <= 600) DOTS.count = Math.round(f);
    else if (k === 'min' && f >= 1 && f <= 16) DOTS.min = Math.round(f);
    else if (k === 'fill' && f >= 0.3 && f <= 1) DOTS.fill = f;
    else if (k === 'gap' && f >= 0 && f <= 1) DOTS.gap = f;
    else if (k === 'round' && f >= 0 && f <= 0.5) DOTS.round = f;
  }
  // "@scale 0.5" (smooth scenes): the same path, render at 1/n, stretched linear, no gap
  const scm = src.match(/\/\*\s*@scale(?=\s|\*)([^*]*)\*\//);
  let SCALE_N = 0;
  if (scm && !DOTS) {
    const v = parseFloat(scm[1]);
    SCALE_N = v >= 0.2 && v <= 1 ? Math.max(1, Math.min(5, Math.round(1 / v))) : 2;
  }
  // remove the embedded blocks like CommonScene does (images, @peak, @feedback, @dots, @scale); other comments stay
  let code = src.replace(/\/\*\s*@(iChannel\d|peak|store|product|feedback|dots|scale)\b[\s\S]*?\*\//g, '');
  const vs = gl.createShader(gl.VERTEX_SHADER);
  gl.shaderSource(vs, FB
    ? 'attribute vec2 a; uniform highp vec2 iFbShift; uniform highp vec2 iFbScale;' +
      ' varying mediump vec2 fragCoord; varying highp vec2 fbCoord;' +
      ' void main(){ fragCoord = a*0.5+0.5; fbCoord = fragCoord * iFbScale + iFbShift; gl_Position = vec4(a,0.,1.); }'
    : 'attribute vec2 a; varying mediump vec2 fragCoord; void main(){ fragCoord = a*0.5+0.5; gl_Position = vec4(a,0.,1.); }');
  gl.compileShader(vs);
  const fs = gl.createShader(gl.FRAGMENT_SHADER);
  gl.shaderSource(fs, code); gl.compileShader(fs);
  if (!gl.getShaderParameter(fs, gl.COMPILE_STATUS)) throw new Error('compile: ' + gl.getShaderInfoLog(fs));
  const pr = gl.createProgram(); gl.attachShader(pr, vs); gl.attachShader(pr, fs); gl.linkProgram(pr);
  if (!gl.getProgramParameter(pr, gl.LINK_STATUS)) throw new Error('link: ' + gl.getProgramInfoLog(pr));
  gl.useProgram(pr);
  const buf = gl.createBuffer(); gl.bindBuffer(gl.ARRAY_BUFFER, buf);
  gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([-1,-1, 1,-1, -1,1, 1,1]), gl.STATIC_DRAW);
  const loc = gl.getAttribLocation(pr, 'a'); gl.enableVertexAttribArray(loc);
  gl.vertexAttribPointer(loc, 2, gl.FLOAT, false, 0, 0);
  const U = n => gl.getUniformLocation(pr, n);

  function makeTex(unit, filter, wrap) {
    const t = gl.createTexture(); gl.activeTexture(gl.TEXTURE0 + unit); gl.bindTexture(gl.TEXTURE_2D, t);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, filter);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, filter);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, wrap);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, wrap);
    gl.uniform1i(U('iChannel' + unit), unit);
    return t;
  }
  const TW = 256;
  const audioTex = makeTex(0, gl.LINEAR, gl.CLAMP_TO_EDGE);
  gl.texImage2D(gl.TEXTURE_2D, 0, gl.LUMINANCE, TW, 2, 0, gl.LUMINANCE, gl.UNSIGNED_BYTE, null);
  const peakTex = makeTex(1, gl.LINEAR, gl.CLAMP_TO_EDGE);
  gl.texImage2D(gl.TEXTURE_2D, 0, gl.LUMINANCE, TW, 1, 0, gl.LUMINANCE, gl.UNSIGNED_BYTE, null);
  const chRes = new Float32Array(24);
  chRes.set([TW, 2, 1], 0); chRes.set([TW, 1, 1], 3);
  for (const im of images) {
    const img = new Image(); img.src = im.url; await img.decode();
    const pot = x => (x & (x - 1)) === 0;
    const rep = im.repeat && pot(img.width) && pot(img.height);
    makeTex(im.channel, im.nearest ? gl.NEAREST : gl.LINEAR, rep ? gl.REPEAT : gl.CLAMP_TO_EDGE);
    gl.pixelStorei(gl.UNPACK_FLIP_Y_WEBGL, true);
    gl.pixelStorei(gl.UNPACK_PREMULTIPLY_ALPHA_WEBGL, true);
    gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, gl.RGBA, gl.UNSIGNED_BYTE, img);
    gl.pixelStorei(gl.UNPACK_FLIP_Y_WEBGL, false);
    gl.pixelStorei(gl.UNPACK_PREMULTIPLY_ALPHA_WEBGL, false);
    chRes.set([img.width, img.height, 1], im.channel * 3);
  }
  gl.uniform3fv(U('iChannelResolution'), chRes);
  gl.uniform3f(U('iResolution'), W, H, 1);

  // Feedback buffers (two RGBA textures + framebuffers, used in turn) and the copy to the canvas;
  // with @dots the dot buffer(s): surface-sized at one texel per dot plus a transparent border
  let fbT = null, fbF = null, fbW = W, fbH = H, fbCur = 0, scrollAcc = 0, copyPr = null, fbUnit = 0;
  let dotPx = 0, cols = 0, rows = 0, dotPr = null, maskTex = null;
  const GRID = DOTS || SCALE_N;                    // the dot path (sharp dots or smooth scale)
  if (DOTS) {
    dotPx = Math.max(DOTS.min, Math.floor(Math.min(W, H) / DOTS.count));
    cols = Math.max(1, Math.floor(W / dotPx)); rows = Math.max(1, Math.floor(H / dotPx));
  } else if (SCALE_N) {
    dotPx = SCALE_N;                               // grid = view + one texel (linear edge)
    cols = Math.ceil(W / dotPx) + 1; rows = Math.ceil(H / dotPx) + 1;
  }
  const bufNearest = DOTS ? true : (FB ? FB.nearest : false);
  if (FB || GRID) {
    if (GRID) { fbW = Math.ceil(W / dotPx) + 1; fbH = Math.ceil(H / dotPx) + 1; }
    else { fbW = Math.max(1, Math.round(W * FB.scale)); fbH = Math.max(1, Math.round(H * FB.scale)); }
    fbUnit = Math.max(2, ...images.map(im => im.channel + 1));     // first unit after the iChannels
    fbT = []; fbF = [];
    for (let i = 0; i < (FB ? 2 : 1); i++) {
      const t = gl.createTexture(); gl.activeTexture(gl.TEXTURE0 + fbUnit); gl.bindTexture(gl.TEXTURE_2D, t);
      const flt = (GRID ? bufNearest : FB.nearest) ? gl.NEAREST : gl.LINEAR;
      gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, flt);
      gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, flt);
      gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE);
      gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE);
      gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, fbW, fbH, 0, gl.RGBA, gl.UNSIGNED_BYTE, null);
      const f = gl.createFramebuffer(); gl.bindFramebuffer(gl.FRAMEBUFFER, f);
      gl.framebufferTexture2D(gl.FRAMEBUFFER, gl.COLOR_ATTACHMENT0, gl.TEXTURE_2D, t, 0);
      gl.viewport(0, 0, fbW, fbH); gl.clearColor(0, 0, 0, 0); gl.clear(gl.COLOR_BUFFER_BIT);
      fbT.push(t); fbF.push(f);
    }
    gl.bindFramebuffer(gl.FRAMEBUFFER, null);
    gl.uniform3f(U('iResolution'), GRID ? cols : fbW, GRID ? rows : fbH, 1);
    gl.uniform1i(U('iFeedback'), fbUnit);
    gl.uniform1f(U('iDotSize'), dotPx);
    gl.uniform2f(U('iFbScale'), GRID ? cols / fbW : 1, GRID ? rows / fbH : 1);
    const cv = gl.createShader(gl.VERTEX_SHADER);
    gl.shaderSource(cv, 'attribute vec2 a; varying highp vec2 uv; void main(){ uv = a*0.5+0.5; gl_Position = vec4(a,0.,1.); }');
    gl.compileShader(cv);
    const cf = gl.createShader(gl.FRAGMENT_SHADER);
    gl.shaderSource(cf, 'precision mediump float; varying vec2 uv; uniform sampler2D tex; void main(){ gl_FragColor = texture2D(tex, uv); }');
    gl.compileShader(cf);
    copyPr = gl.createProgram(); gl.attachShader(copyPr, cv); gl.attachShader(copyPr, cf);
    gl.bindAttribLocation(copyPr, loc, 'a'); gl.linkProgram(copyPr);
  }
  if (GRID) {
    // Dot pass as in render/DotPass.java: lookups computed per vertex, mask repeated per dot
    // (@dots) or plain linear stretch (@scale)
    const dv = gl.createShader(gl.VERTEX_SHADER);
    gl.shaderSource(dv, 'attribute vec2 a; uniform highp vec2 uView, uOrigin, uBuf; uniform highp float uDot;' +
      ' varying highp vec2 vPic, vCell;' +
      ' void main(){ vec2 tc = a*0.5+0.5; vCell = (tc*uView - uOrigin)/uDot; vPic = vCell/uBuf;' +
      ' gl_Position = vec4(a,0.,1.); }');
    gl.compileShader(dv);
    const df = gl.createShader(gl.FRAGMENT_SHADER);
    gl.shaderSource(df, DOTS
      ? 'precision mediump float; varying vec2 vPic, vCell; uniform sampler2D uPic, uMask;' +
        ' void main(){ vec4 c = texture2D(uPic, vPic); float m = texture2D(uMask, vCell).r;' +
        ' gl_FragColor = vec4(c.rgb * m, c.a) * step(0.0, vCell.x); }'
      : 'precision mediump float; varying vec2 vPic, vCell; uniform sampler2D uPic;' +
        ' void main(){ gl_FragColor = texture2D(uPic, vPic); }');
    gl.compileShader(df);
    dotPr = gl.createProgram(); gl.attachShader(dotPr, dv); gl.attachShader(dotPr, df);
    gl.bindAttribLocation(dotPr, loc, 'a'); gl.linkProgram(dotPr);
    if (!gl.getProgramParameter(dotPr, gl.LINK_STATUS)) throw new Error('dot pass: ' + gl.getProgramInfoLog(dotPr));
    // mask (@dots only), as DotPass.buildMask: power of two >= px, each texel = the screen pixel it
    // falls into; the gap is round((1 - fill) * px) whole pixels, an odd one at the left / bottom
    if (DOTS) {
    let ms = 16; while (ms < dotPx && ms < 256) ms *= 2;
    const n = Math.round((1 - DOTS.fill) * dotPx), lo = (n + 1) >> 1, hi = n >> 1;
    const a = lo / dotPx, b = (dotPx - hi) / dotPx, r = DOTS.round * (b - a);
    const pix = tt => Math.floor((tt + 0.5) / ms * dotPx);
    const mask = new Uint8Array(ms * ms);
    for (let ty = 0; ty < ms; ty++) for (let tx = 0; tx < ms; tx++) {
      const kx = pix(tx), ky = pix(ty);
      let inside = kx >= lo && kx < dotPx - hi && ky >= lo && ky < dotPx - hi;
      if (inside && r > 0) {
        const u = (kx + 0.5) / dotPx, v = (ky + 0.5) / dotPx;
        const cx = Math.min(Math.max(u, a + r), b - r), cy = Math.min(Math.max(v, a + r), b - r);
        inside = (u - cx) * (u - cx) + (v - cy) * (v - cy) <= r * r;
      }
      mask[ty * ms + tx] = inside ? 255 : Math.round(DOTS.gap * 255);
    }
    maskTex = gl.createTexture(); gl.activeTexture(gl.TEXTURE0 + fbUnit + 1); gl.bindTexture(gl.TEXTURE_2D, maskTex);
    gl.pixelStorei(gl.UNPACK_ALIGNMENT, 1);
    gl.texImage2D(gl.TEXTURE_2D, 0, gl.LUMINANCE, ms, ms, 0, gl.LUMINANCE, gl.UNSIGNED_BYTE, mask);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.NEAREST);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, gl.NEAREST);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, gl.REPEAT);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.REPEAT);
    }
    gl.useProgram(dotPr);
    gl.uniform2f(gl.getUniformLocation(dotPr, 'uView'), W, H);
    gl.uniform2f(gl.getUniformLocation(dotPr, 'uOrigin'), DOTS ? Math.floor((W - cols * dotPx) / 2) : 0, 0);
    gl.uniform1f(gl.getUniformLocation(dotPr, 'uDot'), dotPx);
    gl.uniform2f(gl.getUniformLocation(dotPr, 'uBuf'), fbW, fbH);
    gl.uniform1i(gl.getUniformLocation(dotPr, 'uPic'), fbUnit);
    gl.uniform1i(gl.getUniformLocation(dotPr, 'uMask'), fbUnit + 1);
    gl.useProgram(pr);
  }
  const ss = cfg.slideshow; gl.uniform4f(U('iSlideshow'), ss[0], ss[1], ss[2], ss[3]);
  const ac = cfg.accent; gl.uniform3f(U('iAccent'), ac[0], ac[1], ac[2]);
  const th = cfg.theme; gl.uniform3f(U('iThemeColor'), th[0], th[1], th[2]);
  gl.uniform1f(U('iDarkTheme'), 1);            // the previews have the dark player background (BG)

  // ---- synthetic music: 120 bpm, kick on every beat, snare on 2 and 4, hats on eighths
  function rnd(i) { const x = Math.sin(i * 127.1 + 311.7) * 43758.5453; return x - Math.floor(x); }
  function smoothNoise(t, k) { const i = Math.floor(t), f = t - i, u = f*f*(3-2*f);
    return rnd(i + k*101) * (1-u) + rnd(i + 1 + k*101) * u; }
  function music(t) {
    const beat = t * 2.0, bp = beat - Math.floor(beat), bi = Math.floor(beat);
    const kick = Math.exp(-bp * 7.0);
    const snare = (bi % 2 === 1) ? Math.exp(-bp * 9.0) : 0.0;
    const hp = (beat * 2.0) % 1.0, hat = Math.exp(-hp * 14.0);
    return {kick, snare, hat, t};
  }
  // Like the app's FFT row of real music: fairly even across the width (the app levels the
  // spectrum), slightly falling to the right, moving with the beat and per band.
  function spectrum(m, x) {                       // x = 0..1 along the FFT row
    const body = (0.50 + 0.22 * smoothNoise(m.t * 2.5 + x * 7.0, 1)) * (1.0 - 0.30 * x);
    const bass = m.kick * 0.30 * Math.exp(-x * 5.0);
    const snr = m.snare * 0.18 * Math.exp(-Math.pow((x - 0.35) / 0.25, 2));
    const hat = m.hat * 0.14 * Math.exp(-Math.pow((x - 0.75) / 0.2, 2));
    const fine = 0.14 * (smoothNoise(m.t * 8.0 + x * 37.0, 2) - 0.5);
    return Math.max(0, Math.min(1, body + bass + snr + hat + fine));
  }
  const fft = new Float32Array(TW), peak = new Float32Array(TW), peakAge = new Float32Array(TW);
  const bands = new Float32Array(32), bandsPeak = new Float32Array(32), bandsAge = new Float32Array(32);
  const bytes = new Uint8Array(TW * 2), pbytes = new Uint8Array(TW);
  const hold = cfg.peakHold, fall = cfg.peakFall;
  // iLevels like the app: needles = RMS through a VU spring (w 13, damping 0.78), peaks held 0.5 s
  // then falling 1.5/s. Synthetic RMS around -11 dBFS with the beat, left and right a bit apart.
  const lv = new Float32Array(4), lvV = new Float32Array(2), lvAge = new Float32Array(2);
  function stepLevels(m, t, dt) {
    for (let ch = 0; ch < 2; ch++) {
      const rms = 0.20 + 0.13 * m.kick + 0.06 * m.snare + 0.05 * smoothNoise(t * 3.0, 5 + ch);
      const pk = Math.min(1, rms * (2.4 + 0.5 * smoothNoise(t * 4.0, 7 + ch)));
      for (let k = 0; k < 4; k++) {               // spring in small steps
        const h = dt / 4, a = 169 * (rms - lv[ch]) - 2 * 0.78 * 13 * lvV[ch];
        lvV[ch] += a * h; lv[ch] += lvV[ch] * h;
      }
      if (pk >= lv[2 + ch]) { lv[2 + ch] = pk; lvAge[ch] = 0; }
      else { lvAge[ch] += dt; if (lvAge[ch] > 0.5) lv[2 + ch] = Math.max(pk, lv[2 + ch] - 1.5 * dt); }
    }
  }
  function step(t, dt) {
    const m = music(t);
    stepLevels(m, t, dt);
    for (let i = 0; i < TW; i++) {
      const v = spectrum(m, i / (TW - 1));
      fft[i] = fft[i] * 0.3 + v * 0.7;
      if (fft[i] >= peak[i]) { peak[i] = fft[i]; peakAge[i] = 0; }
      else { peakAge[i] += dt; if (peakAge[i] > hold) peak[i] = Math.max(fft[i], peak[i] - fall * dt); }
      const amp = 0.25 + 0.45 * m.kick + 0.2 * m.snare;
      const x = i / TW;
      const w = 0.5 + 0.5 * amp * (0.6 * Math.sin(x * 6.2832 * 3 + t * 5) + 0.3 * Math.sin(x * 6.2832 * 11 + t * 13)
                                   + 0.1 * Math.sin(x * 6.2832 * 29 + t * 31));
      bytes[i] = Math.round(Math.max(0, Math.min(1, fft[i])) * 255);
      bytes[TW + i] = Math.round(Math.max(0, Math.min(1, w)) * 255);
      pbytes[i] = Math.round(Math.max(0, Math.min(1, peak[i])) * 255);
    }
    for (let k = 0; k < 32; k++) {                 // 30 Hz .. 20 kHz, log spaced, treble lift
      const v = spectrum(m, Math.pow(k / 31, 1.3) * 0.95) * (1 + 0.4 * k / 31);
      bands[k] = bands[k] * 0.3 + Math.min(1, v) * 0.7;
      if (bands[k] >= bandsPeak[k]) { bandsPeak[k] = bands[k]; bandsAge[k] = 0; }
      else { bandsAge[k] += dt; if (bandsAge[k] > hold) bandsPeak[k] = Math.max(bands[k], bandsPeak[k] - fall * dt); }
    }
  }
  function draw(t, frame, dt, grab) {
    gl.useProgram(pr);
    gl.uniform1f(U('iTimeDelta'), dt);
    gl.activeTexture(gl.TEXTURE0); gl.bindTexture(gl.TEXTURE_2D, audioTex);
    gl.texSubImage2D(gl.TEXTURE_2D, 0, 0, 0, TW, 2, gl.LUMINANCE, gl.UNSIGNED_BYTE, bytes);
    gl.activeTexture(gl.TEXTURE1); gl.bindTexture(gl.TEXTURE_2D, peakTex);
    gl.texSubImage2D(gl.TEXTURE_2D, 0, 0, 0, TW, 1, gl.LUMINANCE, gl.UNSIGNED_BYTE, pbytes);
    gl.uniform4fv(U('iBands'), bands); gl.uniform4fv(U('iBandsPeak'), bandsPeak);
    gl.uniform4fv(U('iLevels'), lv);
    gl.uniform1f(U('iTime'), t); gl.uniform1i(U('iFrame'), frame);
    if (GRID) {
      let px = 0;
      if (FB && FB.scroll > 0) { scrollAcc += FB.scroll * cols * dt; px = Math.floor(scrollAcc); scrollAcc -= px; }
      gl.uniform1f(U('iScroll'), px); gl.uniform2f(U('iFbShift'), px / fbW, 0);
      if (FB) { gl.activeTexture(gl.TEXTURE0 + fbUnit); gl.bindTexture(gl.TEXTURE_2D, fbT[1 - fbCur]); }
      const cur = FB ? fbCur : 0;
      gl.bindFramebuffer(gl.FRAMEBUFFER, fbF[cur]);
      gl.viewport(0, 0, cols, rows);
      gl.drawArrays(gl.TRIANGLE_STRIP, 0, 4);
      gl.bindFramebuffer(gl.FRAMEBUFFER, null);
      if (FB) fbCur = 1 - fbCur;
      if (!grab) return null;
      gl.useProgram(dotPr);
      gl.activeTexture(gl.TEXTURE0 + fbUnit); gl.bindTexture(gl.TEXTURE_2D, fbT[cur]);
      const lin = !DOTS && bufNearest;             // @scale stretches linear also for nearest feedback
      if (lin) { gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.LINEAR); gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, gl.LINEAR); }
      gl.viewport(0, 0, W, H); gl.clearColor(0, 0, 0, 0); gl.clear(gl.COLOR_BUFFER_BIT);
      gl.drawArrays(gl.TRIANGLE_STRIP, 0, 4);
      if (lin) { gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.NEAREST); gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, gl.NEAREST); }
    } else if (FB) {
      let px = 0;
      if (FB.scroll > 0) { scrollAcc += FB.scroll * fbW * dt; px = Math.floor(scrollAcc); scrollAcc -= px; }
      gl.uniform1f(U('iScroll'), px); gl.uniform2f(U('iFbShift'), px / fbW, 0);
      gl.activeTexture(gl.TEXTURE0 + fbUnit); gl.bindTexture(gl.TEXTURE_2D, fbT[1 - fbCur]);
      gl.bindFramebuffer(gl.FRAMEBUFFER, fbF[fbCur]);
      gl.viewport(0, 0, fbW, fbH);
      gl.drawArrays(gl.TRIANGLE_STRIP, 0, 4);
      gl.bindFramebuffer(gl.FRAMEBUFFER, null);
      gl.useProgram(copyPr);
      gl.activeTexture(gl.TEXTURE0 + fbUnit); gl.bindTexture(gl.TEXTURE_2D, fbT[fbCur]);
      gl.uniform1i(gl.getUniformLocation(copyPr, 'tex'), fbUnit);
      // the app copies with linear filtering (smooth upscaling of scale < 1), also for "nearest"
      gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.LINEAR);
      gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, gl.LINEAR);
      gl.viewport(0, 0, W, H); gl.clearColor(0, 0, 0, 0); gl.clear(gl.COLOR_BUFFER_BIT);
      gl.drawArrays(gl.TRIANGLE_STRIP, 0, 4);
      const flt = FB.nearest ? gl.NEAREST : gl.LINEAR;
      gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, flt);
      gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, flt);
      fbCur = 1 - fbCur;
    } else {
      if (!grab) return null;
      gl.viewport(0, 0, W, H); gl.clearColor(0, 0, 0, 0); gl.clear(gl.COLOR_BUFFER_BIT);
      gl.drawArrays(gl.TRIANGLE_STRIP, 0, 4);
    }
    return grab ? c.toDataURL('image/png') : null;
  }
  // warm up so smoothing and peaks are settled; feedback scenes draw the warm-up too, so their
  // trails / history have built up (as on a device that has been playing for a while)
  const dt = 1 / cfg.fps;
  const warm = FB ? Math.min(30.0, Math.max(1.0, cfg.warmup || 4.0)) : 1.0;
  let t = cfg.start - warm, frame = 0;
  while (t < cfg.start) { step(t, dt); if (FB) draw(t, frame, dt, false); t += dt; frame++; }
  const out = [];
  for (let i = 0; i < cfg.frames; i++) {
    step(t, dt);
    out.push(draw(t, frame, dt, true));
    t += dt; frame++;
  }
  return out;
}
"""


def embedded_images(src):
    imgs = []
    for m in re.finditer(r"/\*\s*@iChannel(\d)([^\n]*)\n(.*?)\*/", src, re.S):
        opts = m.group(2).lower().split()
        fmt = opts[0] if opts else "png"
        mime = {"jpg": "jpeg", "jpeg": "jpeg", "png": "png", "webp": "webp"}.get(fmt, "png")
        data = "".join(m.group(3).split())
        imgs.append({"channel": int(m.group(1)), "url": f"data:image/{mime};base64,{data}",
                     "nearest": "nearest" in opts, "repeat": "repeat" in opts})
    return imgs


def peak_settings(src):
    hold, fall = 0.5, 0.6          # VisualizerRenderer defaults
    m = re.search(r"/\*\s*@peak\b([^*]*)\*/", src)
    if m:
        for tok in m.group(1).split():
            k, _, v = tok.partition("=")
            try:
                if k == "hold": hold = float(v)
                if k == "fall": fall = float(v)
            except ValueError:
                pass
    return hold, fall


def render(src, size, frames, cfg):
    from PIL import Image, ImageDraw
    from playwright.sync_api import sync_playwright
    hold, fall = peak_settings(src)
    conf = {"w": size[0], "h": size[1], "frames": frames, "fps": cfg.get("fps", 15),
            "start": cfg.get("start", 2.0), "accent": cfg.get("accent", [0.85, 0.10, 0.12]), "theme": cfg.get("theme", [0.91, 0.12, 0.45]),
            "slideshow": cfg.get("slideshow", [0, 0, 0, 0]), "peakHold": hold, "peakFall": fall,
            "warmup": cfg.get("warmup", 4.0)}
    with sync_playwright() as p:
        # software WebGL, also on CI runners without a GPU. The Google Chrome installed on the
        # GitHub runners is used first (no browser download); else Playwright's own Chromium.
        args = ["--use-angle=swiftshader", "--use-gl=angle", "--enable-webgl",
                "--ignore-gpu-blocklist", "--enable-unsafe-swiftshader"]
        try:
            b = p.chromium.launch(channel="chrome", args=args)
        except Exception:
            b = p.chromium.launch(args=args)
        pg = b.new_page()
        pg.set_content("<html><body style='margin:0'></body></html>")
        urls = pg.evaluate(RENDER_JS, [src, embedded_images(src), conf])
        b.close()
    out = []
    ss = conf["slideshow"]
    for u in urls:
        im = Image.open(io.BytesIO(base64.b64decode(u.split(",", 1)[1]))).convert("RGBA")
        # toDataURL returns straight alpha; composite over the background like the player does
        frame = Image.alpha_composite(Image.new("RGBA", im.size, BG), im)
        if ss[2] > ss[0] + 0.01:
            # the player draws the slideshow image on top of the scene: a plain placeholder
            w, h = im.size
            ImageDraw.Draw(frame).rounded_rectangle(
                [ss[0] * w, (1 - ss[3]) * h, ss[2] * w, (1 - ss[1]) * h],
                radius=int(0.03 * h), fill=(48, 50, 56, 255))
        out.append(frame.convert("RGB"))
    return out



def save_previews(src, pv, thumb_path, preview_path):
    from PIL import Image
    print("  rendering thumbnail ...")
    # rendered at a typical head unit size (scenes lay out by pixels), then scaled down
    thumb = render(src, RENDER, 1, pv)[0].resize(THUMB, Image.LANCZOS)
    fps = int(pv.get("fps", 15))
    n = int(round(float(pv.get("seconds", 4.0)) * fps))
    print(f"  rendering preview ({n} frames) ...")
    frames = [f.resize(PREVIEW, Image.LANCZOS) for f in render(src, RENDER, n, pv)]
    thumb.save(thumb_path, "WEBP", quality=82, method=6)
    frames[0].save(preview_path, "WEBP", save_all=True, append_images=frames[1:],
                   duration=int(1000 / fps), loop=0, quality=70, method=4)
    print(f"  thumb {os.path.getsize(thumb_path)} B, preview {os.path.getsize(preview_path)} B")


def take_inbox():
    """Moves every inbox/*.ddsx to its versioned place. Returns the ids that got a new file."""
    new = set()
    if not os.path.isdir(INBOX):
        return new
    for name in sorted(os.listdir(INBOX)):
        path = os.path.join(INBOX, name)
        if not name.endswith(".ddsx"):
            continue
        sid, ver, _, _, _ = store_data(decrypt(path), f"inbox/{name}")
        os.makedirs(os.path.join(SCENES, sid), exist_ok=True)
        dst = os.path.join(SCENES, sid, f"{sid}-v{ver}.ddsx")
        data = open(path, "rb").read().strip()
        if os.path.exists(dst):
            if open(dst, "rb").read().strip() != data:
                sys.exit(f"inbox/{name}: {sid} v{ver} is already published with other content;"
                         f" raise version= in its @product line")
            print(f"inbox/{name}: {sid} v{ver} already published")
        else:
            newest = max(versions(sid), default=0)
            if ver < newest:
                sys.exit(f"inbox/{name}: {sid} v{ver} is older than the published v{newest}")
            with open(dst, "wb") as f:
                f.write(data)
            print(f"inbox/{name} -> {os.path.relpath(dst, ROOT)}")
            new.add(sid)
        os.remove(path)
    return new


def versions(sid):
    d = os.path.join(SCENES, sid)
    if not os.path.isdir(d):
        return []
    return [int(m.group(1)) for f in os.listdir(d)
            if (m := re.fullmatch(rf"{re.escape(sid)}-v(\d+)\.ddsx", f))]


def file_hash(path):
    """Short content hash of a file, for cache-busting picture addresses in the catalog."""
    with open(path, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()[:12]


def needs_render(force):
    """True if a run would render anything: new files in inbox/, a scene version without
    previews, or a forced id. Needs neither the key nor Pillow / Playwright."""
    if force:
        return True
    if os.path.isdir(INBOX) and any(f.endswith(".ddsx") for f in os.listdir(INBOX)):
        return True
    for sid in os.listdir(SCENES) if os.path.isdir(SCENES) else []:
        vs = versions(sid)
        if vs:
            base = os.path.join(SCENES, sid, f"{sid}-v{max(vs)}")
            if not (os.path.isfile(base + "-thumb.webp") and os.path.isfile(base + "-preview.webp")):
                return True
    return False


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--force", nargs="*", default=[], help="re-render these scene ids")
    ap.add_argument("--plan", action="store_true",
                    help="only report whether rendering is needed (render=true/false)")
    ap.add_argument("--icon", nargs=2, metavar=("SHADER", "OUT_PNG"),
                    help="render a 1024x1024 32-bit PNG product icon for the Play Console "
                         "(accent from the scene's @store preview) and exit")
    ap.add_argument("--icon-height", type=int, default=1024,
                    help="render taller than 1024 and keep the top square, e.g. to cut off "
                         "labels at the bottom (icons may not contain text)")
    ap.add_argument("--thumb", nargs=2, metavar=("SHADER", "OUT_WEBP"),
                    help="render a still thumbnail of a plain shader file (e.g. a scene built into "
                         "the app) and exit; no key or catalog involved")
    a = ap.parse_args()

    if a.icon:
        src = open(a.icon[0], encoding="utf-8").read()
        pv = {"start": 2.0}
        m = re.search(r"/\*\s*@store\s*(\{.*?\})\s*\*/", src, re.S)
        if m:
            p = json.loads(m.group(1)).get("preview", {})
            pv.update({k: p[k] for k in ("accent", "theme", "start") if k in p})
        img = render(src, (1024, max(1024, a.icon_height)), 1, pv)[0]
        img.crop((0, 0, 1024, 1024)).convert("RGBA").save(a.icon[1], "PNG")
        print(f"{a.icon[1]}: 1024x1024")
        return

    if a.thumb:
        from PIL import Image
        src = open(a.thumb[0], encoding="utf-8").read()
        # WebGL only accepts loops with a constant bound (GLSL ES 1.00 appendix A); Android GPUs
        # are less strict. For the thumbnail: constant bound, then break at the real one.
        src = re.sub(r"for\s*\(\s*int\s+(\w+)\s*=\s*0\s*;\s*\1\s*<\s*([A-Za-z_]\w*)\s*;"
                     r"\s*\1\s*\+\+\s*\)\s*\{",
                     r"for (int \1 = 0; \1 < 1024; \1++) { if (\1 >= \2) break;", src)
        img = render(src, RENDER, 1, {"start": 2.0})[0].resize(THUMB, Image.LANCZOS)
        img.save(a.thumb[1], "WEBP", quality=82, method=6)
        print(f"{a.thumb[1]}: {os.path.getsize(a.thumb[1])} B")
        return

    if a.plan:
        line = f"render={'true' if needs_render(a.force) else 'false'}"
        print(line)
        if os.environ.get("GITHUB_OUTPUT"):
            with open(os.environ["GITHUB_OUTPUT"], "a") as f:
                f.write(line + "\n")
        return

    take_inbox()

    cat_path = os.path.join(ROOT, "catalog.json")
    old_cat = json.load(open(cat_path, encoding="utf-8")) if os.path.exists(cat_path) else {"scenes": []}
    old = {s["id"]: s for s in old_cat.get("scenes", [])}
    today = datetime.date.today().isoformat()
    # "added": UTC time of the first publication, so the app can list the newest scenes first
    now = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    # Languages added after a scene was published, without a new scene version
    with open(os.path.join(ROOT, "tools", "translations.json"), encoding="utf-8") as f:
        extra = json.load(f)

    scenes = []
    for sid in sorted(os.listdir(SCENES)) if os.path.isdir(SCENES) else []:
        vs = versions(sid)
        if not vs:
            continue
        ver = max(vs)
        base = f"scenes/{sid}/{sid}-v{ver}"
        rel = {"file": base + ".ddsx", "thumb": base + "-thumb.webp", "preview": base + "-preview.webp"}
        ddse = os.path.join(ROOT, rel["file"])
        src = decrypt(ddse)
        pid, pver, min_app, free, store = store_data(src, rel["file"])
        if pid != sid or pver != ver:
            sys.exit(f"{rel['file']}: @product says scene_{pid} v{pver}")
        enc = open(ddse, "rb").read()

        thumb = os.path.join(ROOT, rel["thumb"])
        preview = os.path.join(ROOT, rel["preview"])
        if sid in a.force or not (os.path.isfile(thumb) and os.path.isfile(preview)):
            print(f"{sid} v{ver}")
            save_previews(src, store.get("preview", {}), thumb, preview)

        prev = old.get(sid)
        entry = {
            "id": sid,
            "product": None if free else f"scene_{sid}",
            "free": free,
            "version": ver,
            # a scene's own text wins over tools/translations.json
            "name": {**extra.get(sid, {}).get("name", {}), **store["name"]},
            "description": {**extra.get(sid, {}).get("description", {}), **store["description"]},
            "minAppVersion": min_app,
            "file": rel["file"],
            "size": len(enc),
            "sha256": hashlib.sha256(enc).hexdigest(),
            # ?h= content hash: a re-rendered picture (--force, same file name) gets a new
            # address, so the app's image cache can't keep showing the old one
            "thumb": rel["thumb"] + "?h=" + file_hash(thumb),
            "preview": rel["preview"] + "?h=" + file_hash(preview),
            "added": prev["added"] if prev else now,
            "updated": today,
        }
        strip = lambda e: {k: v for k, v in e.items() if k not in ("added", "updated")}
        if prev and strip(prev) == strip(entry):
            entry["updated"] = prev["updated"]
        scenes.append(entry)

    scenes.sort(key=lambda s: (s["added"], s["id"]))
    cat = {"format": CATALOG_FORMAT, "updated": old_cat.get("updated") or today, "scenes": scenes}
    if scenes != old_cat.get("scenes"):
        cat["updated"] = today
    with open(cat_path, "w", encoding="utf-8") as f:
        json.dump(cat, f, indent=2, ensure_ascii=False)
        f.write("\n")
    print(f"catalog: {len(scenes)} scene(s)")


if __name__ == "__main__":
    main()
