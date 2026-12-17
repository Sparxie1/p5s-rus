"""Maintainer utility. Compile only operations, never the stock glyph pixels.
Run with: python compile_font_recipe.py <public-src-dir> <native-g1n> <ArsenalBold.ttf> <out.json>
Pin Pillow/numpy/fontTools via requirements.txt for this maintainer step only.
"""
import base64, json, hashlib, sys, zlib, functools, math
from pathlib import Path
src, game, donor, out=map(Path,sys.argv[1:])
sys.path.insert(0,str(src.resolve()))
from PIL import Image,ImageOps,ImageChops,ImageDraw
import artwork as a
import native as n
import native_strokes as ns
from g1n import Font,RU,MATCH
from build_p5s import DONOR_SHA
assert hashlib.sha256(donor.read_bytes()).hexdigest()==DONOR_SHA
f=Font(game.read_bytes());n.check_original(f)
fit=a.model(f,[donor],['high'])[0]
# Each node is a simple raster operation. Only coordinates, public OFL
# glyphs, and an original drawn diagonal are serialized. Crop coordinates
# are derived from supported input and do not contain native bitmaps.
Q=1<<22
def side(n):assert 1<=n<=256
def check(ok):assert ok
def sinc(x):
    return 1.0 if x == 0.0 else math.sin(math.pi*x)/(math.pi*x)

@functools.lru_cache(maxsize=256)
def weights(a, b):
    # Separable Lanczos-3, pixel-center sampling; fixed point per pass.
    side(a); side(b)
    factor=a/b
    filt=max(1.,factor)
    support=3*filt
    rows=[]
    for i in range(b):
        center=(i+0.5)*factor
        lo=max(0,int(center-support+0.5)); hi=min(a,int(center+support+0.5))
        xs=[(j-center+0.5)/filt for j in range(lo,hi)]
        row=[sinc(x)*sinc(x/3) if -3<=x<3 else 0 for x in xs]
        total=sum(row)
        check(total>0)
        rows.append((lo,tuple(int(v/total*Q+(0.5 if v>=0 else -0.5)) for v in row)))
    return rows

graph=[];seen={};kernels={}
def node(*entry):
    key=json.dumps(entry,ensure_ascii=False,separators=(',',':'))
    if key not in seen:
        seen[key]=len(graph);graph.append(entry)
    return seen[key]
class Im:
    def __init__(self,img,index):self.im=img;self.i=index
    @property
    def size(self):return self.im.size
    @property
    def width(self):return self.im.width
    @property
    def height(self):return self.im.height
    def __array__(self,*args,**kwargs):return a.np.asarray(self.im,*args,**kwargs)
    def crop(self,b):return Im(self.im.crop(b),node('crop',self.i,*map(int,b)))
    def resize(self,b,filter):
        assert filter==a.L
        for src_side,dst_side in zip(self.size,b):
            if src_side!=dst_side:kernels[f'{src_side}:{dst_side}']=weights(src_side,dst_side)
        result=self.im.resize(b,filter)
        # Compare *operation order*, not pixels in the distributed data.
        # Choosing pass order is observable because each pass rounds to 8 bits.
        xy=self.im.resize((b[0],self.height),filter).resize(b,filter)
        order='xy' if xy.tobytes()==result.tobytes() else 'yx'
        if order=='yx':assert self.im.resize((self.width,b[1]),filter).resize(b,filter).tobytes()==result.tobytes()
        return Im(result,node('scale',self.i,*b,order))
    def paste(self,img,p):
        base=self.i;self.im.paste(img.im,p);self.i=node('paste',base,img.i,*p)
class Images:
    @staticmethod
    def new(mode,size):
        assert mode=='L'
        return Im(Image.new(mode,size),node('empty',*size))
class Ops:
    @staticmethod
    def flip(im):return Im(ImageOps.flip(im.im),node('flip',im.i))
    @staticmethod
    def mirror(im):return Im(ImageOps.mirror(im.im),node('mirror',im.i))
class Chops:
    @staticmethod
    def lighter(left,right):return Im(ImageChops.lighter(left.im,right.im),node('max',left.i,right.i))
class Draw:
    def __init__(self,im):self.im=im
    def polygon(self,xy,fill):
        assert fill == 255 and graph[self.im.i][0]=='empty'
        ImageDraw.Draw(self.im.im).polygon(xy,fill)
        # One authored diagonal polygon; scan-convert on the build host so
        # this recipe is independent of line-rasterizer/float differences.
        verts=[]
        for y in range(self.im.height):
            row=self.im.im.crop((0,y,self.im.width,y+1)).getbbox()
            verts.append([row[0], row[2]] if row else [0,0])
        self.im.i=node('diagonal',self.im.width,verts)
class DrawApi:pass
DrawApi.Draw=Draw
ns.Image,ns.ImageDraw,ns.ImageOps,ns.ImageChops=Images,DrawApi,Ops,Chops
ns.game_mask=lambda f,c,codec:Im(a.game_mask(f,c,codec),node('local',c))
ns.box=lambda im:a.box(im.im)
letters={}
for c in RU:
    if c in MATCH:letters[c]=['alias',MATCH[c]];continue
    answer=ns.native_art(f,c)
    if answer:
        met,im=answer
        letters[c]=['compose',list(met),im.i]
    else:
        met,im=n.calibrated(f,fit,c)
        # Only the calibrated SIL-OFL Arsenal glyphs are included. Encode
        # once at game precision. Metadata, dimensions and final pixel
        # positions of the other 54 glyphs are reconstructed from the game.
        rows=a.encode(im,'high')
        letters[c]=['ofl',list(met),base64.b64encode(zlib.compress(rows,9)).decode('ascii')]
data={'v':1,'ofl':'Arsenal Bold (SIL OFL 1.1); see Arsenal-OFL.txt','nodes':graph,'letters':letters,'kernels':kernels}
out.write_text(json.dumps(data,ensure_ascii=False,separators=(',',':'))+'\n',encoding='utf-8')
from collections import Counter
print(Counter(v[0] for v in letters.values()),len(graph),out.stat().st_size,hashlib.sha256(out.read_bytes()).hexdigest())
