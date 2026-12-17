"""Append visual glyphs to the verified original Western Strikers PC font.
Guarded by original hash; no base font/end-user install is included.
"""
from artwork import *
from PIL import ImageOps
from statistics import median
from fontTools.ttLib import TTFont
import json
EXPECTED="1f5a7a669e60b8f04c02a61ad25718bfce90fddb36c84afc3f36794d097020d7"
ORIGINALS=442
def storage(im):
    # Observed in EVERY original slot: tightly packed hi-nibble-first prefix shadows
    # the complete 88x74 canvas. Rebuild both representations, as the original did.
    w,h=im.size;assert h==74 and 0<w<=88
    full=Image.new('L',(88,74));full.paste(im,(0,0)); out=bytearray(encode(full,'high'))
    packed=encode(im,'high');out[:len(packed)]=packed
    return bytes(out)
def authentic_flip(f,c):
    ref={'И':'N','Я':'R'}.get(c)
    if ref is None:return
    g=f.gid(ref); rec=f.met(g);im=game_mask(f,ref,'high')
    return rec[:5],ImageOps.mirror(im)
def calibrated(f,fit,c):
    from native_strokes import native_art
    v=native_art(f,c)
    if v:return v
    # Matched font dimensions from reference glyphs incl. x-height, baseline and width.
    rec,raw,canvas=lettering(f,fit,c); l,t,r,b=box(canvas);base=rec[3];adv=rec[4]
    # Keep vertical bounds relative to matched native baseline. The font has a
    # fixed 74px texture height; move descenders upward inside it and bias baseline.
    dy=min(0,73-b);insist(t+dy>=0,'exceeds cell: '+c)
    # Normalize case-appropriate optical baseline to matching original Latin,
    # rather than allowing every candidate's letter to drift independently.
    _,donbbox,_=donor_glyph(fit.face,c)
    body_sy=.456 if c.isupper() else .429
    world_bottom=round(-17+donbbox[3]*body_sy)
    base=b-world_bottom
    core=canvas.crop((l,t,r,b)); left=l
    # Original advance consistently includes both side bearings for every glyph.
    # Do not let donor's predicted advance clip a letter edge.
    w=max(adv,left+core.width+1)
    if w>88:raise FontError('too wide: '+c)
    im=Image.new('L',(w,74));im.paste(core,(left,t+dy))
    return bytes([w,74,0,base+dy,w]),im
def check_original(f):
    insist(sha(f.b)==EXPECTED,'Unexpected font; compare source/build before changing it.')
    insist(f.n==ORIGINALS and f.slot==3256 and len(f.palette)==16,'unsupported layout')
    insist(all(f.met(i)[5:8]==b'\xd4\x00\x4a' and f.met(i)[1]==74 and f.met(i)[4]==f.met(i)[0] and struct.unpack_from('<I',f.met(i),8)[0]==i*f.slot for i in range(f.n)), 'unrecognized record flags')
    # Confirm the reference actually follows the prefix+full buffer layout at each
    # of 442 positions, not just for the English letter that was eyeballed.
    for i in range(f.n):
        raw=f.raw(i);w=f.met(i)[0];step=(w+1)//2
        # The compacted region overwrites the start of the full-pitch storage;
        # verify untouched, whole-row portions of that full-pitch storage.
        t=math.ceil(step*74/44)
        high=np.frombuffer(raw,'u1').reshape(74,44)
        rows=np.frombuffer(raw[:step*74],'u1').reshape(74,step)
        insist(np.all(rows[t:]==high[t:,:step]),f'unsupported texture layout slot {i}')
def patch(src,donor):
    f=Font(src);check_original(f); fit=model(f,[donor],['high'])[0];insist(fit.score>=.78,'donor did not match original')
    recs=bytearray();textures=bytearray();meta={}
    for c in RU:
        if c in MATCH:
            g=f.gid(MATCH[c]);insist(g>0 and not f.same_as_fallback(g),'missing native mapping')
            f.setmap(c,g);meta[c]='alias:'+MATCH[c];continue
        r,im=calibrated(f,fit,c);g=f.n+len(recs)//12
        recs+=r+b'\xd4\x00\x4a'+struct.pack('<I',f.slot*g)
        textures+=storage(im)
        # New slots will be valid when the appended sections are present.
        struct.pack_into('<h',f.b,f.map+2*ord(c),g)
        from native_strokes import native_art
        meta[c]='native strokes' if native_art(f,c) else 'matched donor'
    out=f.b[:f.tex]+recs+f.b[f.tex:]+textures
    struct.pack_into('<I',out,8,len(out));struct.pack_into('<I',out,20,f.tex+len(recs))
    checks=check_result(src,out)
    return bytes(out),fit,meta,checks
def check_result(src,out):
    old=Font(src);new=Font(out)
    insist(struct.unpack_from('<I',out,8)[0]==len(out),'size field wrong')
    insist(new.n==488 and new.n-old.n==46 and new.slot==old.slot,'wrong expanded geometry')
    # These are the two header words whose referents really moved. No others may change.
    pre=bytearray(new.b[:new.map]);pre[8:12]=old.b[8:12];pre[20:24]=old.b[20:24];insist(pre==old.b[:old.map],'header/palette changed')
    ru=set(map(ord,RU));insist(all(x==new.cmap[i] for i,x in enumerate(old.cmap) if i not in ru),'non-Russian mapping changed')
    for i in range(old.n):
        insist(old.met(i)==new.met(i) and old.raw(i)==new.raw(i),'old record or texture changed')
    for c in RU:
        gid=new.gid(c);insist(new.valid(gid) and not new.same_as_fallback(gid),'missing '+c)
        if c in MATCH:insist(gid==old.gid(MATCH[c]),'native alias mismatch')
        m=new.met(gid);insist(m[1]==74 and m[0]==m[4] and struct.unpack_from('<I',m,8)[0]==gid*new.slot,'misaddressed glyph')
        mask=game_mask(new,c,'high');bb=box(mask);insist(bb is not None and bb[3]-bb[1]>=22,'empty/tiny glyph '+c)
    return {'native_slots_unchanged':old.n,'nonrussian_mappings_unchanged':65536-66,'russian_mappings':66,'appended_slots':new.n-old.n,'verified_new_size':len(out),'palette_unchanged':True,'sha256':sha(out)}
if __name__=='__main__':
    import sys
    p=argparse.ArgumentParser();p.add_argument('source',type=Path);p.add_argument('output',type=Path);p.add_argument('--donor',type=Path,required=True);a=p.parse_args()
    buf,fit,meta,checks=patch(a.source.read_bytes(),a.donor);write_new(a.output,buf);print(json.dumps(checks,indent=2))
