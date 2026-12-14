"""Public, synthetic evidence only. Exercise actual editor state and coach contract."""
import base64
import copy
import csv
import http.client
import json
import math
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from demo.coach_demo import synthetic, build, px, W, H
from coach_geometry import calibrate, landmarks, project, ground, reconstruct
from coach_record import binding, blank, digest, validate, derive, load, save, from_keypoints
from coach import facts, bundle
from coach_export import portable, selection, modules, safe_json, link_players
from local_model import Conflict, Store, read, write
from local_editor import make_server


def example(i=0, count=2):
    p, r = synthetic(i,count)
    # Most cases need only floor measurements and should run without fitting.
    for s in r['shots']:
        s['fit'] = False
    return p, r


def lesson():
    return dict(id='plan',player='A', title='Read the return', observed='A first example',
                interpretation='Test more margin', alternative='Check the prior serve',
                practice='Alternate targets', test='Record 10 more',
                shots=['P001-2','P001-3'], comparisons=['P002-3'])


class QuickStart(unittest.TestCase):
    def test_start_real_clip_with_direct_copy_and_proxy_metadata(self):
        from coach import start

        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp)
            build(work / 'source', count=2)
            source = work / 'source' / 'diagram.mp4'
            prepared = work / 'source' / 'proxy.media.json'
            target = work / 'new'
            marks = [
                dict(
                    inSeconds=0,
                    outSeconds=4.8,
                    pointId='first',
                    note='Test the return.',
                    serverId='A',
                    pointCall=dict(broadcast=dict(winner='B', method='announcement', evidence='Synthetic announcement')),
                    shots=[dict(t=0.4, player='A', end='near', stroke='serve', evidence='Synthetic serve')],
                    cues=[dict(kind='hit', t=0.44, evidence='Synthetic impulse')],
                ),
                dict(
                    inFrame=144,
                    outFrame=288,
                    shots=[
                        dict(
                            t=6.27,
                            player='B',
                            end='near',
                            phase='return',
                            stroke='backhand',
                            evidence='Observed stroke',
                            status='reviewed',
                        )
                    ],
                ),
            ]
            result = start(target, source, 'en', marks, names=['First', 'Second'])
            self.assertEqual(result['timing'], 'cfr-original')
            self.assertEqual(result['revision'], 1)
            p = Store(target).get()
            self.assertEqual(p['assets'][0]['path'], str(source.resolve()))
            self.assertEqual(p['clips'][0]['pointId'], 'first')
            self.assertEqual(p['players'][0]['name'], 'First')
            self.assertFalse(p['answers'] or p['approval'])
            b = bundle(Store(target))
            self.assertEqual(len(b['record']['views']), 2)
            self.assertEqual(len(b['record']['cues']), 1)
            self.assertEqual([r['id'] for r in b['current']['rows']], ['P002-01'])
            self.assertEqual(b['current']['points'][0], dict(pointId='first',server='A',
                broadcast='B',method='announcement'))
            self.assertEqual(b['record']['shots'][0]['phase'], 'serve')
            self.assertEqual(b['record']['shots'][0]['status'], 'candidate')
            self.assertFalse(b['stale'])
            with self.assertRaises(ValueError):
                start(target, source, 'en')
            other = work / 'other'
            for invalid in [
                [],
                [{'outSeconds': 3}],
                [marks[0], marks[0]],
                [dict(marks[0], inFrame=1)],
                [dict(marks[0], extra=True)],
                [dict(marks[0], shots=[dict(t=5.6, player='A', end='near', evidence='Too late')])],
            ]:
                with self.assertRaises(ValueError):
                    start(other, prepared, 'zh-CN', invalid)
                self.assertFalse(other.exists())
            result = start(other, prepared, 'zh-CN')
            self.assertEqual(result['timing'], 'cfr-proxy')
            self.assertEqual(result['points'], 1)
            self.assertEqual(result['shots'], 0)
            self.assertEqual(Store(other).get()['outputLanguage'], 'zh-CN')


class Geometry(unittest.TestCase):
    def test_deflection_preserves_bounce_but_suppresses_the_arc(self):
        p,r=example()
        s=r['shots'][1]
        s.update(fit=True,netTouch='possibleCord')
        d=derive(r,validate(r,p))
        self.assertEqual(d[s['id']]['flight'],{'reason':'interrupted'})
        self.assertIn('bounce',d[s['id']])
        s['netTouch']='maybe'
        with self.assertRaisesRegex(ValueError,'netTouch'):
            validate(r,p)
        s['netTouch']='clear'
        s.update(result='error',miss='net')
        with self.assertRaisesRegex(ValueError,'net miss'):
            validate(r,p)
        p,r=example()
        s=r['shots'][0]
        s.update(netTouch='cord',serveSpeed=dict(kph=170,method='endpoint',range=[155,192],
                                                audit='Synthetic endpoints',accepted=True))
        with self.assertRaisesRegex(ValueError,'possible net'):
            validate(r,p)
        s['serveSpeed']['firstImpact']='net'
        validate(r,p)
        s['netTouch']='possibleCord'
        with self.assertRaisesRegex(ValueError,'confirm a net collision'):
            validate(r,p)
        del s['serveSpeed']['firstImpact']
        s['serveSpeed']['method']='display'
        self.assertEqual(derive(r,validate(r,p))[s['id']]['flight'],{'reason':'interrupted'})

    def setUp(self):
        self.project, self.record = synthetic(count=1)
        self.view = self.record['views'][0]
        self.shot = self.record['shots'][1]

    def test_calibration_reprojects_and_roundtrips_floor_only(self):
        for support in ('singles', 'doubles'):
            pts = landmarks(support)
            marks = {k:px(p) for k,p in pts.items()}
            cal = calibrate(dict(supports=support,marks=marks,confirmed=True),W,H)
            self.assertEqual(cal['status'],'spatial')
            for key,v in pts.items():
                np.testing.assert_allclose(project(cal['camera'],v)[0],marks[key],atol=.002)
                if not v[2]:
                    np.testing.assert_allclose(ground(cal['H'],marks[key]),v[:2],atol=.001)
            self.assertIsNone(ground(None,[20,48]))
            self.assertIsNone(ground(cal['H'],project(cal['H'],[24,-11])[0]))

    def test_damped_ballistic_arc_and_curved_crossing(self):
        from coach_geometry import _arc, _crossing, RADIUS
        start = np.array([-2., -11., 1.3])
        end = np.array([3., 8.])
        span = 1.02
        f = np.linspace(0, 1, 501)
        for drag, g, bend in [(.018, 16., .004), (.028, 6., -.007), (0., 9.81, 0.)]:
            path = _arc(start, end, span, f, drag, g, bend)
            np.testing.assert_allclose(path[0], start, atol=1e-12)
            np.testing.assert_allclose(path[-1], [*end, RADIUS], atol=1e-12)
            t, margin = _crossing(start, end, span, drag, g, 6.399, bend)
            self.assertTrue(0 < t < span)
            x, y, z = _arc(start, end, span, [t/span], drag, g, bend)[0]
            self.assertAlmostEqual(y, 0., places=11)
            self.assertAlmostEqual(margin + RADIUS + .914 + .156*(x/6.399)**2, z)
            # Check the vertical equation of motion away from both pins.
            dt = span / (len(f)-1)
            z = path[:, 2]
            v = (z[2:]-z[:-2])/(2*dt)
            a = np.diff(z, 2)/dt**2
            b = math.expm1(drag * np.linalg.norm(end - start[:2]))
            d = 1 + b*f[1:-1]
            np.testing.assert_allclose(a + b*v/(span*d), -9.81 - (g-9.81)/d**2, atol=5e-5)
        with self.assertRaises(ValueError):
            _crossing(start, np.array([1., -7.]), span, .02, 9.81, 6.399, 0.)

    def test_flight_derivative_in_both_directions(self):
        from coach_geometry import _arc, _jacobian
        from tools.coach_benchmark import camera
        rng = np.random.default_rng(321)
        for sign,reverse in [(1,False),(-1,False),(1,True),(-1,True)]:
            end = np.array([-2., sign*(-5 if reverse else 10)])
            cam = camera(eye=(.8,-19,4.0))
            span, sigma, dt = .98, 2., .016
            q = np.array([3., -sign*11, 1.04, -.022 if reverse else .022, 14., -.002, .003])
            samples = np.c_[np.linspace(0,span-.03,15),rng.uniform(0,800,(15,2))]

            def residual(q):
                drag, g, shift, bend = q[3:]
                track = _arc(q[:3],end,span+shift,samples[:,0]/(span+shift),drag,g,bend)
                pixels = (project(cam,track) - samples[:,1:])/sigma
                return np.r_[pixels.ravel(), (q[1]+sign*10.9)/.5, (drag-.02)/.005,
                             (g-9.81)/4, shift/dt, bend/.002]

            exact = _jacobian(q,samples,end,span,cam,sigma,dt)
            numerical = np.column_stack([(residual(q+d)-residual(q-d))/2e-6
                                         for d in 1e-6*np.eye(len(q))])
            np.testing.assert_allclose(exact, numerical, rtol=1e-6, atol=2e-6)

    def test_rebound_requires_a_separate_track_and_independent_reply(self):
        s,reply,_=self.record['shots']
        maps=validate(self.record,self.project)
        d=derive(self.record,maps)
        row=d[s['id']]
        rise=row['rise']
        self.assertEqual(rise['stage'],'apex')
        self.assertAlmostEqual(rise['m'],1.15,delta=.06)
        self.assertAlmostEqual(rise['path'][0][0],s['bounce'][0])
        self.assertAlmostEqual(rise['path'][-1][0],reply['t'])
        self.assertIn([rise['t'],*rise['point']],rise['path'])
        self.assertLess(rise['holdoutPx'],2)
        self.assertNotIn('m',d[reply['id']]['rise'])
        self.assertIs(derive(self.record,maps,d)[s['id']],row)
        data=dict(record=self.record,derived=d,stale=False)
        observed=facts(data,self.project)
        self.assertEqual(observed[0]['reboundMethod'],'estimated')
        self.assertEqual(observed[0]['rebound'],rise['m'])
        self.assertEqual(observed[0]['reboundRange'],rise['heightRange'])
        self.assertNotIn('rebound',observed[1])
        for change,reason in [({'status':'candidate'},'reply'),({'contactPx':[25,25]},'contact'),
                              ({'clock':'proxy'},'clock'),({'replyTo':None},'reply'),
                              ({'form':'halfVolley'},'conflict')]:
            with self.subTest(change=change):
                r=copy.deepcopy(self.record)
                r['shots'][1].update(change)
                actual=derive(r,maps,d)[s['id']]
                self.assertNotEqual(row['key'],actual['key'])
                self.assertEqual(actual['rise']['reason'],reason)
                self.assertEqual(actual['flight'],row['flight'])
        s['netTouch']='possibleCord'
        item=derive(self.record,maps,d)[s['id']]
        self.assertEqual(item['flight']['reason'],'interrupted')
        self.assertEqual(item['rise'],rise)
        s.update(rebound=dict(m=1.22,t=1.31,basis='Independent synthetic measurement'))
        data['derived']=derive(self.record,maps,d)
        self.assertNotIn('rise',data['derived'][s['id']])
        self.assertEqual(facts(data,self.project)[0]['reboundMethod'],'documented')

    def test_rising_ball_has_no_extrapolated_peak(self):
        from coach_geometry import _arc
        s,reply,_=self.record['shots']
        t=s['bounce'][0]
        span=.335
        reply['t']=t+span
        s['timingError']=reply['timingError']=.005
        times=np.linspace(.025,span-.025,9)
        samples=_arc(np.array([-1.3,11.8,1.06]),np.array([-.85,5.5]),span,1-times/span,-.02,9.81)
        s['afterBounce']=[[float(t+x),*px(y)] for x,y in zip(times,samples)]
        d=derive(self.record,validate(self.record,self.project))
        rise=d[s['id']]['rise']
        self.assertEqual(rise['stage'],'rising')
        self.assertNotIn('path',rise)
        self.assertNotIn('m',rise)
        self.assertNotIn('rebound',facts(dict(record=self.record,derived=d,stale=False),self.project)[0])

    def test_no_marks_at_or_beyond_either_end_of_rebound(self):
        for key,bad in [('afterBounce',[[.93,2,3]]),('afterBounce',[[1.1,1,1],[1.1,2,3]]),
                        ('afterBounce',[[1.47,2,3]]),('afterBounce',[[1.26,-1,3]]),
                        ('afterBounce',[]),('bounce',None)]:
            r=copy.deepcopy(self.record)
            if bad==[]:
                r['shots'][0][key]=bad
                self.assertNotIn('rise',derive(r,validate(r,self.project))['P001-1'])
                continue
            if bad is None:
                del r['shots'][0][key]
            else:
                r['shots'][0][key]=bad
            with self.subTest(key=key,bad=bad),self.assertRaises(ValueError):
                validate(r,self.project)

    def test_draft_preview_cannot_produce_derived_positions(self):
        self.view['confirmed'] = False
        maps = validate(self.record,self.project)
        self.assertIn('preview',maps['source'])
        self.assertIsNone(maps['source']['H'])
        self.assertEqual(maps['source']['reason'],'review')
        d = derive(self.record,maps)[self.shot['id']]
        self.assertNotIn('bounce',d)
        self.assertEqual(d['flight']['reason'],'camera')
        self.view['marks'] = {k:self.view['marks'][k] for k in ('nearL','nearR','farL','farR')}
        self.assertEqual(calibrate(self.view,W,H)['reason'],'coverage')
        self.view['confirmed']=True
        with self.assertRaisesRegex(ValueError,'confirm'):
            validate(self.record,self.project)

    def test_symmetry_swaps_bad_landmarks_and_vertical(self):
        for key in ['nearL','nearR','farSL','strapFoot']:
            v = copy.deepcopy(self.view)
            v['marks'][key][0] += 34
            self.assertIsNone(calibrate(v,W,H)['H'])
        v = copy.deepcopy(self.view)
        v['marks'] = {k:[W-p[0],p[1]] for k,p in v['marks'].items()}
        self.assertIsNone(calibrate(v,W,H)['H'])
        self.view['marks']['leftTop'][1]+=55
        cal=calibrate(self.view,W,H)
        self.assertEqual(cal['status'],'floor')
        self.assertIsNone(cal['camera'])
        self.view['marks'].pop('leftTop')
        self.assertEqual(calibrate(self.view,W,H)['reason'],'vertical')

    def test_shape_agrees_with_projectile_difference_halfway_along_ground(self):
        from coach_geometry import _arc, flight_shape
        for drag, acc, bend, direction in ((.02,14.,.001,1),(.01,5.1,-.004,-1),(.01,9.81,0.,1)):
            a=np.array([2.,-11.,1.6])*[direction,direction,1.]
            b=np.array([-3.,9.])*direction
            delta=b-a[:2]
            length=np.linalg.norm(delta)
            k=drag*length
            f=[np.expm1(.5*k)/np.expm1(k)]
            direct=_arc(a,b,.84,f,drag,9.81,0)[0]
            bent=_arc(a,b,.84,f,drag,acc,bend)[0]
            up,left=flight_shape(a,b,.84,drag,acc,bend)
            self.assertAlmostEqual(np.dot(direct[:2]-a[:2],delta)/length**2,.5)
            self.assertAlmostEqual(up,bent[2]-direct[2])
            self.assertAlmostEqual(left,np.dot((bent-direct)[:2],[-delta[1],delta[0]])/length)

    def test_airborne_depth_and_endpoint_brackets(self):
        p,r=self.project,self.record
        s=r['shots'][0]
        feet=s.pop('feet')
        s['serveDepth']=dict(m=11.8,range=[11.1,12.5],basis='Separate synthetic side camera')
        def fit():
            return derive(r,validate(r,p))[s['id']]
        nominal=fit()
        self.assertNotIn('feet',nominal)
        self.assertNotIn('speed',nominal)
        f=nominal['flight']
        self.assertIsNone(f['reason'])
        self.assertEqual(f['depthSource'],'serveDepth')
        self.assertAlmostEqual(f['contact'][2],2.76,delta=.08)
        self.assertEqual(f['samplesUsed'],len(s['track']))
        points=s['track']
        s['track']=[[s['t']+.015,12,11],*points,[s['bounce'][0]-.01,31,45]]
        self.assertEqual(fit()['flight'],f)
        s['track']=s['track'][:8]
        self.assertEqual(fit()['flight']['reason'],'span')
        s['track']=points
        p0=r['views'][0]
        p0['start']=s['t']-.001
        self.assertEqual(fit()['flight']['reason'],'clock')
        p0['start']=0
        for q in (dict(feet=feet),dict(contactPx=None),dict(serveDepth={}),
                  dict(serveDepth=dict(s['serveDepth'],basis='')),
                  dict(serveDepth=dict(s['serveDepth'],range=[11.8,12.5]))):
            with self.subTest(q=q):
                change=copy.deepcopy(r)
                change['shots'][0].update(q)
                with self.assertRaises(ValueError):
                    validate(change,p)
        r['shots'][1]['serveDepth']=s['serveDepth']
        with self.assertRaises(ValueError):
            validate(r,p)

    def test_real_solver_reprojects_predicts_and_withholds(self):
        maps=validate(self.record,self.project)
        d=derive(self.record,maps)
        row=d[self.shot['id']]
        f=row['flight']
        self.assertIsNone(f['reason'])
        self.assertEqual(f['method'], 'conditional-arc/v3')
        for lo,mid,hi in f['shape'].values():
            self.assertLessEqual(lo,mid)
            self.assertLessEqual(mid,hi)
        self.assertAlmostEqual(f['contact'][2],1.06,delta=.08)
        self.assertGreater(f['flightMeanKph'],45)
        self.assertNotIn('speed',row)
        self.assertTrue(self.shot['t']<f['crossing']<self.shot['bounce'][0])
        self.assertLess(f['holdoutPx'],2)
        for value,span in [('clearance','marginRange'),('contact','heightRange')]:
            v=f[value] if value=='clearance' else f[value][2]
            self.assertTrue(f[span][0]<=v<=f[span][1])
        self.assertGreater(f['clearance'],0)
        observed=facts(dict(record=self.record,derived=d,stale=False),self.project)
        item=next(r for r in observed if r['id']==self.shot['id'])
        self.assertEqual(item['marginRange'],f['marginRange'])
        self.assertEqual(item['heightRange'],f['heightRange'])
        self.assertEqual(item['bounceShift'],row['bounceShift'])
        self.assertLessEqual(max(row['bounceShift']),row['bounceSensitivity'])
        self.assertGreater(min(row['feetShift']),0)
        sign=-1 if self.shot['end']=='far' else 1
        self.assertEqual(item['contactXRange'],sorted(sign*x for x in f['contactXRange']))
        self.assertTrue(item['contactXRange'][0]<=item['contact'][0]<=item['contactXRange'][1])
        np.testing.assert_allclose(f['path'][-1][1:3],row['bounce'])
        self.assertNotIn('serveSpeed',self.record['shots'][0])
        with patch('coach_record.reconstruct', side_effect=AssertionError('Cache was missed')):
            self.assertEqual(derive(self.record,maps,d),d)
        cal=maps['source']
        for key,value,reason in [('feet',None,'depth'),('bounce',None,'samples'),('track',[],'samples'),
                                 ('timingError',.5,'span'),('track',self.shot['track'][9:],'span')]:
            with self.subTest(key=key):
                test={**self.shot,key:value}
                self.assertEqual(reconstruct(test,cal,'doubles')['reason'],reason)
        test=copy.deepcopy(self.shot)
        test['track'][4][1]+=240
        self.assertEqual(reconstruct(test,cal,'doubles')['reason'],'residual')

    def test_no_trusted_landing_when_projection_disagrees(self):
        self.shot['bounce'][1:]=px([4.6,-10,0])
        d=derive(self.record,validate(self.record,self.project))[self.shot['id']]
        self.assertEqual(d['bounceStatus'],'conflict')
        self.assertIsNone(d.get('bounce'))
        self.assertTrue(d['disputedBounce'])
        self.assertEqual(d['flight']['reason'],'conflict')
        self.shot['bounce'][1:]=px([4.1149,-10,0])
        d=derive(self.record,validate(self.record,self.project))[self.shot['id']]
        self.assertEqual(d['bounceStatus'],'edge')
        self.shot.update(result='unknown')
        self.shot['bounce'][1:]=px([4.117,-10,0])
        d=derive(self.record,validate(self.record,self.project))[self.shot['id']]
        self.assertEqual(d['bounceStatus'],'edge')
        self.assertIsNotNone(d['bounce'])

    def test_control_adapter_is_canonical_and_unconfirmed(self):
        self.assertEqual(from_keypoints([{'keypoint':0,'selected':{'x':2,'y':7}},
                                        {'keypoint':1,'selected':None}],3,4),{'farDL':[6,28]})
        with self.assertRaises(ValueError):
            from_keypoints([{'keypoint':-1,'selected':{}}])


class Contract(unittest.TestCase):
    def setUp(self):
        self.p,self.r=example()
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.store=Store(self.tmp.name)
        self.library=Path(self.tmp.name)/'history.db'
        write(self.store.path,self.p)

    def test_tentative_spin_is_reviewable_and_never_an_adopted_class(self):
        serve=self.r['shots'][0]
        serve.update(spin='kick',spinBasis='tentative',spinEvidence='Only toss is clear')
        save(self.store,self.r,0)
        state=bundle(self.store)
        item=next(s for s in state['current']['rows'] if s['id']==serve['id'])
        self.assertEqual((item['spin'],item['spinBasis']), ('unknown','tentative'))
        self.assertNotIn('spinEvidence',item)
        self.assertEqual(state['record']['shots'][0]['spin'],'kick')
        serve['spin']='unknown'
        with self.assertRaisesRegex(ValueError,'basis'):
            validate(self.r,self.p)

    def test_tweener_keeps_its_own_stroke_through_save_and_dashboard(self):
        self.r['shots'][2]['stroke']='tweener'
        data=save(self.store,self.r,0)
        self.assertEqual(facts(data,self.p)[2]['stroke'],'tweener')
        self.assertEqual(bundle(self.store)['current']['rows'][2]['stroke'],'tweener')
        self.r['shots'][0]['stroke']='tweener'
        with self.assertRaisesRegex(ValueError,'serve phase'):
            validate(self.r,self.p)

    def test_intervals_only_use_source_clocks_and_reviewed_contacts(self):
        first,second,third=self.r['shots'][:3]
        first['status']='candidate'
        second['clock']='proxy'
        del third['clockEvidence']
        d=save(self.store,self.r,0)
        rows=facts(d,self.p)
        self.assertNotIn('replyTo',rows[0])
        self.assertIn('replyTo',rows[1])
        for s in rows[:2]:
            self.assertNotIn('contactErrorSeconds',s)
            self.assertNotIn('toBounceSeconds',s)
        self.assertEqual(rows[2]['contactErrorSeconds'],self.r['shots'][3]['timingError'])
        fourth=self.r['shots'][3]
        self.assertAlmostEqual(rows[2]['toBounceSeconds'],fourth['bounce'][0]-fourth['t'])
        self.assertNotIn('clockEvidence',rows[2])
        # The review record must retain all links for later correction.
        self.assertEqual(d['record']['shots'][1]['replyTo'],first['id'])

    def test_point_ledger_deduplicates_live_clips_and_keeps_unplayed_contacts(self):
        self.r['shots']=self.r['shots'][:3]
        self.p['clips']+=[dict(self.p['clips'][0],id='alt'),dict(self.p['clips'][0],id='hold',
            pointId='not-play',kind='hold',durationFrames=18)]
        self.p['answers'].pop('P002')
        self.p['review']['rows'][1]['initial']={'scoringPlayerId':'A','deadBallType':'winner'}
        self.r['binding']=binding(self.p)
        self.r['pointCalls']={'P002':dict(broadcast=dict(winner='B',method='scoreboard',evidence='private score change'))}
        write(self.store.path,self.p)
        d=save(self.store,self.r,0)
        match=bundle(self.store)['current']
        self.assertEqual(match['points'],[dict(pointId='P001',server='A',winner='B'),
            dict(pointId='P002',server='A',broadcast='B',method='scoreboard')])
        self.assertNotIn('private score change',json.dumps(match))
        self.assertEqual(self.store.get()['answers'],self.p['answers'])
        projected=portable(self.p,d,self.p['clips'][:1])['data']['current']
        self.assertEqual(projected['points'],match['points'][:1])
        self.assertEqual(projected['scope'],'sample')
        self.assertEqual(match['total'],3)

    def test_point_ledger_excludes_replay_and_extra_and_checks_separate_calls(self):
        for patch in (dict(deadBallType='replay'),dict(extra=True)):
            self.p['answers']['P001']=patch
            self.r['binding']=binding(self.p)
            write(self.store.path,self.p)
            save(self.store,self.r,load(self.store,self.p)['revision'])
            match=bundle(self.store)['current']
            self.assertEqual([p['pointId'] for p in match['points']],['P002'])
            self.assertEqual(len(match['rows']),3)
        for k,call in [('P001',dict(chart=dict(winner='B',evidence='replay'))),
                       ('P002',dict(chart=dict(winner='X',evidence='unknown side'))),
                       ('P002',dict(broadcast=dict(winner='B',method='reaction',evidence='celebration'))),
                       ('P002',dict(chart=dict(winner='B',evidence=' '))),
                       ('other',dict(chart=dict(winner='B',evidence='unknown point')))]:
            self.r['pointCalls']={k:call}
            with self.assertRaises(ValueError):
                validate(self.r,self.p)

    def test_independent_sources_keep_disagreement_visible_without_changing_review(self):
        self.r['pointCalls']={'P002':dict(broadcast=dict(winner='A',method='announcement',evidence='announcement'),
                                          chart=dict(winner='B',evidence='independent chart'))}
        save(self.store,self.r,0)
        match=bundle(self.store)['current']
        self.assertEqual(match['points'][-1],dict(pointId='P002',server='A',winner='B',broadcast='A',
                                                   method='announcement',chart='B',disputed=True))
        self.assertEqual(self.store.get()['answers'],self.p['answers'])

    def test_spacing_needs_observable_support_and_report_discards_private_notes(self):
        x=self.r['shots'][2]
        x.update(arrival='braking',spacing='jammed')
        with self.assertRaisesRegex(ValueError,'footwork'):
            validate(self.r,self.p)
        x['movementEvidence']='Synthetic step across followed by short swing'
        d=save(self.store,self.r,0)
        y=facts(d,self.p)[2]
        self.assertEqual(y['arrival'],'braking')
        self.assertNotIn('movementEvidence',y)

    def test_reject_invalid_fields(self):
        for patch_data in [dict(t=-1),dict(player='C'),dict(t=math.inf),dict(t=True),dict(stroke='serve'),
                           dict(contactPx=[1,W+2]),dict(opponent=[0,-1]),dict(feet=[True,32]),
                           dict(bounce=[1,2,3]),dict(timingError=0),dict(pixelError=math.nan),
                           dict(confidence='certain'),dict(status='confirmed'),dict(end='far',player='A'),
                           dict(result='forced'),dict(result='error',spin='kick'),dict(phase='serve'),
                           dict(miss='net'),dict(side='deuce'),dict(attempt=1),dict(track=[[2,2,3],[2,5,6]]),
                           dict(pressure='forced'),dict(result='ace'),dict(spinEvidence=''),
                           dict(spinBasis='guess'),dict(spinBasis='unknown'),
                           dict(gap='cut'),dict(rebound={'m':3,'t':9,'basis':'observed'}),dict(fit=1),
                           dict(fit=True,clock='proxy'),dict(replyTo='other'),dict(phase='rally'),
                           dict(serveSpeed={'kph':130}),dict(pointId='P002')]:
            with self.subTest(patch_data=patch_data),self.assertRaises(ValueError):
                rec=copy.deepcopy(self.r)
                rec['shots'][1].update(patch_data)
                validate(rec,self.p)
        for bad in [True,None,'',4,0,-1,1.0]:
            self.r['shots'][0]['attempt']=bad
            if bad is not None:
                with self.subTest(attempt=bad),self.assertRaises(ValueError):
                    validate(self.r,self.p)

    def test_unknowns_stay_unknown_and_source_speed_is_separate(self):
        s=self.r['shots'][0]
        s.pop('attempt')
        s.update(serveSpeed=dict(method='display',kph=159.4,audit='Scripted changed display',accepted=True))
        data=save(self.store,self.r,0)
        a=facts(data,self.p)[0]
        self.assertEqual((a['speedMethod'],a['speed']),('display',159.4))
        self.assertNotIn('attempt',a)
        s['serveSpeed'].update(method='joint')
        with self.assertRaises(ValueError):
            validate(self.r,self.p)
        s['serveSpeed']['range']=[152,170]
        validate(self.r,self.p)
        s['serveSpeed']['accepted']=False
        with self.assertRaises(ValueError):
            validate(self.r,self.p)

    def test_late_board_can_follow_a_return_and_stays_independent_of_the_test(self):
        s=self.r['shots'][0]
        s.update(card=dict(value=100,unit='mph',source='Scripted board',timing='launch',t=1.8),
                 serveSpeed=dict(method='display',kph=160.93,accepted=True,audit='Scripted board'),
                 launchCheck=dict(method='endpoint',kph=162,accepted=False,range=[131,192],audit='Scripted fit'))
        data=save(self.store,self.r,0)
        row=facts(data,self.p)[0]
        self.assertEqual(row['speed'],160.93)
        self.assertAlmostEqual(row['cardOffset'],1.4)
        self.assertEqual(row['trialKph'],162)
        self.assertAlmostEqual(row['paceGapKph'],1.0656)
        self.assertNotIn('Scripted board',json.dumps(row))
        s['bounce'][1]+=2
        second=save(self.store,self.r,1)
        q=second['record']['shots'][0]
        self.assertIn('launchReview',q)
        self.assertIn('serveSpeed',q)
        self.assertNotIn('paceGapKph',facts(second,self.p)[0])
        q['card']['t']+=.1
        third=save(self.store,second['record'],2)
        self.assertFalse(third['record']['shots'][0]['cardReview']['accepted'])
        self.assertIn('speedReview',third['record']['shots'][0])
        self.assertNotIn('speed',facts(third,self.p)[0])

    def test_display_requires_unit_and_timing_cannot_be_promoted_from_average(self):
        s=self.r['shots'][0]
        s['card']=dict(value=100,unit='mph',source='Scripted board',timing='flight',t=.96)
        for change in [dict(t=.3),dict(t=100),dict(unit='knots'),dict(value=True),dict(timing='other')]:
            old=s['card']
            s['card']=dict(old,**change)
            with self.assertRaises(ValueError):
                validate(self.r,self.p)
            s['card']=old
        data=save(self.store,self.r,0)
        row=facts(data,self.p)[0]
        self.assertNotIn('speed',row)
        if row.get('flightMeanKph'):
            self.assertAlmostEqual(row['paceGapKph'],row['flightMeanKph']-160.9344)
        s['serveSpeed']=dict(method='display',kph=160.93,accepted=True,audit='Scripted board')
        for mode in ('flight','unknown'):
            s['card']['timing']=mode
            with self.assertRaises(ValueError):
                validate(self.r,self.p)
        s['card']['timing']='launch'
        s['serveSpeed']['kph']=161.4
        with self.assertRaises(ValueError):
            validate(self.r,self.p)

    def test_checked_first_bounce_does_not_adopt_a_speed(self):
        from coach_launch import endpoint
        store=build(self.store.directory/'case',0,1)
        project=store.get()
        s=load(store,project)['record']
        s['shots'][0]['netTouch']='clear'
        saved=save(store,s,1)
        serve=s['shots'][0]
        sid=serve['id']
        case=dict(shotId=sid,contact='Scripted contact and release',firstBounce='First scripted bounce',
                  continuity='Scripted sequence without a cut',ballIdentityVerified=True,crossesEarlierCollision=False,
                  depth=dict(m=11.8,range=[11.2,12.4],basis='Separate generated camera'),
                  dragPerM=dict(value=.02,range=[.016,.024],basis='Scripted drag'),
                  liftPerM=dict(value=0,range=[-.005,.005],basis='Scripted lift'))
        path=self.store.directory/'case.json'
        write(path,case)
        cmd=[sys.executable,str(ROOT/'skills/tennis-point-edit-review/scripts/coach.py'),
             str(store.directory),'launch','--shot',sid,'--case',str(path)]
        value=json.loads(subprocess.check_output(cmd))
        self.assertEqual(value['state'],'candidate-only')
        self.assertFalse(value['launchCheck']['accepted'])
        self.assertEqual(value['launchCheck']['kph'],value['model']['launchSpeedKphEstimate'])
        self.assertFalse(value['accepted'])
        self.assertEqual(value['sourceSHA256'],project['assets'][0]['sourceIdentity']['sha256'])
        self.assertGreater(value['netCheck']['clearanceM'],0)
        model=value['model']
        lo,hi=model['sensitivityRangeKph']
        self.assertLess(lo,model['launchSpeedKphEstimate'])
        self.assertLess(model['launchSpeedKphEstimate'],hi)
        self.assertLess(model['horizontalMeanFlightKph'],model['launchSpeedKphEstimate'])
        self.assertGreater(model['evidence']['endpointHeightMetres']['value'],0)
        self.assertEqual(read(store.directory/'coach.json'),saved)
        cal=saved['maps']['source']
        for change,c in [({'netTouch':'unknown'},{}),({'netTouch':'possibleCord'},{}),({'result':'let'},{}),
                         ({'clock':'proxy'},{}),({'t':.003},{}),({'timingError':.28},{}),
                         ({'contactPx':None},{}),({},dict(ballIdentityVerified=False)),
                         ({},dict(shotId='different')),({},dict(crossesEarlierCollision=True)),
                         ({},dict(depth={})),({},dict(dragPerM={})),({},dict(liftPerM={}))]:
            with self.subTest(change=change,case=c),self.assertRaises(ValueError):
                endpoint(dict(serve,**change),s['views'][0],cal,dict(case,**c))
        with Path(project['assets'][0]['originalPath']).open('ab') as f:
            f.write(b'changed synthetic file')
        failure=subprocess.run(cmd,capture_output=True)
        self.assertNotEqual(failure.returncode,0)
        self.assertIn(b'identity mismatch',failure.stderr)

    def test_changed_speed_inputs_cannot_leak_into_history_or_offline_selections(self):
        s0,s1=self.r['shots'][0::3]
        s0.update(serveSpeed=dict(method='display',kph=159,audit='Target display',accepted=True))
        s1.update(serveSpeed=dict(method='endpoint',kph=153,range=[144,161],audit='Conditional replay',accepted=True))
        d=save(self.store,self.r,0)
        r=d['record']
        r['views'][0]['marks']['nearL'][0]+=.2
        with self.assertRaisesRegex(ValueError,'new audit'):
            validate(r,self.p)
        d=save(self.store,r,1)
        rows=facts(d,self.p)
        self.assertEqual(rows[0]['speed'],159)
        self.assertNotIn('speed',rows[3])
        self.assertEqual(d['record']['shots'][3]['speedReview']['kph'],153)
        exported=portable(self.p,d,self.p['clips'])
        self.assertNotIn('Conditional replay',json.dumps(exported))
        r=d['record']
        r['shots'][0]['t']+=.001
        d=save(self.store,r,2)
        self.assertNotIn('speed',facts(d,self.p)[0])
        r=d['record']
        r['shots'][3]['serveSpeed']=dict(method='endpoint',kph=152,range=[143,160],
                                         audit='Recomputed after new control',accepted=True)
        d=save(self.store,r,3)
        self.assertEqual(facts(d,self.p)[3]['speed'],152)
        self.assertNotIn('speedReview',d['record']['shots'][3])
        self.assertFalse(d['record']['shots'][0]['speedReview']['accepted'])
        self.assertEqual(load(self.store,self.p)['record'],d['record'])

    def test_camera_continuity_and_no_replay_or_skipped_link(self):
        second=copy.deepcopy(self.r['views'][0])
        second.update(id='two',start=1.25,confirmed=False,marks={})
        self.r['views'][0]['stop']=1.25
        self.r['views'].append(second)
        for s in self.r['shots'][1:]:
            s['viewId']='two'
        for q in self.r['cues']:
            if q['t']>=1.25:q['viewId']='two'
        with self.assertRaisesRegex(ValueError,'afterBounce'):
            validate(self.r,self.p)
        del self.r['shots'][0]['afterBounce']
        with self.assertRaisesRegex(ValueError,'continuous'):
            validate(self.r,self.p)
        self.r['shots'][1]['continuity']='Same camera starts to pan, no time cut.'
        validate(self.r,self.p)
        second['start']=1
        with self.assertRaisesRegex(ValueError,'Overlapping'):
            validate(self.r,self.p)
        self.p,self.r=example()
        del self.r['shots'][0]['afterBounce']
        self.r['shots'][0]['bounce'][0]=1.6
        with self.assertRaisesRegex(ValueError,'reply chain'):
            validate(self.r,self.p)
        self.p,self.r=example()
        self.r['shots'][2]['form']='volley'
        with self.assertRaisesRegex(ValueError,'volley'):
            validate(self.r,self.p)

    def test_adjudication_is_independent_and_explicit(self):
        self.r['shots'][2]['result']='winner'
        self.r['shots'][2].pop('miss')
        with self.assertRaisesRegex(ValueError,'winner'):
            validate(self.r,self.p)
        self.p['answers']['P001']['reviewConfirmed']=False
        self.r['binding']=binding(self.p)
        data=save(self.store_with(self.p),self.r,0)
        self.assertNotIn('won',facts(data,self.p)[0])
        self.p['answers']['P001'].update(deadBallType='replay',reviewConfirmed=True)
        self.r['binding']=binding(self.p)
        data=save(self.store_with(self.p),self.r,1)
        self.assertEqual({s['pointId'] for s in facts(data,self.p)},{'P002'})

    def store_with(self,project):
        write(self.store.path,project)
        return self.store

    def test_binding_revision_lock_archive_and_lesson_recheck(self):
        self.assertEqual(digest({'xy':[1.,2]}),digest({'xy':[1,2.]}))
        self.assertEqual(load(self.store,self.p)['revision'],0)
        self.r['lessons']=[lesson()]
        one=save(self.store,self.r,0)
        self.assertEqual(one['outdated'],[])
        with self.assertRaises(Conflict):
            save(self.store,self.r,0)
        with self.store.locked(), self.assertRaises(Conflict):
            save(self.store,self.r,1)
        changed=copy.deepcopy(one['record'])
        changed['shots'][0]['evidence']='New observation'
        two=save(self.store,changed,1)
        self.assertEqual(read(self.store.directory/'coach-history'/'000001.json'),one)
        self.assertEqual(two['outdated'],['plan'])
        changed['lessons'][0].pop('basis')
        self.assertEqual(save(self.store,changed,2)['outdated'],[])
        self.assertEqual(read(self.store.path),self.p)
        self.p['clips'][0]['outFrame']-=1
        self.store_with(self.p)
        data=bundle(self.store)
        self.assertTrue(data['stale'])
        self.assertIsNone(data['current'])
        with self.assertRaises(Conflict):
            facts(data,self.p)
        with self.assertRaises(Conflict):
            bundle(self.store,self.library,dict(action='publish',revision=3))
        with self.assertRaises(Conflict):
            save(self.store,self.r,3)
        self.assertFalse(self.library.exists())

    def test_browser_refresh_checks_edit_revision_and_preserves_evidence(self):
        self.r['lessons']=[lesson()]
        saved=save(self.store,self.r,0)
        p=self.store.apply(0,dict(type='review',pointId='P001',
            answer=dict(self.p['answers']['P001'],note='Look again')))
        state=bundle(self.store)
        changes=state['changes']
        self.assertTrue(state['stale'])
        self.assertEqual(changes['differences'][0]['fields'],['note'])
        self.assertNotIn('Look again',json.dumps(changes))
        request=dict(action='reconcile',revision=1,checked=True,projectRevision=1,binding=changes['binding'])
        for bad in [dict(checked=False),dict(revision=0),dict(projectRevision=0),dict(binding='another')]:
            with self.assertRaises(Conflict):
                bundle(self.store,request=dict(request,**bad))
        self.assertEqual(read(self.store.directory/'coach.json'),saved)
        result=bundle(self.store,request=request)
        self.assertFalse(result['stale'])
        self.assertEqual(result['record']['shots'],saved['record']['shots'])
        self.assertEqual(result['outdated'],['plan'])
        self.assertEqual(result['revision'],2)
        self.assertEqual(self.store.get(),p)
        with self.assertRaises(Conflict):
            bundle(self.store,request=request)
        self.store.apply(1,dict(type='trim',id='c0',inFrame=1,outFrame=141))
        state=bundle(self.store)
        self.assertEqual(state['changes']['differences'][0]['kind'],'clip')
        self.assertIn('binding',state['changes'])

    def test_browser_refresh_blocks_source_answer_roles_and_missing_turns(self):
        save(self.store,self.r,0)
        for op,why in [
            (dict(type='review',pointId='P001',answer=dict(self.p['answers']['P001'],scoringPlayerId='A')),'winner'),
            (dict(type='trim',id='c0',inFrame=60,outFrame=144),'outside')
        ]:
            write(self.store.path,self.p)
            p=self.store.apply(0,op)
            changes=bundle(self.store)['changes']
            self.assertEqual(changes['blocked'],'conflict')
            self.assertIn(why,changes['detail'])
            with self.assertRaises(Conflict):
                bundle(self.store,request=dict(action='reconcile',revision=1,checked=True,
                                               projectRevision=1,binding=binding(p)))
        self.p['assets'][0]['path']='different.mp4'
        write(self.store.path,self.p)
        self.assertEqual(bundle(self.store)['changes']['blocked'],'identity')
        self.assertFalse(self.library.exists())

    def test_advice_tracks_players_and_point_context_separately_from_goals(self):
        self.r['lessons']=[lesson()]
        r=save(self.store,self.r,0)['record']
        r['profiles']['A']['test']='Check 10 returns'
        self.assertEqual(save(self.store,r,1)['outdated'],[])
        r['profiles']['A']['hand']='right' if r['profiles']['A'].get('hand')!='right' else 'left'
        self.assertEqual(save(self.store,r,2)['outdated'],['plan'])
        del r['lessons'][0]['basis']
        r=save(self.store,r,3)['record']
        r['pointNotes']={'P001':'A different sequence'}
        self.assertEqual(save(self.store,r,4)['outdated'],['plan'])

    def test_roster_and_longitudinal_retest(self):
        import sqlite3

        self.library = Path(self.tmp.name) / 'family #2 ? 私.db'
        if sys.platform == 'win32':
            self.library = Path(self.tmp.name) / 'family #2 私.db'
        one = bundle(self.store, self.library, dict(action='save', revision=0, record=self.r))
        m = one['current']
        pin = dict(
            player='player-river',
            baseline=m['id'],
            key=m['baselineKey'],
            question=dict(phase='plusOne', outcome='miss', field='incomingLane', value='left', against=None),
        )
        for invalid in [
            dict(pin, player='player-sky'),
            dict(pin, key='oops'),
            dict(pin, extra='private'),
            dict(pin, question=dict(pin['question'], against='left')),
            dict(pin, question=dict(pin['question'], body='private')),
        ]:
            self.r['profiles']['A']['followUp'] = invalid
            with self.assertRaisesRegex(ValueError, 'retest'):
                validate(self.r, self.p)
        self.r['profiles']['A'].update(followUp=pin, focus='Recovery')
        saved = save(self.store, self.r, 1)
        marked = bundle(self.store, self.library, dict(action='publish', revision=saved['revision']))
        self.assertEqual(marked['current']['baselineKey'], m['baselineKey'])
        self.assertEqual(marked['roster'], [])
        p, r = example(1)
        store = Store(self.store.directory / 'new-player')
        write(store.path, p)
        first = bundle(store, self.library)
        self.assertEqual(first['history'], [])
        self.assertEqual({p['id'] for p in first['roster']}, {'player-river', 'player-sky'})
        self.assertNotIn('rows', json.dumps(first['roster']))
        self.assertEqual(next(p for p in first['roster'] if p['id'] == 'player-river')['followUp'], pin)
        save(store, r, 0)
        self.assertEqual(len(bundle(store, self.library)['history']), 1)
        # Emulate an unindexed earlier database. Reading must not migrate it.
        with sqlite3.connect(self.library) as db:
            db.execute('DROP TABLE participants')
        self.assertEqual(len(bundle(store, self.library)['history']), 1)
        with sqlite3.connect(self.library) as db:
            self.assertIsNone(db.execute("SELECT 1 FROM sqlite_master WHERE name='participants'").fetchone())
        bundle(store, self.library, dict(action='publish', revision=1))
        with sqlite3.connect(self.library) as db:
            self.assertEqual(db.execute('SELECT count(*) FROM participants').fetchone()[0], 4)
        r['profiles']['B']['id'] = 'player-different'
        save(store, r, 1)
        changed = bundle(store, self.library, dict(action='publish', revision=2))
        self.assertFalse(changed['history'])
        self.assertFalse(bundle(self.store, self.library)['history'])
        self.r['shots'][0]['spin'] = 'unknown'
        save(self.store, self.r, 2)
        self.assertNotEqual(bundle(self.store)['current']['baselineKey'],m['baselineKey'])

    def test_info_does_not_enter_new_match_without_opt_in(self):
        self.assertEqual(blank(self.p)['profiles'],{})
        with self.assertRaisesRegex(ValueError,'library'):
            bundle(self.store,None,dict(action='publish',revision=0))
        self.assertEqual(bundle(self.store,self.library)['history'],[])
        self.assertFalse(self.library.exists())
        self.r['profiles']['A'].update(focus='First forehand',test='Count 10',extra='private note')
        first=bundle(self.store,None,dict(action='save',revision=0,record=self.r))
        self.assertIsNone(first['history'])
        self.assertFalse(self.library.exists())
        one=bundle(self.store,self.library,dict(action='publish',revision=1))
        self.assertEqual(len(one['history']),0)
        # Idempotent re-save. This match appears just once, with its current revision.
        bundle(self.store,self.library,dict(action='publish',revision=1))
        p,r=example(1)
        store=Store(self.store.directory/'other')
        write(store.path,p)
        save(store,r,0)
        two=bundle(store,self.library,dict(action='publish',revision=1))
        self.assertEqual(len(two['history']),1)
        prior=two['history'][0]
        self.assertEqual(prior['profiles']['A']['test'],'Count 10')
        self.assertNotIn('private note',json.dumps(prior))
        self.assertNotIn('path',json.dumps(prior))
        self.assertNotIn('evidence',json.dumps(prior))
        self.assertEqual(prior['rows'][0]['profile'],two['current']['rows'][0]['profile'])
        r['matchId']=one['current']['id']
        save(store,r,1)
        with self.assertRaises(Conflict):
            bundle(store,self.library,dict(action='publish',revision=2))
        with self.assertRaises(Conflict):
            bundle(self.store,self.library,dict(action='publish',revision=0))
        self.r['profiles']['B']['id']=self.r['profiles']['A']['id']
        with self.assertRaisesRegex(ValueError,'distinct'):
            save(self.store,self.r,1)

    def test_player_end_normalization_and_review_filter(self):
        p,r=example(0,4)
        r['shots'][3]['status']='candidate'
        r['shots'][11]['status']='excluded'
        d=save(self.store_with(p),r,0)
        rows=facts(d,p)
        self.assertEqual(len(rows),10)
        for s in rows:
            self.assertLess(s['feet'][1],0)
            self.assertGreater(s['receiver'][1],0)
            self.assertGreater(s['bounce'][1],0)
        self.assertEqual(len({s['pointId'] for s in rows}),4)

    def test_lessons_require_replayable_citations(self):
        self.r['lessons']=[lesson()]
        self.r['shots'][1]['status']='candidate'
        with self.assertRaisesRegex(ValueError,'reviewed'):
            validate(self.r,self.p)
        self.r['shots'][1]['status']='reviewed'
        self.r['lessons'][0]['shots'].append('P001-3')
        with self.assertRaisesRegex(ValueError,'distinct'):
            validate(self.r,self.p)

    def test_lesson_contrast_requires_cited_anchors_and_survives_a_complete_edit(self):
        pair = dict(a='P001-3', b='P002-3', watch='Check the first step before the strike.')
        self.r['lessons'] = [dict(lesson(),pair=pair)]
        validate(self.r,self.p)
        for change in (dict(a='P001-2'), dict(a='P002-3'), dict(watch=''), dict(b='P002-1'),
                       dict(b='missing'), dict(extra=True)):
            self.r['lessons'][0]['pair']=dict(pair,**change)
            with self.subTest(change=change),self.assertRaisesRegex(ValueError,'[Pp]air'):
                validate(self.r,self.p)
        self.r['lessons'][0]['pair']=pair
        save(self.store,self.r,0)
        p,d,clips=selection(self.store,['P001','P002'],True)
        self.assertEqual(portable(p,d,clips)['data']['record']['lessons'][0]['pair'],pair)
        p,d,clips=selection(self.store,['P001'],True)
        self.assertFalse(portable(p,d,clips)['data']['record']['lessons'])

    def test_private_subset_rebases_clock_without_names_or_local_paths(self):
        next(s for s in self.r['shots'] if s['id']=='P002-1')['fit']=True
        next(s for s in self.r['shots'] if s['id']=='P002-1')['spinBasis']='tentative'
        next(s for s in self.r['shots'] if s['id']=='P002-2')['netTouch']='possibleCord'
        self.r['profiles']['A']['name']='Secret profile only'
        self.r['views'][0]['referenceStart']=8
        self.r['lessons']=[lesson()]
        self.r['pointNotes']={'P001':'Private remainder','P002':'</script><script>unsafe()</script>'}
        save(self.store,self.r,0)
        with self.assertRaisesRegex(ValueError,'deferred'):
            selection(self.store,['P002'],False)
        with self.assertRaisesRegex(ValueError,'Choose'):
            selection(self.store,['P005'],True)
        project,data,clips=selection(self.store,['P002'],True)
        result=portable(project,data,clips)
        written=safe_json(result)
        for term in ['Secret profile only','Private remainder','<script>','synthetic.mp4','player-river','P001']:
            self.assertNotIn(term,written)
        public=json.loads(written)
        self.assertEqual(public['data']['record']['shots'][0]['spinBasis'],'tentative')
        self.assertEqual(public['data']['current']['rows'][0]['spin'],'unknown')
        self.assertIn('shape',public['data']['derived']['P002-1']['flight'])
        self.assertEqual(public['data']['record']['shots'][1]['netTouch'],'possibleCord')
        self.assertEqual(public['data']['derived']['P002-2']['flight']['reason'],'interrupted')
        self.assertEqual(public['data']['record']['lessons'],[])
        self.assertEqual(public['project']['assets'][0]['frames'],144)
        self.assertAlmostEqual(public['data']['record']['shots'][0]['t'],.4)
        self.assertAlmostEqual(public['data']['record']['shots'][0]['afterBounce'][0][0],.96667)
        post=public['data']['derived']['P002-1']['rise']
        self.assertEqual(post['stage'],'apex')
        self.assertAlmostEqual(post['path'][0][0],.93)
        self.assertAlmostEqual(post['path'][-1][0],1.47)
        self.assertTrue(1.1<post['timeRange'][0]<=post['t']<=post['timeRange'][1]<1.47)
        self.assertAlmostEqual(public['data']['record']['views'][0]['referenceStart'],12.8)
        self.assertAlmostEqual(public['data']['record']['cues'][1]['t'],.93)
        self.assertEqual(public['data']['current']['scope'],'sample')
        imports=json.loads(modules())['imports']
        source=base64.b64decode(imports['courtside/coach.js'].split(',',1)[1]).decode()
        self.assertIn("from 'courtside/coach-panel.js'",source)

    def test_collection_requires_explicit_exact_profile_links(self):
        parts,records=[],[]
        for i in range(2):
            p,r=example(i,1)
            r['profiles']['A']['focus']='Personal note'
            data=dict(record=r,derived=derive(r,validate(r,p)),stale=False,revision=1)
            parts.append(portable(p,data,p['clips']))
            records.append(r)
        default=safe_json(parts)
        self.assertNotIn('linked',default)
        self.assertNotIn('2026-01',default)
        unlinked=copy.deepcopy(records)
        unlinked[1]['profiles']['B']['id']='other-id-with-same-name'
        with self.assertRaisesRegex(ValueError,'No shared player'):
            link_players(copy.deepcopy(parts),unlinked)
        with self.assertRaisesRegex(ValueError,'distinct match'):
            link_players(copy.deepcopy(parts),[records[0]]*2)
        with self.assertRaisesRegex(ValueError,'date'):
            link_players(copy.deepcopy(parts),[records[0],dict(records[1],date=None)])
        link_players(parts,records)
        a,b=[part['data']['current'] for part in parts]
        self.assertEqual(a['profiles']['A']['id'],b['profiles']['B']['id'])
        self.assertNotEqual(a['profiles']['B']['id'],b['profiles']['A']['id'])
        self.assertEqual(a['rows'][0]['id'],b['rows'][0]['id'])
        self.assertNotEqual(a['rows'][0]['match'],b['rows'][0]['match'])
        self.assertEqual(a['rows'][0]['profile'],b['rows'][0]['profile'])
        self.assertNotEqual(a['rows'][0]['opponent'],b['rows'][0]['opponent'])
        text=safe_json(parts)
        self.assertIn('2026-01',text)
        for private in ('player-river','player-vale','Personal note','practice-0','practice-1','synthetic.mp4'):
            self.assertNotIn(private,text)

    def test_authenticated_api_concurrent_edit_fences(self):
        server=make_server(self.tmp.name,library=self.library)
        thread=threading.Thread(target=server.serve_forever,daemon=True)
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        token=server.launch_url.split('#token=')[1]
        def request(path,body=None,auth=True,origin=None):
            conn=http.client.HTTPConnection('127.0.0.1',server.server_port,timeout=8)
            headers={'X-Session-Token':token} if auth else {}
            if origin:headers['Origin']=origin
            try:
                conn.request('GET' if body is None else 'POST',path,
                             json.dumps(body).encode() if body is not None else None,headers)
                response=conn.getresponse()
                return response.status,json.loads(response.read())
            finally:
                conn.close()
        self.assertEqual(request('/api/coach',auth=False)[0],403)
        self.assertEqual(request('/api/coach',origin='https://invalid.example')[0],403)
        code,data=request('/api/coach')
        self.assertEqual((code,data['revision'],data['current']['rows']),(200,0,[]))
        code,data=request('/api/coach/map',self.r['views'][0])
        self.assertEqual((code,data['reason']),(200,'review'))
        self.assertIsNone(data['H'])
        self.assertEqual(request('/api/coach',{})[0],400)
        self.assertEqual(request('/api/coach',dict(action='save',record=None,revision=0))[0],400)
        req=dict(action='save',record=self.r,revision=0)
        self.assertEqual(request('/api/coach',req)[0],200)
        self.assertEqual(request('/api/coach',req)[0],409)
        self.assertFalse(self.library.exists())
        self.assertEqual(request('/api/coach',dict(action='publish',revision=True))[0],400)
        self.assertEqual(request('/api/coach',dict(action='publish',revision=1))[0],200)
        self.assertTrue(self.library.is_file())

    @unittest.skipUnless(shutil.which('node'),'Node required')
    def test_cli_uses_browser_denominators(self):
        p,r=example(0,8)
        self.store_with(p)
        r['lessons']=[lesson()]
        save(self.store,r,0)
        cmd=[sys.executable,str(ROOT/'skills/tennis-point-edit-review/scripts/coach.py'),
             str(self.store.directory),'report','--player','A','--group-by','incomingDepth']
        report=json.loads(subprocess.check_output(cmd))
        self.assertEqual(report['summary']['shots'],16)
        self.assertEqual(report['summary']['points'],8)
        self.assertEqual(report['summary']['serveIn']['d'],8)
        self.assertEqual(report['summary']['plusOneMiss']['n'],4)
        self.assertEqual(report['summary']['placements']['wide']['d'],8)
        self.assertEqual(report['patterns'][0]['misses']['n'],3)
        self.assertEqual(len(report['feedback']),1)
        filtered=json.loads(subprocess.check_output(cmd+['--filter','{"incomingDepth":"deep"}']))
        self.assertEqual(filtered['summary']['shots'],4)
        self.assertEqual(filtered['summary']['miss']['n'],3)
        self.assertEqual(filtered['patterns'],[])
        page=subprocess.check_output(cmd+['--format','html','--language','en']).decode()
        self.assertIn('One pattern to check',page)
        self.assertNotIn('Read the return',page)
        lesson_page=subprocess.check_output(cmd+['--format','html','--include-notes','--language','zh-CN']).decode()
        self.assertIn('教练复盘',lesson_page)
        self.assertIn('Read the return',lesson_page)
        path=self.store.directory/'new.csv'
        shotcmd=cmd+['--filter','{"incomingDepth":"deep"}','--format','csv','--output',str(path)]
        subprocess.check_call(shotcmd)
        with path.open(encoding='utf-8-sig',newline='') as f:
            rows=list(csv.DictReader(f))
        self.assertEqual(len(rows),4)
        self.assertEqual({s['phase'] for s in rows},{'plusOne'})
        before=path.read_bytes()
        self.assertNotEqual(subprocess.run(shotcmd,capture_output=True).returncode,0)
        self.assertEqual(path.read_bytes(),before)


if __name__=='__main__':
    unittest.main()
