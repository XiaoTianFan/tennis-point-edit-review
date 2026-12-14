"""Moving-camera regressions. One floor transform per marked frame."""
import copy
from fractions import Fraction
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

import numpy as np
from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from demo.coach_demo import build, picture, synthetic
from coach_export import portable
from coach_measure import paint
from coach_pan import describe, proposal, transfer
from coach_record import derive, event_map, save, validate
from coach_reel import Layout, lines
from tools.test_coach_doubles import sample


def textured():
    im = picture()
    draw = ImageDraw.Draw(im)
    rng = np.random.default_rng(415)
    for _ in range(850):
        x,y = rng.integers([0,80],im.size)
        if 288 < x < 992 and y>150:
            continue
        l = int(rng.integers(30,153))
        draw.rectangle((x,y,x+rng.integers(3,19),y+rng.integers(2,15)),fill=(l,l+12,l+15))
    return im


def setup_pan(r):
    h = r['views'][0]
    marks = h['marks']
    s = r['shots'][0]
    at = int(s['t']*30+1e-7)
    after = int(s['bounce'][0]*30+1e-7)
    frames=[
        dict(frame=at,marks=marks,confirmed=True),
        dict(frame=after,marks={k:[x+23,y-14] for k,(x,y) in marks.items()},confirmed=True),
    ]
    s['bounce'][1]+=23
    s['bounce'][2]-=14
    h.update(keyframes=frames,marks={},confirmed=False)
    return frames


class Presentation(TestCase):
    def test_subframe_contact_and_wrapped_caption(self):
        import av
        p,r = synthetic(0,1)
        maps = validate(r,p)
        d = dict(record=r,maps=maps,derived=derive(r,maps),revision=1,stale=False)
        layout = Layout(p,d,None)
        text = 'Watch the split step just before the return. '*4
        result = lines(text,layout.font(25),1262)
        self.assertEqual(len(result),2)
        self.assertEqual(' '.join(result),text.strip())
        font = layout.font(23)
        for text in ['中路深球的落点，跟进后截击。'*18,'W'*240]:
            result = lines(text,font,425)
            self.assertEqual(len(result),2)
            self.assertTrue(result[-1].endswith('…'))
            self.assertTrue(all(font.getlength(q)<=425 for q in result))
        image = av.VideoFrame.from_image(picture())
        def check(index,shot):
            layout.frame(image,p['assets'][0],p['clips'][0],index/30)
            self.assertEqual(layout.key,(p['clips'][0]['id'],shot))
        self.assertEqual(r['shots'][1]['t'],1.47)
        check(43,'P001-1')
        check(44,'P001-2')
        check(45,'P001-2')


class Moving(TestCase):
    def test_different_frames_one_shot_reject_neighbours_and_drafts(self):
        p, r = synthetic(0,1)
        for singles in [True, False]:
            if not singles:
                p, d = sample()
                r = d['record']
            base = derive(r,validate(r,p))
            s = r['shots'][0]
            first = base[s['id']]
            refs = setup_pan(r)
            maps = validate(r,p)
            cal = maps['source']
            self.assertIsNone(cal['H'])
            self.assertIsNone(event_map(cal,s['t'])['camera'])
            self.assertIsNone(event_map(cal,s['t']-.04)['H'])
            self.assertIsNone(event_map(cal,s['t']+.04)['H'])
            self.assertIsNotNone(event_map(cal,s['t']+.012)['H'])
            updated = derive(r,maps,base)
            now = updated[s['id']]
            for k in (['feet','bounce','opponent'] if singles else ['feet','bounce']):
                np.testing.assert_allclose(first[k],now[k],atol=1e-5)
            if not singles:
                self.assertEqual(first['positions'],now['positions'])
                self.assertFalse(updated[r['shots'][1]['id']]['positions'])
            self.assertEqual(now['flight'],{'reason':'moving'})
            if now.get('rise'):
                self.assertEqual(now['rise'],{'reason':'moving'})
            self.assertNotIn('feet',updated[r['shots'][1]['id']])
            d = dict(record=r,maps=maps,derived=updated,revision=1,stale=False)
            clip = portable(p,d,p['clips'])
            self.assertTrue(clip['data']['record']['views'][0]['moving'])
            self.assertNotIn('keyframes',clip['data']['record']['views'][0])
            self.assertTrue(clip['data']['derived'][s['id']]['moving'])
            layout = Layout(p,d,None)
            import av
            frame = av.VideoFrame.from_image(picture())
            for time in (s['t'],s['bounce'][0]):
                image = layout.frame(frame,p['assets'][0],p['clips'][0],time)
                self.assertEqual(image.width,1920)
            refs[1]['confirmed']=False
            unconfirmed = derive(r,validate(r,p),updated)
            same = unconfirmed[s['id']]
            self.assertEqual(same['bounceStatus'],'unmapped')
            self.assertIn('feet',same)
            self.assertNotIn('bounce',same)
            self.assertIs(updated[r['shots'][1]['id']],unconfirmed[r['shots'][1]['id']])
            refs[1]['confirmed']=True
            refs[0]['frame']-=1
            shifted=derive(r,validate(r,p),unconfirmed)[s['id']]
            self.assertEqual(shifted['feetStatus'],'unmapped')
            self.assertIn('bounce',shifted)

    def test_reject_ambiguous_invalid_or_unordered_maps(self):
        p,r = synthetic(0,1)
        setup_pan(r)
        for mistake in ['fixed','marks','order','empty','type','outside','duplicate','bad']:
            bad = copy.deepcopy(r)
            view=bad['views'][0]
            a,b=view['keyframes']
            if mistake=='fixed':view['confirmed']=True
            if mistake=='marks':view['marks']=a['marks']
            if mistake=='order':view['keyframes'].reverse()
            if mistake=='empty':b['marks']={}
            if mistake=='type':a['frame']=True
            if mistake=='outside':b['frame']=p['assets'][0]['frames']
            if mistake=='duplicate':b['frame']=a['frame']
            if mistake=='bad':b['extra']='unreviewed'
            with self.subTest(mistake=mistake),self.assertRaises(ValueError):
                validate(bad,p)

    def test_unknown_scenes(self):
        a = describe(np.zeros((128,128),np.uint8))
        self.assertEqual(proposal(a,a,{},(128,128))['status'],'uncertain')

    def test_extrapolation_unstable_at_hidden_corner(self):
        import cv2 as cv
        from coach_pan import _sensitivity
        from coach_geometry import project
        # One patch on the left controls extrapolation to the entire
        # baseline. All training residuals are small in both cases.
        points=np.mgrid[570:930:67,36:426:64].reshape(2,-1).T
        src=np.vstack([points,[[396,245]]]).astype(float)
        marks=np.array([[28,464],[917,399],[424,138],[609,112]])
        for bad in (False,True):
            dst=src+[24,13]
            if bad:
                dst[-1]+=[3.,.5]
            matrix,_=cv.findHomography(src,dst,0)
            self.assertLess(np.linalg.norm(dst-project(matrix,src),axis=1).max(),2.)
            shift=_sensitivity(src,dst,marks,project(matrix,marks),(960,540))
            self.assertEqual(shift>4.,bad)

    def test_transfer_returns_unsigned_draft_from_bound_original(self):
        with TemporaryDirectory() as tmp,patch('demo.coach_demo.picture',textured):
            store=build(Path(tmp)/'source',count=1)
            p=store.get()
            from coach_record import load
            r=load(store,p)['record']
            v=r['views'][0]
            a,b=setup_pan(r)
            v['keyframes'].pop()
            save(store,r,1)
            out=transfer(p,v,a['frame'],b['frame'])
            self.assertEqual(out['status'],'draft',out)
            self.assertEqual(load(store,p)['revision'],2)
            self.assertEqual(list(out['marks']),list(a['marks']))
            for key,where in out['marks'].items():
                np.testing.assert_allclose(where,a['marks'][key],atol=1.5)
            self.assertLess(out['heldPx'],2)
            self.assertLess(out['shiftPx'],2)
            self.assertFalse(out['lowerGraphics'])
            high=transfer(p,v,a['frame'],b['frame'],lower_graphics=True)
            self.assertTrue(high['lowerGraphics'])
            self.assertEqual(high['status'],'draft',high)
            for key,where in high['marks'].items():
                np.testing.assert_allclose(where,a['marks'][key],atol=1.5)
            with self.assertRaisesRegex(ValueError,'graphics'):
                transfer(p,v,a['frame'],b['frame'],lower_graphics='false')
            self.assertNotIn('confirmed',out)
            seen=paint(p,v,(a['frame']+.8)/30)
            self.assertAlmostEqual(seen['t'],a['frame']/30)
            with self.assertRaisesRegex(ValueError,'four distributed'):
                paint(p,v,b['frame']/30)
            v['keyframes'].append(b)
            with self.assertRaisesRegex(ValueError,'already'):
                transfer(p,v,a['frame'],b['frame'])
            for start,stop in [(0,25),(a['frame'],a['frame']),(-1,27),(12,15000)]:
                with self.assertRaises(ValueError):
                    transfer(p,v,start,stop)
            v['keyframes'].pop()
            a['confirmed']=False
            with self.assertRaisesRegex(ValueError,'Confirm'):
                transfer(p,v,a['frame'],b['frame'])
