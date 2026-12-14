"""Review-only measurements and comparison with event clocks."""
import copy
import math
import shutil
import subprocess
import sys
import tempfile
import unittest
from fractions import Fraction
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from coach_geometry import CV_KEYS, calibrate
from coach_lines import crossings
from coach_measure import (
    _ball_patch,
    _display,
    _gray,
    _review_intersections,
    centre,
    pale_centre,
    displacement,
    impulses,
    measure,
    motion,
    paint,
    preview_track,
    sound,
    trace,
    transitions,
)
from coach_record import derive, load, validate
from coach_turns import turns

from demo.coach_demo import FPS, build, picture, synthetic
from tools.coach_compare import align, score


class Clocks(unittest.TestCase):
    def test_foreshortening_protects_existing_marks(self):
        found = {k:{'xy':[12,34]} for k in CV_KEYS}
        marked = {'nearL','nearR','farL','farR','nearT'}
        for factor, narrow in [(8,True),(10,False)]:
            # At this resolution the search bands extend 24 px each.
            h = np.array([[35,0,960],[0,-factor,540],[0,0,1.]])
            show, limited = _review_intersections(found, h, (1080,1920), marked)
            self.assertIs(limited,narrow)
            self.assertEqual(set(show), {'nearDL','nearDR','nearSL','nearSR'} if narrow else set(CV_KEYS))
        self.assertEqual(set(found),set(CV_KEYS))

    def test_line_suggestions_require_two_visible_stripes(self):
        _, record = synthetic(count=1)
        view = record['views'][0]
        image = np.array(picture().convert('L'))
        marks = view['marks']
        corners = ('nearL','farL','nearR','farR')
        seeds = {k:[marks[k][0]+7, marks[k][1]-5] for k in corners}
        preview = calibrate(dict(view,marks=seeds,confirmed=False),*image.shape[::-1])
        h = preview['preview']
        found = crossings(image,h)
        self.assertTrue(set(found) <= set(CV_KEYS))
        self.assertGreaterEqual(len(found),10)
        for k,v in found.items():
            self.assertLess(math.dist(v['xy'],marks[k]),3)
            self.assertTrue(0 < v['support'] <= 1)
        x,y = map(round,marks['nearSR'])
        image[y-17:y+17,x-26:x+26] = 50
        self.assertNotIn('nearSR',crossings(image,h))
        noise = np.random.default_rng(61)
        horizontal = np.zeros_like(image)
        horizontal[::16] = 245
        for negative in [horizontal, horizontal*0, noise.integers(0,256,image.shape,dtype='u1'),
                         noise.normal(105,17,image.shape).clip(0,255).astype('u1')]:
            self.assertFalse(crossings(negative,h))

    def test_pan_zoom_cut_and_occlusion(self):
        import cv2 as cv
        gray=np.random.default_rng(120).integers(0,255,(480,832),dtype=np.uint8)
        controls={f'{x}-{y}':[x,y] for x in (80,300,482,710) for y in (70,220,380)}
        translated=np.roll(gray,(3,-4),axis=(0,1))
        scaled=cv.warpAffine(gray,cv.getRotationMatrix2D((416,240),0,1.02),(832,480))
        blurred=cv.GaussianBlur(gray,(3,3),.55)
        blurred[50:145,:190]=0
        cut=np.flip(gray,axis=1)
        for other,expected in [(gray,'quiet'),(blurred,'quiet'),(translated,'movement'),
                               (scaled,'movement'),(cut,'uncertain')]:
            self.assertEqual(displacement(gray,other,controls)['status'],expected)
        self.assertEqual(displacement(gray,translated,controls)['shiftPx'],5)
        narrow={k:v for k,v in controls.items() if v[1]==220}
        self.assertEqual(displacement(gray,gray,narrow)['status'],'uncertain')

    def test_turns_distinguish_ordinary_apex_from_bounces_and_reversals(self):
        for fps in (25,30,50,60):
            t=[(i-fps)/fps for i in range(2*fps+1)]
            same=[(x+1,960+x*250,480+200*x*x) for x in t]
            bounced=[(x+1,960+x*250,750-360*abs(x)) for x in t]
            hit=[(x+1,960-450*abs(x),660+140*x) for x in t]
            self.assertEqual(turns(same,1920,1080),[])
            for seq,label in [(bounced,'bounce'),(hit,'hit')]:
                events=turns(seq,1920,1080)
                self.assertEqual(len(events),1)
                self.assertEqual(events[0]['kind'],label)
                self.assertEqual(events[0]['status'],'candidate')
                self.assertEqual(events[0]['index'],fps)
            missing=[s if abs(s[0]-1)>.12 else (s[0],None,None) for s in hit]
            self.assertEqual(turns(missing,1920,1080),[])
        for seq in ([(1,0,0)]*5, [(0,1,None),(.03,5,5)],[(0,4,5),(1,4,5)],
                    [(0,1,1),(.04,-3,2)],[(0,1,1),(.04,1,float('nan'))]):
            with self.assertRaises(ValueError):
                turns(seq,1920,1080)

    def test_alignment_respects_cardinality_delay_and_duplicates(self):
        # Nearest to .5 instead of ordered matching would lose the second event.
        self.assertEqual(align([.5, .65], [.35, .55], .16), [(0,0),(1,1)])
        self.assertEqual(align([1.], [.82,.98,1.1], .2), [(0,1)])
        results=score([dict(reference=[1.],passes=dict(av=[.9,1.03,1.5],quiet=[])),
                       dict(reference=[1.],passes=dict(av=[1.1]))],.1)
        self.assertEqual(results['av']['duplicatesWithinTolerance'],1)
        self.assertEqual(results['av']['matches'],2)
        self.assertEqual(results['av']['precision'],.5)
        self.assertEqual(results['av']['matchedMedianAbsMs'],65)
        self.assertEqual(results['quiet']['misses'],1)
        self.assertIsNone(results['quiet']['precision'])
        for times in ([True],[float('nan')],[-1],[.2,.11]):
            with self.assertRaises(ValueError):
                align(times,[],.1)

    def test_silence_and_transients_do_not_invent_hits(self):
        samples = np.zeros(24000)
        self.assertEqual(impulses(samples), [])
        self.assertEqual(impulses(samples[:200]), [])
        samples[7200:7440] = np.random.default_rng(17).normal(0, 0.2, 240)
        marks = impulses(samples, 10)
        self.assertEqual(len(marks), 1)
        self.assertAlmostEqual(marks[0]['t'], 10.305)
        self.assertEqual((marks[0]['kind'], marks[0]['status']), ('other', 'candidate'))

    def test_colour_search_stays_near_guide(self):
        image = np.zeros((90, 120, 3), dtype=np.uint8)
        image[:] = [40, 70, 130]
        self.assertIsNone(centre(image, (3, 5), 12))
        image[7:13, 1:7] = [200, 255, 30]
        self.assertIsNone(centre(image, (55, 50), 22))
        result = centre(image, (4, 10), 8)
        self.assertLess(result['fromGuidePx'], 2)

    def test_pale_moving_ball_next_to_a_static_line(self):
        # Green-blue contrast is under 20 levels on this floodlit court.
        blank = np.empty((90, 90, 3), np.uint8)
        blank[:] = [63, 68, 65]
        paint = blank.copy()
        paint[:, 44:50] = [220] * 3
        scene = paint.copy()
        scene[52:57, 58:65] = [188, 199, 181]
        item = pale_centre(scene, (49, 50), 24, (paint, paint))
        self.assertTrue(item['neighbours'])
        np.testing.assert_allclose([item['x'], item['y']], [61, 54], atol=1)
        # No centre when the only evidence is in neighbouring frames.
        self.assertIsNone(pale_centre(blank, (49, 50), 24, (scene, scene)))

    def test_native_crop_maps_to_scaled_player_views(self):
        import av

        # Forward check by physically rotating the observed pixels as the player would.
        image = np.zeros((2160, 3840, 3), dtype=np.uint8)
        image[741:749, 1104:1112] = [225, 255, 53]
        image[2:8, 3:9] = [225, 255, 53]
        frame = av.VideoFrame.from_ndarray(image, format='rgb24')
        frame.pts = 0
        frame.time_base = Fraction(1, FPS)

        class View:
            side_data = ()
            width, height = 3840, 2160

        for angle in [0, 90, -90, -180]:
            view = View()
            view.rotation = angle
            quarter = angle // 90 % 4
            rotated = np.rot90(image, quarter)
            h, w = rotated.shape[:2]
            asset = dict(width=w // 4, height=h // 4)
            transform = _display(asset, view)
            self.assertEqual(_gray(asset, frame, quarter).shape, (h // 4, w // 4))
            for x, y in [(1107, 744), (6, 5)]:
                marker = np.zeros_like(image[:, :, 0])
                marker[y, x] = 1
                v, u = np.nonzero(np.rot90(marker, quarter))
                seed = (np.array([u[0], v[0]]) + 0.5) / 4 - 0.5
                p = _ball_patch(frame, seed, 20, transform)
                self.assertIsNotNone(p)
                np.testing.assert_allclose([p['x'], p['y']], seed, atol=1)
                np.testing.assert_allclose(p['codedPx'], [x, y], atol=4)
        with self.assertRaisesRegex(ValueError, 'Padded'):
            _display(dict(width=960, height=544), frame)
        view.rotation = 45
        with self.assertRaisesRegex(ValueError, 'right-angle'):
            _display(asset, view)

    @unittest.skipUnless(shutil.which('ffmpeg'), 'FFmpeg required')
    def test_real_display_matrix_and_cfr_proxy_match_original_search(self):
        import av
        from local_media import prepare_media

        help_text = subprocess.check_output(
            ['ffmpeg', '-hide_banner', '-h', 'full'], stderr=subprocess.STDOUT
        )
        if b'-display_rotation' not in help_text:
            self.skipTest('Test uses the FFmpeg display_rotation option')
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            raw = root / 'original.mp4'
            subprocess.check_call(
                [
                    'ffmpeg',
                    '-v',
                    'error',
                    '-f',
                    'lavfi',
                    '-i',
                    'color=0x202040:s=960x540:d=0.35:r=30,drawbox=x=134:y=100:w=10:h=10:color=0xccff20:t=fill',
                    '-c:v',
                    'libx264',
                    '-crf',
                    '15',
                    str(raw),
                ]
            )
            rotated=root/'rotated.mp4'
            subprocess.check_call(['ffmpeg','-v','error','-display_rotation:v','90','-i',str(raw),
                '-c','copy',str(rotated)])
            asset=prepare_media(rotated,root/'small.mp4',width=270)
            with av.open(asset['path']) as src:
                im=next(src.decode(video=0)).to_ndarray(format='rgb24')
            y,x=np.where((im[:,:,1]>110)&(im[:,:,2]<80))
            self.assertGreater(len(x),5)
            seed=[float(x.mean()),float(y.mean())]
            rows=trace(asset,dict(id='p1',track=[[i/30,*seed] for i in (1,3,6)]))['samples']
            self.assertEqual(len(rows),6)
            self.assertFalse(any(s['candidate']['neighbours'] for s in rows))
            timed = trace(asset,dict(id='p1',track=[[i/30,*seed] for i in (1,3,6)]),search='pale')
            self.assertEqual(timed['search'],'pale')
            self.assertEqual([s['candidate']['neighbours'] for s in timed['samples']],
                             [False, True, True, True, True, False])
            for row in rows:
                p=row['candidate']
                np.testing.assert_allclose([p['x'],p['y']],seed,atol=2)
                np.testing.assert_allclose(p['codedPx'],[139,105],atol=4)

    def test_inconsistent_racquet_position_suppresses_trajectory(self):
        p,r=synthetic(count=1)
        s=r['shots'][1]
        s['contactPx'][0]+=300
        result=derive(r,validate(r,p))[s['id']]
        self.assertEqual(result['flight'],{'reason':'contact'})
        self.assertGreater(result['contactResidualPx'],result['contactLimitPx'])

    @unittest.skipUnless(shutil.which('ffmpeg'),'FFmpeg required')
    def test_seek_preserves_pts_and_never_writes_proposals(self):
        with tempfile.TemporaryDirectory() as folder:
            store=build(Path(folder)/'diagram',count=2)
            project=store.get()
            original=load(store,project)
            r=copy.deepcopy(original['record'])
            v=r['views'][0]
            proposals=paint(project,v,.481)
            self.assertEqual(proposals['status'],'review_required')
            self.assertAlmostEqual(proposals['t'],14/FPS)
            self.assertFalse(proposals['nearOnly'])
            self.assertTrue(set(proposals['candidates']) <= set(CV_KEYS))
            self.assertEqual(len(proposals['sourceSha256']),64)
            self.assertEqual(r,original['record'])
            for at in [-.1,v['stop'],True,None]:
                with self.assertRaises(ValueError):
                    paint(project,v,at)
            with self.assertRaises(ValueError):
                paint(project,dict(v,marks={}),0)
            inspect=motion(project,v,0,1.6)
            self.assertEqual(inspect['status'],'quiet')
            self.assertGreater(inspect['compared'],3)
            self.assertTrue(all(0<s['t']<1.6 for s in inspect['samples']))
            for start,stop in [(-1,2),(1,0),(0,46),(0,None)]:
                with self.assertRaises(ValueError):
                    motion(project,v,start,stop)
            with self.assertRaises(ValueError):
                motion(project,dict(v,marks={}),0,1)
            track=dict(sourceSha256=project['assets'][0]['sourceIdentity']['sha256'],
                       viewId='source',samples=[[i/30,200,400-8*abs(12-i)] for i in range(24)])
            result=transitions(project,r,'source',track)
            self.assertEqual(result['candidates'][0]['kind'],'bounce')
            with self.assertRaises(ValueError):
                transitions(project,r,'source',{**track,'sourceSha256':'stale'})
            s=r['shots'][4]
            start=s['t']-.20
            audio=measure(project,r,'source',start=start,stop=start+.65)
            self.assertTrue(any(abs(c['t']-s['t'])<.04 for c in audio['candidates']))
            self.assertAlmostEqual(audio['decodedSeconds'],.65,delta=.001)
            with self.assertRaises(ValueError):
                sound(project['assets'][0],0,61)
            with self.assertRaises(ValueError):
                measure(project,r,'source',start=0,stop=22)
            trace=np.array(s['track'])
            times=np.array([round(trace[i,0]*FPS)/FPS for i in (2,8,14)])
            s['track']=np.column_stack([times]+[np.interp(times,trace[:,0],trace[:,j]) for j in (1,2)]).tolist()
            samples=measure(project,r,None,s['id'])['samples']
            self.assertEqual(len(samples),13)
            self.assertEqual(sum(q['anchor'] for q in samples),3)
            self.assertAlmostEqual(samples[0]['t']*FPS,round(s['track'][0][0]*FPS))
            self.assertAlmostEqual(samples[-1]['t']-samples[0]['t'],.4)
            self.assertGreaterEqual(sum(q['candidate'] is not None for q in samples),10)
            self.assertEqual(samples,preview_track(project,r,s)['samples'])
            for change in [{'t':-1},{'pointId':'outside'}, {'track':[[0,1],[1,1],[2,1]]},
                           {'track':s['track'][::-1]}, {'track':[[q[0],9999,0] for q in s['track']]}]:
                with self.assertRaises(ValueError):
                    preview_track(project,r,{**s,**change})
            with self.assertRaises(ValueError):
                measure(project,r,'wrong',s['id'])
            with self.assertRaises(ValueError):
                measure(project,r,None,s['id'],radius=1000)
            s['track'].pop()
            with self.assertRaises(ValueError):
                measure(project,r,None,s['id'])
            self.assertEqual(load(store,project),original)


if __name__=='__main__':
    unittest.main()
