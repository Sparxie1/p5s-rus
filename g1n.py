"""Conservative P5S G1N cmap and texture access; zero installation dependencies.
Format reference: TekkaGB/P5SFontEditor @ 1ac56e3772377b07eb8fa9df5225e519997ea001.
Input must be the unpacked _N1G asset, not the RDB wrapper. Never edit inputs in place.
"""
import argparse, hashlib, json, struct
from collections import Counter
from pathlib import Path
from statistics import median

AZ = "АБВГДЕЁЖЗИЙКЛМНОПРСТУФХЦЧШЩЪЫЬЭЮЯ"
RU = AZ + AZ.lower()
# Do not fake the other letters with visually *similar* Latin characters.
MATCH = dict(zip("АВЕКМНОРСТХаеорсух", "ABEKMHOPCTXaeopcyx"))
MATCH.update({"Ё":"Ë","ё":"ë"})
def sha(b): return hashlib.sha256(b).hexdigest()
class FontError(ValueError): pass
def insist(x,t):
    if not x: raise FontError(t)
class Font:
    def __init__(self,src):
        self.b=bytearray(src)
        insist(len(src)>=36 and src[:4]==b'_N1G','not an unpacked P5S G1N')
        self.tex=struct.unpack_from('<I',src,20)[0]
        self.map=struct.unpack_from('<I',src,32)[0]
        self.meta=self.map+131072
        insist(self.map>=36 and (self.map-36)%4==0 and self.meta<self.tex<=len(src),'unsupported G1N offsets')
        insist((self.tex-self.meta)%12==0,'glyph record block is not a multiple of 12')
        self.n=(self.tex-self.meta)//12
        self.slot,r=divmod(len(src)-self.tex,self.n)
        insist(self.slot>0 and r==0 and self.n<=32768,'not the fixed-slot G1N variant supported by Tekka editor')
        self.cmap=list(struct.unpack_from('<65536h',src,self.map))
        self.unknown,self.unknown_count=Counter(self.cmap).most_common(1)[0]
        self.palette=tuple(struct.iter_unpack('4B',src[36:self.map]))
    def gid(self,c): return self.cmap[ord(c)]
    def valid(self,gid): return 0<=gid<self.n
    def met(self,gid): 
        insist(self.valid(gid),'invalid glyph id')
        return bytes(self.b[self.meta+12*gid:self.meta+12*(gid+1)])
    def raw(self,gid): 
        insist(self.valid(gid),'invalid glyph id')
        return bytes(self.b[self.tex+self.slot*gid:self.tex+self.slot*(gid+1)])
    def setmap(self,c,gid):
        insist(c in RU and self.valid(gid),'cyrillic-only mapping violation')
        struct.pack_into('<h',self.b,self.map+2*ord(c),gid)
        self.cmap[ord(c)]=gid
    def unbound(self):
        used=set(self.cmap)
        return sorted(set(range(self.n))-used)
    def fallback(self):
        insist(self.unknown_count>=16000,'ambiguous fallback glyph; inspect mappings first')
        ret={self.unknown,-1}
        for c in ('*','\ufffd'):
            if self.valid(self.gid(c)):ret.add(self.gid(c))
        return ret
    def same_as_fallback(self,g):
        if g in self.fallback():return True
        if not self.valid(g):return True
        return any(self.valid(f) and self.met(g)[:5]==self.met(f)[:5] and self.raw(g)==self.raw(f) for f in self.fallback())
    def explain(self):
        return {'sha256':sha(self.b),'size':len(self.b),'headers':[hex(x) for x in struct.unpack_from('<9I',self.b)],'records':self.n,'bytes_per_texture':self.slot,'colors':len(self.palette),'unbound_slots':len(self.unbound()),'fallback':self.unknown,
                'glyphs':{k:{'index':self.gid(k),'metric':list(self.met(self.gid(k))[:5]) if self.valid(self.gid(k)) else None} for k in ('*?eëËAоОааяЁЖШЩ')}}
def proof(font):
    """Only add mappings for perfect homographs, leave native bytes & other codepoints invariant."""
    changed={}
    for c,latin in MATCH.items():
        g=font.gid(latin)
        if font.valid(g) and not font.same_as_fallback(g) and font.same_as_fallback(font.gid(c)):
            font.setmap(c,g);changed[c]=latin
    insist(changed,'no eligible fallback/homograph mappings found')
    return changed
def write_new(p,b):
    # Atomic no-overwrite publication via a temporary sibling and hard link.
    import os,tempfile
    p=Path(p); fd,t=tempfile.mkstemp(dir=p.parent,prefix='.g1n-')
    try:
        with os.fdopen(fd,'wb') as f:f.write(b)
        os.link(t,p)
    finally:os.unlink(t)
def main():
    a=argparse.ArgumentParser(description=__doc__);a.add_argument('action',choices=['inspect','homograph-probe']);a.add_argument('font',type=Path);a.add_argument('output',nargs='?',type=Path);ns=a.parse_args()
    f=Font(ns.font.read_bytes())
    if ns.action=='inspect':print(json.dumps(f.explain(),ensure_ascii=False,indent=2)); return
    insist(ns.output,'missing distinct output path'); print(json.dumps(proof(f),ensure_ascii=False))
    write_new(ns.output,f.b)
if __name__=='__main__':main()
