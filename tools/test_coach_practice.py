"""Synthetic local tests for the opt-in on-court practice ledger."""
import copy
import json
import subprocess
import sys
import tempfile
import unittest
from datetime import date
from pathlib import Path

from tools.test_coach import ROOT, Conflict, Store, bundle, example, save, write
from coach_practice import practice, results, schedule


def plan():
    return dict(title='Make room', context='Practice, same opponent', slots=8,
                trigger='Before toss, ad-side second serve', A='Usual return position',
                B='Half step deeper', benefit='Deep return?', cost='Server stepped in?',
                expect='More depth without giving ground',
                rethink='More aces or easy attacks', source='private-source-88')


def entry(i, **fields):
    base = dict(day=date.today().isoformat(),session='a',slot=i,eligible='yes',
                actual='A',benefit='no',cost='no',finish='continued',end='?')
    base.update(fields)
    return base


def skip(i, **fields):
    return entry(i, eligible='?',actual='?',benefit='?',cost='?',finish='?',**fields)


class Practice(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.store=Store(tmp.name)
        self.path=Path(tmp.name)/'private.sqlite'
        self.p,self.r=example()
        self.r['date']=date.today().isoformat()
        write(self.store.path,self.p)
        self.data=save(self.store,self.r,0)
        self.rev=1

    def act(self,action,player='A',**payload):
        return practice(self.store,self.path,dict(action=action,player=player,
                                                 revision=self.rev,**payload))

    def new(self,**updates):
        return self.act('create',spec={**plan(),**updates})

    def test_order_eligibility_missing_and_pairs(self):
        for n in (2,64,200):
            order=schedule(n)
            self.assertEqual(len(order),n)
            self.assertTrue(all(order[k:k+2] in ('AB','BA') for k in range(0,n,2)))
        entries=[entry(1,benefit='yes',actual='B',end='win'),
                 entry(2,benefit='?',actual='B',cost='yes',end='loss',finish='passed'),
                 skip(3),entry(4,benefit='yes'),entry(5,session='b'),entry(6,session='c'),
                 entry(7,actual='other',session='c',benefit='?',cost='?',end='loss')]
        report=results(dict(schedule='ABBAABBA'),entries)
        self.assertEqual(report['eligiblePairs'],1)
        self.assertEqual(report['pairs']['benefit']['missing'],1)
        self.assertEqual(report['pairs']['end']['A'],1)
        self.assertEqual(report['pairs']['cost']['B'],1)
        self.assertEqual(report['A']['switched'],1)
        self.assertEqual(report['A']['execution']['n'],2)
        self.assertEqual(report['B']['benefit'],dict(n=0,d=1,total=3,missing=2,low=0,high=2))
        self.assertEqual(report['B']['finishes']['passed'],1)
        self.assertEqual(report['B']['exceptions'],[2,6,7])
        self.assertEqual(len(report['sessions']),3)
        self.assertEqual(report['remaining'],1)

    def test_creation_is_explicit_and_scoped(self):
        self.assertFalse(self.act('list')['cards'])
        self.assertFalse(self.path.exists())
        with self.assertRaises(ValueError):
            self.new(slots=5)
        with self.assertRaises(ValueError):
            self.new(B=plan()['A'])
        with self.assertRaises(ValueError):
            self.new(undeclared=True)
        with self.assertRaises(Conflict):
            practice(self.store,self.path,dict(action='create',player='A',revision=0,spec=plan()))
        self.assertFalse(self.path.exists())
        first=self.new()['plan']
        self.assertEqual(first['version'],1)
        self.assertFalse(self.act('list',player='B')['cards'])
        with self.assertRaises(ValueError):
            self.act('show',card=first['card'],player='B')
        a=self.act('create',parent=first['card'],spec=plan())
        self.assertEqual(a['plan']['version'],2)
        self.assertNotEqual(a['plan']['card'],first['card'])
        self.assertEqual(a['plan']['parent'],first['card'])
        self.assertEqual(self.act('show',card=first['card'])['plan'],first)
        self.assertEqual(len(self.act('list')['cards']),2)
        self.assertEqual(bundle(self.store,self.path)['history'],[])
        saved=bundle(self.store,self.path,dict(action='publish',revision=1))
        self.assertEqual(saved['history'],[])
        self.assertNotIn('private-source-88',json.dumps(saved))
        self.assertEqual(len(self.act('list')['cards']),2)

    def test_cumulative_no_overwrite_or_ambiguous_labels(self):
        answers=self.new()['answers']
        card=answers['card']
        def put(data,**params):
            return self.act('import',card=card,answers=data,**params)
        for bad in ([],[entry(2)],[entry(1),entry(1)],[entry(1,day='1990-03-03')],
                    [entry(1,session='')],[entry(1,day='2028-02-30')],[dict(skip(1),benefit='no')],
                    [entry(1,finish='winner',end='loss')],[entry(1,finish='passed',end='win')],
                    [entry(1,actual='D')],[entry(1,schedule='AB')],[entry(i+1) for i in range(9)]):
            with self.subTest(bad=bad),self.assertRaises(ValueError):
                put(dict(answers,entries=bad))
        good=dict(answers,entries=[skip(1),entry(2)])
        first=put(good)
        self.assertEqual(put(good),first)
        self.assertEqual(first['answers']['revision'],1)
        with self.assertRaises(Conflict):
            put(dict(answers,entries=[entry(1),entry(2)]))
        correction=dict(first['answers'],entries=[entry(1),entry(2)])
        with self.assertRaises(ValueError):
            put(correction)
        changed=put(correction,reason='Incorrect first entry')
        self.assertEqual(changed['versions'][0]['reason'],'Incorrect first entry')
        self.assertEqual(changed['answers']['revision'],2)
        self.assertEqual(self.act('audit',card=card,number=1)['answers'],first['answers'])
        with self.assertRaises(ValueError):
            put(dict(changed['answers'],entries=[entry(1)]),reason='Shorter')
        self.assertEqual(put(dict(changed['answers'],entries=[entry(1),entry(2),entry(3)]))
                         ['answers']['revision'],3)

    def test_film_keeps_result_separate_and_detects_reuse(self):
        first=self.new()
        card=first['plan']['card']
        answers=dict(first['answers'],entries=[entry(1),entry(2)])
        self.act('import',card=card,answers=answers)
        ref=dict(slot=1,point='P001',shot='P001-2')
        def link(value):
            return self.act('link',card=card,link=value,answerRevision=1)
        for invalid in [dict(ref,point='nonexistent'),dict(ref,shot='P002-2'),dict(ref,slot=3)]:
            with self.assertRaises(ValueError):
                link(invalid)
        a=link(ref)
        self.assertEqual(a,link(ref))
        self.assertEqual(a['links'][0]['state'],'current')
        self.assertEqual(a['answers']['entries'],answers['entries'])
        with self.assertRaises(ValueError):
            link(dict(ref,slot=2))
        with self.assertRaises(Conflict):
            self.act('unlink',card=card,link=a['links'][0],answerRevision=0)
        new=copy.deepcopy(self.data['record'])
        new['shots'][0]['balance']='stretched'
        save(self.store,new,1)
        self.rev=2
        changed=self.act('show',card=card)
        self.assertEqual(changed['links'][0]['state'],'changed')
        self.act('unlink',card=card,link=changed['links'][0],answerRevision=1)
        self.assertEqual(link(dict(ref,slot=2))['links'][0]['slot'],2)

    def test_card_text_privacy_and_cli(self):
        created=self.new(title='Do </script><img src=x> & recheck')
        html=self.act('card',card=created['plan']['card'],language='zh-CN')['html']
        for value in ['private-source-88',self.r['profiles']['A']['id'],self.r['matchId'],
                      '</script><img',self.p['assets'][0]['path']]:
            self.assertNotIn(value,html)
        self.assertIn('\\u003c/script',html)
        self.assertIn('"language":"zh-CN"',html)
        root=ROOT/'skills'/'tennis-point-edit-review'/'scripts'
        cmd=[sys.executable,str(root/'coach.py'),str(self.store.directory),
             'practice','--library',str(self.path),'--player','A']
        self.assertEqual(json.loads(subprocess.check_output(cmd)),self.act('list'))
        req=self.path.with_suffix('.json')
        write(req,dict(card=created['plan']['card'],language='zh-CN',action='card'))
        out=self.path.with_suffix('.html')
        subprocess.run(cmd+['--request',str(req),'--output',str(out)],check=True)
        self.assertEqual(out.read_text(encoding='utf-8'),html)
