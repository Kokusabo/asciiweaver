"""Interactive exports (HTML/JS, Python curses, C# console). Each embeds the document as JSON plus a small runtime
that mirrors interact.Runtime. The JSON is the only user-controlled text; it is escaped for its host language."""
import json

from .fileio import doc_to_dict


def _data(doc):
    d = doc_to_dict(doc)
    for k in ('emitters', 'guides'):
        del d[k]
    return json.dumps(d, separators=(',', ':'))  # ASCII only: every non-ASCII char is a \u escape


_JS = r'''
const D=JSON.parse(document.getElementById('d').textContent),W=D.width,H=D.height,L=D.layers,FR=D.frames,R=D.rules||[],T=D.tags||[];
const G=FR.map(f=>f.grids.map(g=>({c:[...g.chars.join('')],f:g.fg,b:g.bg})));
const gp=(p,k,d)=>k in p?p[k]:d,P=r=>r.params||{};
let f=0,mx=null,my=null,vis=L.map(l=>l.visible),off={},src={},txt={},play=null;
const acc=R.map(_=>0),ins=R.map(_=>false);
const lay=n=>{const i=L.findIndex(l=>l.name===n);return i<0?null:i},tag=n=>T.find(t=>t.name===n);
function center(i){const g=G[f][i];let x0=1e9,x1=-1,y0=1e9,y1=-1;
 for(let k=0;k<g.c.length;k++)if(g.c[k]!==' '||(g.b&&g.b[k]!==null)){const x=k%W,y=Math.floor(k/W);
  x0=Math.min(x0,x);x1=Math.max(x1,x);y0=Math.min(y0,y);y1=Math.max(y1,y);}
 return x1<0?[(W-1)/2,(H-1)/2]:[(x0+x1)/2,(y0+y1)/2];}
function act(r){const p=P(r),a=r.action,i=lay(r.target||'');
 if(a==='play_tag'){const t=tag(p.tag);if(t){const s=[];for(let k=t.start;k<=Math.min(t.end,FR.length-1);k++)s.push(k);
  if(t.mode==='pingpong'){const n=s.length;for(let k=n-2;k>=1;k--)s.push(s[k]);}play=[s,0,0];f=s[0];}}
 else if(a==='goto_frame'){f=Math.max(0,Math.min(gp(p,'frame',0),FR.length-1));play=null;}
 else if(i===null)return;
 else if(a==='show_layer'||a==='hide_layer'||a==='toggle_layer')vis[i]=a==='show_layer'?true:a==='hide_layer'?false:!vis[i];
 else if(a==='set_text'){const x=gp(p,'tx',0),y=gp(p,'ty',0);txt[i]=(txt[i]||[]).filter(e=>e[0]!==x||e[1]!==y).concat([[x,y,gp(p,'text','')]]);}
 else if(mx!==null){const [cx,cy]=center(i),dx=mx-cx,dy=my-cy;
  if(a==='follow'){const k=1-gp(p,'lag',0.5),o=off[i]||[0,0];off[i]=[o[0]+(dx-o[0])*k,o[1]+(dy-o[1])*k];return;}
  const d=Math.sqrt(dx*dx+dy*dy),rad=gp(p,'radius',2),t=tag(p.tag);
  if(t){const n=d<=rad?0:1+(((Math.floor(Math.atan2(dy,dx)/(2*Math.PI)*8+0.5)%8)+8)%8);src[i]=Math.min(t.start+n,t.end,FR.length-1);}
  else{const k=d<=rad?1:rad/d;off[i]=[dx*k,dy*k];}}}
const hit=p=>{const x=gp(p,'x',0),y=gp(p,'y',0);return x<=mx&&mx<x+gp(p,'w',1)&&y<=my&&my<y+gp(p,'h',1);};
function tick(dt){R.forEach((r,i)=>{if(r.trigger==='timer'){const ms=gp(P(r),'ms',1000);acc[i]+=dt;if(acc[i]>=ms){acc[i]%=ms;act(r);}}});
 if(play){let [s,pos,a]=play;a+=dt;while(a>=Math.max(1,FR[s[pos]].duration)){a-=Math.max(1,FR[s[pos]].duration);pos=(pos+1)%s.length;}
  play=[s,pos,a];f=s[pos];}}
function ev(kind,d){d=d||{};if(kind==='tick')tick(d.dt||0);else if(kind==='move'||kind==='click'){mx=d.x;my=d.y;}
 R.forEach((r,i)=>{const p=P(r),t=r.trigger;
  if(t==='mouse_move'&&kind==='move')act(r);
  else if((t==='hover'||t==='leave')&&(kind==='move'||kind==='out')){const h=kind==='move'&&hit(p);if(h!==ins[i]&&h===(t==='hover'))act(r);ins[i]=h;}
  else if(t==='click'&&kind==='click'&&hit(p))act(r);
  else if(t==='key'&&kind==='key'&&d.ch===p.key)act(r);});}
function cells(){const N=W*H,gs=L.map((l,i)=>{const g=G[src[i]!==undefined?src[i]:f][i],o=off[i]||[0,0],ox=Math.floor(o[0]+0.5),oy=Math.floor(o[1]+0.5);
  const c=Array(N).fill(' '),fg=Array(N).fill(null),bg=Array(N).fill(null);
  for(let y=0;y<H;y++)for(let x=0;x<W;x++){const sx=x-ox,sy=y-oy;if(sx>=0&&sx<W&&sy>=0&&sy<H){const k=sy*W+sx,j=y*W+x;
   c[j]=g.c[k];fg[j]=g.f?g.f[k]:null;bg[j]=g.b?g.b[k]:null;}}
  for(const [x,y,s] of txt[i]||[])[...s].forEach((ch,k)=>{if(x+k>=0&&x+k<W&&y>=0&&y<H)c[y*W+x+k]=ch;});
  return {c,fg,bg};});
 const out=[];for(let k=0;k<N;k++){let ch=' ',fg=null,bg=null,found=false;
  for(let j=gs.length-1;j>=0;j--){if(!vis[j])continue;const g=gs[j];
   if(!found&&(g.c[k]!==' '||g.bg[k]!==null)){ch=g.c[k];fg=g.fg[k];found=true;}if(g.bg[k]!==null){bg=g.bg[k];break;}}
  out.push([ch,fg,bg]);}return out;}
const esc=s=>s.replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;'),hx=c=>'#'+c.toString(16).padStart(6,'0');
function html(){const o=cells();let s='';for(let y=0;y<H;y++){for(let x=0;x<W;x++){const [ch,fg,bg]=o[y*W+x];
  const st=(fg!==null?'color:'+hx(fg)+';':'')+(bg!==null?'background:'+hx(bg):'');s+=st?'<span style="'+st+'">'+esc(ch)+'</span>':esc(ch);}
  s+='\n';}return s;}
const pre=document.getElementById('s');
if(pre){let last='',t0=performance.now();
 const draw=()=>{const h=html();if(h!==last){pre.innerHTML=h;last=h;}},cell=e=>{const r=pre.getBoundingClientRect();
  return {x:Math.floor((e.clientX-r.left)/(r.width/W)),y:Math.floor((e.clientY-r.top)/(r.height/H))};};
 document.addEventListener('mousemove',e=>{ev('move',cell(e));draw();});
 document.documentElement.addEventListener('mouseleave',()=>{ev('out',{});draw();});
 document.addEventListener('click',e=>{ev('click',cell(e));draw();});
 document.addEventListener('keydown',e=>{if(e.key.length===1){ev('key',{ch:e.key});draw();}});
 setInterval(()=>{const n=performance.now();ev('tick',{dt:Math.min(n-t0,250)});t0=n;draw();},33);draw();}
if(typeof module!=='undefined')module.exports={ev,cells};
'''

_HTML = '''<!DOCTYPE html>
<html><head><meta charset="utf-8"><title>AsciiWeaver interactive</title>
<style>body{background:@@PAPER@@;color:@@INK@@;margin:2em}
pre{display:inline-block;font-family:"DejaVu Sans Mono","Fira Code",monospace;font-size:14px;line-height:1.2;margin:0}</style></head>
<body><pre id="s"></pre>
<script type="application/json" id="d">@@DATA@@</script>
<script>@@JS@@</script></body></html>
'''


def export_interactive_html(doc, ink='#d0d0d0', paper='#1b1d21'):
    # \u003c for every '<': the JSON can never close its script tag or open a comment
    data = _data(doc).replace('<', '\\u003c')
    return _HTML.replace('@@PAPER@@', paper).replace('@@INK@@', ink).replace('@@JS@@', _JS).replace('@@DATA@@', data)


_PY = r'''#!/usr/bin/env python3
"""Interactive ASCII, generated by AsciiWeaver. Move the mouse and click in a terminal; Esc quits."""
import curses
import json
import math
import os
import sys
import time

D = json.loads(@@DATA@@)


class Runtime:
    def __init__(s, d):
        s.w, s.h, s.layers, s.rules, s.tags = d['width'], d['height'], d['layers'], d.get('rules', []), d.get('tags', [])
        s.dur = [fr['duration'] for fr in d['frames']]
        s.G = [[(list(''.join(g['chars'])), g['fg'], g['bg']) for g in fr['grids']] for fr in d['frames']]
        s.f, s.mx, s.my, s.play = 0, None, None, None
        s.vis, s.off, s.src, s.text = [l['visible'] for l in s.layers], {}, {}, {}
        s.acc, s.inside = [0] * len(s.rules), [False] * len(s.rules)
        for r in s.rules:
            if r['trigger'] == 'start':
                s.do(r)

    def event(s, kind, **d):
        if kind == 'tick':
            s.tick(d.get('dt', 0))
        elif kind in ('move', 'click'):
            s.mx, s.my = d['x'], d['y']
        for i, r in enumerate(s.rules):
            p, t = r.get('params', {}), r['trigger']
            if t == 'mouse_move' and kind == 'move':
                s.do(r)
            elif t in ('hover', 'leave') and kind in ('move', 'out'):
                h = kind == 'move' and s.hit(p)
                if h != s.inside[i] and h == (t == 'hover'):
                    s.do(r)
                s.inside[i] = h
            elif t == 'click' and kind == 'click' and s.hit(p):
                s.do(r)
            elif t == 'key' and kind == 'key' and d.get('ch') == p.get('key'):
                s.do(r)

    def hit(s, p):
        x, y = p.get('x', 0), p.get('y', 0)
        return x <= s.mx < x + p.get('w', 1) and y <= s.my < y + p.get('h', 1)

    def tick(s, dt):
        for i, r in enumerate(s.rules):
            if r['trigger'] == 'timer':
                ms = r.get('params', {}).get('ms', 1000)
                s.acc[i] += dt
                if s.acc[i] >= ms:
                    s.acc[i] %= ms
                    s.do(r)
        if s.play:
            seq, pos, acc = s.play
            acc += dt
            while acc >= max(1, s.dur[seq[pos]]):
                acc -= max(1, s.dur[seq[pos]])
                pos = (pos + 1) % len(seq)
            s.play, s.f = [seq, pos, acc], seq[pos]

    def center(s, i):
        c, _, b = s.G[s.f][i]
        ks = [k for k in range(len(c)) if c[k] != ' ' or (b and b[k] is not None)]
        if not ks:
            return (s.w - 1) / 2, (s.h - 1) / 2
        xs, ys = [k % s.w for k in ks], [k // s.w for k in ks]
        return (min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2

    def do(s, r):
        p, a = r.get('params', {}), r['action']
        i = next((j for j, l in enumerate(s.layers) if l['name'] == r.get('target', '')), None)
        if a == 'play_tag':
            t = next((t for t in s.tags if t['name'] == p.get('tag')), None)
            if t:
                fwd = list(range(t['start'], min(t['end'], len(s.dur) - 1) + 1))
                s.play = [fwd + fwd[-2:0:-1] if t.get('mode') == 'pingpong' else fwd, 0, 0]
                s.f = fwd[0]
        elif a == 'goto_frame':
            s.f, s.play = max(0, min(p.get('frame', 0), len(s.dur) - 1)), None
        elif i is None:
            return
        elif a in ('show_layer', 'hide_layer', 'toggle_layer'):
            s.vis[i] = {'show_layer': True, 'hide_layer': False}.get(a, not s.vis[i])
        elif a == 'set_text':
            x, y = p.get('tx', 0), p.get('ty', 0)
            s.text[i] = [e for e in s.text.get(i, []) if e[:2] != [x, y]] + [[x, y, p.get('text', '')]]
        elif s.mx is not None:
            cx, cy = s.center(i)
            dx, dy = s.mx - cx, s.my - cy
            if a == 'follow':
                k = 1 - p.get('lag', 0.5)
                ox, oy = s.off.get(i, (0, 0))
                s.off[i] = (ox + (dx - ox) * k, oy + (dy - oy) * k)
                return
            d, rad = math.sqrt(dx * dx + dy * dy), p.get('radius', 2)
            t = next((t for t in s.tags if t['name'] == p.get('tag')), None)
            if t:
                n = 0 if d <= rad else 1 + (math.floor(math.atan2(dy, dx) / (2 * math.pi) * 8 + 0.5) % 8)
                s.src[i] = min(t['start'] + n, t['end'], len(s.dur) - 1)
            else:
                k = 1 if d <= rad else rad / d
                s.off[i] = (dx * k, dy * k)

    def cells(s):
        n, gs = s.w * s.h, []
        for i in range(len(s.layers)):
            c0, f0, b0 = s.G[s.src.get(i, s.f)][i]
            ox, oy = (math.floor(v + 0.5) for v in s.off.get(i, (0, 0)))
            c, fg, bg = [' '] * n, [None] * n, [None] * n
            for y in range(s.h):
                for x in range(s.w):
                    sx, sy = x - ox, y - oy
                    if 0 <= sx < s.w and 0 <= sy < s.h:
                        k, j = sy * s.w + sx, y * s.w + x
                        c[j], fg[j], bg[j] = c0[k], f0[k] if f0 else None, b0[k] if b0 else None
            for x, y, t in s.text.get(i, []):
                for k, ch in enumerate(t):
                    if 0 <= x + k < s.w and 0 <= y < s.h:
                        c[y * s.w + x + k] = ch
            gs.append((c, fg, bg))
        out = []
        for k in range(n):
            ch, fg, bg, found = ' ', None, None, False
            for j in range(len(gs) - 1, -1, -1):
                if not s.vis[j]:
                    continue
                c, f, b = gs[j]
                if not found and (c[k] != ' ' or b[k] is not None):
                    ch, fg, found = c[k], f[k], True
                if b[k] is not None:
                    bg = b[k]
                    break
            out.append((ch, fg, bg))
        return out


def xterm(c):
    q = lambda v: 0 if v < 48 else 1 if v < 115 else (v - 35) // 40
    return 16 + 36 * q(c >> 16 & 255) + 6 * q(c >> 8 & 255) + q(c & 255)


def run(scr):
    rt = Runtime(D)
    curses.curs_set(0)
    curses.mousemask(curses.ALL_MOUSE_EVENTS | curses.REPORT_MOUSE_POSITION)
    sys.stdout.write('\033[?1003h')  # xterm: report motion even with no button held
    sys.stdout.flush()
    colors = curses.has_colors() and curses.COLORS >= 256
    if colors:
        curses.start_color()
        curses.use_default_colors()
    pairs = {}

    def pair(fg, bg):
        if not colors or (fg, bg) == (None, None):
            return 0
        if (fg, bg) not in pairs and len(pairs) + 1 < curses.COLOR_PAIRS:
            curses.init_pair(len(pairs) + 1, -1 if fg is None else xterm(fg), -1 if bg is None else xterm(bg))
            pairs[(fg, bg)] = len(pairs) + 1
        return curses.color_pair(pairs.get((fg, bg), 0))

    scr.nodelay(True)
    t0 = time.monotonic()
    while True:
        k = scr.getch()
        while k != -1:
            if k == 27:
                return
            if k == curses.KEY_MOUSE:
                try:
                    _, x, y, _, st = curses.getmouse()
                except curses.error:
                    continue
                rt.event('move', x=x, y=y)
                if st & curses.BUTTON1_PRESSED:
                    rt.event('click', x=x, y=y)
            elif 32 <= k < 127:
                rt.event('key', ch=chr(k))
            k = scr.getch()
        now = time.monotonic()
        rt.event('tick', dt=min((now - t0) * 1000, 250))
        t0 = now
        rows, cols = scr.getmaxyx()
        cs = rt.cells()
        for y in range(min(rt.h, rows)):
            for x in range(min(rt.w, cols - 1)):
                ch, fg, bg = cs[y * rt.w + x]
                scr.addstr(y, x, ch, pair(fg, bg))
        scr.refresh()
        time.sleep(0.03)


if __name__ == '__main__':
    os.environ.setdefault('ESCDELAY', '25')
    try:
        curses.wrapper(run)
    except KeyboardInterrupt:
        pass
    finally:
        sys.stdout.write('\033[?1003l')  # curses.wrapper restores the screen, not this xterm mode
        sys.stdout.flush()
'''


def export_interactive_py(doc):
    return _PY.replace('@@DATA@@', repr(_data(doc)))  # a repr() string literal cannot be escaped out of


_CS = r'''// Interactive ASCII, generated by AsciiWeaver. Build: dotnet new console, replace Program.cs, dotnet run.
// A .NET console cannot read mouse motion without P/Invoke, so the cursor is driven by the keyboard:
//   arrow keys move the cursor (the "mouse"), Enter clicks, other keys fire key rules, Esc quits.
using System;
using System.Collections.Generic;
using System.Linq;
using System.Text;
using System.Text.Json.Nodes;
using System.Threading;

var D = JsonNode.Parse("@@DATA@@")!;
int W = (int)D["width"]!, H = (int)D["height"]!;
var L = D["layers"]!.AsArray();
var FR = D["frames"]!.AsArray();
var R = D["rules"]?.AsArray() ?? new JsonArray();
var T = D["tags"]?.AsArray() ?? new JsonArray();

int?[] Col(JsonNode? n) { var a = new int?[W * H]; if (n != null) for (int k = 0; k < a.Length; k++) a[k] = (int?)n.AsArray()[k]; return a; }
var G = new List<Grid[]>();
foreach (var fr in FR) {
    var gs = new List<Grid>();
    foreach (var g in fr!["grids"]!.AsArray()) {
        var c = new List<string>();
        foreach (var row in g!["chars"]!.AsArray()) foreach (var r in row!.GetValue<string>().EnumerateRunes()) c.Add(r.ToString());
        gs.Add(new Grid { C = c.ToArray(), F = Col(g["fg"]), B = Col(g["bg"]) });
    }
    G.Add(gs.ToArray());
}
int f = 0, mx = 0, my = 0;
bool has = false;
var vis = L.Select(l => (bool)l!["visible"]!).ToList();
var off = new Dictionary<int, (double, double)>();
var src = new Dictionary<int, int>();
var txt = new Dictionary<int, List<(int, int, string)>>();
List<int>? seq = null;
int pos = 0;
double pacc = 0;
var acc = new double[R.Count];
var ins = new bool[R.Count];

double Pn(JsonNode r, string k, double d) => r["params"]?[k] is JsonNode n ? (double)n : d;
string Ps(JsonNode r, string k) => r["params"]?[k] is JsonNode n ? (string)n! : "";
bool HasP(JsonNode r, string k) => r["params"]?[k] != null;
int Lay(string n) { for (int i = 0; i < L.Count; i++) if ((string)L[i]!["name"]! == n) return i; return -1; }
JsonNode? Tag(string n) => T.FirstOrDefault(t => (string)t!["name"]! == n);
bool Hit(JsonNode r) => Pn(r, "x", 0) <= mx && mx < Pn(r, "x", 0) + Pn(r, "w", 1) && Pn(r, "y", 0) <= my && my < Pn(r, "y", 0) + Pn(r, "h", 1);
(double, double) Center(int i) {
    var g = G[f][i]; int x0 = int.MaxValue, x1 = -1, y0 = int.MaxValue, y1 = -1;
    for (int k = 0; k < W * H; k++) if (g.C[k] != " " || g.B[k] != null) { int x = k % W, y = k / W; x0 = Math.Min(x0, x); x1 = Math.Max(x1, x); y0 = Math.Min(y0, y); y1 = Math.Max(y1, y); }
    return x1 < 0 ? ((W - 1) / 2.0, (H - 1) / 2.0) : ((x0 + x1) / 2.0, (y0 + y1) / 2.0);
}
void Act(JsonNode r) {
    string a = (string)r["action"]!;
    int i = Lay((string?)r["target"] ?? "");
    if (a == "play_tag") {
        var t = Tag(Ps(r, "tag"));
        if (t != null) {
            var q = new List<int>();
            for (int k = (int)t["start"]!; k <= Math.Min((int)t["end"]!, FR.Count - 1); k++) q.Add(k);
            if ((string?)t["mode"] == "pingpong") { int n = q.Count; for (int k = n - 2; k >= 1; k--) q.Add(q[k]); }
            seq = q; pos = 0; pacc = 0; f = q[0];
        }
    } else if (a == "goto_frame") { f = Math.Max(0, Math.Min((int)Pn(r, "frame", 0), FR.Count - 1)); seq = null; }
    else if (i < 0) return;
    else if (a == "show_layer" || a == "hide_layer" || a == "toggle_layer") vis[i] = a == "show_layer" ? true : a == "hide_layer" ? false : !vis[i];
    else if (a == "set_text") {
        int x = (int)Pn(r, "tx", 0), y = (int)Pn(r, "ty", 0);
        var l = txt.GetValueOrDefault(i) ?? new List<(int, int, string)>();
        l = l.Where(e => e.Item1 != x || e.Item2 != y).ToList(); l.Add((x, y, Ps(r, "text"))); txt[i] = l;
    } else if (has) {
        var (cx, cy) = Center(i); double dx = mx - cx, dy = my - cy;
        if (a == "follow") {
            double k = 1 - Pn(r, "lag", 0.5); var o = off.GetValueOrDefault(i);
            off[i] = (o.Item1 + (dx - o.Item1) * k, o.Item2 + (dy - o.Item2) * k); return;
        }
        double d = Math.Sqrt(dx * dx + dy * dy), rad = Pn(r, "radius", 2);
        var t = Tag(Ps(r, "tag"));
        if (t != null) {
            int n = d <= rad ? 0 : 1 + (((int)Math.Floor(Math.Atan2(dy, dx) / (2 * Math.PI) * 8 + 0.5) % 8) + 8) % 8;
            src[i] = Math.Min(Math.Min((int)t["start"]! + n, (int)t["end"]!), FR.Count - 1);
        } else { double k = d <= rad ? 1 : rad / d; off[i] = (dx * k, dy * k); }
    }
}
void Tick(double dt) {
    for (int i = 0; i < R.Count; i++) if ((string)R[i]!["trigger"]! == "timer") {
        double ms = Pn(R[i]!, "ms", 1000); acc[i] += dt;
        if (acc[i] >= ms) { acc[i] %= ms; Act(R[i]!); }
    }
    if (seq != null) {
        pacc += dt;
        while (pacc >= Math.Max(1, (int)FR[seq[pos]]!["duration"]!)) { pacc -= Math.Max(1, (int)FR[seq[pos]]!["duration"]!); pos = (pos + 1) % seq.Count; }
        f = seq[pos];
    }
}
void Ev(string kind, string ch = "") {
    if (kind == "tick") return;
    for (int i = 0; i < R.Count; i++) {
        var r = R[i]!; string t = (string)r["trigger"]!;
        if (t == "mouse_move" && kind == "move") Act(r);
        else if ((t == "hover" || t == "leave") && (kind == "move" || kind == "out")) { bool h = kind == "move" && Hit(r); if (h != ins[i] && h == (t == "hover")) Act(r); ins[i] = h; }
        else if (t == "click" && kind == "click" && Hit(r)) Act(r);
        else if (t == "key" && kind == "key" && HasP(r, "key") && Ps(r, "key") == ch) Act(r);
    }
}
string Render() {
    int N = W * H;
    var gs = new List<(string[] c, int?[] f, int?[] b)>();
    for (int i = 0; i < L.Count; i++) {
        var g = G[src.TryGetValue(i, out var sf) ? sf : f][i];
        var o = off.GetValueOrDefault(i); int ox = (int)Math.Floor(o.Item1 + 0.5), oy = (int)Math.Floor(o.Item2 + 0.5);
        var c = Enumerable.Repeat(" ", N).ToArray(); var fg = new int?[N]; var bg = new int?[N];
        for (int y = 0; y < H; y++) for (int x = 0; x < W; x++) {
            int sx = x - ox, sy = y - oy;
            if (sx >= 0 && sx < W && sy >= 0 && sy < H) { int k = sy * W + sx, j = y * W + x; c[j] = g.C[k]; fg[j] = g.F[k]; bg[j] = g.B[k]; }
        }
        foreach (var (x, y, s) in txt.GetValueOrDefault(i) ?? new List<(int, int, string)>()) {
            int k = 0;
            foreach (var rune in s.EnumerateRunes()) { if (x + k >= 0 && x + k < W && y >= 0 && y < H) c[y * W + x + k] = rune.ToString(); k++; }
        }
        gs.Add((c, fg, bg));
    }
    var sb = new StringBuilder("\u001b[H");
    for (int y = 0; y < H; y++) {
        for (int x = 0; x < W; x++) {
            int k = y * W + x; string ch = " "; int? fgc = null, bgc = null; bool found = false;
            for (int j = gs.Count - 1; j >= 0; j--) {
                if (!vis[j]) continue;
                if (!found && (gs[j].c[k] != " " || gs[j].b[k] != null)) { ch = gs[j].c[k]; fgc = gs[j].f[k]; found = true; }
                if (gs[j].b[k] != null) { bgc = gs[j].b[k]; break; }
            }
            sb.Append("\u001b[0m");
            if (fgc is int a) sb.Append($"\u001b[38;2;{a >> 16 & 255};{a >> 8 & 255};{a & 255}m");
            if (bgc is int b) sb.Append($"\u001b[48;2;{b >> 16 & 255};{b >> 8 & 255};{b & 255}m");
            sb.Append(ch);
        }
        sb.Append("\u001b[0m\u001b[K\n");
    }
    return sb.ToString();
}

Console.OutputEncoding = Encoding.UTF8;
Console.Clear();
int cx0 = W / 2, cy0 = H / 2;
mx = cx0; my = cy0;
foreach (var r in R) if ((string)r!["trigger"]! == "start") Act(r!);
var sw = System.Diagnostics.Stopwatch.StartNew();
long last = 0;
try {
    while (true) {
        while (Console.KeyAvailable) {
            var k = Console.ReadKey(true);
            if (k.Key == ConsoleKey.Escape) return;
            if (k.Key == ConsoleKey.LeftArrow) mx = Math.Max(0, mx - 1);
            else if (k.Key == ConsoleKey.RightArrow) mx = Math.Min(W - 1, mx + 1);
            else if (k.Key == ConsoleKey.UpArrow) my = Math.Max(0, my - 1);
            else if (k.Key == ConsoleKey.DownArrow) my = Math.Min(H - 1, my + 1);
            else if (k.Key == ConsoleKey.Enter) { has = true; Ev("click"); continue; }
            else { if (k.KeyChar >= ' ') Ev("key", k.KeyChar.ToString()); continue; }
            has = true; Ev("move");
        }
        long now = sw.ElapsedMilliseconds; Tick(Math.Min(now - last, 250)); last = now;
        Console.Write(Render());
        Console.SetCursorPosition(mx, my);
        Thread.Sleep(30);
    }
} finally { Console.Write("\u001b[0m"); Console.SetCursorPosition(0, Math.Min(H, Console.BufferHeight - 1)); Console.WriteLine(); }

class Grid { public string[] C = null!; public int?[] F = null!, B = null!; }
'''


def export_interactive_cs(doc):
    s = _data(doc).replace('\\', '\\\\').replace('"', '\\"')  # the JSON is ASCII and one line, so this makes a valid C# literal
    return _CS.replace('@@DATA@@', s)
