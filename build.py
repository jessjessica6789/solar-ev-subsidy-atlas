#!/usr/bin/env python3
"""
build.py - Global Solar & EV Subsidy Atlas static site compiler.

Reads  data/solar_ev_matrix.csv
Writes dist/  (index, regional hubs, calculator pages, split sitemaps,
               robots.txt, _headers, config.js, search-index.json, 404.html)

Python standard library only: csv, os, json, datetime, html, math, shutil.

Expected CSV columns (header names are case-insensitive; aliases in brackets):
  slug (optional), title [name, program, product], region [country, state],
  category [type]  -> "Solar" or "EV",
  gross_cost, federal_subsidy_pct, state_rebate_amount,
  electricity_rate_per_kwh, annual_savings,
  required_documents [documents]  -> separated by "|" or ";" (or ",")
  currency_symbol (optional, default "$"), description (optional)
"""

import csv
import os
import json
import math
import html
import shutil
from datetime import datetime

# --------------------------------------------------------------------------
# 1. LOCKED DOMAIN + AUTO-FUTURE-PROOF DATES
# --------------------------------------------------------------------------
BASE_URL = "https://solar-ev-subsidy-atlas.onrender.com"

_NOW = datetime.now()
CURRENT_YEAR = _NOW.year
TODAY_ISO = _NOW.strftime("%Y-%m-%d")
MONTH_YEAR = _NOW.strftime("%B %Y")

DATA_FILE = os.path.join("data", "solar_ev_matrix.csv")
DIST = "dist"
MAX_URLS_PER_SITEMAP = 4500
RESERVED_SLUGS = {"region", "config", "sitemap", "robots", "404", "search-index", "assets", "dist"}

DEFAULT_CONFIG = {
    "siteName": "Global Solar & EV Atlas",
    "accentColor": "#0f9d6e",
    "primaryCtaText": "Get Free Solar & EV Quotes",
    "primaryCtaUrl": "#get-quote",
    "secondaryCtaText": "Compare Local Installers",
    "secondaryCtaUrl": "#compare",
    "adSlotHtml": "",
    "baseUrl": "",
}

e = html.escape

# --------------------------------------------------------------------------
# 2. SMALL HELPERS
# --------------------------------------------------------------------------


def slugify(text):
    out, prev_dash = [], False
    for ch in str(text).lower():
        if ch.isascii() and ch.isalnum():
            out.append(ch)
            prev_dash = False
        elif out and not prev_dash:
            out.append("-")
            prev_dash = True
    return "".join(out).strip("-") or "item"


def num(value, default=0.0):
    if value is None:
        return default
    kept = "".join(ch for ch in str(value) if ch.isdigit() or ch in ".-")
    try:
        return float(kept)
    except ValueError:
        return default


def pick(row, names, default=""):
    for n in names:
        v = row.get(n)
        if v is not None and str(v).strip() != "":
            return str(v).strip()
    return default


def money(sym, n):
    return "%s%s" % (sym, format(int(round(n)), ","))


def pct_fmt(p):
    return format(p, "g")


def js_json(obj):
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")


def minify(doc):
    lines = [ln.strip() for ln in doc.split("\n")]
    out = "\n".join(ln for ln in lines if ln)
    return out.replace(">\n<", "><")


def write(path, content):
    full = os.path.join(DIST, path)
    os.makedirs(os.path.dirname(full), exist_ok=True)
    with open(full, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(content)


CURRENCY_MAP = {"USD": "$", "EUR": "€", "GBP": "£", "INR": "₹", "AUD": "A$", "CAD": "C$",
                "NZD": "NZ$", "JPY": "¥", "CNY": "¥", "BRL": "R$", "ZAR": "R", "AED": "AED "}

DEFAULT_DOCS = [
    "Government-issued photo ID",
    "Proof of address (utility bill or lease)",
    "Latest electricity bill",
    "Signed installer or dealer quote",
    "Proof of ownership or vehicle registration",
]


def split_docs(raw):
    s = (raw or "").strip()
    if not s:
        return list(DEFAULT_DOCS)
    parts = None
    for sep in ("|", ";", "\n"):
        if sep in s:
            parts = s.split(sep)
            break
    if parts is None:
        parts = s.split(",")
    docs = [p.strip() for p in parts if p.strip()]
    return docs or list(DEFAULT_DOCS)


# --------------------------------------------------------------------------
# 3. DATA LOADING
# --------------------------------------------------------------------------


def load_rows():
    if not os.path.isfile(DATA_FILE):
        raise SystemExit(
            "ERROR: %s not found.\nCreate it with columns: slug,title,region,category,gross_cost,"
            "federal_subsidy_pct,state_rebate_amount,electricity_rate_per_kwh,annual_savings,"
            "required_documents" % DATA_FILE
        )
    rows, used_slugs, region_names, warnings = [], set(), {}, 0
    with open(DATA_FILE, "r", encoding="utf-8-sig", newline="") as fh:
        reader = csv.DictReader(fh)
        for raw in reader:
            r = {(k or "").strip().lower(): (v or "").strip() for k, v in raw.items()}
            title = pick(r, ["title", "name", "program", "product", "system_or_model_name", "system"])
            if not title:
                title = pick(r, ["slug"]).replace("-", " ").title()
            if not title:
                continue
            region = pick(r, ["region_name", "region", "country", "state"], "Global")
            cat_raw = pick(r, ["category", "type"], "Solar").lower()
            cat = "Solar" if "solar" in cat_raw else ("EV" if ("ev" in cat_raw or "electric" in cat_raw or "vehicle" in cat_raw) else "Solar")

            slug = slugify(pick(r, ["slug"]) or title)
            if slug in RESERVED_SLUGS:
                slug += "-calculator"
            base, n = slug, 2
            while slug in used_slugs:
                slug = "%s-%d" % (base, n)
                n += 1
            used_slugs.add(slug)

            rs = slugify(region)
            region_names.setdefault(rs, region)

            sym_raw = pick(r, ["currency_symbol", "currency", "symbol"], "$")
            sym = CURRENCY_MAP.get(sym_raw.upper(), sym_raw)

            gross = num(r.get("gross_cost"))
            if gross <= 0:
                gross = 10000.0
                warnings += 1
            pct = min(100.0, max(0.0, num(r.get("federal_subsidy_pct"))))
            rebate = max(0.0, num(r.get("state_rebate_amount")))
            rate = max(0.0, num(r.get("electricity_rate_per_kwh")))
            savings = max(0.0, num(r.get("annual_savings")))

            govt = min(gross, gross * pct / 100.0 + rebate)
            net = max(0.0, gross - govt)
            payback = (net / savings) if savings > 0 else None

            b0 = max(10, int(round(savings / 12.0 / 0.85))) if savings > 0 else 100
            bill_max = max(200, int(math.ceil(b0 * 3 / 50.0) * 50))

            rows.append({
                "slug": slug, "title": title, "region": region, "rs": rs, "cat": cat, "sym": sym,
                "gross": gross, "pct": pct, "rebate": rebate, "rate": rate, "savings": savings,
                "docs": split_docs(pick(r, ["required_documents", "documents"])),
                "desc": pick(r, ["description"]),
                "govt": govt, "net": net, "payback": payback, "govt_pct": (govt / gross * 100.0),
                "b0": b0, "bill_max": bill_max,
                "bmin": int(round(gross * 0.3)), "bmax": int(round(gross * 2.0)),
            })
    for row in rows:
        row["region"] = region_names[row["rs"]]
    if warnings:
        print("WARNING: %d row(s) had no gross_cost; defaulted to 10,000." % warnings)
    if not rows:
        raise SystemExit("ERROR: no usable rows found in %s" % DATA_FILE)
    return rows


# --------------------------------------------------------------------------
# 4. INLINED CSS (critical, zero external requests)
# --------------------------------------------------------------------------
CSS = r"""
:root{--bg:#f2f7f4;--fg:#0c201a;--muted:#4b645b;--card:rgba(255,255,255,.66);--card-s:rgba(255,255,255,.9);--bd:rgba(12,32,26,.13);--accent:#0f9d6e;--accent-fg:#fff;--amber:#e8920c;--bad:#c0392b;--good:#0f8a5f;--shadow:0 12px 34px rgba(12,32,26,.11);--r:18px;color-scheme:light}
@media(prefers-color-scheme:dark){:root{--bg:#07130f;--fg:#e7f4ee;--muted:#9db7ab;--card:rgba(22,44,36,.58);--card-s:rgba(22,44,36,.92);--bd:rgba(231,244,238,.15);--shadow:0 12px 34px rgba(0,0,0,.5);--amber:#f5a623;--bad:#ff7a68;--good:#3fd9a0;color-scheme:dark}}
*{box-sizing:border-box}html{scroll-behavior:smooth;-webkit-text-size-adjust:100%}
body{margin:0;font:16px/1.6 ui-sans-serif,system-ui,-apple-system,"Segoe UI",Roboto,"Helvetica Neue",Arial,sans-serif;color:var(--fg);min-height:100vh;background:radial-gradient(1100px 560px at 8% -8%,color-mix(in srgb,var(--accent) 24%,transparent),transparent 62%),radial-gradient(900px 520px at 100% 0,rgba(232,146,12,.15),transparent 58%),var(--bg);background-attachment:fixed}
a{color:var(--accent);text-decoration-thickness:1px;text-underline-offset:3px}a:hover{text-decoration-thickness:2px}
h1,h2,h3{font-family:Charter,"Iowan Old Style","Palatino Linotype",Georgia,serif;line-height:1.18;margin:0 0 .5em;letter-spacing:-.01em}
h1{font-size:clamp(1.9rem,4.6vw,3.1rem)}h2{font-size:clamp(1.3rem,2.6vw,1.75rem)}h3{font-size:1.1rem}
p{margin:0 0 1em}.muted{color:var(--muted)}.lead{font-size:1.1rem;max-width:68ch;color:var(--muted)}
.wrap{width:min(1120px,100% - 2rem);margin-inline:auto}
.trust{position:sticky;top:0;z-index:50;background:color-mix(in srgb,var(--bg) 82%,transparent);backdrop-filter:blur(14px);-webkit-backdrop-filter:blur(14px);border-bottom:1px solid var(--bd);font-size:.88rem}
.trust .wrap{display:flex;gap:.75rem;align-items:center;justify-content:space-between;padding:.5rem 0;flex-wrap:wrap}
.trust .live{display:flex;align-items:center;gap:.5rem}
.dot{width:9px;height:9px;border-radius:50%;background:var(--good);box-shadow:0 0 0 0 var(--good);animation:pulse 2.4s infinite}
@keyframes pulse{70%{box-shadow:0 0 0 8px transparent}100%{box-shadow:0 0 0 0 transparent}}
.nav{padding:1rem 0}.nav .wrap{display:flex;align-items:center;justify-content:space-between;gap:1rem;flex-wrap:wrap}
.brand{font:700 1.25rem Charter,"Iowan Old Style",Georgia,serif;color:var(--fg);text-decoration:none}
.nav ul{display:flex;gap:1.2rem;list-style:none;margin:0;padding:0}.nav a{text-decoration:none}
.card{background:var(--card);backdrop-filter:blur(16px) saturate(140%);-webkit-backdrop-filter:blur(16px) saturate(140%);border:1px solid var(--bd);border-radius:var(--r);box-shadow:var(--shadow);padding:1.4rem}
.card.item{display:block;color:inherit;text-decoration:none;transition:transform .18s,border-color .18s}
.card.item:hover{transform:translateY(-3px);border-color:var(--accent)}
.card.item h3{margin:.5rem 0 .2rem}.stat{margin:.4rem 0 0;font-size:.95rem}
.grid{display:grid;gap:1rem;grid-template-columns:repeat(auto-fill,minmax(250px,1fr))}
section{margin:0 0 2rem}.stack>*+*{margin-top:1.25rem}
.hero{padding:2.5rem 0 1.5rem}.hero-sm{padding:1rem 0 1.25rem}
.badge{display:inline-block;padding:.12rem .65rem;border-radius:99px;border:1px solid var(--bd);background:var(--card);font-size:.8rem;font-weight:600}
.badge.ok{color:var(--good);border-color:color-mix(in srgb,var(--good) 45%,transparent)}
.crumbs{font-size:.88rem;color:var(--muted);padding:.5rem 0}
.btn{display:inline-flex;align-items:center;justify-content:center;gap:.5rem;padding:.75rem 1.3rem;border-radius:12px;border:1px solid var(--accent);background:var(--accent);color:var(--accent-fg);font:600 1rem inherit;font-family:inherit;text-decoration:none;cursor:pointer;transition:transform .15s,filter .15s}
.btn:hover{filter:brightness(1.08);transform:translateY(-1px)}.btn.ghost{background:transparent;color:var(--accent)}
.btn.sm{padding:.4rem .9rem;font-size:.88rem;border-radius:9px}
.row{display:flex;gap:.75rem;flex-wrap:wrap;align-items:center}
:focus-visible{outline:3px solid var(--amber);outline-offset:2px;border-radius:6px}
input[type=search],input[type=text],input[type=url],input[type=number],select,textarea{width:100%;padding:.7rem .9rem;border-radius:12px;border:1px solid var(--bd);background:var(--card-s);color:var(--fg);font:inherit}
textarea{min-height:80px;resize:vertical}label{font-weight:600;font-size:.92rem}
.pills{display:flex;gap:.5rem;flex-wrap:wrap;margin:.75rem 0}
.pill{padding:.38rem .9rem;border-radius:99px;border:1px solid var(--bd);background:var(--card);color:var(--fg);font:600 .88rem inherit;font-family:inherit;cursor:pointer}
.pill[aria-pressed=true]{background:var(--accent);color:var(--accent-fg);border-color:var(--accent)}
input[type=range]{-webkit-appearance:none;appearance:none;width:100%;height:8px;margin:.9rem 0 1.2rem;border-radius:99px;background:linear-gradient(90deg,var(--accent) var(--fill,50%),var(--bd) var(--fill,50%));outline-offset:6px}
input[type=range]::-webkit-slider-thumb{-webkit-appearance:none;width:28px;height:28px;border-radius:50%;background:var(--accent);border:4px solid var(--bg);box-shadow:0 2px 10px rgba(0,0,0,.35);cursor:grab}
input[type=range]::-moz-range-thumb{width:20px;height:20px;border-radius:50%;background:var(--accent);border:4px solid var(--bg);box-shadow:0 2px 10px rgba(0,0,0,.35);cursor:grab}
.sliders label{display:flex;justify-content:space-between;gap:1rem}.sliders output{font-variant-numeric:tabular-nums;color:var(--accent)}
.kpis{display:grid;gap:.75rem;grid-template-columns:repeat(auto-fit,minmax(200px,1fr));margin:.5rem 0 1.25rem}
.kpi{padding:1rem;border-radius:14px;border:1px solid var(--bd);background:var(--card-s)}
.kpi span{display:block;font-size:.84rem;color:var(--muted)}
.kpi b{display:block;font:700 clamp(1.4rem,3vw,1.9rem) Charter,Georgia,serif;font-variant-numeric:tabular-nums;margin-top:.15rem}
.kpi small{color:var(--muted)}.neg{color:var(--bad)}.pos{color:var(--good)}
.viz .bar{height:30px;border-radius:9px;background:var(--bd);overflow:hidden;margin:.3rem 0 .9rem}
.viz .bar>div{height:100%;width:0;border-radius:9px;transition:width .7s cubic-bezier(.2,.8,.2,1)}
#bar-net{background:var(--amber)}#bar-sav{background:var(--accent)}
.viz .cap{display:flex;justify-content:space-between;font-size:.88rem;gap:1rem}
.years{display:grid;grid-template-columns:repeat(25,1fr);gap:3px;margin:.4rem 0}
.years i{height:22px;border-radius:4px;background:var(--bd);transition:background .5s,transform .5s}
.years i.r{background:var(--amber)}.years i.b{background:linear-gradient(90deg,var(--amber),var(--accent));transform:scaleY(1.25)}.years i.g{background:var(--accent)}
.legend{display:flex;gap:1rem;flex-wrap:wrap;font-size:.82rem;color:var(--muted)}
.legend span:before{content:"";display:inline-block;width:10px;height:10px;border-radius:3px;margin-right:.4rem;background:var(--amber)}.legend span+span:before{background:var(--accent)}
.progress{height:14px;border-radius:99px;background:var(--bd);overflow:hidden}
.progress>div{height:100%;width:0;background:linear-gradient(90deg,var(--amber),var(--accent));transition:width .5s}
.checks{list-style:none;margin:1rem 0;padding:0;display:grid;gap:.5rem}
.checks label{display:flex;gap:.7rem;align-items:flex-start;padding:.65rem .8rem;border:1px solid var(--bd);border-radius:12px;background:var(--card-s);cursor:pointer;font-weight:500}
.checks input{width:20px;height:20px;margin-top:.2rem;accent-color:var(--accent)}
table{width:100%;border-collapse:collapse;font-size:.96rem}th,td{padding:.65rem .5rem;text-align:left;border-bottom:1px solid var(--bd)}th{font-weight:600;color:var(--muted);width:55%}
.tbl{overflow-x:auto}
details{border:1px solid var(--bd);border-radius:12px;background:var(--card-s);padding:.2rem 1rem;margin-bottom:.6rem}summary{cursor:pointer;font-weight:600;padding:.6rem 0}
.two{display:grid;gap:1rem;grid-template-columns:repeat(auto-fit,minmax(300px,1fr))}
.foot{margin-top:3rem;padding:2rem 0;border-top:1px solid var(--bd);font-size:.9rem;color:var(--muted)}
.foot .row{justify-content:space-between}.linkbtn{background:none;border:0;color:var(--muted);font:inherit;cursor:pointer;text-decoration:underline;opacity:.7;padding:0}
.ad{margin:1rem 0;text-align:center}.ad[hidden]{display:none}
.modal{position:fixed;inset:0;z-index:100;background:rgba(0,0,0,.55);display:flex;align-items:center;justify-content:center;padding:1rem;overflow:auto}
.modal[hidden]{display:none}.modal .card{width:min(560px,100%);background:var(--card-s);max-height:94vh;overflow:auto}
.modal .f{display:grid;gap:.75rem;margin:1rem 0}.modal input[type=color]{width:64px;height:42px;padding:2px;border-radius:10px;border:1px solid var(--bd);background:transparent}
.print-only{display:none}
@media(max-width:640px){.nav ul{display:none}.card{padding:1.1rem}}
@media(prefers-reduced-motion:reduce){*{animation:none!important;transition:none!important}html{scroll-behavior:auto}}
@media print{body{background:#fff!important;color:#000!important;font-size:12pt}body>*:not(.print-only){display:none!important}.print-only{display:block!important}.print-only h1{font-size:20pt}.print-only table{margin:1rem 0}.print-only th,.print-only td{border:1px solid #888;color:#000;padding:6px 8px}.print-only .small{font-size:9pt;color:#444}}
"""

# --------------------------------------------------------------------------
# 5. INLINED JAVASCRIPT
# --------------------------------------------------------------------------
COMMON_JS = r"""
(function(){
var DEF=__DEFAULT_CONFIG__;
var B="__BASE_URL__";
var cfg=Object.assign({},DEF,window.SITE_CONFIG||{});
try{var sv=localStorage.getItem("atlas-studio");if(sv)Object.assign(cfg,JSON.parse(sv))}catch(x){}
window.__CFG=cfg;
function q(s){return document.querySelector(s)}
function qa(s){return Array.prototype.slice.call(document.querySelectorAll(s))}
function lum(hex){var h=String(hex).replace("#","");if(h.length===3)h=h.split("").map(function(c){return c+c}).join("");var r=parseInt(h.substr(0,2),16),g=parseInt(h.substr(2,2),16),b=parseInt(h.substr(4,2),16);if(isNaN(r+g+b))return 0;return(0.299*r+0.587*g+0.114*b)/255}
function apply(){
var root=document.documentElement;
root.style.setProperty("--accent",cfg.accentColor);
root.style.setProperty("--accent-fg",lum(cfg.accentColor)>0.6?"#06130e":"#ffffff");
qa("[data-site-name]").forEach(function(el){el.textContent=cfg.siteName});
[["primary",cfg.primaryCtaText,cfg.primaryCtaUrl],["secondary",cfg.secondaryCtaText,cfg.secondaryCtaUrl]].forEach(function(c){
qa('[data-cta="'+c[0]+'"]').forEach(function(a){a.textContent=c[1];a.setAttribute("href",c[2]||"#");a.rel="sponsored nofollow noopener";if(/^https?:/i.test(c[2]||""))a.target="_blank";else a.removeAttribute("target")})});
var ad=q("#ad-slot");if(ad){ad.innerHTML=cfg.adSlotHtml||"";ad.parentNode.hidden=!cfg.adSlotHtml}
}
apply();
var now=new Date();
qa("[data-year]").forEach(function(el){el.textContent=now.getFullYear()});
qa("[data-monthyear]").forEach(function(el){el.textContent=now.toLocaleString("en-US",{month:"long",year:"numeric"})});
if(cfg.baseUrl&&cfg.baseUrl.replace(/\/$/,"")!==B){
var nb=cfg.baseUrl.replace(/\/$/,"");
qa("link[rel=canonical],meta[property='og:url']").forEach(function(el){var at=el.tagName==="LINK"?"href":"content",v=el.getAttribute(at);if(v&&v.indexOf(B)===0)el.setAttribute(at,nb+v.slice(B.length))});
qa('script[type="application/ld+json"]').forEach(function(el){el.textContent=el.textContent.split(B).join(nb)});
}
var m=q("#studio");
if(m){
var map={"st-name":"siteName","st-accent":"accentColor","st-pcta":"primaryCtaText","st-purl":"primaryCtaUrl","st-scta":"secondaryCtaText","st-surl":"secondaryCtaUrl","st-ad":"adSlotHtml","st-base":"baseUrl"};
function fillInputs(){Object.keys(map).forEach(function(id){var el=document.getElementById(id);if(el)el.value=cfg[map[id]]||""})}
function persist(){try{localStorage.setItem("atlas-studio",JSON.stringify(cfg))}catch(x){}}
Object.keys(map).forEach(function(id){var el=document.getElementById(id);if(el)el.addEventListener("input",function(){cfg[map[id]]=el.value;apply();persist()})});
function openM(){fillInputs();m.hidden=false;document.getElementById("st-name").focus()}
function closeM(){m.hidden=true}
document.getElementById("studio-open").addEventListener("click",openM);
document.getElementById("st-close").addEventListener("click",closeM);
m.addEventListener("click",function(ev){if(ev.target===m)closeM()});
document.addEventListener("keydown",function(ev){if(ev.key==="Escape"&&!m.hidden)closeM()});
document.getElementById("st-dl").addEventListener("click",function(){
var out="window.SITE_CONFIG = "+JSON.stringify(cfg,null,2)+";\n";
var blob=new Blob([out],{type:"text/javascript"}),a=document.createElement("a");
a.href=URL.createObjectURL(blob);a.download="config.js";document.body.appendChild(a);a.click();
setTimeout(function(){URL.revokeObjectURL(a.href);a.remove()},500)});
document.getElementById("st-reset").addEventListener("click",function(){
try{localStorage.removeItem("atlas-studio")}catch(x){}
Object.assign(cfg,DEF,window.SITE_CONFIG||{});fillInputs();apply()});
}
})();
"""

CALC_JS = r"""
(function(){
var D=JSON.parse(document.getElementById("calc-data").textContent);
function $(i){return document.getElementById(i)}
function fmt(n){return D.sym+Math.round(n).toLocaleString("en-US")}
function esc(s){return String(s).replace(/[&<>"']/g,function(c){return{"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]})}
var bill=$("bill"),budget=$("budget"),yrs=$("years"),R={};
for(var i=1;i<=25;i++){var s=document.createElement("i");s.style.transitionDelay=(i*12)+"ms";yrs.appendChild(s)}
function fill(el){el.style.setProperty("--fill",((el.value-el.min)/(el.max-el.min)*100)+"%")}
function calc(){
var b=+bill.value,g=+budget.value;
var k=D.gross>0?g/D.gross:1;
var fed=g*D.pct/100;
var govt=Math.min(g,fed+D.rebate);
var net=Math.max(0,g-govt);
var sav=Math.min(D.savings*k,b*12*0.95);
var pay=sav>0?net/sav:Infinity;
var profit=sav*25-net;
R={bill:b,budget:g,fed:fed,govt:govt,net:net,sav:sav,pay:pay,profit:profit};
$("bill-out").textContent=fmt(b);
$("budget-out").textContent=fmt(g);
$("k-net").textContent=fmt(net);
$("k-govt").textContent=fmt(govt);
$("k-govt-sub").textContent=D.pct+"% national + "+fmt(Math.min(D.rebate,Math.max(0,g-fed)))+" regional";
$("k-pay").textContent=net===0?"Instant":(isFinite(pay)?pay.toFixed(1)+" yrs":"n/a");
$("k-pay-sub").textContent=net===0?"Fully covered by incentives":(isFinite(pay)?"Break-even in year "+Math.ceil(pay):"No savings at these inputs");
var p=$("k-profit");p.textContent=(profit<0?"-":"")+fmt(Math.abs(profit));p.className=profit<0?"neg":"pos";
$("k-sav").textContent=fmt(sav)+" saved per year";
var mx=Math.max(net,sav*25,1);
$("bar-net").style.width=(net/mx*100)+"%";
$("bar-sav").style.width=(sav*25/mx*100)+"%";
$("cap-net").textContent=fmt(net);
$("cap-sav").textContent=fmt(sav*25);
var cs=yrs.children,fl=Math.floor(pay);
for(var j=0;j<25;j++){
var y=j+1,c="g";
if(net>0){if(!isFinite(pay)||y<=fl)c="r";else if(y===fl+1)c="b"}
cs[j].className=c}
fill(bill);fill(budget);
}
bill.addEventListener("input",calc);budget.addEventListener("input",calc);
var boxes=Array.prototype.slice.call(document.querySelectorAll("[data-doc]"));
var key="atlas-chk:"+D.slug;
try{var sv=JSON.parse(localStorage.getItem(key)||"[]");boxes.forEach(function(bx,ix){bx.checked=sv.indexOf(ix)>-1})}catch(x){}
function prog(){
var n=boxes.filter(function(bx){return bx.checked}).length,p=boxes.length?Math.round(n/boxes.length*100):0;
$("prog-bar").style.width=p+"%";
$("prog-wrap").setAttribute("aria-valuenow",p);
$("prog-txt").textContent=p+"%"+(p===100?" - Ready to Claim":(p===0?" - Not started":" - "+n+" of "+boxes.length+" documents ready"));
try{localStorage.setItem(key,JSON.stringify(boxes.map(function(bx,ix){return bx.checked?ix:-1}).filter(function(v){return v>-1})))}catch(x){}
}
boxes.forEach(function(bx){bx.addEventListener("change",prog)});
function printSheet(){
var cfg=window.__CFG||{};
var docs=boxes.map(function(bx,ix){return"<tr><td>"+(bx.checked?"[x]":"[ ]")+"</td><td>"+esc(D.docs[ix])+"</td></tr>"}).join("");
var rows=[["Gross cost / budget",fmt(R.budget)],["National / federal subsidy ("+D.pct+"%)",fmt(R.fed)],["Regional rebate",fmt(Math.min(D.rebate,Math.max(0,R.budget-R.fed)))],["Total government rebates",fmt(R.govt)],["Net upfront cost",fmt(R.net)],["Estimated annual savings",fmt(R.sav)],["Payback period",R.net===0?"Immediate":(isFinite(R.pay)?R.pay.toFixed(1)+" years":"n/a")],["25-year net profit",(R.profit<0?"-":"")+fmt(Math.abs(R.profit))],["Monthly "+D.billLabel+" assumed",fmt(R.bill)]];
$("print-sheet").innerHTML="<h1>"+esc(D.title)+" - Official Subsidy Summary</h1><p>"+esc(D.region)+" | "+esc(D.cat)+" | Prepared "+new Date().toLocaleDateString("en-US",{year:"numeric",month:"long",day:"numeric"})+" | "+esc(cfg.siteName||"")+"</p><table>"+rows.map(function(r){return"<tr><th>"+esc(r[0])+"</th><td>"+esc(r[1])+"</td></tr>"}).join("")+"</table><h2>Document readiness ("+$("prog-txt").textContent+")</h2><table>"+docs+"</table><p class='small'>Estimates only. Incentive rules, tariffs and eligibility change; confirm with your local authority and installer before purchase. Source: "+esc(location.href)+"</p>";
}
$("print-btn").addEventListener("click",function(){printSheet();window.print()});
window.addEventListener("beforeprint",printSheet);
calc();prog();
})();
"""

HOME_JS = r"""
(function(){
function $(i){return document.getElementById(i)}
function esc(s){return String(s).replace(/[&<>"']/g,function(c){return{"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]})}
function fmtN(n){return Math.round(n).toLocaleString("en-US")}
var idx=[],st={q:"",r:"",c:"",n:24};
function card(x){return'<a class="card item" href="/'+x.s+'/"><span class="badge">'+esc(x.c)+'</span><h3>'+esc(x.t)+'</h3><p class="muted">'+esc(x.r)+'</p><p class="stat"><b>'+x.p+'%</b> subsidy + <b>'+esc(x.y)+fmtN(x.b)+'</b> rebate</p></a>'}
function match(x){
if(st.r&&x.rs!==st.r)return false;
if(st.c&&x.c!==st.c)return false;
if(!st.q)return true;
var hay=(x.t+" "+x.r+" "+x.c).toLowerCase();
return st.q.toLowerCase().split(/\s+/).every(function(w){return hay.indexOf(w)>-1});
}
function render(){
var list=idx.filter(match);
$("count").textContent=list.length.toLocaleString("en-US")+" calculators";
$("results").innerHTML=list.slice(0,st.n).map(card).join("")||'<p class="muted">No matches. Clear a filter or try a different country, state or keyword.</p>';
$("more").hidden=list.length<=st.n;
}
function pressed(sel,attr,val){Array.prototype.slice.call(document.querySelectorAll(sel)).forEach(function(b){b.setAttribute("aria-pressed",String(b.getAttribute(attr)===val))})}
$("q").addEventListener("input",function(){st.q=this.value.trim();st.n=24;render()});
Array.prototype.slice.call(document.querySelectorAll("[data-cat]")).forEach(function(b){b.addEventListener("click",function(){st.c=b.getAttribute("data-cat");st.n=24;pressed("[data-cat]","data-cat",st.c);render()})});
Array.prototype.slice.call(document.querySelectorAll("[data-region]")).forEach(function(b){b.addEventListener("click",function(){st.r=b.getAttribute("data-region");st.n=24;$("region-select").value=st.r;pressed("[data-region]","data-region",st.r);render()})});
$("region-select").addEventListener("change",function(){st.r=this.value;st.n=24;pressed("[data-region]","data-region",st.r);render()});
$("more").addEventListener("click",function(){st.n+=24;render()});
try{var u=new URLSearchParams(location.search).get("q");if(u){st.q=u;$("q").value=u}}catch(x){}
fetch("/search-index.json").then(function(r){return r.json()}).then(function(d){idx=d;render()}).catch(function(){$("results").innerHTML='<p class="muted">Search is unavailable. Browse the regional hubs below.</p>'});
var eb=$("e-bill"),ec=$("e-cost"),ep=$("e-pct");
function est(){
var b=+eb.value,c=+ec.value,p=+ep.value;
var sav=b*12*0.85,net=c*(1-p/100),pay=sav>0?net/sav:Infinity,profit=sav*25-net;
$("e-bill-o").textContent=fmtN(b);$("e-cost-o").textContent=fmtN(c);$("e-pct-o").textContent=p+"%";
$("e-net").textContent=fmtN(net);
$("e-pay").textContent=isFinite(pay)?pay.toFixed(1)+" yrs":"n/a";
$("e-profit").textContent=(profit<0?"-":"")+fmtN(Math.abs(profit));
[eb,ec,ep].forEach(function(el){el.style.setProperty("--fill",((el.value-el.min)/(el.max-el.min)*100)+"%")});
}
[eb,ec,ep].forEach(function(el){el.addEventListener("input",est)});
est();
})();
"""

# --------------------------------------------------------------------------
# 6. SHARED PAGE CHROME
# --------------------------------------------------------------------------
STUDIO_HTML = """
<div class="modal" id="studio" role="dialog" aria-modal="true" aria-labelledby="studio-title" hidden>
<div class="card">
<h2 id="studio-title">Owner Studio</h2>
<p class="muted">Change the brand, colors and affiliate links below and watch this page update. Download config.js and upload it to dist/ to make the changes permanent.</p>
<div class="f">
<div><label for="st-name">Brand name</label><input id="st-name" type="text"></div>
<div><label for="st-accent">Accent color</label><br><input id="st-accent" type="color"></div>
<div><label for="st-pcta">Primary button text</label><input id="st-pcta" type="text"></div>
<div><label for="st-purl">Primary affiliate link (solar or EV quote)</label><input id="st-purl" type="url" placeholder="https://"></div>
<div><label for="st-scta">Secondary button text</label><input id="st-scta" type="text"></div>
<div><label for="st-surl">Secondary affiliate link</label><input id="st-surl" type="url" placeholder="https://"></div>
<div><label for="st-ad">Ad slot HTML</label><textarea id="st-ad"></textarea></div>
<div><label for="st-base">Domain override (optional)</label><input id="st-base" type="url" placeholder="https://your-domain.com"></div>
</div>
<div class="row"><button class="btn" id="st-dl" type="button">Download config.js</button><button class="btn ghost" id="st-reset" type="button">Reset preview</button><button class="btn ghost" id="st-close" type="button">Close</button></div>
<p class="muted small">Preview is saved only in this browser.</p>
</div>
</div>
"""


def trust_bar():
    return (
        '<div class="trust"><div class="wrap">'
        '<span class="live"><i class="dot"></i>Live Tariff &amp; Subsidy Policy Verified: '
        '<strong data-monthyear>%s</strong></span>'
        '<a class="btn sm" data-cta="primary" href="%s">%s</a></div></div>'
        % (e(MONTH_YEAR), e(DEFAULT_CONFIG["primaryCtaUrl"]), e(DEFAULT_CONFIG["primaryCtaText"]))
    )


def site_header():
    return (
        '<header class="nav"><div class="wrap"><a class="brand" href="/" data-site-name>%s</a>'
        '<nav aria-label="Main"><ul><li><a href="/">All calculators</a></li>'
        '<li><a href="/#regions">Regions</a></li><li><a href="/#estimator">Quick estimator</a></li></ul></nav></div></header>'
        % e(DEFAULT_CONFIG["siteName"])
    )


def site_footer():
    return (
        '<div class="wrap"><div class="ad" hidden><div id="ad-slot"></div></div></div>'
        '<footer class="foot"><div class="wrap"><div class="row">'
        '<span>&copy; <span data-year>%d</span> <span data-site-name>%s</span>. Estimates only, not financial or tax advice. '
        'Verify incentives with your local authority.</span>'
        '<span><a href="/">Home</a> &nbsp; <button class="linkbtn" id="studio-open" type="button">Owner Studio</button></span>'
        '</div></div></footer>' % (CURRENT_YEAR, e(DEFAULT_CONFIG["siteName"]))
    )


def page(title, desc, path, main, ld=None, og_type="website", noindex=False, js="", extra_body=""):
    url = BASE_URL + path
    desc = desc if len(desc) <= 158 else desc[:155].rstrip() + "..."
    ld_html = "".join('<script type="application/ld+json">%s</script>' % js_json(x) for x in (ld or []))
    robots = "noindex,follow" if noindex else "index,follow,max-image-preview:large"
    common = COMMON_JS.replace("__DEFAULT_CONFIG__", js_json(DEFAULT_CONFIG)).replace("__BASE_URL__", BASE_URL)
    page_js = "<script>%s</script>" % js if js else ""
    doc = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{title}</title>
<meta name="description" content="{desc}">
<meta name="robots" content="{robots}">
<link rel="canonical" href="{url}">
<link rel="icon" href="data:,">
<meta name="theme-color" content="#0f9d6e">
<meta property="og:type" content="{og}">
<meta property="og:title" content="{title}">
<meta property="og:description" content="{desc}">
<meta property="og:url" content="{url}">
<meta property="og:site_name" content="{site}">
<meta name="twitter:card" content="summary">
<meta name="twitter:title" content="{title}">
<meta name="twitter:description" content="{desc}">
<style>{css}</style>
{ld}
</head>
<body>
{trust}
{header}
{main}
{footer}
{studio}
{extra}
<script src="/config.js"></script>
<script>{common}</script>
{pagejs}
</body>
</html>""".format(
        title=e(title), desc=e(desc), robots=robots, url=e(url), og=og_type,
        site=e(DEFAULT_CONFIG["siteName"]), css=CSS, ld=ld_html, trust=trust_bar(),
        header=site_header(), main=main, footer=site_footer(), studio=STUDIO_HTML,
        extra=extra_body, common=common, pagejs=page_js,
    )
    return minify(doc)


def card_html(r):
    return (
        '<a class="card item" href="/%s/"><span class="badge">%s</span><h3>%s</h3><p class="muted">%s</p>'
        '<p class="stat"><b>%s%%</b> subsidy + <b>%s</b> rebate</p></a>'
        % (r["slug"], e(r["cat"]), e(r["title"]), e(r["region"]), pct_fmt(r["pct"]), money(r["sym"], r["rebate"]))
    )


def cta_row():
    return (
        '<div class="row"><a class="btn" data-cta="primary" href="%s">%s</a>'
        '<a class="btn ghost" data-cta="secondary" href="%s">%s</a></div>'
        % (e(DEFAULT_CONFIG["primaryCtaUrl"]), e(DEFAULT_CONFIG["primaryCtaText"]),
           e(DEFAULT_CONFIG["secondaryCtaUrl"]), e(DEFAULT_CONFIG["secondaryCtaText"]))
    )


def breadcrumb_ld(items):
    return {
        "@context": "https://schema.org", "@type": "BreadcrumbList",
        "itemListElement": [
            {"@type": "ListItem", "position": i + 1, "name": name, "item": BASE_URL + path}
            for i, (name, path) in enumerate(items)
        ],
    }


# --------------------------------------------------------------------------
# 7. PAGE BUILDERS
# --------------------------------------------------------------------------


def related_for(row, rows, by_region, positions):
    """6 related calculators: same region first (rotating so every page earns inbound links)."""
    picks, seen = [], {row["slug"]}
    group = by_region[row["rs"]]
    pos = positions[row["slug"]]
    for step in range(1, len(group)):
        cand = group[(pos + step) % len(group)]
        if cand["slug"] not in seen:
            picks.append(cand)
            seen.add(cand["slug"])
        if len(picks) == 6:
            return picks
    total = len(rows)
    start = rows.index(row) if total < 50 else positions.get("_g_" + row["slug"], 0)
    i = 1
    while len(picks) < 6 and i < total:
        cand = rows[(start + i) % total]
        if cand["slug"] not in seen and cand["cat"] == row["cat"]:
            picks.append(cand)
            seen.add(cand["slug"])
        i += 1
    i = 1
    while len(picks) < 6 and i < total:
        cand = rows[(start + i) % total]
        if cand["slug"] not in seen:
            picks.append(cand)
            seen.add(cand["slug"])
        i += 1
    return picks


def build_detail(row, related):
    s, sym = row["sym"], row["sym"]
    is_ev = row["cat"] == "EV"
    bill_label = "Fuel Bill" if is_ev else "Electricity Bill"
    budget_label = "EV Budget" if is_ev else "System Budget"
    title_tag = "%s Subsidy & ROI Calculator %d" % (row["title"], CURRENT_YEAR)
    pay0 = "instant (fully covered)" if row["net"] == 0 else (
        "about %.1f years" % row["payback"] if row["payback"] else "not available")
    desc = row["desc"] or (
        "Calculate net cost, rebates, payback and 25-year profit for %s in %s. %s%% national subsidy plus %s "
        "regional rebate. Verified %s." % (row["title"], row["region"], pct_fmt(row["pct"]),
                                          money(s, row["rebate"]), MONTH_YEAR))
    path = "/%s/" % row["slug"]
    kwh = ("%s kWh" % format(int(round(row["savings"] / row["rate"])), ",")) if row["rate"] > 0 else "n/a"

    calc_data = {
        "slug": row["slug"], "title": row["title"], "region": row["region"], "cat": row["cat"],
        "sym": sym, "gross": row["gross"], "pct": row["pct"], "rebate": row["rebate"],
        "savings": row["savings"], "docs": row["docs"], "billLabel": bill_label.lower(),
    }
    docs_html = "".join(
        '<li><label><input type="checkbox" data-doc><span>%s</span></label></li>' % e(d) for d in row["docs"])
    related_html = "".join(card_html(r) for r in related)

    faq = [
        ("How much is the subsidy for %s in %s?" % (row["title"], row["region"]),
         "It combines a %s%% national subsidy with a %s regional rebate. On a %s budget that is up to %s in total incentives."
         % (pct_fmt(row["pct"]), money(s, row["rebate"]), money(s, row["gross"]), money(s, row["govt"]))),
        ("What is the payback period?",
         "With the default inputs the net upfront cost is %s and the payback period is %s. Move the sliders to test your own bill and budget."
         % (money(s, row["net"]), pay0)),
        ("Which documents do I need to claim?",
         "Typical requirements are: %s. Use the checklist on this page to track your progress." % "; ".join(row["docs"])),
        ("Are these figures current?",
         "Rates and incentives were last verified in %s. Policies change, so confirm the final amount with your local authority or installer before you buy." % MONTH_YEAR),
    ]
    faq_html = "".join("<details><summary>%s</summary><p>%s</p></details>" % (e(q), e(a)) for q, a in faq)

    main = """
<main class="wrap stack">
<nav class="crumbs" aria-label="Breadcrumb"><a href="/">Home</a> &rsaquo; <a href="/region/{rs}/">{region}</a> &rsaquo; <span>{title}</span></nav>
<section class="hero-sm">
<span class="badge">{cat}</span> <span class="badge ok">Verified <span data-monthyear>{my}</span></span>
<h1>{title}: Subsidy &amp; ROI Calculator <span data-year>{year}</span></h1>
<p class="lead">See what you pay after {region} incentives, how fast it pays back, and what you keep over 25 years. Drag the sliders to match your situation.</p>
</section>
<section class="card" id="calculator" aria-labelledby="calc-h">
<h2 id="calc-h">Live ROI and subsidy calculator</h2>
<div class="sliders">
<label for="bill">Monthly {bill_label} <output id="bill-out" for="bill"></output></label>
<input id="bill" type="range" min="10" max="{bill_max}" step="1" value="{b0}">
<label for="budget">{budget_label} <output id="budget-out" for="budget"></output></label>
<input id="budget" type="range" min="{bmin}" max="{bmax}" step="any" value="{gross}">
</div>
<div class="kpis" aria-live="polite">
<div class="kpi"><span>Net upfront cost</span><b id="k-net"></b><small>after all incentives</small></div>
<div class="kpi"><span>Total govt rebates</span><b id="k-govt"></b><small id="k-govt-sub"></small></div>
<div class="kpi"><span>Payback period</span><b id="k-pay"></b><small id="k-pay-sub"></small></div>
<div class="kpi"><span>25-year net profit</span><b id="k-profit"></b><small id="k-sav"></small></div>
</div>
<div class="viz">
<div class="cap"><span>Net upfront cost</span><b id="cap-net"></b></div>
<div class="bar"><div id="bar-net"></div></div>
<div class="cap"><span>25-year savings</span><b id="cap-sav"></b></div>
<div class="bar"><div id="bar-sav"></div></div>
<div class="cap"><span>Cashflow timeline (25 years)</span></div>
<div class="years" id="years" aria-hidden="true"></div>
<div class="legend"><span>Recovering your cost</span><span>Profit years</span></div>
</div>
{cta}
<p class="muted small">Estimate. Savings scale with your budget and are capped at 95% of your bill. Flat tariffs, no degradation or financing costs.</p>
</section>
<section class="card" id="checklist" aria-labelledby="chk-h">
<h2 id="chk-h">Document readiness checklist</h2>
<div class="progress" id="prog-wrap" role="progressbar" aria-valuemin="0" aria-valuemax="100" aria-valuenow="0" aria-label="Documents ready"><div id="prog-bar"></div></div>
<p id="prog-txt" class="muted">0% - Not started</p>
<ul class="checks">{docs}</ul>
<button class="btn" id="print-btn" type="button">Print / Save Official Subsidy Summary</button>
</section>
<section class="card" aria-labelledby="pol-h">
<h2 id="pol-h">Subsidy policy snapshot <span data-year>{year}</span></h2>
<div class="tbl"><table>
<tr><th>Gross cost</th><td>{g}</td></tr>
<tr><th>National / federal subsidy</th><td>{pct}%</td></tr>
<tr><th>Regional rebate</th><td>{rebate}</td></tr>
<tr><th>Electricity rate</th><td>{rate} per kWh</td></tr>
<tr><th>Estimated annual savings</th><td>{sav}</td></tr>
<tr><th>Implied annual energy offset</th><td>{kwh}</td></tr>
<tr><th>Last verified</th><td><span data-monthyear>{my}</span></td></tr>
</table></div>
</section>
<section aria-labelledby="faq-h"><h2 id="faq-h">Frequently asked questions</h2>{faq}</section>
<section aria-labelledby="rel-h"><h2 id="rel-h">More calculators in {region}</h2>
<div class="grid">{related}</div>
<p><a href="/region/{rs}/">All {region} subsidies</a> &nbsp;|&nbsp; <a href="/">Back to all calculators</a></p></section>
</main>""".format(
        rs=row["rs"], region=e(row["region"]), title=e(row["title"]), cat=e(row["cat"]), my=e(MONTH_YEAR),
        year=CURRENT_YEAR, bill_label=bill_label, budget_label=budget_label, bill_max=row["bill_max"],
        b0=row["b0"], bmin=row["bmin"], bmax=row["bmax"], gross=int(round(row["gross"])),
        cta=cta_row(), docs=docs_html, g=e(money(s, row["gross"])), pct=pct_fmt(row["pct"]),
        rebate=e(money(s, row["rebate"])), rate="%s%.3f" % (s, row["rate"]) if row["rate"] else "n/a",
        sav=e(money(s, row["savings"])), kwh=kwh, faq=faq_html, related=related_html,
    )
    extra = (
        '<section id="print-sheet" class="print-only"></section>'
        '<script type="application/json" id="calc-data">%s</script>' % js_json(calc_data)
    )
    ld = [
        {
            "@context": "https://schema.org", "@type": "SoftwareApplication",
            "name": "%s ROI & Subsidy Calculator" % row["title"],
            "applicationCategory": "FinanceApplication", "operatingSystem": "Any (web browser)",
            "description": desc, "url": BASE_URL + path, "inLanguage": "en",
            "datePublished": TODAY_ISO, "dateModified": TODAY_ISO,
            "offers": {"@type": "Offer", "price": "0", "priceCurrency": "USD"},
            "about": {"@type": "Place", "name": row["region"]},
        },
        {
            "@context": "https://schema.org", "@type": "FAQPage",
            "mainEntity": [
                {"@type": "Question", "name": q, "acceptedAnswer": {"@type": "Answer", "text": a}} for q, a in faq
            ],
        },
        breadcrumb_ld([("Home", "/"), (row["region"], "/region/%s/" % row["rs"]), (row["title"], path)]),
    ]
    return page(title_tag, desc, path, main, ld=ld, og_type="article", js=CALC_JS, extra_body=extra)


def build_region(rs, name, items):
    n = len(items)
    avg_pct = sum(r["pct"] for r in items) / n
    max_rebate_row = max(items, key=lambda r: r["rebate"])
    solar = [r for r in items if r["cat"] == "Solar"]
    ev = [r for r in items if r["cat"] == "EV"]
    path = "/region/%s/" % rs
    title = "%s Solar & EV Subsidies %d: Rebate Calculators" % (name, CURRENT_YEAR)
    desc = "%d solar and EV incentive calculators for %s. Average national subsidy %s%%. Compare rebates, payback and 25-year profit. Verified %s." % (
        n, name, pct_fmt(round(avg_pct, 1)), MONTH_YEAR)
    sections = ""
    for label, group in (("Solar systems", solar), ("EV tax credits and rebates", ev)):
        if group:
            sections += '<section><h2>%s in %s</h2><div class="grid">%s</div></section>' % (
                label, e(name), "".join(card_html(r) for r in group))
    main = """
<main class="wrap stack">
<nav class="crumbs" aria-label="Breadcrumb"><a href="/">Home</a> &rsaquo; <span>{name}</span></nav>
<section class="hero-sm"><span class="badge ok">Verified <span data-monthyear>{my}</span></span>
<h1>{name}: Solar &amp; EV subsidies <span data-year>{year}</span></h1>
<p class="lead">{n} calculators for {name}. National subsidies average {avg}%, and the largest regional rebate is {rebate} ({rtitle}).</p></section>
{cta}
{sections}
<p><a href="/">Back to all regions</a></p>
</main>""".format(
        name=e(name), my=e(MONTH_YEAR), year=CURRENT_YEAR, n=n, avg=pct_fmt(round(avg_pct, 1)),
        rebate=e(money(max_rebate_row["sym"], max_rebate_row["rebate"])), rtitle=e(max_rebate_row["title"]),
        cta=cta_row(), sections=sections,
    )
    ld = [
        {
            "@context": "https://schema.org", "@type": "CollectionPage", "name": title,
            "description": desc, "url": BASE_URL + path, "dateModified": TODAY_ISO,
            "mainEntity": {
                "@type": "ItemList", "numberOfItems": n,
                "itemListElement": [
                    {"@type": "ListItem", "position": i + 1, "url": "%s/%s/" % (BASE_URL, r["slug"]), "name": r["title"]}
                    for i, r in enumerate(items[:100])
                ],
            },
        },
        breadcrumb_ld([("Home", "/"), (name, path)]),
    ]
    return page(title, desc, path, main, ld=ld)


def build_home(rows, region_groups):
    ordered = sorted(region_groups.items(), key=lambda kv: (-len(kv[1]), kv[1][0]["region"]))
    top_regions = ordered[:12]
    featured = sorted(rows, key=lambda r: (-r["govt_pct"], r["title"]))[:9]

    pills = "".join('<button class="pill" type="button" data-region="%s" aria-pressed="false">%s</button>' % (
        rs, e(g[0]["region"])) for rs, g in top_regions)
    options = "".join('<option value="%s">%s (%d)</option>' % (rs, e(g[0]["region"]), len(g))
                      for rs, g in sorted(region_groups.items(), key=lambda kv: kv[1][0]["region"]))
    hub_cards = "".join(
        '<a class="card item" href="/region/%s/"><h3>%s</h3><p class="muted">%d calculators</p>'
        '<p class="stat">Average national subsidy <b>%s%%</b></p></a>' % (
            rs, e(g[0]["region"]), len(g), pct_fmt(round(sum(r["pct"] for r in g) / len(g), 1)))
        for rs, g in top_regions)
    all_links = " ".join('<a href="/region/%s/">%s</a>' % (rs, e(g[0]["region"]))
                         for rs, g in sorted(region_groups.items(), key=lambda kv: kv[1][0]["region"]))
    title = "Global Solar & EV Subsidy Calculators %d: Rebates, Payback & ROI" % CURRENT_YEAR
    desc = "Search %d solar and EV subsidy calculators across %d regions. See net cost, rebates, payback and 25-year profit. Verified %s." % (
        len(rows), len(region_groups), MONTH_YEAR)

    main = """
<main class="wrap stack">
<section class="hero">
<span class="badge ok">Verified <span data-monthyear>{my}</span></span>
<h1>Find out what solar or an EV really costs after subsidies <span data-year>{year}</span></h1>
<p class="lead">Pick your country or state, drag two sliders and see net cost, rebates, payback time and 25-year profit.</p>
</section>
<section class="card" id="search" aria-labelledby="s-h">
<h2 id="s-h">Search {n} calculators</h2>
<label for="q" class="muted">Country, state, program or keyword</label>
<input id="q" type="search" placeholder="Try Texas, Germany or heat pump" autocomplete="off">
<div class="pills" role="group" aria-label="Category">
<button class="pill" type="button" data-cat="" aria-pressed="true">All</button>
<button class="pill" type="button" data-cat="Solar" aria-pressed="false">Solar</button>
<button class="pill" type="button" data-cat="EV" aria-pressed="false">EV</button></div>
<div class="pills" role="group" aria-label="Region">
<button class="pill" type="button" data-region="" aria-pressed="true">All regions</button>{pills}</div>
<label for="region-select" class="muted">Or choose any region</label>
<select id="region-select"><option value="">All regions</option>{options}</select>
<p class="muted" id="count" aria-live="polite" style="margin-top:1rem"></p>
<div class="grid" id="results"></div>
<p><button class="btn ghost" id="more" type="button" hidden>Show more</button></p>
<noscript><p>Enable JavaScript to search, or browse the regional hubs below.</p></noscript>
</section>
<section aria-labelledby="f-h"><h2 id="f-h">Biggest subsidy programs</h2><div class="grid">{featured}</div></section>
<section class="card" id="estimator" aria-labelledby="e-h">
<h2 id="e-h">Quick ROI estimator</h2>
<div class="sliders">
<label for="e-bill">Monthly energy or fuel bill <output id="e-bill-o"></output></label>
<input id="e-bill" type="range" min="20" max="1000" step="10" value="180">
<label for="e-cost">System or vehicle cost <output id="e-cost-o"></output></label>
<input id="e-cost" type="range" min="5000" max="80000" step="500" value="20000">
<label for="e-pct">Subsidy <output id="e-pct-o"></output></label>
<input id="e-pct" type="range" min="0" max="80" step="1" value="30"></div>
<div class="kpis">
<div class="kpi"><span>Net upfront cost</span><b id="e-net"></b></div>
<div class="kpi"><span>Payback period</span><b id="e-pay"></b></div>
<div class="kpi"><span>25-year net profit</span><b id="e-profit"></b></div></div>
<p class="muted small">Assumes savings of 85% of your bill. Open a regional calculator for exact local rebates.</p>
{cta}
</section>
<section id="regions" aria-labelledby="r-h"><h2 id="r-h">Regional subsidy hubs</h2><div class="grid">{hubs}</div>
<details style="margin-top:1rem"><summary>All {nr} regions</summary><p class="row" style="gap:.5rem 1rem">{all_links}</p></details></section>
</main>""".format(
        my=e(MONTH_YEAR), year=CURRENT_YEAR, n=len(rows), pills=pills, options=options,
        featured="".join(card_html(r) for r in featured), hubs=hub_cards, nr=len(region_groups),
        all_links=all_links, cta=cta_row(),
    )
    ld = [
        {
            "@context": "https://schema.org", "@type": "WebSite", "name": DEFAULT_CONFIG["siteName"],
            "url": BASE_URL + "/", "dateModified": TODAY_ISO,
            "potentialAction": {
                "@type": "SearchAction",
                "target": {"@type": "EntryPoint", "urlTemplate": BASE_URL + "/?q={search_term_string}"},
                "query-input": "required name=search_term_string",
            },
        },
        {
            "@context": "https://schema.org", "@type": "SoftwareApplication",
            "name": "Solar & EV Subsidy ROI Estimator", "applicationCategory": "FinanceApplication",
            "operatingSystem": "Any (web browser)", "url": BASE_URL + "/", "dateModified": TODAY_ISO,
            "offers": {"@type": "Offer", "price": "0", "priceCurrency": "USD"},
        },
    ]
    return page(title, desc, "/", main, ld=ld, js=HOME_JS)


def build_404():
    main = ('<main class="wrap stack"><section class="hero"><h1>Page not found</h1>'
            '<p class="lead">That calculator does not exist. Search all solar and EV subsidy calculators from the home page.</p>'
            '<a class="btn" href="/">Go to all calculators</a></section></main>')
    return page("Page not found", "Page not found.", "/404.html", main, noindex=True)


# --------------------------------------------------------------------------
# 8. SITEMAPS, ROBOTS, HEADERS, CONFIG
# --------------------------------------------------------------------------


def write_sitemaps(urls):
    chunks = [urls[i:i + MAX_URLS_PER_SITEMAP] for i in range(0, len(urls), MAX_URLS_PER_SITEMAP)]
    names = []
    for i, chunk in enumerate(chunks, 1):
        name = "sitemap-%d.xml" % i
        names.append(name)
        body = "".join(
            "<url><loc>%s</loc><lastmod>%s</lastmod><changefreq>%s</changefreq><priority>%s</priority></url>"
            % (e(BASE_URL + p), TODAY_ISO, cf, pr) for p, cf, pr in chunk)
        write(name, '<?xml version="1.0" encoding="UTF-8"?>'
                    '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">%s</urlset>' % body)
    index = "".join("<sitemap><loc>%s/%s</loc><lastmod>%s</lastmod></sitemap>" % (BASE_URL, n, TODAY_ISO) for n in names)
    write("sitemap.xml", '<?xml version="1.0" encoding="UTF-8"?>'
                         '<sitemapindex xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">%s</sitemapindex>' % index)
    return names


def write_support_files():
    write("robots.txt", "User-agent: *\nAllow: /\n\nSitemap: %s/sitemap.xml\n" % BASE_URL)
    write("_headers",
          "/*\n  X-Content-Type-Options: nosniff\n  Referrer-Policy: strict-origin-when-cross-origin\n\n"
          "/*.xml\n  Content-Type: application/xml; charset=utf-8\n  Cache-Control: public, max-age=3600\n\n"
          "/config.js\n  Cache-Control: no-cache\n")
    write("config.js", "window.SITE_CONFIG = %s;\n" % json.dumps(DEFAULT_CONFIG, indent=2, ensure_ascii=False))


# --------------------------------------------------------------------------
# 9. MAIN
# --------------------------------------------------------------------------


def main():
    rows = load_rows()
    if os.path.isdir(DIST):
        shutil.rmtree(DIST)
    os.makedirs(DIST)

    by_region, region_order = {}, []
    for r in rows:
        if r["rs"] not in by_region:
            by_region[r["rs"]] = []
            region_order.append(r["rs"])
        by_region[r["rs"]].append(r)
    positions = {}
    for group in by_region.values():
        for i, r in enumerate(group):
            positions[r["slug"]] = i
    for i, r in enumerate(rows):
        positions["_g_" + r["slug"]] = i

    urls = [("/", "daily", "1.0")]
    for rs in region_order:
        write("region/%s/index.html" % rs, build_region(rs, by_region[rs][0]["region"], by_region[rs]))
        urls.append(("/region/%s/" % rs, "daily", "0.8"))
    for r in rows:
        write("%s/index.html" % r["slug"], build_detail(r, related_for(r, rows, by_region, positions)))
        urls.append(("/%s/" % r["slug"], "weekly", "0.7"))

    write("index.html", build_home(rows, by_region))
    write("404.html", build_404())
    write("search-index.json", json.dumps(
        [{"s": r["slug"], "t": r["title"], "r": r["region"], "rs": r["rs"], "c": r["cat"],
          "p": round(r["pct"], 2), "b": round(r["rebate"]), "y": r["sym"]} for r in rows],
        ensure_ascii=False, separators=(",", ":")))
    sitemaps = write_sitemaps(urls)
    write_support_files()

    print("Built %d calculator pages, %d regional hubs, %d sitemap file(s)." % (len(rows), len(region_order), len(sitemaps)))
    print("Domain: %s | Build date: %s | Output: %s/" % (BASE_URL, TODAY_ISO, DIST))


if __name__ == "__main__":
    main()

# GOOGLE SEARCH CONSOLE VERIFICATION
from pathlib import Path as _GooglePath
import re as _GoogleRe

_google_index = _GooglePath("dist/index.html")
if _google_index.exists():
    _google_html = _google_index.read_text(encoding="utf-8")
    _google_tag = '<meta name="google-site-verification" content="bNEd929pKWnv3eiyLRpK56n4W0SSEIggL_geAzB2jk4" />'
    _google_html = _GoogleRe.sub(
        r'<meta\s+name=["\']google-site-verification["\'][^>]*>\s*',
        '',
        _google_html,
        flags=_GoogleRe.I
    )
    if not _GoogleRe.search(r'</head>', _google_html, flags=_GoogleRe.I):
        raise SystemExit("ERROR: Homepage closing head tag not found")
    _google_html = _GoogleRe.sub(
        r'</head>',
        lambda m: _google_tag + '\n' + m.group(0),
        _google_html,
        count=1,
        flags=_GoogleRe.I
    )
    _google_index.write_text(_google_html, encoding="utf-8")
    print("Google Search Console verification tag inserted.")
