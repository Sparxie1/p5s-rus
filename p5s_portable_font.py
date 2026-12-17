"""Recreate the checked v0.1.0-beta Cyrillic font from the player's stock font.

No Pillow, NumPy, FreeType, fontTools, donor TTF, or network. The recipe is
data, not code. It contains 20 aliases, 34 compositions of native strokes
(read at install time), and the ink of 12 new Arsenal-derived Russian glyphs
under SIL OFL 1.1 (Arsenal-OFL.txt). Never writes the input or touches saves.
"""
import base64
import hashlib
import json
from pathlib import Path
import zlib

from g1n import Font, MATCH, RU

SOURCE = "1f5a7a669e60b8f04c02a61ad25718bfce90fddb36c84afc3f36794d097020d7"
TARGET = "8895bf912031262664af533d134a51d3d54cdd7d1f4b6197cac0541204126ed5"
RECIPE = "b9c2a22b7438df8dabdcee566731edd80292eb59555cc0129a64577ce8d31fe4"
DEFAULT = Path(__file__).with_name("font-recipe-v1.json")
MAX_SIDE = 256
Q = 1 << 22

def check(ok, text="Некорректный рецепт шрифта. Распакуйте установщик заново."):
    if not ok:
        raise ValueError(text)

def sha(b):
    return hashlib.sha256(b).hexdigest()

def side(n):
    check(type(n) is int and 1 <= n <= MAX_SIDE)
    return n

def empty(w, h):
    return [bytes(side(w)) for _ in range(side(h))]

def local_ink(f, char):
    gid = f.gid(char)
    w, h = f.met(gid)[:2]
    stride = (w + 1) // 2
    raw = f.raw(gid)
    return [bytes(17 * ((raw[y*stride+x//2] >> (4 if x % 2 == 0 else 0)) & 15)
                  for x in range(w)) for y in range(h)]

def project(v, kernels):
    return bytes(max(0,min(255,(Q//2+sum(p*v[start+j] for j,p in enumerate(k))) >> 22))
                 for start,k in kernels)

def scale(rows, w, h, order, tables):
    side(w); side(h)
    old=len(rows[0]); n=len(rows)
    # Round and clip after each pass; replay the same pass order as the
    # audited reference rasterizer rather than choosing an implementation default.
    check(order in ("xy","yx"))
    if order=="yx":
        cols = list(map(bytes,zip(*rows)))
        return list(map(bytes,zip(*scale(cols,h,w,"xy",tables))))
    if w!=old:
        kernels=tables[f"{old}:{w}"]
        rows=[project(row,kernels) for row in rows]
    if h!=n:
        kernels=tables[f"{n}:{h}"]
        cols=[project(col,kernels) for col in zip(*rows)]
        rows=list(map(bytes,zip(*cols)))
    return rows

def graph(f, nodes, tables):
    check(isinstance(nodes,list) and len(nodes)<=350)
    images=[]
    for item in nodes:
        op,*args=item
        def ref(i):
            check(type(i) is int and 0<=i<len(images))
            return images[i]
        if op=='local':
            c,=args
            check(isinstance(c,str) and len(c)==1)
            im=local_ink(f,c)
        elif op=='empty':
            im=empty(*args)
        elif op=='diagonal':
            w, spans=args
            side(w); side(len(spans))
            im=[]
            for l,r in spans:
                check(0<=l<=r<=w)
                im.append(bytes(l)+b'\xff'*(r-l)+bytes(w-r))
        elif op in ('mirror','flip'):
            image=ref(*args)
            im=image[::-1] if op=='flip' else [r[::-1] for r in image]
        elif op=='max':
            a,b=map(ref,args)
            check(len(a)==len(b) and len(a[0])==len(b[0]))
            im=[bytes(map(max,x,y)) for x,y in zip(a,b)]
        elif op=='scale':
            i,w,h,order=args; im=scale(ref(i),w,h,order,tables)
        elif op=='crop':
            i,x,y,r,b=args; source=ref(i)
            check(0<=x<r<=len(source[0]) and 0<=y<b<=len(source))
            im=[row[x:r] for row in source[y:b]]
        elif op=='paste':
            a,b,x,y=args; base,patch=ref(a),ref(b)
            check(x>=0 and y>=0)
            im=base.copy()
            w,h=len(base[0]),len(base)
            step=max(0,min(len(patch[0]),w-x))
            for j in range(min(len(patch),h-y)):
                row=base[y+j]
                im[y+j]=row[:x]+patch[j][:step]+row[x+step:]
        else:
            raise ValueError("Неизвестная операция в рецепте шрифта.")
        images.append(im)
    return images

def pack_rows(rows):
    packed=[]
    for row in rows:
        a=[(v+8)//17 for v in row]
        if len(a)%2: a.append(0)
        packed.append(bytes((high<<4)|low for high,low in zip(a[::2],a[1::2])))
    return b''.join(packed)

def texture(packed,w,h):
    check(0<w<=88 and h==74 and len(packed)==((w+1)//2)*h)
    stride=(w+1)//2
    full=bytearray(b''.join(packed[i:i+stride].ljust(44,b'\0') for i in range(0,len(packed),stride)))
    full[:len(packed)]=packed
    return bytes(full)

def unpack_ofl(encoded,n):
    check(type(encoded) is str and len(encoded)<=8192 and 0<n<=3256)
    d=zlib.decompressobj()
    raw=d.decompress(base64.b64decode(encoded,validate=True),n+1)
    check(len(raw)==n and d.eof and not d.unused_data)
    return raw

def check_recipe(recipe_path=DEFAULT):
    """Verify shipped recipe before Steam discovery or a long build (no game needed)."""
    p=Path(recipe_path)
    check(p.stat().st_size<=96*1024)
    raw=p.read_bytes()
    check(sha(raw)==RECIPE)
    recipe=json.loads(raw)
    check(recipe['v']==1 and set(recipe['letters'])==set(RU))
    check(type(recipe['nodes']) is list and len(recipe['nodes'])<=350)
    tables=recipe['kernels']
    check(type(tables) is dict and len(tables)<=128)
    for label, rows in tables.items():
        a,b=map(int,label.split(':'))
        side(a);side(b)
        check(len(rows)==b)
        for start,k in rows:
            check(type(start) is int and 0<=start<a and 0<len(k)<=a-start)
            check(all(type(x) is int and -2*Q<=x<=2*Q for x in k))
    return recipe

def build_portable(original, manifest, recipe_path=DEFAULT):
    check(sha(original)==SOURCE,"Неизвестный исходный шрифт. Проверьте версию игры или целостность файлов в Steam.")
    recipe=check_recipe(recipe_path)
    mapping=manifest['mapping']
    check(set(mapping)==set(RU))
    f=Font(original)
    check(f.n==442 and f.slot==3256)
    images=graph(f,recipe['nodes'],recipe['kernels'])
    result=bytearray(original)
    slots=set()
    for c,rec in recipe['letters'].items():
        cpt=mapping[c]
        check(len(cpt)==1 and len(cpt.encode('utf8'))==2)
        g=f.gid(cpt)
        check(0<g<f.n and g not in slots and f.cmap.count(g)==1)
        slots.add(g)
        if rec[0]=='alias':
            alias=rec[1]
            check(MATCH.get(c)==alias)
            gid=f.gid(alias)
            met=f.met(gid)[:8]
            data=f.raw(gid)
        else:
            check(rec[0] in ('ofl','compose') and c not in MATCH)
            met=bytes(rec[1])+b'\xd4\x00\x4a'
            check(len(met)==8 and met[0]==met[4])
            w,h=met[:2]
            if rec[0]=='compose':
                i=rec[2];check(type(i) is int and 0<=i<len(images))
                im=images[i]
                check(len(im)==h and len(im[0])==w)
                packed=pack_rows(im)
            else:
                packed=unpack_ofl(rec[2],((w+1)//2)*h)
            data=texture(packed,w,h)
        check(len(data)==f.slot)
        t=f.tex+g*f.slot; m=f.meta+g*12
        result[t:t+f.slot]=data
        result[m:m+8]=met
    check(sha(result)==TARGET,"Собранный шрифт не прошёл контрольную проверку. Установка отменена.")
    return bytes(result)
