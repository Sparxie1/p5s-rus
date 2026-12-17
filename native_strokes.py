"""Construct selected Russian masks from native strokes at the native cap and x-heights."""
from artwork import *
from PIL import ImageOps,ImageChops
def native_art(f,c):
    def core(ch):
        im=game_mask(f,ch,'high');return im.crop(box(im))
    def size(im,w,h):return im.resize((w,h),L)
    def paste(dst,img,x,y):
        lay=Image.new('L',dst.size);lay.paste(img,(x,y));return ImageChops.lighter(dst,lay)
    def finish(im,w=None,left=None,baseline=90,bottom=73):
        if left is None:left=4
        if w is None:w=im.width+left+4
        insist(0<=left and w>=im.width+left and 0<=bottom-im.height and bottom<=74,'native composition overflow '+c)
        full=Image.new('L',(w,74));full.paste(im,(left,bottom-im.height));return bytes((w,74,0,baseline,w)),full
    def beam(w,h): # flared, not a featureless rectangle; lower arm from original L
        cap=core('L');out=cap.crop((7,cap.height-5,cap.width,cap.height));return size(out,w,h)
    def plain_stem(isupper):
        if isupper:return core('I')
        lo=game_mask(f,'i','high').crop((5,43,15,73));return lo
    upper=c.isupper();H=42 if upper else 30;st=plain_stem(upper)
    def two_or_three(count,W,bbar=False):
        result=Image.new('L',(W,H))
        for pos in [round(i*(W-st.width)/(count-1)) for i in range(count)]:result=paste(result,st,pos,0)
        by=H-(4 if upper else 3) if bbar else 0
        return paste(result,beam(W-4,4 if upper else 3),2,by)
    def tail(im):
        # Paired Ц/Щ share the same short tapered descender; native vertical stroke
        # from p, softened at the visible lower edge.
        W=im.width;H=im.height;dep=8 if upper else 7
        out=Image.new('L',(W+3,H+dep));out=paste(out,im,0,0)
        unit=core('p');tip=unit.crop((0,unit.height-10,9,unit.height))
        out=paste(out,size(tip,6,dep+3),W-3,H-3)
        out=paste(out,beam(7,3),W-5,H-3)
        return out
    if c in 'Гг':
        F=core('F');I=core('I')
        mask=Image.new('L',(F.width,F.height))
        mask=paste(mask,I,0,0); mask=paste(mask,F.crop((0,0,F.width,9)),0,0)
        if not upper:mask=size(mask,21,30)
        return finish(mask,left=5 if upper else 4)
    if c in 'Пп':
        return finish(two_or_three(2,38 if upper else 30),left=5 if upper else 4)
    if c in 'ШшЦцЩщ':
        tail_needed=c.lower() in 'цщ'; cnt=2 if c.lower()=='ц' else 3
        W=(37 if upper else 30) if cnt==2 else (54 if upper else 43)
        im=two_or_three(cnt,W,True)
        if tail_needed:
            im=tail(im);return finish(im,left=4,baseline=90-(im.height-H))
        return finish(im,left=4)
    if c in 'БЬЪЫбьъы':
        if c=='б':return None
        # Turn the native P bowl into the lower half of a soft sign.
        stemwithbowl=ImageOps.flip(core('P'))
        # Down/up reflection changes aperture direction but retains the genuine
        # main strokes, rounded counter, flare and native 4-bit ink.
        if c.lower()=='б':
            im=paste(stemwithbowl,core('F').crop((0,0,24,7)),0,0)
        else:im=stemwithbowl
        if not upper:im=size(im,26,30)
        if c.lower()=='ы':
            w=im.width+(7 if upper else 5)+st.width
            both=Image.new('L',(w,H));both=paste(both,im,0,0);im=paste(both,st,w-st.width,0)
        if c.lower()=='ъ':
            lead=10 if upper else 7
            both=Image.new('L',(im.width+lead,H));both=paste(both,im,lead,0);im=paste(both,ImageOps.flip(beam(lead+6,5 if upper else 3)),0,0)
        return finish(im,left=4)
    if c in 'НнМмВвТт' and not upper:
        src={'н':('H',30),'м':('M',40),'в':('B',26),'т':('T',26)}[c]
        return finish(size(core(src[0]),src[1],30),left={'н':4,'м':3,'т':2,'в':4}[c])
    if c=='к':
        # Lowercase Latin k below its ascender is the very same native joint.
        im=game_mask(f,'k','high').crop((5,43,35,73));im=paste(im,plain_stem(False),0,0)
        return finish(im,w=36,left=4)
    if c in 'Ээ':
        glyph=ImageOps.mirror(core('C' if upper else 'c'));w,h=glyph.size
        seg=beam(int(0.55*w),4 if upper else 3)
        glyph=paste(glyph,seg,int(.25*w),round(h*.49));return finish(glyph,left=3,baseline=89)
    if c in 'Юю':
        O=core('O' if upper else 'o');wO=40 if upper else 29;hO=44 if upper else 32
        O=size(O,wO,hO);gap=5 if upper else 4
        img=Image.new('L',(st.width+gap+wO,hO))
        img=paste(img,st,0,1);img=paste(img,beam(gap+st.width,4 if upper else 3),st.width//2,hO//2);img=paste(img,O,st.width+gap,0)
        return finish(img,left=4,baseline=89)
    if c in 'Зз':
        shape=core('3') if upper else size(core('3'),24,32)
        return finish(shape,left=3,baseline=89)
    if c in 'Яя':
        shape=ImageOps.mirror(core('R'))
        if not upper:shape=size(shape,27,30)
        return finish(shape,left=3)
    if c in 'ИиЙй':
        # A Cyrillic И is not simply a reflected Latin N: the uprights bear
        # the weight, the rising diagonal is lighter. Reuse the game's uprights.
        W=38 if upper else 30
        shape=Image.new('L',(W,H));shape=paste(shape,st,0,0);shape=paste(shape,st,W-st.width,0)
        ss=4; diag=Image.new('L',(W*ss,H*ss))
        stroke=4.2 if upper else 3.3; end=st.width/2
        xy=[(end,H-1.6),(end+stroke*.64,H-1.6),(W-end,2.4+stroke*.52),(W-end,0),(W-end-stroke*.56,0),(end,H-stroke-2)]
        ImageDraw.Draw(diag).polygon([(round(x*ss),round(y*ss)) for x,y in xy],255)
        shape=ImageChops.lighter(shape,diag.resize((W,H),L))
        if c.lower()=='й':
            donor=game_mask(f,'Ŏ' if upper else 'ŏ','high')
            bx=box(donor); mask=np.asarray(donor)>45
            indices=np.where(mask.any(axis=1))[0];cut=np.where(np.diff(indices)>1)[0]
            insist(len(cut)>0,'no isolated native breve')
            acc=donor.crop((0,int(indices[0]),donor.width,int(indices[cut[0]])+1));acc=acc.crop(box(acc))
            Hnew=shape.height+acc.height+(3 if upper else 2)
            result=Image.new('L',(shape.width,Hnew));result=paste(result,shape,0,Hnew-shape.height);shape=paste(result,acc,(shape.width-acc.width)//2,0)
        return finish(shape,left=4)
    return None
