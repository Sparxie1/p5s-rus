"""Portable recipe tests: no game files, optional packages, or network."""
from collections import Counter
import json
from pathlib import Path
import tempfile
import unittest

import p5s_portable_font as pf


class PortableFont(unittest.TestCase):
    def test_release_recipe_is_data_with_all_66_glyphs(self):
        r=pf.check_recipe()
        self.assertEqual(len(r['letters']),66)
        self.assertEqual(Counter(a[0] for a in r['letters'].values()),
                         {'alias':20, 'compose':34, 'ofl':12})
        self.assertIn('Arsenal-OFL',r['ofl'])
        # Native stroke images are only character names referencing the stock.
        self.assertTrue(all(len(n)==2 and len(n[1])==1
                            for n in r['nodes'] if n[0]=='local'))
        for kind, *args in r['letters'].values():
            if kind=='ofl':
                (w,h,*_),encoded=args
                self.assertEqual(len(pf.unpack_ofl(encoded,((w+1)//2)*h)),((w+1)//2)*h)

    def test_garbage_source_and_modified_recipe_fail_closed(self):
        with self.assertRaisesRegex(ValueError,'исходный шрифт'):
            pf.build_portable(b'not game data',{})
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'recipe.json'
            p.write_bytes(pf.DEFAULT.read_bytes().replace(b'"v":1',b'"v":2',1))
            with self.assertRaisesRegex(ValueError,'рецепт'):
                pf.check_recipe(p)
            p.write_bytes(b' '*100000)
            with self.assertRaises(ValueError):
                pf.check_recipe(p)

    def test_raster_replays_on_synthetic_pixels(self):
        nodes=[['empty',3,2],['diagonal',3,[[0,1],[1,3]]],['mirror',1],
               ['flip',2],['max',1,3],['crop',4,0,0,2,2],['paste',0,5,1,0]]
        imgs=pf.graph(None,nodes,{})
        self.assertEqual(imgs[-1],[bytes([0,255,255]),bytes([0,0,255])])
        # Synthetic, asymmetric values exercise odd-width packing and prefix.
        raw=pf.pack_rows([bytes([0,17,255])]*74)
        self.assertEqual(raw[:2],b'\x01\xf0')
        rebuilt=pf.texture(raw,3,74)
        self.assertEqual(len(rebuilt),3256)
        self.assertEqual(rebuilt[:148],raw)
        self.assertEqual(rebuilt[-44:-42],raw[:2])
        with self.assertRaises(ValueError):
            pf.graph(None,[['flip',-1]],{})

    def test_deterministic_scaling_has_no_floating_point(self):
        # Width only: three fixed-point sampling kernels (left, mean, right).
        weights={'2:3':[[0,[pf.Q]],[0,[pf.Q//2,pf.Q//2]],[1,[pf.Q]]]}
        self.assertEqual(pf.scale([bytes([0,255])],3,1,'xy',weights),
                         [bytes([0,128,255])])
        self.assertEqual(pf.scale([bytes([0,255])],3,1,'yx',weights),
                         [bytes([0,128,255])])

if __name__=='__main__':
    unittest.main()
