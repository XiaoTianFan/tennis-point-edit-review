"""Round-trip a real, generated MP4 across two different source roots."""
import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from demo.coach_demo import build
from coach import snapshot
from coach_record import digest, load, save
from coach_transfer import archive, restore
from local_model import Store, write


class ProjectCopy(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.root = Path(cls.tmp.name)
        cls.original = cls.root / 'start'
        store = build(cls.original, count=2)
        p = store.get()
        saved = load(store, p)
        s = saved['record']['shots'][0]
        s.update(card=dict(value=90, unit='mph', timing='unknown', source='Test graphic'))
        lesson = dict(id='lesson', player=s['player'], title='Serve',
                      observed='Inside service line', interpretation='Space to attack',
                      alternative='Short return', practice='Vary depth', test='Vary direction',
                      shots=[s['id']])
        saved['record']['lessons'] = [lesson]
        save(store, saved['record'], saved['revision'])
        p['approval'] = dict(pointAttribution=True)
        p['events'].append(dict(note='EXCLUDED EVENT'))
        write(store.path, p)
        cls.mp4 = cls.root / '移動.mp4'
        shutil.copyfile(cls.original / 'diagram.mp4', cls.mp4)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def setUp(self):
        self.dir = self.root / self._testMethodName
        self.dir.mkdir()
        self.store = Store(shutil.copytree(self.original / 'editor', self.dir / 'before'))
        self.file = self.dir / 'study.json'
        self.new = self.dir / 'after'

    def pack(self):
        text = archive(self.store)
        self.assertNotIn(str(self.root), text)
        self.assertNotIn('EXCLUDED EVENT', text)
        self.file.write_text(text, encoding='utf8')
        return json.loads(text)

    def test_move_reprobe_and_recompute(self):
        content = self.pack()
        restore(self.new, self.file, self.mp4)
        other = Store(self.new)
        self.assertEqual(json.loads(archive(other)), content)
        a, b = self.store.get(), other.get()
        self.assertNotEqual(a['projectId'], b['projectId'])
        self.assertEqual(b['assets'][0]['originalPath'], str(self.mp4.resolve()))
        self.assertEqual(a['needsRebuild'], b['needsRebuild'])
        self.assertFalse(b['approval'] or b['undo'] or b['redo'])
        before, after = load(self.store, a), load(other, b)
        self.assertFalse(after['stale'] or after['outdated'])
        self.assertIn('evidenceKey', after['record']['shots'][0]['card'])
        self.assertEqual(dict(snapshot(before, a), revision=after['revision']), snapshot(after, b))
        with self.assertRaisesRegex(ValueError, 'new project'):
            restore(self.new, self.file, self.mp4)

    def test_different_video_or_changed_data(self):
        body = self.pack()
        with self.assertRaisesRegex(ValueError, 'exact original'):
            restore(self.new, self.file, self.original / 'proxy.mp4')
        body['project']['players'][0]['name'] = 'Changed'
        write(self.file, body)
        with self.assertRaisesRegex(ValueError, 'checksum'):
            restore(self.new, self.file, self.mp4)
        del body['sha256']
        body['project']['clips'][0]['outFrame'] = 9999999
        write(self.file, dict(body, sha256=digest(body)))
        with self.assertRaisesRegex(ValueError, 'Clip outside'):
            restore(self.new, self.file, self.mp4)
        self.assertFalse(self.new.exists())

    def test_reconciliation_and_lesson_status(self):
        p = self.store.get()
        p = self.store.apply(p['revision'], dict(type='trim', id='c0', inFrame=1, outFrame=p['clips'][0]['outFrame']))
        with self.assertRaisesRegex(ValueError, 'reconcile'):
            archive(self.store)
        data = load(self.store, p)
        data['record']['binding'] = data['changes']['binding']
        save(self.store, data['record'], data['revision'])
        self.pack()
        result = restore(self.new, self.file, self.mp4)
        self.assertEqual(result['outdated'], ['lesson'])
        self.assertIn('graphics-timing', Store(self.new).get()['needsRebuild'])
