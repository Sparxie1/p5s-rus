"""Generate and fit Cyrillic bitmaps against the ACTUAL native Latin artwork.
No donor is chosen on name alone. An original render is needed to validate QA.
"""
from pathlib import Path
import math
from statistics import median
import numpy as np
from PIL import Image,ImageFont,ImageDraw
from g1n import *
from dataclasses import dataclass
L=Image.Resampling.LANCZOS
def box(im):
    return im.point(lambda v:255 if v>24 else 0).getbbox()
def game_mask(f,c,codec):
    g=f.gid(c); insist(f.valid(g) and not f.same_as_fallback(g),'absent '+c)
    w,h,*_=f.met(g)[:5];stride=(w+1)//2
    insist(w and h and stride*h<=f.slot,'texture shape does not fit '+c)
    a=np.frombuffer(f.raw(g)[:stride*h],np.uint8).reshape((h,stride))
    if codec=='gray':return Image.fromarray(a).resize((w,h),Image.Resampling.BILINEAR)
    arr=np.empty((h,stride*2),np.uint8)
    if codec=='low':arr[:,::2],arr[:,1::2]=(a&15)*17,(a>>4)*17
    elif codec=='high':arr[:,::2],arr[:,1::2]=(a>>4)*17,(a&15)*17
    else:raise FontError('unknown texture codec')
    return Image.fromarray(arr[:,:w])
def encode(im,codec):
    w,h=im.size;a=np.asarray(im)
    if codec=='gray':return im.resize(((w+1)//2,h),L).tobytes()
    pp=(a.astype(np.uint16)+8)//17
    if w%2:pp=np.pad(pp,((0,0),(0,1)))
    hi,lo=(pp[:,0::2],pp[:,1::2]) if codec=='high' else (pp[:,1::2],pp[:,0::2])
    return ((hi<<4)|lo).astype(np.uint8).tobytes()
REF="HEROATMKXZhabenkocgpxsy"
def donor_glyph(face,c):
    # Returned coordinates are in donor design pixels relative to baseline.
    l,t,r,b=face.getbbox(c,anchor='ls')
    im=Image.new('L',(max(1,r-l),max(1,b-t)))
    ImageDraw.Draw(im).text((-l,-t),c,255,font=face,anchor='ls')
    bb=box(im);insist(bb is not None,'no donor glyph for '+c)
    return im.crop(bb),(bb[0]+l,bb[1]+t,bb[2]+l,bb[3]+t),face.getlength(c)
@dataclass
class Fit:
    path:Path;face:object;codec:str;score:float;sx:float;sy:float;adv:float;refs:dict
def model(f,donors,codecs):
    opts=[]
    for params in donors:
        p,axes=params if isinstance(params,tuple) else (params,{})
        face=ImageFont.truetype(str(p),140)
        if axes:
            from fontTools.ttLib import TTFont
            with TTFont(str(p),lazy=True) as vv:
                coords=[axes.get(ax.axisTag,ax.defaultValue) for ax in vv['fvar'].axes]
            face.set_variation_by_axes(coords)
        dref={c:donor_glyph(face,c) for c in REF}
        # Require genuine Russian outlines for all letters, not the .notdef glyph.
        from fontTools.ttLib import TTFont
        with TTFont(str(p),lazy=True) as tt:
            chars=tt.getBestCmap(); 
            if any(ord(c) not in chars for c in RU): continue
        for codec in codecs:
            refs={}
            for c in REF:
                try:image=game_mask(f,c,codec)
                except FontError:continue
                bb=box(image)
                if bb is None:continue
                m,db,ad=dref[c]
                refs[c]=(image,bb,m,db,ad)
            insist(len(refs)>=13,'too few native reference glyphs')
            sx=median((bb[2]-bb[0])/m.width for (_,bb,m,_,_) in refs.values())
            sy=median((bb[3]-bb[1])/m.height for (_,bb,m,_,_) in refs.values())
            adv=median(f.met(f.gid(c))[4]/v[4] for c,v in refs.items())
            errors=[]
            for image,bb,m,db,ad in refs.values():
                ww,hh=bb[2]-bb[0],bb[3]-bb[1]
                ma=np.asarray(m.resize((ww,hh),L),dtype=float)/255
                ref=np.asarray(image.crop(bb),dtype=float)/255
                iou=np.minimum(ref,ma).sum()/max(1,np.maximum(ref,ma).sum())
                errors.append(1-iou+0.20*abs(math.log(ww/(m.width*sx)))+0.20*abs(math.log(hh/(m.height*sy))))
            entry=Fit(p,face,codec,1-sum(errors)/len(errors),sx,sy,adv,refs);entry.axes=axes;opts.append(entry)
    insist(opts,'no candidate with full Cyrillic alphabet')
    return sorted(opts,key=lambda x:-x.score)
def lettering(f,fit,c):
    # Use Latin reference with closest ascender+descender relative to baseline.
    m0,db,da=donor_glyph(fit.face,c)
    tags=list(fit.refs)
    if c.isupper():tags=[k for k in tags if k.isupper()]
    else:tags=[k for k in tags if k.islower()]
    ref=min(tags,key=lambda k:abs(db[1]-fit.refs[k][3][1])+abs(db[3]-fit.refs[k][3][3])+0.07*abs(da-fit.refs[k][4]))
    nimg,nb,don,rb,ra=fit.refs[ref]; rec=list(f.met(f.gid(ref))[:5])
    iw=max(1,round(m0.width*fit.sx));ih=max(1,round(m0.height*fit.sy))
    # Keep baseline tied to the reference's actual bitmap; account for donor bbox/bearings.
    left=round(nb[0]+(db[0]-rb[0])*fit.sx)
    top=round(nb[1]+(db[1]-rb[1])*fit.sy)
    # A glyph that would extend above its cell needs a tailored native reference.
    # Do NOT silently clip the accent or shift a whole letter off the baseline.
    if top<0:raise FontError(f'{c}: above cell by {-top}px; manual metric calibration required')
    left=max(0,left); right=max(0,nimg.width-nb[2]); 
    w=max(2,left+iw+right);w+=(w%2);h=max(nimg.height,top+ih)
    adv=max(1,round(rec[4]+(da-ra)*fit.adv))
    insist(w<=255 and h<=255 and adv<=255,f'{c}: glyph metrics do not fit')
    canvas=Image.new('L',(w,h));canvas.paste(m0.resize((iw,ih),L),(left,top))
    rec[:2]=w,h;rec[4]=adv
    pixels=encode(canvas,fit.codec)
    insist(len(pixels)<=f.slot,f'{c}: glyph exceeds fixed texture slot ({len(pixels)} > {f.slot})')
    return bytes(rec),pixels,canvas
def candidate_paths():
    root=Path('/usr/share/fonts/truetype')
    dirs=[root/'liberation',root/'liberation2',root/'dejavu',root/'noto',root/'artifacts'/'merriweather',root/'artifacts'/'playfair-display']
    return sorted({q for d in dirs if d.exists() for q in d.glob('*.ttf') if any(t in q.name for t in ('Serif','erriweather','layfair','LiberationSans','DejaVuSans')) and not any(i in q.name for i in ('Italic','Oblique','Condensed','Mono','Display-','CJK')) and (d.name!='noto' or q.name.startswith(('NotoSerif-','NotoSans-')))})
def prepare(f,fit):
    # Full appearance-preserving patch: only cmap entries for the 66 letters and truly
    # unreferenced blank slots; if insufficient, no writing occurs.
    plan={};draw=[]
    for c in RU:
        if not f.same_as_fallback(f.gid(c)):plan[c]=f.gid(c);continue
        latin=MATCH.get(c);g=f.gid(latin) if latin else None
        if g is not None and f.valid(g) and not f.same_as_fallback(g):plan[c]=g;continue
        draw.append(c)
    blanks=[g for g in f.unbound() if not any(f.raw(g)) and not any(f.met(g)[:5])]
    insist(len(blanks)>=len(draw),f'need {len(draw)} unreferenced blank slots, found {len(blanks)}; leave source intact; extension needs native header verification')
    expected={}
    for c,g in zip(draw,blanks):
        m,px,_=lettering(f,fit,c)
        expected[g]=(m,px);plan[c]=g
    for g,(m,px) in expected.items():
        f.b[f.meta+12*g:f.meta+12*g+5]=m
        start=f.tex+f.slot*g
        f.b[start:start+len(px)]=px
    for c,g in plan.items():f.setmap(c,g)
    return expected
def verify(source,new):
    a=Font(source);b=Font(new);insist(len(source)==len(new),'length changed')
    insist(a.b[:a.map]==b.b[:b.map],'header/palette changed'); allowed=set(map(ord,RU))
    insist(all(v==b.cmap[i] for i,v in enumerate(a.cmap) if i not in allowed),'non-Cyrillic mapping changed')
    prior={g for g in a.cmap if a.valid(g)}
    for g in prior:
        insist(a.met(g)==b.met(g) and a.raw(g)==b.raw(g),'existing glyph texture or metrics changed')
    newids={b.gid(c) for c in RU}
    for g in range(a.n):
        if g in prior or g not in newids:
            insist(a.met(g)==b.met(g) and a.raw(g)==b.raw(g),'unexpected slot edit')
        else:
            insist(not any(a.met(g)[:5]) and not any(a.raw(g)) and a.met(g)[5:]==b.met(g)[5:],'slot not blank or unknown metadata changed')
    insist(all(not b.same_as_fallback(b.gid(c)) and b.valid(b.gid(c)) for c in RU),'missing target mapping')
    return {'preserved_original_referenced_glyphs':len(prior),'cyrillic_codepoints':len(RU),'new_slots':len(newids-prior)}
def cli():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('source',type=Path);p.add_argument('--donor',action='append',type=Path);p.add_argument('--codec',choices=['gray','high','low']);p.add_argument('--output',type=Path);ns=p.parse_args()
    src=ns.source.read_bytes(); f=Font(src); models=model(f,ns.donor or candidate_paths(),[ns.codec] if ns.codec else ['gray','high','low'])
    print(json.dumps([{'donor':k.path.name,'codec':k.codec,'score':round(k.score,4)} for k in models[:8]],indent=2))
    if not ns.output:return
    insist(ns.codec and len(ns.donor or [])==1,'select audited donor + codec explicitly before exporting');fit=models[0];insist(fit.score>=.64,'font similarity below review threshold')
    prepare(f,fit);checks=verify(src,f.b);write_new(ns.output,f.b);print(json.dumps(checks))
if __name__=='__main__':cli()
