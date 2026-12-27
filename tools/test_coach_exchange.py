"""Export reviewed synthetic evidence through the editor's actual project model."""

import copy
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from fractions import Fraction
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / 'skills/tennis-point-edit-review/scripts')]
import coach_exchange_series as series
from coach import start
from coach_exchange import compile_match, encode, flight_samples, source_selection
from coach_exchange_clock import Clock, original_clock
from coach_exchange_series import Identities, draft, export, parse, sha
from coach_record import binding, load, save
from coach_transfer import archive
from local_media import prepare_media
from local_model import Store, read

from demo.coach_demo import FPS, synthetic
from demo.match_exchange import EXAMPLE_SHA256, example


def simple(point, s, when, who='A', result='in', attempt=1, **more):
    return dict(
        id=s,
        pointId=point,
        viewId='source',
        player=who,
        t=when,
        end='near' if who == 'A' else 'far',
        phase='serve',
        stroke='serve',
        spin='unknown',
        status='reviewed',
        evidence='Synthetic impact',
        confidence='high',
        result=result,
        attempt=attempt,
        **more,
    )


class ReviewEvidence(unittest.TestCase):
    def setUp(self):
        self.project, self.record = synthetic(count=4)
        for shot in self.record['shots']:
            shot['fit'] = False
        n = self.project['assets'][0]['frames']
        self.clock = Clock(
            dict(sha256='a' * 64, size=1), FPS, 0, Fraction(1, FPS), 0, range(n), Fraction(n, FPS)
        )

    def prepare(self):
        self.record['binding'] = binding(self.project)
        return source_selection(self.project, self.record)

    def compile(self, plan=None, previous=None):
        if plan is None:
            plan = self.prepare()
        ids = Identities(self.project, self.record, 'test', previous)
        data, report = compile_match(self.project, self.record, plan, self.clock, ids, None)
        self.ids = ids.state()
        self.report = report
        return data

    def test_pinned_bytes_and_reconstructed_flights(self):
        body = example()
        self.assertEqual(sha(body), EXAMPLE_SHA256)
        self.assertEqual(len(body), 5941)
        p, gap, changed, last = parse(body)['points']
        self.assertEqual((p['nearId'], changed['nearId']), ('A', 'B'))
        self.assertEqual([s['track']['basis'] for s in p['shots'] + changed['shots']], ['estimated'] * 6)
        self.assertEqual([gap[k] for k in ['coverage', 'startMs', 'endMs', 'shots']], ['gap', None, None, []])
        self.assertEqual((last['coverage'], last['winnerId']), ('partial', None))
        self.assertEqual(last['shots'][0]['tMs'], 14800)
        for k in ('feetM', 'opponentM', 'bounce', 'track'):
            self.assertIsNone(last['shots'][0][k])

    def test_renderer_cues_keep_supported_rebound_separate_from_the_following_hit(self):
        from replay_cues import encode as encode_cues
        p,r = synthetic(count=4)
        player = r['profiles']['B']
        player['name'] = 'Private display name'
        first = r['shots'][0]
        first.update(footwork=[dict(kind='split', player='B', t=.55, xy=first['opponent'],
                                   pixelError=1, timingError=.02)], movementEvidence='Private support note',
                     responseMove=dict(player='B', state='waiting', action='starts', toward='left',
                                       t=.62, timingError=.016, evidence='Private movement note'))
        cues = {}
        ids = Identities(p,r,'test')
        data, report = compile_match(p,r,source_selection(p,r),self.clock,ids,None,cues=cues)
        points = data['points']
        a,b = points[0]['shots'][:2]
        samples = a['track']['samples']
        self.assertGreater(len(samples), 10)
        self.assertLess(samples[-1][0], b['tMs'])
        self.assertGreater(samples[-1][0], a['bounce']['tMs'])
        self.assertEqual(sum(k[0] == a['bounce']['tMs'] for k in samples),1)
        self.assertGreater(report['fittedRebounds'],0)
        self.assertEqual(cues['hands'],dict(A='right', B='left'))
        first, second = cues['points'][0]['shots'][:2]
        self.assertEqual(first['response']['tMs'],620)
        self.assertEqual(first['support'][0]['kind'],'split')
        self.assertTrue(second['linked'])
        packed = encode_cues(cues,data,sha(encode(data)))
        self.assertNotIn(b'Private',packed)
        self.assertNotIn(b'player-river',packed)
        self.assertNotIn('hands',data)
        self.assertEqual(parse(packed)['sha256'],sha(encode(data)))

    def test_match_preserves_movement_bounds_without_giving_unmapped_steps_a_position(self):
        from match_file import encode as pack, open_match
        from replay_cues import encode as encode_cues
        p, r = synthetic(count=4)
        first = r['shots'][0]
        first.update(movementEvidence='No private notes', footwork=[
            dict(kind='split', player='B', t=.55, xy=first['opponent'], pixelError=1, timingError=.02),
            dict(kind='push', player='B', t=.71, xy=first['opponent'], timingError=.01)],
            responseMove=dict(player='B', state='waiting', action='starts', toward='left',
                              t=.62, timingError=.016, evidence='No private notes'))
        r['shots'][1]['responseMove'] = dict(player='A', state='travelling', direction='left',
                                             evidence='No private notes')
        cues, chart = {}, dict(revision=2)
        data, _ = compile_match(p, r, source_selection(p,r), self.clock, Identities(p,r,'test'),
                                None, cues=cues, chart=chart)
        body = encode(data)
        local = encode_cues(cues, data, sha(body))
        packet = pack(body, local, chart)
        self.assertNotIn(b'No private notes', packet)
        with tempfile.TemporaryDirectory() as folder, patch.object(series, 'conformance'):
            path = Path(folder)/'match.json'
            path.write_bytes(packet)
            snap, stamp = open_match(path, None)
        self.assertEqual(stamp, sha(packet))
        a, b = snap['rows'][:2]
        self.assertAlmostEqual(a['responseMove']['elapsed'], .22)
        self.assertGreater(a['responseMove']['bound'], .016)
        self.assertEqual(b['responseMove'], dict(player='A', state='travelling', direction='left'))
        split, push = a['footwork']
        self.assertAlmostEqual(split['elapsed'], .15)
        self.assertGreater(split['bound'], .02)
        self.assertIn('shift', split)
        self.assertAlmostEqual(push['elapsed'], .31)
        self.assertEqual(push['status'], 'noError')
        self.assertNotIn('xy', push)
        self.assertEqual(len(cues['points'][0]['shots'][0]['support']), 1)
        chart['points'][0]['shots'][0]['steps'][0]['timing'][0] = .45
        with self.assertRaisesRegex(ValueError, 'Invalid step'):
            pack(body, local, chart)

    def test_unknown_attempt_only_in_local_file_before_a_reviewed_return(self):
        p, r = synthetic(count=4)
        serve, reply = r['shots'][:2]
        serve['attempt'] = None

        def build():
            cues = {}
            ids = Identities(p, r, 'test')
            data, report = compile_match(p, r, source_selection(p, r), self.clock, ids, None, cues=cues)
            return data, report, ids.state(), cues['points'][0]

        data, report, issued, row = build()
        self.assertEqual(data['points'][0]['coverage'], 'partial')
        self.assertEqual(data['points'][0]['shots'][0]['stroke'], reply['stroke'])
        self.assertEqual(report['localServeAttemptsUnknown'], 1)
        self.assertEqual(report['tracks'], 11)
        opening = row['opening']
        self.assertIsNone(opening['shot']['attempt'])
        self.assertEqual(opening['shot']['shotId'], data['points'][0]['pointId'] + '-serve')
        self.assertLess(opening['shot']['track']['samples'][-1][0], round(reply['t'] * 1000))
        self.assertFalse(row['shots'][0]['linked'])
        serve['confidence'] = 'low'
        other, _, again, withheld = build()
        self.assertNotIn('opening', withheld)
        self.assertEqual(encode(data), encode(other))
        self.assertEqual(issued, again)
        serve['confidence'] = 'high'
        reply.pop('replyTo')
        self.assertNotIn('opening', build()[-1])

    def test_unknown_attempt_with_mapped_bounce_can_survive_as_timing_only(self):
        from replay_cues import encode as encode_cues

        p, r = synthetic(count=4)
        serve, reply = r['shots'][:2]
        serve.update(attempt=None, fit=False)

        def build():
            cues = {}
            ids = Identities(p, r, 'test')
            data, report = compile_match(p, r, source_selection(p, r), self.clock, ids, None, cues=cues)
            return data, report, ids.state(), cues

        data, report, issued, cues = build()
        self.assertEqual(report['contacts'], 11)
        self.assertEqual(report['localServeAttemptsUnknown'], 1)
        self.assertEqual(report['timingOnlyOpenings'], 1)
        self.assertEqual(report['timingOnly'], 1)
        opening = cues['points'][0]['opening']
        self.assertTrue(opening['timingOnly'])
        self.assertIsNone(opening['shot']['attempt'])
        self.assertIsNone(opening['shot']['track'])
        self.assertNotIn('projection', opening['cue'])
        self.assertLess(opening['shot']['bounce']['tMs'], data['points'][0]['shots'][0]['tMs'])
        self.assertLess(opening['cue']['imageMarks']['marks'][-1][0], opening['shot']['bounce']['tMs'])
        full = encode_cues(cues, data, sha(encode(data)))
        expected = 1 + sum('imageMarks' in s for p in cues['points'] for s in p['shots'])
        self.assertGreater(expected, 1)
        self.assertEqual(report['imageMarkShots'], expected)
        with patch('replay_cues.LIMIT', len(full) - 1):
            small = encode_cues(cues, data, sha(encode(data)), report)
        self.assertNotIn(b'imageMarks', small)
        self.assertTrue(parse(small)['points'][0]['opening']['timingOnly'])
        self.assertEqual(report['omittedImageMarkShots'], expected)
        self.assertEqual(report['imageMarkShots'], 0)
        self.assertIn('imageMarks', opening['cue'])
        serve['confidence'] = 'low'
        other, _, again, withheld = build()
        self.assertNotIn('opening', withheld['points'][0])
        self.assertEqual(issued, again)
        self.assertEqual(encode(data), encode(other))
        serve['confidence'] = 'high'
        reply['confidence'] = 'low'
        self.assertNotIn('opening', build()[-1]['points'][0])

    def test_image_marks_do_not_displace_the_matched_cues_at_the_size_limit(self):
        from unittest.mock import patch
        from replay_cues import encode as encode_cues
        data = dict(analysisId='example', revision=1)
        dots = dict(width=320, height=180, marks=[[100, 10, 10], [200, 35, 25]])
        cues = dict(points=[dict(shots=[dict(shotId='P1-1', imageMarks=dots)])])
        receipt = dict(imageMarkShots=1, omittedImageMarkShots=2)
        full = encode_cues(cues, data, 'a'*64)
        with patch('replay_cues.LIMIT', len(full)-1):
            smaller = encode_cues(cues, data, 'a'*64, receipt)
        self.assertNotIn(b'imageMarks', smaller)
        self.assertEqual(parse(smaller)['points'][0]['shots'][0], dict(shotId='P1-1'))
        self.assertEqual(receipt, dict(imageMarkShots=0, omittedImageMarkShots=3))
        self.assertEqual(full, encode_cues(cues, data, 'a'*64))
        with patch('replay_cues.LIMIT', len(smaller)-1), self.assertRaisesRegex(ValueError, '8 MiB'):
            encode_cues(cues, data, 'a'*64)

    def test_height_bounds_follow_local_timing_and_survive_without_a_flight(self):
        from replay_cues import encode as encode_cues, height_bands
        from coach_record import validate, derive
        p, r = synthetic(count=4)
        s = r['shots'][1]
        s['track'] = s['track'][6:]
        cues = {}
        data, report = compile_match(p, r, source_selection(p, r), self.clock, Identities(p, r, 'test'), None, cues=cues)
        hit = data['points'][0]['shots'][1]
        item = cues['points'][0]['shots'][1]
        self.assertNotIn('heightBands', hit)
        self.assertEqual(report['heightBandShots'], 1)
        self.assertIsNone(hit['track'])
        row = derive(r, validate(r, p))[s['id']]
        bounds = item['heightBands']
        self.assertEqual(bounds['contactCm'], [76, 131])
        self.assertEqual(bounds['clearanceCm'], [43, 99])
        t = s['t'] + row['netInterval']['window'][1]
        support = [v[0] for v in s['track'] if v[0] >= t][:2]
        self.assertGreater(bounds['visibleFromMs'], self.clock.event(support[-1], True))
        self.assertLess(bounds['visibleFromMs'], hit['bounce']['tMs'])
        def get(d, shot=s, end=2910):
            return height_bands(shot, hit, d, self.clock, end)
        contact = dict(contactCm=[76,131], clearanceCm=None, visibleFromMs=None)
        self.assertEqual(get(row, end=2010), contact)
        self.assertEqual(get(row, dict(s, track=s['track'][:3])), contact)
        self.assertEqual(get({k:v for k,v in row.items() if k != 'netInterval'}), contact)
        self.assertIsNone(get({k:v for k,v in row.items() if k != 'impactInterval'})['contactCm'])
        for delta in (dict(clock='edit'), dict(clockEvidence=''), dict(netTouch='possibleCord'),
                      dict(fit=False), dict(gap=True), dict(status='draft'), dict(confidence='low')):
            self.assertIsNone(get(row, dict(s, **delta)))
        for reason in ('contact', 'conflict', 'residual', 'interrupted'):
            self.assertIsNone(get(dict(row, flight=dict(reason=reason))))
        small = dict(points=[dict(shots=[dict(shotId='s')])])
        room = len(encode_cues(small, data, 'b'*64))
        small['points'][0]['shots'][0].update(heightBands=bounds, imageMarks=item['imageMarks'])
        with patch('replay_cues.LIMIT', room):
            retry = encode_cues(small, data, 'b'*64, report)
        self.assertNotIn(b'heightBands', retry)
        self.assertNotIn(b'imageMarks', retry)
        self.assertEqual(report['heightBandShots'], 0)
        self.assertEqual(report['omittedHeightBandShots'], 1)
        self.assertIn('heightBands', small['points'][0]['shots'][0])

    def test_contact_anchored_projection_checks_independent_net_and_height_evidence(self):
        from coach_record import validate, derive
        from replay_projection import local_projection
        p,r = synthetic(count=4)
        shot = r['shots'][1]
        shot['track'] = shot['track'][6:]
        maps = validate(r,p)
        d = derive(r,maps)[shot['id']]
        hit = dict(track=None, feetM=[0,11], opponentM=[0,-11])
        def preview(row, s=shot):
            return local_projection(s, row, hit, r['views'][0], maps['source'], self.clock)
        arc = preview(d)['arc']
        self.assertEqual(arc['observations'], len(shot['track']))
        self.assertEqual(arc['samples'][0][0], 1470)
        self.assertEqual(arc['samples'][-1][0], 2440)
        self.assertLess(arc['heldPx'], 1)
        self.assertIsNone(preview(dict(d, impactInterval=[2, 2.5])))
        self.assertIsNone(preview(dict(d, netInterval=dict(d['netInterval'], margin=[2,3]))))
        self.assertIsNone(preview(dict(d, netInterval=dict(d['netInterval'], window=[.2,.25]))))
        noisy = copy.deepcopy(shot)
        noisy['track'][1][2] += 80
        self.assertIsNone(preview(d, noisy))
        self.assertEqual(d['flight']['reason'], 'span')

    def test_conditional_drawing_never_becomes_a_measured_track(self):
        p, r = synthetic(count=4)
        shot = r['shots'][1]
        shot['track'] = shot['track'][6:]
        cues = {}
        data, report = compile_match(p, r, source_selection(p, r), self.clock, Identities(p, r, 'test'), None, cues=cues)
        hit = data['points'][0]['shots'][1]
        self.assertIsNone(hit['track'])
        self.assertNotIn('projection', hit)
        self.assertNotIn('imageMarks', hit)
        dots = cues['points'][0]['shots'][1]['imageMarks']
        self.assertEqual(dots['marks'][0], [hit['tMs'], *(round(x, 2) for x in shot['contactPx'])])
        self.assertLess(dots['marks'][-1][0], hit['bounce']['tMs'])
        self.assertEqual(dots['width'], p['assets'][0]['width'])
        first = data['points'][0]['shots'][0]
        self.assertIsNotNone(first['track'])
        marks = cues['points'][0]['shots'][0]['imageMarks']['marks']
        self.assertEqual(marks[0][0], first['tMs'])
        self.assertLess(marks[-1][0], first['bounce']['tMs'])
        self.assertNotIn('imageMarks', first)
        self.assertGreater(report['imageMarkShots'], 0)
        self.assertGreater(report['previewArcs'], 0)
        self.assertGreater(report['withheld.span'], 0)
        arc = cues['points'][0]['shots'][1]['projection']['arc']
        self.assertLess(arc['heldPx'], 1)
        self.assertEqual(arc['observations'], len(shot['track']))
        self.assertEqual(arc['samples'][0][0], hit['tMs'])
        self.assertEqual(arc['samples'][-1][0], hit['bounce']['tMs'])
        self.assertLess(arc['samples'][-1][3], .04)
        self.assertNotIn('projection', cues['points'][0]['shots'][0])
        # Never redraw a net interruption, failed camera, missing depth,
        # stale clock or a strike with contradictory held-out evidence.
        from coach_record import validate, derive
        from replay_projection import local_projection
        from replay_cues import image_marks
        size = dots['width'], dots['height']
        many = dict(shot, track=[[shot['t'] + i / 1000, 20, 40] for i in range(240)])
        marks = image_marks(many, hit, size, self.clock, hit['tMs'] + 128)['marks']
        self.assertEqual(len(marks), 64)
        self.assertEqual(marks[-1][0], hit['tMs'] + 127)
        self.assertEqual([x[0] for x in marks], sorted(set(x[0] for x in marks)))
        for bad in (dict(confidence='low'), dict(clock='edit'), dict(gap=True),
                    dict(track=[]), dict(clockEvidence=''), dict(status='draft')):
            self.assertIsNone(image_marks(dict(shot, **bad), hit, size, self.clock, hit['tMs'] + 128))
        maps = validate(r, p)
        derived = derive(r, maps)[shot['id']]
        cal, view = maps['source'], r['views'][0]
        for changes in (dict(contactPx=[0, 0]), dict(track=shot['track'][:9]), dict(feet=None), dict(gap='cut'),
                        dict(fit=False), dict(netTouch='cord'), dict(clock='edit'), dict(confidence='low')):
            self.assertIsNone(local_projection(dict(shot, **changes), derived, hit, view, cal, self.clock))
        self.assertIsNone(local_projection(shot, derived, hit, view, dict(cal, status='floor'), self.clock))
        for reason in ('residual', 'conflict', 'interrupted', 'off', 'contact'):
            self.assertIsNone(local_projection(shot, dict(derived, flight=dict(reason=reason)), hit, view, cal, self.clock))

    def test_independent_rebound_survives_missing_outgoing_track_only_with_reviewed_reply(self):
        from collections import Counter
        from replay_cues import extra_flight

        shot = dict(result='in', track={'samples': [[400, 0, 0, .034]]})
        following = dict(track=None, tMs=1000)
        row = dict(rise=dict(stage='apex', path=[[.4, 0, 0, .034], [.6, .5, 2, 2],
                                                [.95, 1, 5.5, 1.2], [1, 1, 6, 1]]))
        reply = dict(t=1, clock='source', clockEvidence='observed', status='reviewed',
                     contactPx=[320, 240], feet=[300, 260])
        report = Counter()
        for change in [dict(status='candidate'), dict(t=.96), dict(feet=None), dict(clockEvidence='')]:
            extra_flight(shot, following, row, dict(reply, **change), self.clock, report)
            self.assertEqual(len(shot['track']['samples']), 1)
        extra_flight(shot, following, row, reply, self.clock, report)
        self.assertEqual([s[0] for s in shot['track']['samples']], [400, 600, 950])
        self.assertEqual(report['fittedRebounds'], 1)
        self.assertIsNone(following['track'])

    def test_no_bridge_between_different_fits(self):
        from collections import Counter
        from replay_cues import extra_flight
        shot = dict(result='in',track={'samples':[[400,0,0,.034]]})
        following = dict(track={'samples':[[1000,1,5,1.5]]})
        row = dict(rise=dict(stage='apex',path=[[.4,0,0,.034],[.6,.5,2,2],[1,1,6,1]]))
        report = Counter()
        extra_flight(shot,following,row,dict(clock='source',clockEvidence='observed'),self.clock,report)
        self.assertEqual(len(shot['track']['samples']),1)
        self.assertEqual(report['rejectedJoins'],1)

    def test_source_ledger_independent_of_duplicate_clips_holds_extras_and_replays(self):
        p, r = self.project, self.record
        p['clips'].reverse()
        p['clips'] += [
            dict(p['clips'][-1], id='highlight'),
            dict(p['clips'][-1], id='paused', kind='hold', durationFrames=2000),
        ]
        p['answers']['P002']['deadBallType'] = 'replay'
        p['answers']['P004']['extra'] = True
        p['overlays'] = [dict(id='title', component='scoreboard', clipId='c0', startFrame=0, endFrame=4)]
        result = self.compile()
        self.assertEqual([p['startMs'] for p in result['points']], [0, 9600])
        self.assertEqual(self.report['contacts'], 6)
        self.assertEqual([p['nearId'] for p in result['points']], ['A', 'B'])
        p['clips'].reverse()
        r['shots'].reverse()
        self.assertEqual(self.compile(previous=self.ids), result)

    def test_tentative_scores_candidates_and_missing_evidence(self):
        p, r = self.project, self.record
        p['answers']['P001']['reviewConfirmed'] = False
        p['answers']['P002'] = dict(winnerUndetermined=True, reviewConfirmed=True)
        r['pointCalls'] = {'P001': {'chart': {'winner': 'A', 'evidence': 'Test only'}}}
        r['shots'][0].pop('attempt')
        r['shots'][1]['confidence'] = 'unknown'
        for shot in r['shots'][3:6]:
            shot['status'] = 'candidate'
        for shot in r['shots'][6:9]:
            shot['status'] = 'excluded'
        plan = self.prepare()
        plan['points'][3]['unknownEnd'] = True
        a, b, c, d = self.compile(plan)['points']
        self.assertIsNone(a['winnerId'])
        self.assertEqual((a['coverage'], len(a['shots'])), ('partial', 1))
        self.assertEqual(self.report['unrepresentable'], 2)
        self.assertEqual(self.report['candidates'], 3)
        self.assertEqual((b['coverage'], b['startMs'], b['endMs'], b['winnerId']), ('gap', 4800, 9600, None))
        self.assertEqual((c['coverage'], c['winnerId'], c['nearId']), ('gap', 'A', None))
        self.assertIsNone(d['nearId'])
        self.assertEqual(d['winnerId'], 'B')

    def test_review_unknown_never_deduced_from_terminal(self):
        self.project['answers']['P001'] = dict(reviewConfirmed=True, winnerUndetermined=True)
        q = self.compile()['points'][0]
        self.assertEqual(q['shots'][-1]['result'], 'out')
        self.assertIsNone(q['winnerId'])

    def test_missing_finish_is_not_completed_by_the_score(self):
        self.record['shots'] = [simple('P001', 'short', 0.4)]
        self.assertEqual(self.compile()['points'][0]['coverage'], 'partial')
        self.project['answers']['P001'].update(scoringPlayerId='A', deadBallType='winner')
        self.assertEqual(self.compile()['points'][0]['coverage'], 'partial')
        self.record['shots'][0]['result'] = 'winner'
        point = self.compile()['points'][0]
        self.assertEqual((point['coverage'], point['shots'][0]['result']), ('complete', 'in'))

    def test_range_must_contain_the_shot_evidence(self):
        p = self.project
        p['clips'].append(dict(p['clips'][0], id='short', outFrame=24))
        plan = self.prepare()
        plan['points'][0]['clips'] = ['short']
        point = self.compile(plan)['points'][0]
        self.assertEqual(self.report['outsideSelection'], 3)
        self.assertEqual((point['coverage'], point['endMs'], point['shots']), ('gap', 800, []))

    def test_no_confirmations_are_created_for_a_blank_project(self):
        self.record['shots'] = []
        self.project['answers'] = {}
        with self.assertRaisesRegex(ValueError, 'Review evidence'):
            self.compile()
        self.record['shots'] = [simple('P001', 'serve', 0.5, attempt=None)]
        with self.assertRaisesRegex(ValueError, 'Review evidence'):
            self.compile()

    def test_unconfirmed_map_keeps_bounce_time_only(self):
        self.record['views'][0]['confirmed'] = False
        self.record['shots'][0]['fit'] = True
        q = self.compile()['points'][0]['shots'][0]
        self.assertEqual(q['bounce'], dict(tMs=930, xyM=None))
        self.assertTrue(all(q[key] is None for key in ('feetM', 'opponentM', 'track')))
        self.assertEqual(self.report['unavailableTracks'], 1)

    def test_fault_let_and_held_second_serve_across_cuts(self):
        p, r = self.project, self.record
        p['clips'][0]['outFrame'] = 60
        p['clips'].append(dict(p['clips'][0], id='retry', inFrame=90, outFrame=144))
        r['shots'] = [
            simple('P001', 'dismiss', 0.4, result='let'),
            simple('P001', 'first', 1.2, result='fault'),
            simple('P001', 'more', 3.2, result='let', attempt=2),
            simple('P001', 'last', 4.2, result='fault', attempt=2),
        ]
        p['answers']['P001']['doubleFaultConfirmed'] = True
        q = self.compile()['points'][0]
        self.assertEqual((q['startMs'], q['endMs'], q['coverage'], q['winnerId']), (0, 4800, 'complete', 'B'))
        self.assertEqual([s['attempt'] for s in q['shots']], [1, 1, 2, 2])
        self.assertEqual([s['tMs'] for s in q['shots']], [400, 1200, 3200, 4200])
        r['shots'].pop(1)
        self.assertEqual(self.compile()['points'][0]['coverage'], 'partial')
        p['answers']['P001']['scoringPlayerId'] = 'A'
        with self.assertRaisesRegex(ValueError, 'conflicting'):
            self.compile()

    def test_second_serve_ace_with_first_missing_stays_partial(self):
        self.record['shots'] = [simple('P001', 'ace', 1.4, result='ace', attempt=2)]
        self.project['answers']['P001'].update(scoringPlayerId='A', deadBallType='ace')
        q = self.compile()['points'][0]
        self.assertEqual((q['coverage'], q['shots'][0]['attempt'], q['winnerId']), ('partial', 2, 'A'))
        self.record['shots'][0]['attempt'] = 1
        self.assertEqual(self.compile()['points'][0]['coverage'], 'complete')

    def test_source_order_conflict_and_edit_coverage(self):
        plan = self.prepare()
        plan['points'].reverse()
        with self.assertRaisesRegex(ValueError, 'overlapping'):
            self.compile(plan)
        self.record['scope'] = 'full'
        plan = self.prepare()
        plan['coverage'] = 'whole-match'
        self.assertEqual(self.compile(plan)['coverage'], 'whole-match')
        plan['points'].pop()
        with self.assertRaisesRegex(ValueError, 'inventory'):
            self.compile(plan)
        plan['coverage'] = 'excerpt'
        plan['points'].append(dict(pointId='P001', clips=[]))
        with self.assertRaisesRegex(ValueError, 'unique'):
            self.compile(plan)

    def test_insert_reorder_retire_and_restore_identities(self):
        plan = self.prepare()
        first = copy.deepcopy(plan)
        first['points'].pop(0)
        before = self.compile(first)
        after = self.compile(plan, self.ids)
        self.assertEqual(before['points'], after['points'][1:])
        self.assertEqual(after['points'][0]['pointId'], 'P004')
        self.assertEqual(self.compile(first, self.ids), before)
        self.assertEqual(self.compile(plan, self.ids), after)
        self.record['shots'][1]['id'] = 'other'
        self.record['shots'][2]['replyTo'] = 'other'
        revised = self.compile(previous=self.ids)
        self.assertEqual([s['shotId'] for s in revised['points'][0]['shots']], ['P004-1', 'P004-4', 'P004-3'])

    def test_ids_never_reused_for_another_participant_or_point(self):
        self.compile()
        self.record['profiles']['A']['id'] = 'changed'
        with self.assertRaisesRegex(ValueError, 'identity changed'):
            self.compile(previous=self.ids)
        self.record['profiles']['A']['id'] = 'player-river'
        self.record['shots'] = [simple('P001', 'P003-1', 1)]
        with self.assertRaisesRegex(ValueError, 'reused'):
            self.compile(previous=self.ids)

    def test_watch_for_recycled_keys_in_same_point_and_disjoint_ranges(self):
        self.compile()
        self.record['shots'] = [simple('P001', 'P001-1', 2.94)]
        with self.assertRaisesRegex(ValueError, 'different contact'):
            self.compile(previous=self.ids)
        self.record['shots'] = [simple('P001', 'new', 6.2)]
        self.project['clips'] = [dict(self.project['clips'][1], pointId='P001')]
        with self.assertRaisesRegex(ValueError, 'disjoint'):
            self.compile(previous=self.ids)

    def test_removed_point_requires_explicit_slot_for_a_whole_match(self):
        self.project['clips'].pop(1)
        del self.record['shots'][3:6]
        self.record['scope'] = 'full'
        plan = self.prepare()
        plan['coverage'] = 'whole-match'
        with self.assertRaisesRegex(ValueError, 'inventory'):
            self.compile(plan)
        plan['points'].insert(1, dict(pointId='P002', clips=[]))
        q = self.compile(plan)['points'][1]
        self.assertEqual((q['coverage'], q['winnerId'], q['startMs']), ('gap', 'B', None))
        self.project['answers']['P002']['extra'] = True
        changed = self.prepare()
        changed['points'] = plan['points']
        with self.assertRaisesRegex(ValueError, 'missing point'):
            self.compile(changed)

    def test_correction_and_earlier_let_can_be_retried_together(self):
        self.record['shots'] = [simple('P001', 'attempt', 1.0, result='fault')]
        before = self.compile()
        self.record['shots'] = [
            simple('P001', 'let', 1.8, result='let'),
            simple('P001', 'attempt', 2.2, result='fault'),
        ]
        corrected = self.compile(previous=self.ids)
        self.assertEqual(
            before['points'][0]['shots'][0]['shotId'], corrected['points'][0]['shots'][1]['shotId']
        )
        self.assertEqual(corrected, self.compile(previous=self.ids))

    def test_high_lob_keeps_actual_solver_samples_inside_replay_threshold(self):
        path = [[0.4 + i / 20, i / 24, -11 + i / 2, (48 - i) / 20] for i in range(49)]
        data = flight_samples(self.clock, {'flight': {'path': path}}, dict(tMs=2800, xyM=[2, 13]), 400)
        self.assertEqual(len(data['samples']), 9)
        for i, s in enumerate(data['samples']):
            self.assertEqual(s[0], 400 + 300 * i)
            self.assertEqual(s[1:], path[i * 6][1:])
        self.assertIsNone(
            flight_samples(self.clock, {'flight': {'path': path}}, dict(tMs=2800, xyM=[1, 13]), 400)
        )

    def test_untimed_gap_acquires_first_window_without_renumbering(self):
        project, record = copy.deepcopy((self.project, self.record))
        self.project['clips'].pop(1)
        self.project['review']['rows'].pop(1)
        self.project['answers'].pop('P002')
        del self.record['shots'][3:6]
        plan = self.prepare()
        plan['points'].insert(1, dict(pointId='P002', clips=[]))
        gap = self.compile(plan)
        self.project, self.record = project, record
        revised = self.compile(previous=self.ids)
        self.assertEqual([p['pointId'] for p in gap['points']], [p['pointId'] for p in revised['points']])
        self.assertEqual(revised['points'][1]['coverage'], 'complete')
        self.assertEqual(self.ids['windows']['P002'], [4800, 9600])

    def test_long_match_and_repeat_through_shared_reader(self):
        p, r = self.project, self.record
        count = 180
        span = p['assets'][0]['frames']
        clips, rows, answers, shots = p['clips'], p['review']['rows'], p['answers'], r['shots']
        p['clips'], p['review']['rows'], p['answers'], r['shots'], r['cues'] = [], [], {}, [], []
        n = p['assets'][0]['frames'] = count * span // 4
        r['views'][0].update(stop=n / FPS, marks={}, confirmed=False)
        r['scope'] = 'full'
        self.clock = Clock(
            dict(sha256='a' * 64, size=1), FPS, 0, Fraction(1, FPS), 0, range(n), Fraction(n, FPS)
        )
        for i in range(count):
            k = i % 4
            pid = f'local-{i}'
            delta = i // 4 * span
            p['clips'].append(
                dict(
                    clips[k],
                    id=f'cut-{i}',
                    pointId=pid,
                    inFrame=clips[k]['inFrame'] + delta,
                    outFrame=clips[k]['outFrame'] + delta,
                )
            )
            p['review']['rows'].append(dict(rows[k], pointId=pid, reviewId=f'row-{i}'))
            p['answers'][pid] = answers[clips[k]['pointId']]
            for j, old in enumerate(shots[k * 3 : k * 3 + 3]):
                shot = {
                    key: old[key]
                    for key in (
                        'player',
                        'phase',
                        'end',
                        'viewId',
                        'status',
                        'stroke',
                        'attempt',
                        'spin',
                        'spinEvidence',
                        'result',
                        'miss',
                        'confidence',
                        'evidence',
                        'pressureEvidence',
                    )
                    if key in old
                }
                shot.update(id=f'{pid}-{j}', pointId=pid, t=round(old['t'] + delta / FPS, 5))
                if j:
                    shot['replyTo'] = f'{pid}-{j - 1}'
                r['shots'].append(shot)
        plan = self.prepare()
        plan['coverage'] = 'whole-match'
        data = self.compile(plan)
        self.assertEqual(self.report['complete'], count)
        self.assertEqual(self.report['contacts'], count * 3)
        self.assertEqual(data['points'][-1]['endMs'], 864000)
        body = encode(data)
        self.assertEqual(encode(self.compile(plan, self.ids)), body)
        if os.environ.get('TENNIS_MATCH_KIT'):
            with tempfile.TemporaryDirectory() as tmp:
                path = Path(tmp) / 'long.json'
                path.write_bytes(body)
                series.conformance(os.environ['TENNIS_MATCH_KIT'], path)

    def test_untrusted_text_and_local_ids_stay_private(self):
        p, r = self.project, self.record
        p['title'] = 'SECRET'
        r['surface'] = 'SECRET'
        p['players'][0]['name'] = 'SECRET'
        p['clips'][0]['pointId'] = 'SECRET-point'
        p['review']['rows'][0]['pointId'] = 'SECRET-point'
        p['answers']['SECRET-point'] = p['answers'].pop('P001')
        for s in r['shots'][:3]:
            s['pointId'] = 'SECRET-point'
        r['shots'][2]['id'] = 'SECRET-shot'
        r['shots'][2]['evidence'] = 'https://example.invalid/SECRET'
        body = encode(self.compile())
        for label in (b'SECRET', b'synthetic', b'player-river', b'http', b'.mp4', b'profiles', b'notes'):
            self.assertNotIn(label, body)

    def test_limit_untrusted_selections_and_encodings(self):
        with self.assertRaisesRegex(ValueError, 'nested'):
            parse(b'[' * 40 + b']' * 40)
        with self.assertRaisesRegex(ValueError, 'Duplicate'):
            parse(b'{"field":1,"fiel\\u0064":2}')
        with self.assertRaisesRegex(ValueError, 'Nonfinite'):
            parse(b'{"field":NaN}')
        with self.assertRaisesRegex(ValueError, '16 MiB'), patch.object(series, 'LOCAL_BYTES', 8):
            series.read_bytes(Path(__file__))
        plan = self.prepare()
        plan['points'][0]['url'] = 'https://example.invalid/'
        with self.assertRaisesRegex(ValueError, 'pointId'):
            self.compile(plan)
        with self.assertRaisesRegex(ValueError, '32 MiB'), patch('coach_exchange.MAX_BYTES', 64):
            encode(self.compile())

    def test_analysis_ceiling_does_not_expand_private_inputs(self):
        mib = 1024 * 1024
        self.assertEqual(series.MAX_BYTES, 32 * mib)
        self.assertEqual(series.LOCAL_BYTES, 16 * mib)
        # The encoder adds quotes and a final LF. No large fixture is checked in.
        exact = encode('x' * (32 * mib - 3))
        self.assertEqual(len(exact), 32 * mib)
        with self.assertRaisesRegex(ValueError, '32 MiB'):
            encode('x' * (32 * mib - 2))
        with self.assertRaisesRegex(ValueError, '16 MiB'):
            encode('x' * (16 * mib - 2), max_mib=16)
        with self.assertRaisesRegex(ValueError, '16 or 32'):
            encode({}, max_mib=64)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'boundary.json'
            path.write_bytes(exact)
            self.assertEqual(series.read_bytes(path, analysis=True), exact)
            with self.assertRaisesRegex(ValueError, '16 MiB'):
                series.read_bytes(path)
            with path.open('ab') as stream:
                stream.write(b' ')
            with self.assertRaisesRegex(ValueError, '32 MiB'):
                series.read_bytes(path, analysis=True)

    def test_compatible_limit_does_not_change_bytes(self):
        data = self.compile()
        self.assertEqual(encode(data, max_mib=16), encode(data))

    def test_unrelated_views_and_doubles_refused(self):
        self.record['lineup'] = []
        with self.assertRaisesRegex(ValueError, 'singles'):
            self.prepare()
        self.record.pop('lineup')
        self.project['assets'].append(dict(self.project['assets'][0], id='other'))
        with self.assertRaisesRegex(ValueError, 'original'):
            self.prepare()


def real_video(path, variable=False):
    args = ['ffmpeg', '-v', 'error', '-nostdin', '-f', 'lavfi', '-i', 'testsrc2=size=160x96:rate=30:duration=2']
    if variable:
        args += ['-vf', "select='not(eq(mod(n,3),1))',setpts=PTS+2/TB", '-fps_mode', 'vfr']
    subprocess.run(
        [*args, '-c:v', 'libx264', '-threads', '1', '-g', '25', '-pix_fmt', 'yuv420p', str(path)], check=True
    )


def mark(t, who='A'):
    return dict(
        t=t,
        player=who,
        end='near' if who == 'A' else 'far',
        phase='serve',
        stroke='serve',
        attempt=1,
        status='reviewed',
        result='ace',
        confidence='high',
        evidence='Test serve',
    )


class SourceClock(unittest.TestCase):
    def test_ffmpeg_half_tick_ties_in_downsampled_proxies(self):
        # Compare source indices against actual rendered frames. All images
        # are synthetic. No images are decoded for this comparison at export.
        from local_render import grid_filter, source_input

        for rate in (Fraction(30), Fraction(30000, 1001)):
            with self.subTest(rate=rate), tempfile.TemporaryDirectory() as tmp:
                folder = Path(tmp)
                path = folder / 'rate.mp4'
                subprocess.run(
                    [
                        'ffmpeg',
                        '-v',
                        'error',
                        '-nostdin',
                        '-f',
                        'lavfi',
                        '-i',
                        f'testsrc2=size=160x96:rate={rate * 2}:duration=1',
                        '-c:v',
                        'libx264',
                        '-threads',
                        '1',
                        str(path),
                    ],
                    check=True,
                )
                asset = prepare_media(path, folder / 'proxy.mp4', fps=rate)
                clock, _ = original_clock(asset, rate)
                _, grid = grid_filter(asset, 0, rate)

                def frames(filters):
                    raw = subprocess.check_output(
                        source_input(asset, 0)
                        + filters
                        + ['-fps_mode', 'passthrough', '-pix_fmt', 'yuv420p', '-f', 'rawvideo', '-']
                    )
                    step = 160 * 96 * 3 // 2
                    return [raw[i : i + step] for i in range(0, len(raw), step)]

                original = frames([])
                self.assertEqual(len(original), len(set(original)))
                rendered = frames(['-vf', grid])
                self.assertEqual(len(rendered), 30)
                observed = [round(original.index(picture) * 1000 / (2 * rate)) for picture in rendered]
                self.assertEqual([clock.boundary(i) for i in range(30)], observed)

    def test_source_index_vfr_nonzero_origin_and_trimmed_proxy(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            media = root / 'variable.mp4'
            real_video(media, True)
            asset = prepare_media(media, root / 'bounded.mp4', fps=30, start=0.3, length=1.1)
            clock, identity = original_clock(asset, '30')
            self.assertEqual(identity['sha256'], sha(media.read_bytes()))
            self.assertEqual(clock.zero, 2)
            self.assertEqual(clock.offset, Fraction(3, 10))
            self.assertEqual(clock.recording['durationMs'], 2000)
            self.assertEqual([clock.boundary(k) for k in range(5)], [300, 300, 367, 400, 400])
            self.assertEqual(clock.boundary(asset['frames']), 1400)
            self.assertEqual(clock.event(0.04, False), 300)
            self.assertEqual(clock.event(0.04, True), 340)
            store = Store(root / 'editor')
            start(
                store.directory,
                root / 'bounded.media.json',
                'en',
                [dict(inFrame=0, outFrame=33, shots=[mark(0.04)])],
            )
            p, r = series.snapshot(store)
            data, _ = compile_match(p, r, source_selection(p, r), clock, Identities(p, r, 'check'), None)
            q = data['points'][0]
            self.assertEqual([q['startMs'], q['shots'][0]['tMs'], q['endMs']], [300, 300, 1400])

    def test_fractions_rounded_once_and_collisions_stopped(self):
        clock = Clock(
            dict(sha256='f' * 64, size=10),
            '30000/1001',
            Fraction(1001, 30000),
            Fraction(1, 30000),
            0,
            range(0, 30030, 1001),
            Fraction(1001, 1000),
        )
        self.assertEqual(clock.boundary(1), 67)
        self.assertEqual(clock.event('1001/30000', True), 67)
        with self.assertRaisesRegex(ValueError, 'outside'):
            clock.boundary(90)

    def test_duplicate_source_milliseconds_rejected(self):
        p, r = synthetic(count=1)
        r['shots'] = [
            simple('P001', 'a', 0.4, result='let', clock='source', clockEvidence='Checked'),
            simple('P001', 'b', 0.4001, result='fault', clock='source', clockEvidence='Checked'),
        ]
        c = Clock(dict(sha256='f' * 64, size=10), 30, 0, Fraction(1, 30), 0, range(144), Fraction(24, 5))
        with self.assertRaisesRegex(ValueError, 'overlapping'):
            compile_match(p, r, source_selection(p, r), c, Identities(p, r, 'test'), None)


class RevisionTests(unittest.TestCase):
    """Always test the publisher. Supply TENNIS_MATCH_KIT to also run the actual shared decoder."""

    @classmethod
    def setUpClass(cls):
        cls.work = tempfile.TemporaryDirectory()
        cls.base = Path(cls.work.name)
        cls.original = cls.base / 'original.mp4'
        real_video(cls.original)

    @classmethod
    def tearDownClass(cls):
        cls.work.cleanup()

    def setUp(self):
        self.root = self.base / self._testMethodName
        self.root.mkdir()
        self.media = self.root / 'private.mp4'
        shutil.copyfile(self.original, self.media)
        self.store = Store(self.root / 'editor')
        start(
            self.store.directory,
            self.media,
            'en',
            [
                dict(inFrame=0, outFrame=30, shots=[mark(0.4)]),
                dict(inFrame=30, outFrame=60, shots=[mark(1.4, 'B')]),
            ],
        )
        self.selection = self.root / 'private.json'
        draft(self.store, self.selection)
        self.output = self.root / 'series'
        self.kit = os.environ.get('TENNIS_MATCH_KIT')
        if not self.kit:
            # Default repository CI is independent of an external installation.
            # The reviewed Node contract is exercised by the opt-in cross-project run.
            def check_json(_, path):
                data = parse(path.read_bytes())
                self.assertEqual(data['schema'], 'tennis-match-analysis/v1-draft.1')
                self.assertEqual(len(data['players']), 2)

            checker = patch.object(series, 'conformance', side_effect=check_json)
            checker.start()
            self.addCleanup(checker.stop)

    def send(self, **options):
        return export(self.store, self.output, self.selection, self.kit, **options)

    def test_bound_verified_edit_never_replaces_original_analysis_clock(self):
        from local_media import export_video
        folder = self.root / 'approved'
        project = self.store.get()
        result = export_video(project, folder, user_requested=True)
        movie = Path(result['path'])
        source = self.root / 'prior.json'
        prior = self.send(replay_cues=source)
        with self.assertRaisesRegex(ValueError, 'replay-cues'):
            self.send(edited_video=movie)
        local = self.root / 'linked.json'
        linked = self.send(edited_video=movie, replay_cues=local)
        self.assertTrue(linked['unchanged'])
        self.assertEqual(linked['sha256'], prior['sha256'])
        self.assertNotIn(str(self.root), local.read_text())
        from coach_exchange_series import unpack_replay
        packet = self.root / 'replay.json'
        single = self.send(edited_video=movie, replay_file=packet)
        self.assertTrue(single['unchanged'])
        self.assertEqual(unpack_replay(packet), (Path(linked['file']).read_bytes(), local.read_bytes()))
        self.assertNotIn(str(self.root), packet.read_text())
        self.assertEqual(single, self.send(edited_video=movie, replay_file=packet))
        with self.assertRaises(ValueError):
            self.send(replay_cues=packet, replay_file=packet)
        with self.assertRaises(ValueError):
            self.send(replay_file=self.store.directory / 'replay.json')
        bad = parse(packet.read_bytes())
        bad['analysis'] += ' '
        packet.write_text(json.dumps(bad))
        with self.assertRaises(ValueError):
            unpack_replay(packet)
        with self.assertRaisesRegex(ValueError, 'fresh replay JSON'):
            self.send(edited_video=movie, replay_file=packet)
        doc = parse(local.read_bytes())
        cut = doc.pop('editor')
        self.assertEqual(doc, parse(source.read_bytes()))
        self.assertEqual(cut['sha256'], result['sha256'])
        self.assertEqual(len(cut['clips']), 2)
        self.assertEqual(cut['clips'][0]['inMs'], 0)
        self.assertEqual(cut['clips'][0]['outMs'], cut['clips'][1]['inMs'])
        self.assertEqual(cut['clips'][0]['inFrame'], 0)
        self.assertEqual(cut['clips'][0]['outFrame'], cut['clips'][1]['inFrame'])
        self.assertEqual(cut['clips'][1]['outFrame'], cut['frameClock']['frames'])
        self.assertEqual(cut['frameClock']['frames'], result['frames'])
        report = folder / 'export.json'
        saved = parse(report.read_bytes())
        for fields in [dict(revision=-1), dict(state='running'), dict(verifiedDecode=False),
                       dict(ranges=[]), dict(sha256='f'*64), dict(originals=[])]:
            report.write_text(json.dumps(dict(saved, **fields)))
            with self.assertRaises(ValueError):
                self.send(edited_video=movie, replay_cues=local)
        report.write_text(json.dumps(saved))
        # Moving the MP4 is safe. The submitted bytes, never a filename
        # or a location stored inside the receipt, are authoritative.
        copy_path = self.root / 'relocated.mp4'
        copy_path.write_bytes(movie.read_bytes())
        self.assertTrue(self.send(edited_video=copy_path, edit_receipt=report, replay_cues=local)['unchanged'])
        with copy_path.open('r+b') as handle:
            handle.write(b'wrong')
        with self.assertRaisesRegex(ValueError, 'exact verified'):
            self.send(edited_video=copy_path, edit_receipt=report, replay_cues=local)

    def test_match_report_resolves_slots_and_explicit_local_profile_ids(self):
        from coach import match_player

        self.assertEqual(match_player('A', {}), 'A')
        self.assertEqual(match_player('B', {'A': {'id': 'B'}}), 'B')
        self.assertEqual(match_player('alice', {'A': {'id': 'ben'}, 'B': {'id': 'alice'}}), 'B')
        with self.assertRaisesRegex(ValueError, 'select --player'):
            match_player('alice', {})

    def test_single_match_delivery_reopens_in_dashboard_and_local_history(self):
        import sqlite3
        from coach import _save_snapshot
        from match_file import open_match

        first = export(self.store, self.output, None, self.kit, default_match=True)
        file = Path(first['matchFile'])
        self.assertEqual(file.name, 'match.json')
        self.assertEqual(list(file.parent.iterdir()), [file])
        self.assertFalse(file.is_relative_to(self.output))
        self.assertEqual(first['contactCount'], 2)
        self.assertEqual(first['review']['contacts'], first['contactCount'])
        self.assertEqual(first['review']['tracked'], 0)
        self.assertEqual(first['review']['status'], 'recheck-source')
        self.assertEqual({r['point'] for r in first['review']['windows']}, {1, 2})
        body, cues, facts, stamp = series.read_packet(file)
        self.assertEqual(stamp, first['matchSha256'])
        self.assertEqual(sha(body), first['sha256'])
        self.assertEqual(facts['cuesSha256'], sha(cues))
        self.assertNotIn(b'private.mp4', file.read_bytes())
        self.assertNotIn(b'Test serve', file.read_bytes())
        self.assertEqual(self.send(default_match=True)['matchFile'], str(file))
        with self.assertRaisesRegex(ValueError, 'Reload'):
            self.send(default_match=True, expected_versions=(0, 0))
        roster = ['p-one', 'p-two']
        with self.assertRaisesRegex(ValueError, 'distinct'):
            open_match(file, self.kit, ['one', 'one'])
        snap, digest = open_match(file, self.kit, roster, ['Ada', 'Ben'], facts['date'] or '2026-12-01')
        self.assertEqual(stamp, digest)
        self.assertEqual([s['profile'] for s in snap['rows']], roster)
        self.assertEqual(len(snap['points']), 2)
        self.assertTrue(all('contact' not in s and 'regions' not in s for s in snap['rows']))
        self.assertNotIn(b'p-one', file.read_bytes())
        db = sqlite3.connect(':memory:')
        self.addCleanup(db.close)
        pid = 'portable:' + snap['id']
        for inserted in [True, False]:
            with db:
                self.assertIs(_save_snapshot(db, pid, snap, imported=True), inserted)
        self.assertEqual(db.execute('SELECT count(*) FROM matches').fetchone()[0], 1)
        self.assertEqual(db.execute('SELECT count(*) FROM participants').fetchone()[0], 2)
        from local_model import Conflict
        changed = dict(snap, revision=snap['revision']+1, profiles=dict(zip('BA', snap['profiles'].values())))
        with self.assertRaises(Conflict), db:
            _save_snapshot(db, pid, changed, imported=True)

    def test_rehashed_foreign_or_private_match_details_cannot_be_imported(self):
        from match_file import compact
        packet = read(self.send(default_match=True)['matchFile'])
        bad = self.root / 'altered.json'
        bad.write_bytes(compact(dict(packet, coaching=packet['coaching']+' ')))
        with self.assertRaisesRegex(ValueError, 'checksum'):
            series.read_packet(bad)
        for change in [dict(shotId='foreign'), dict(notes='Private'), dict(repair='zone'),
                       dict(regions={'contact': [[1, -2], [1, 3]]}), dict(height=True)]:
            facts = json.loads(packet['coaching'])
            facts['points'][0]['shots'][0].update(change)
            body = compact(facts)
            bad.write_bytes(compact(dict(packet, coaching=body.decode(), coachingSha256=sha(body))))
            with self.assertRaises(ValueError):
                series.read_packet(bad)
        facts = json.loads(packet['coaching'])
        facts['points'].reverse()
        body = compact(facts)
        bad.write_bytes(compact(dict(packet, coaching=body.decode(), coachingSha256=sha(body))))
        with self.assertRaises(ValueError):
            series.read_packet(bad)

    def test_replay_cues_are_bound_local_and_not_published_in_follow(self):
        follow = self.root/'follow'
        local = self.root/'replay.json'
        for bad in [self.selection,self.output/'cues.json',self.store.directory/'cues.json',follow/'cues.json']:
            with self.assertRaises(ValueError):
                self.send(replay_cues=bad,follow_dir=follow)
        first = self.send(replay_cues=local,follow_dir=follow)
        self.assertEqual(len(list(follow.iterdir())),1)
        self.assertEqual(Path(first['followFile']).read_bytes(),Path(first['file']).read_bytes())
        self.assertEqual(first['cuesSha256'],sha(local.read_bytes()))
        self.assertEqual(parse(local.read_bytes())['sha256'],first['sha256'])
        self.assertTrue(self.send(replay_cues=local,follow_dir=follow)['unchanged'])
        local.write_bytes(b'{}')
        with self.assertRaisesRegex(ValueError,'fresh replay cues'):
            self.send(replay_cues=local)
        self.assertEqual(local.read_bytes(),b'{}')

    def redraft(self, name):
        self.selection = self.root / name
        draft(self.store, self.selection)

    def change(self, **patches):
        _, record = series.snapshot(self.store)
        record['shots'][0].update(patches)
        save(self.store, record, load(self.store, self.store.get())['revision'])

    def test_follow_publishes_validated_prefix_only(self):
        folder = self.root / 'points'
        first = self.send(follow_dir=folder, through=1)
        body = (folder / 'r0000000001.json').read_bytes()
        self.assertEqual(Path(first['file']).read_bytes(), body)
        self.assertEqual(parse(body)['coverage'], 'excerpt')
        self.assertEqual(len(parse(body)['points']), 1)
        self.assertTrue(self.send(follow_dir=folder, through=1)['unchanged'])
        second = self.send(follow_dir=folder, through=2)
        full = read(second['followFile'])
        self.assertEqual(full['revision'], 2)
        self.assertEqual(full['previousSha256'], sha(body))
        self.assertEqual(full['points'][:1], parse(body)['points'])
        self.assertEqual(len(full['points']), 2)
        self.assertEqual(sorted(f.name for f in folder.iterdir()), ['r0000000001.json', 'r0000000002.json'])
        self.assertTrue(self.send(follow_dir=folder)['unchanged'])
        with self.assertRaisesRegex(ValueError, 'append'):
            self.send(follow_dir=folder, through=1, previous=second['sha256'])

    def test_folder_metadata_is_ignored_but_other_records_stay_private(self):
        folder = self.root / 'follow'
        self.send(follow_dir=folder, through=1)
        (folder/'.DS_Store').write_bytes(b'opaque metadata')
        (folder/'draft.json').write_bytes(b'not a reviewed revision')
        with self.assertRaisesRegex(ValueError, 'dedicated folder'):
            self.send(follow_dir=folder)
        (folder/'draft.json').unlink()
        self.assertEqual(self.send(follow_dir=folder)['revision'], 2)
        self.assertEqual((folder/'.DS_Store').read_bytes(), b'opaque metadata')

    def test_follow_prevents_unreviewed_replacement_or_private_files(self):
        folder = self.root / 'points'
        for path in (self.output / 'public', self.store.directory, self.root):
            with self.assertRaises(ValueError):
                self.send(follow_dir=path, through=1)
        for count in (0, 3, True):
            with self.assertRaises(ValueError):
                self.send(follow_dir=folder, through=count)
        self.assertFalse(self.output.exists())
        first = self.send(follow_dir=folder, through=1)
        self.change(confidence='low')
        self.redraft('changed.json')
        with self.assertRaisesRegex(ValueError, 'append'):
            self.send(follow_dir=folder)
        self.assertEqual(len(list(self.output.iterdir())), 1)
        self.send(previous=first['sha256'])
        with self.assertRaisesRegex(ValueError, 'append'):
            self.send(follow_dir=folder)

    def test_follow_can_recover_after_copy_failed(self):
        folder = self.root / 'points'
        with patch.object(series, '_publish', side_effect=OSError('busy')), self.assertRaises(OSError):
            self.send(follow_dir=folder, through=1)
        self.assertFalse(folder.exists())
        self.assertTrue(self.send(follow_dir=folder, through=1)['unchanged'])
        (folder/'r0000000001.json').write_bytes(b'changed')
        with self.assertRaisesRegex(ValueError, 'predecessor'):
            self.send(follow_dir=folder)

    def test_preserve_original_project_archive_and_permissions(self):
        def snapshot():
            return {
                p.relative_to(self.store.directory): p.read_bytes()
                for p in self.store.directory.rglob('*')
                if p.is_file()
            }

        before = snapshot()
        transfer = archive(self.store)
        first = self.send()
        self.assertIsNone(read(first['file'])['matchRef'])
        self.assertFalse(first['unchanged'])
        self.assertTrue(self.send()['unchanged'])
        self.assertEqual(snapshot(), before)
        self.assertEqual(transfer, archive(self.store))
        self.assertEqual(self.media.read_bytes(), self.original.read_bytes())
        self.assertEqual(read(first['file'])['recording']['sha256'], sha(self.media.read_bytes()))
        self.assertEqual(sha(Path(first['file']).read_bytes()), first['sha256'])
        self.assertEqual(
            Path(first['file']).with_suffix('.sha256').read_bytes(), (first['sha256'] + '\n').encode()
        )
        self.assertEqual(len(list(self.output.iterdir())), 1)

    def test_reconcile_before_appending_keep_old_revisions(self):
        first = self.send(match_ref='service-ref')
        origin = Path(first['file']).read_bytes()
        self.assertIsNone(parse(origin)['previousSha256'])
        with self.assertRaisesRegex(ValueError, 'Match reference'):
            self.send(match_ref='another')
        p = self.store.get()
        trimmed = self.store.apply(p['revision'], dict(type='trim', id='clip-1', inFrame=3, outFrame=29))
        with self.assertRaisesRegex(ValueError, 'reconcile'):
            self.send(previous=first['sha256'])
        data = load(self.store, trimmed)
        r = data['record']
        r['binding'] = binding(trimmed)
        save(self.store, r, data['revision'])
        with self.assertRaisesRegex(ValueError, 'Stale selection'):
            self.send(previous=first['sha256'])
        self.redraft('fresh.json')
        for prev in (None, '0' * 64):
            with self.assertRaisesRegex(ValueError, 'latest exact'):
                self.send(previous=prev)
        second = self.send(previous=first['sha256'])
        self.assertEqual(second['revision'], 2)
        self.assertTrue(self.send(previous=first['sha256'])['unchanged'])
        one, two = parse(origin), read(second['file'])
        self.assertEqual(one['analysisId'], two['analysisId'])
        self.assertEqual(two['matchRef'], 'service-ref')
        self.assertEqual(two['previousSha256'], first['sha256'])
        self.assertEqual(two['points'][0]['startMs'], 100)
        self.assertEqual([p['shots'] for p in one['points']], [p['shots'] for p in two['points']])
        self.assertEqual(Path(first['file']).read_bytes(), origin)
        self.change(confidence='medium')
        self.redraft('third.json')
        with self.assertRaisesRegex(ValueError, 'latest exact'):
            self.send(previous=first['sha256'])
        third = self.send(previous=second['sha256'])
        self.assertEqual(third['revision'], 3)
        self.assertEqual(read(third['file'])['previousSha256'], second['sha256'])

    def test_correction_and_note_only_revision(self):
        prior = self.send()
        self.change(evidence='Recheck on original media')
        with self.assertRaisesRegex(ValueError, 'Stale selection'):
            self.send(previous=prior['sha256'])
        self.redraft('note.json')
        self.assertTrue(self.send()['unchanged'])
        self.change(t=0.5)
        self.redraft('change.json')
        later = self.send(previous=prior['sha256'])
        self.assertEqual(read(later['file'])['points'][0]['shots'][0]['tMs'], 500)
        self.assertEqual(later['revision'], 2)

    def test_wrong_original_even_for_same_path_length_and_file_time(self):
        before = self.media.stat()
        body = self.media.read_bytes()
        self.media.write_bytes(body[:-1] + bytes([body[-1] ^ 1]))
        os.utime(self.media, ns=(before.st_atime_ns, before.st_mtime_ns))
        with self.assertRaisesRegex(ValueError, 'identity mismatch'):
            self.send()
        self.assertFalse(self.output.exists())

    def test_different_bound_source_needs_own_series(self):
        first = self.send()
        other = self.root / 'another'
        real_video(self.media.with_name('second.mp4'), True)
        prepare_media(self.root / 'second.mp4', self.root / 'other.mp4', fps=30)
        start(other, self.root / 'other.media.json', 'en', [dict(inFrame=0, outFrame=30, shots=[mark(0.4)])])
        self.store = Store(other)
        self.redraft('other.json')
        with self.assertRaisesRegex(ValueError, 'Different source'):
            self.send(previous=first['sha256'])
        self.output = self.root / 'second'
        fresh = self.send()
        self.assertEqual(fresh['revision'], 1)
        self.assertNotEqual(read(first['file'])['analysisId'], read(fresh['file'])['analysisId'])

    def test_corrupt_predecessor_private_mapping_or_wrong_target(self):
        first = self.send()
        p = Path(first['file'])
        for f in [p, p.with_suffix('.sha256'), p.parent / 'private.json']:
            saved = f.read_bytes()
            if f.name == 'private.json':
                altered = parse(saved)
                altered['ids']['points'] = {}
                f.write_bytes(json.dumps(altered).encode())
            else:
                f.write_bytes(saved + b' ')
            with self.assertRaisesRegex(ValueError, 'checksum|map changed'):
                self.send()
            f.write_bytes(saved)
        self.output = self.store.directory / 'write'
        with self.assertRaisesRegex(ValueError, 'outside'):
            self.send()
        with self.assertRaisesRegex(ValueError, 'outside'):
            draft(self.store, self.store.directory / 'new.json')

    def test_reject_interleaving_edit_and_failed_shared_check_without_revision(self):
        def change_while_checking(*_):
            self.change(confidence='medium')

        with patch.object(series, 'conformance', side_effect=change_while_checking):
            with self.assertRaisesRegex(ValueError, 'changed during'):
                self.send()
        self.assertFalse(self.output.exists())

    def test_stop_when_selection_changes_while_validating(self):
        def edit(*_):
            self.selection.write_bytes(self.selection.read_bytes() + b' ')

        with patch.object(series, 'conformance', side_effect=edit):
            with self.assertRaisesRegex(ValueError, 'Selection changed'):
                self.send()
        self.assertFalse(self.output.exists())

    def test_interleaving_export_preserves_the_first_writer(self):
        saved = []

        def compete(*_):
            with patch.object(series, 'conformance', return_value=None):
                saved.append(self.send())

        with patch.object(series, 'conformance', side_effect=compete):
            with self.assertRaisesRegex(ValueError, 'Series changed'):
                self.send()
        self.assertEqual(len(list(self.output.iterdir())), 1)
        self.assertEqual(self.send()['sha256'], saved[0]['sha256'])

    def test_approved_project_keeps_both_approval_and_editor_history(self):
        from local_model import write

        project = self.store.get()
        for row, player in zip(project['review']['rows'], ['A', 'B']):
            project['answers'][row['pointId']] = dict(
                serverId=player, scoringPlayerId=player, deadBallType='ace', reviewConfirmed=True
            )
        write(self.store.path, project)
        approved = self.store.apply(
            project['revision'], dict(type='approval', field='pointAttribution', confirmed=True)
        )
        self.assertTrue(approved['approval']['pointAttribution'])
        data = load(self.store, approved)
        record = data['record']
        record['binding'] = binding(approved)
        save(self.store, record, data['revision'])
        self.redraft('approved.json')
        previous = self.store.path.read_bytes()
        result = self.send()
        self.assertEqual([p['winnerId'] for p in read(result['file'])['points']], ['A', 'B'])
        self.assertEqual(self.store.path.read_bytes(), previous)

    def test_no_revision_after_checker_failure(self):
        self.redraft('again.json')
        with patch.object(series, 'conformance', side_effect=ValueError('synthetic rejection')):
            with self.assertRaisesRegex(ValueError, 'synthetic rejection'):
                self.send()
        self.assertFalse(self.output.exists())

    def test_refuse_wrong_match_ref_and_broken_chain(self):
        with self.assertRaisesRegex(ValueError, 'opaque'):
            self.send(match_ref='https://example.invalid/private')
        with self.assertRaisesRegex(ValueError, 'Missing earlier'):
            self.send(previous='a' * 64)
        self.assertFalse(self.output.exists())


class ReaderSafety(unittest.TestCase):
    def test_legacy_reader_does_not_receive_an_oversized_export(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(series.subprocess, 'run') as call:
            script = Path(tmp) / 'check.mjs'
            script.write_bytes(b'// old')
            analysis = Path(tmp) / 'analysis.json'
            analysis.write_bytes(b' ' * 9)
            with (
                patch.object(series, 'LOCAL_BYTES', 8),
                patch.dict(series.READERS, {sha(script.read_bytes()): {}}),
                self.assertRaisesRegex(ValueError, 'reader supports 16 MiB'),
            ):
                series.conformance(tmp, analysis)
            call.assert_not_called()

    def test_fail_closed_if_node_did_not_invoke_the_checker(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(series.subprocess, 'run') as call:
            path = Path(tmp) / 'check.mjs'
            path.write_bytes(b'// inert')
            (path.parent / 'schema.json').write_bytes(b'{}')
            call.return_value = subprocess.CompletedProcess([], 0, stdout='', stderr='')
            with (
                patch.object(series, 'SCHEMA_SHA', sha(b'{}')),
                patch.dict(series.READERS, {sha(path.read_bytes()): {}}),
            ):
                with self.assertRaisesRegex(ValueError, 'Shared check failed'):
                    series.conformance(tmp, path)

    def test_unknown_reader_is_never_invoked(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(series.subprocess, 'run') as call:
            path = Path(tmp) / 'check.mjs'
            path.write_bytes(b'// unreviewed kit')
            with self.assertRaisesRegex(ValueError, 'reviewed'):
                series.conformance(tmp, path)
            call.assert_not_called()


if __name__ == '__main__':
    unittest.main()
