import html,textwrap,re,collections
names={int(l.split('|')[0]):l.split('|')[1] for l in open('d.txt')}
rows={}
for l in open('w.txt'):
    n,p,s=l.rstrip('\n').split('|')
    rows[int(n)]=([int(x) for x in p.split(',') if x],s.split(';'))
assert sorted(rows)==list(range(1,176))
for n,(p,s) in rows.items():
    assert all(x<n for x in p),(n,p)
    for i,t in enumerate(s):
        if t[0]=='?':
            q,k=t[1:].split('>'); assert 1<=int(k)<=i and 0<i<len(s)-1,(n,t)
kids=collections.defaultdict(list)
for n,(p,_) in rows.items():
    for x in p: kids[x].append(n)
e=html.escape
def svg(n,steps):
    W=340;cx=185;y=6;boxes=[];out=[]
    for i,t in enumerate(steps):
        dec=t[0]=='?'
        lab=t[1:].split('>')[0]+'?' if dec else t
        lines=textwrap.wrap(lab,28 if dec else 36)
        h=(len(lines)*15+30) if dec else (len(lines)*15+16)
        boxes.append((y,h,lines,dec,t)); y+=h+22
    H=y-14
    ends={0,len(steps)-1}
    for i,(y,h,lines,dec,t) in enumerate(boxes):
        if i<len(boxes)-1:
            out.append(f'<path class="a" d="M{cx} {y+h}v19" marker-end="url(#h)"/>')
            if dec: out.append(f'<text class="s" x="{cx+8}" y="{y+h+14}">yes</text>')
        if dec:
            out.append(f'<path class="d" d="M{cx} {y}L{cx+140} {y+h/2}L{cx} {y+h}L{cx-140} {y+h/2}Z"/>')
            k=int(t.split('>')[1])-1; ty,th=boxes[k][0],boxes[k][1]
            tx=cx-(140 if boxes[k][3] else 125)
            out.append(f'<path class="a" d="M{cx-140} {y+h/2}H16V{ty+th/2}H{tx-2}" marker-end="url(#h)"/><text class="s" x="20" y="{y+h/2-5}">no</text>')
        else:
            cls='io' if i in ends else 'p'
            out.append(f'<rect class="{cls}" x="{cx-125}" y="{y}" width="250" height="{h}" rx="{h/2 if i in ends else 5}"/>')
        ty=y+h/2-(len(lines)-1)*7.5+4
        for j,ln in enumerate(lines): out.append(f'<text x="{cx}" y="{ty+j*15}">{e(ln)}</text>')
    return f'<svg viewBox="0 0 {W} {H}" width="{W}" role="img" aria-label="workflow: {e(names[n])}">'+''.join(out)+'</svg>'
def chips(l): return ' '.join(f'<a href="#a{x}">{x}</a>' for x in l) or '—'
head='''<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>175 workflows</title>
<meta name="claude:search" content="Flowcharts for 175 algorithms and imagined future AI capabilities, numbered in order, with links showing which ones build on which. Search by name or number and follow the links between diagrams.">
<style>
:root{--bg:#f6f4ee;--fg:#1d2421;--card:#fff;--line:#6b7a72;--p:#eef3ef;--io:#dcead9;--d:#f6ead0}
@media(prefers-color-scheme:dark){:root{--bg:#121614;--fg:#e6ece8;--card:#1a201d;--line:#8ea098;--p:#242d28;--io:#2b3d2c;--d:#40371f}}
@media (prefers-reduced-motion:reduce){*,*::before,*::after{animation:none!important;transition:none!important}}
body{margin:0;background:var(--bg);color:var(--fg);font:15px/1.5 system-ui,sans-serif}
main,header{max-width:1180px;margin:auto;padding:16px}
a{color:inherit}
input{width:100%;box-sizing:border-box;padding:10px;font:inherit;background:var(--card);color:var(--fg);border:1px solid var(--line);border-radius:6px}
#g{display:grid;grid-template-columns:repeat(auto-fill,minmax(300px,1fr));gap:14px;align-items:start}
article,section.m{background:var(--card);border-radius:10px;padding:12px;min-width:0}
article.f{border:2px dashed var(--line)}
article:target{outline:3px solid #c9962c}
h2{font-size:16px;margin:0 0 8px}
svg{display:block;max-width:100%;height:auto;margin:auto}
svg text{fill:var(--fg);font-size:12px;text-anchor:middle}
svg .s{font-size:10px;text-anchor:start}
.p{fill:var(--p);stroke:var(--line)}.io{fill:var(--io);stroke:var(--line)}.d{fill:var(--d);stroke:var(--line)}
.a{fill:none;stroke:var(--line);stroke-width:1.3}
.r{font-size:13px;margin:8px 0 0}
.r a{display:inline-block;padding:0 3px}
</style></head><body>
<svg width="0" height="0" style="position:absolute" aria-hidden="true"><defs><marker id="h" viewBox="0 0 8 8" refX="7" refY="4" markerWidth="7" markerHeight="7" orient="auto"><path d="M0 0L8 4L0 8z" fill="var(--line)"/></marker></defs></svg>
<header><h1>175 workflows</h1>
<p>simplified teaching diagrams, not implementation specs. "builds on" shows my reading of the main influences, not a documented family tree. dashed cards (156–175) are imagined future workflows. several recent commercial models have not published their inner workings.</p></header>
<main>'''
master=[("the shape most of them share",["something comes in","turn it into numbers or symbols","predict, search or generate","?good enough>2","a person or the world gets the result"])]
fam=[("rules and logic","14 → 21 → 26 → 34 → 36 → 79"),("neurons and deep networks","8 → 18 → 47 → 82 → 92 → 101"),("search and games","6 → 15 → 76 → 97 → 105 → 110"),("probability","1 → 46 → 74 ; 5 → 30 → 33"),("language","75 → 83 → 87 → 88 → 101 → 111 → 128"),("generation","84 → 94 → 114 → 125 → 140"),("agents","121 → 127 → 143 → 145 → 156 → 163"),("discovery","116 → 141 → 167 → 168 → 174 → 175")]
names_x={}
def link(s): return re.sub(r'\d+',lambda m:f'<a href="#a{m[0]}">{m[0]} {e(names[int(m[0])])}</a>',s)
names['x']=''
def msvg(steps):
    names[0]='the common loop'; return svg(0,steps)
m='<section class="m"><h2>workflow of the workflows</h2>'+msvg(master[0][1])+'<h2>how the lines run into each other</h2>'+''.join(f'<p class="r"><b>{a}:</b> {link(b)}</p>' for a,b in fam)+'</section>'
cards=''
for n in range(1,176):
    p,s=rows[n]
    cards+=f'<article id="a{n}"{" class=\"f\"" if n>155 else ""} data-t="{n} {e(names[n])}"><h2>{n}. {e(names[n])}</h2>{svg(n,s)}<p class="r">builds on: {chips(p)}<br>leads to: {chips(kids[n])}</p></article>\n'
tail='''</main><script>
const q=document.getElementById('q'),c=[...document.querySelectorAll('article')];
q.addEventListener('input',()=>{const v=q.value.trim().toLowerCase();c.forEach(a=>a.hidden=v&&!(/^\\d+$/.test(v)?a.id==='a'+v:a.dataset.t.includes(v)))});
addEventListener('click',ev=>{if(ev.target.closest('a[href^="#a"]')){q.value='';c.forEach(a=>a.hidden=false)}});
</script></body></html>'''
open('index.html','w').write(head+m+'<p><input id="q" type="search" placeholder="search by name or number" aria-label="search workflows"></p><div id="g">'+cards+'</div>'+tail)
print('ok',len(open('index.html').read()))
