import json, re, sys
sys.path.insert(0, '/home/user/nr'); from logo import logo
import subprocess
sys.path.insert(0, '/home/user/ig-newsroom/tools'); import prepublish_check as PC
D = '/home/user/nr/fonts/'
F = ''.join(f"@font-face{{font-family:{n};font-weight:100 900;src:url(file://{D}{f}-{s}-wght-normal.woff2)}}" for n, f in (('Geist', 'geist'), ('GM', 'geist-mono')) for s in ('latin', 'latin-ext'))
CSS = F + open('base_css.txt').read() + open('extra_css.txt').read() + '.kick span.dy{color:var(--fg,#F5F3F8);font-weight:600}.L .kick span.dy{color:#16131E}.V .kick span.dy{color:#fff}'
exec(open('helpers.txt').read())          # N, bar(), grid(), line svg
def kbar(lbl, v, mx, c):
    return f'<div class=bl><span>{lbl}</span><b>{v}%</b></div><div class=tr><div class=fi style="width:{100*v/mx:.0f}%;{c}"></div></div>'
K = 'background:linear-gradient(90deg,#C4B5FD,#7C3AED)'; E = 'background:#4B4458'
EU, KS = '2026-12-15', '2026-06-05'        # Eurostat ddn-20261215-2 ; isoc_ai_iaiu last update
S = [  # theme, data_years, source_published, footer source, body
 ('D', [2025], KS, 'Eurostat (isoc_ai_iaiu)', '<h1 style="font-size:104px">Kosova përdor <em>më shumë AI</em> se BE-ja.</h1><p>Kanë përdorur AI gjeneruese në 3 muajt e fundit, mosha 16 deri 74, viti 2025.</p><div class=vis style="padding-top:10px">'+kbar('Kosovë',45,50,K)+kbar('BE',33,50,E)+'<div class=note style="margin-top:28px">FIRMAT NË KOSOVË? EUROSTAT NUK KA SHIFËR.</div></div>'),
 ('D', [2025, 2026], EU, 'Eurostat, INSTAT', '<h2>Shqipëria po rritet.<br><em>BE&#8209;ja më shpejt.</em></h2><p>Dallimi ishte 11 pikë përqindjeje në 2025. Në 2026 është 20.</p><div class=vis>'+line+'<div class=note>FIRMAT ME 10 OSE MË SHUMË TË PUNËSUAR QË PËRDORIN AI</div></div>'),
 ('L', [2026], EU, 'Eurostat, INSTAT', '<h2>Në nivelin e <em>Rumanisë,</em> e fundit në BE</h2><div class=vis>'+bar('','Danimarkë',58.8,60)+bar('eu','Mesatarja BE',32.5,60)+bar('','Poloni',17.5,60)+bar('','Bullgari',17.2,60)+bar('hi','Shqipëri',12.4,60)+bar('','Rumani',12.0,60)+'<div class=note>FIRMAT QË PËRDORIN AI · SHQIPËRIA SIPAS INSTAT</div></div>'),
 ('D', [2025], KS, 'Eurostat (isoc_ai_iaiu)', '<h2>Ku e përdorin <em>kosovarët?</em></h2><div class=vis style="padding-bottom:110px">'+kbar('Për punë · Kosovë',24,45,K)+kbar('Për punë · BE',15,45,E)+kbar('Për shkollim · Kosovë',20,45,K)+kbar('Për shkollim · BE',9,45,E)+'<div class=note style="margin-top:24px">PËR FIRMAT NË KOSOVË EUROSTAT NUK KA SHIFËR.</div></div>'),
 ('L', [2026], EU, 'Eurostat', '<h2>Pse u ndalën firmat?<br><em>U mungon dija.</em></h2><div class=vis><div><div class=big2 style="color:#7C3AED">67%</div><p style="margin-top:20px;color:#16131E">nuk kanë njohuritë e duhura</p></div><div style="display:grid;grid-template-columns:1fr 1fr;gap:40px;border-top:3px solid #DDD6EA;padding-top:36px;margin-top:14px"><div><div class=big2 style="font-size:104px">55%</div><p style="font-size:36px;margin-top:16px">shqetësohen për të dhënat dhe privatësinë</p></div><div><div class=big2 style="font-size:104px">54%</div><p style="font-size:36px;margin-top:16px">nuk i kanë të qarta pasojat ligjore</p></div></div><div class=note>FIRMAT NË BE QË E MENDUAN AI-NË, POR NUK E PËRDORIN</div></div>'),
 ('V', [2026], EU, 'Eurostat', '<h2>Ku e përdorin ata që kanë nisur?</h2><div class=vis style="justify-content:flex-start;margin-top:60px;gap:44px"><div style="display:flex;align-items:center;gap:40px"><div class=big2 style="font-size:150px;flex:none;width:350px">41%</div><p style="margin:0;color:#fff">marketing dhe shitje</p></div><div style="display:flex;align-items:center;gap:40px"><div class=big2 style="font-size:150px;flex:none;width:350px">40%</div><p style="margin:0;color:#fff">administratë dhe menaxhim</p></div><div class=note style="color:#E4DBFF">NGA FIRMAT NË BE QË PËRDORIN AI</div></div><div class=cta>Ndiq @diamantbajra për AI-në, me shifra</div>'),
]
caption = open('caption.txt', encoding='utf-8').read()
spec = {"caption": caption, "slides": []}
for i, (t, ys, pub, src, body) in enumerate(S, 1):
    h = (f'<!DOCTYPE html><html lang=sq><meta charset=utf-8><style>{CSS}</style><div class="s {t}"><div class=grid></div>'
         f'<div class=top>{logo(52)}<div class=kick><b>LAJM</b><span class=dy>TË DHËNAT: {PC.label(ys)}</span></div></div>{body}'
         f'<div class=ft><span>@diamantbajra</span><span>Burimi: {src}</span><span>{i}/{N}</span></div></div>')
    spec["slides"].append({"data_years": ys, "source_published": pub, "html": h})
json.dump(spec, open('out/spec.json', 'w'), ensure_ascii=False)
errs = PC.check(spec)
if errs:
    print('\n'.join('BLLOKUAR: ' + e for e in errs)); sys.exit(1)   # no render, no publish
for i, sl in enumerate(spec["slides"], 1):
    open(f'out/f{i}.html', 'w').write(sl["html"])
    subprocess.run(['google-chrome','--headless=new','--no-sandbox','--disable-gpu','--hide-scrollbars','--force-device-scale-factor=1','--virtual-time-budget=3000','--window-size=1080,1350',f'--screenshot=out/f{i}.png',f'file:///home/user/nr/out/f{i}.html'],capture_output=True)
    subprocess.run(['python3','-c',f"from PIL import Image;Image.open('out/f{i}.png').convert('RGB').save('out/f{i}.jpg',quality=92)"],check=True)
print('ok')
